"""Two bounded, rebuildable offline reference copies; never owner data.

The OS lease prevents concurrent rebuilds. A fixed staging filename and atomic
replacement prevent a killed process leaving an unbounded series of copies.
A cache is reused only after its expected content digest is checked.
"""
from __future__ import annotations

import errno
import hashlib
import os
from pathlib import Path
import shutil
import stat
import tempfile
import time

from .runtime_guard import installation_lease, RuntimeBusyError

BANKS = {"english": "wordnet.sqlite3", "latin": "latin.sqlite3"}
RESERVE = 64 * 1024


def _ordinary(path, directory=False):
    st = path.lstat()
    mode = st.st_mode
    kind = stat.S_ISDIR(mode) if directory else stat.S_ISREG(mode)
    if (not kind or getattr(st, "st_file_attributes", 0) & 0x400
            or (not directory and st.st_nlink != 1)):
        raise OSError("Unsafe temporary reference path.")
    if hasattr(os, "getuid") and (st.st_uid != os.getuid() or mode & 0o077):
        raise OSError("Temporary reference cache must be private to this user.")
    return st


def _root():
    suffix = "-" + str(os.getuid()) if hasattr(os, "getuid") else ""
    path = Path(tempfile.gettempdir()) / ("mochi-reference-cache-v1" + suffix)
    path.mkdir(mode=0o700, exist_ok=True)
    _ordinary(path, directory=True)
    return path


def _exists(path):
    # A dangling symlink is not absence.
    return path.exists() or path.is_symlink()


def _valid(path, size, digest):
    if not _exists(path):
        return False
    if _ordinary(path).st_size != size:
        return False
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest() == digest


def materialize(bank, *, size, digest, build, available=None):
    if bank not in BANKS:
        raise ValueError("Unknown disposable reference bank.")
    root = _root() / bank
    root.mkdir(mode=0o700, exist_ok=True)
    _ordinary(root, directory=True)
    target = root / BANKS[bank]
    stage = root / (BANKS[bank] + ".stage")
    available = available or (lambda: shutil.disk_usage(root).free)
    for attempt in range(40):
        try:
            with installation_lease(root):
                if _exists(stage):
                    _ordinary(stage)
                    stage.unlink()
                if _valid(target, size, digest):
                    return target
                # Only these exact, private cache files are eligible for removal.
                if _exists(target):
                    _ordinary(target)
                    target.unlink()
                if available() < size + RESERVE:
                    raise OSError(errno.ENOSPC, "Not enough temporary reference storage.")
                fd = os.open(stage, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600)
                os.close(fd)
                try:
                    build(stage)
                    if not _valid(stage, size, digest):
                        raise ValueError("Temporary reference integrity check failed.")
                    os.replace(stage, target)
                    return target
                finally:
                    if _exists(stage):
                        _ordinary(stage)
                        stage.unlink()
        except RuntimeBusyError:
            if attempt == 39:
                raise
            time.sleep(.025)
    raise RuntimeBusyError("Reference cache is busy.")


def file_stamp(path):
    st = _ordinary(path)
    return (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns)
