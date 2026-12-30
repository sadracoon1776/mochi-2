"""Verified, local-only installation preparation for the Windows x64 kit.

The trusted runtime carries the exact package manifest. An untrusted copy in a
download cannot add a dependency, change its hash, or direct a file write.
Personal assets remain outside signed app updates and existing data is retained.
"""
from __future__ import annotations

import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path, PurePosixPath

MANIFEST = Path(__file__).with_name("offline_install_manifest.json")
MAX_FILE = 300 * 1024 * 1024
MAX_TOTAL = 490 * 1024 * 1024
MAX_ENTRIES = 120
LOCK = "requirements.lock"
ALLOWED_ASSET_PREFIXES = ("assets/reference/", "assets/voice/openvoice/",
                          "assets/voice/vosk-model-small-en-us-0.15/")


def _digest(path):
    h = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def _contained(root, name):
    p = PurePosixPath(name)
    if (p.is_absolute() or not p.parts or any(not re.fullmatch(r"[A-Za-z0-9_.+\-]+", part)
                                               or part in {".", ".."} for part in p.parts)
            or p.as_posix() != name):
        raise ValueError("Unsafe offline kit path")
    target = root.joinpath(*p.parts)
    for parent in (target, *target.parents):
        if parent == root:
            break
        if parent.is_symlink() or getattr(parent, "is_junction", lambda: False)():
            raise ValueError("Symbolic links/junctions are not accepted in the kit")
    if not target.resolve().is_relative_to(root.resolve()):
        raise ValueError("Offline kit path escapes its root")
    return target


def _manifest(path=MANIFEST):
    if path.stat().st_size > 64000:
        raise ValueError("Offline manifest too large")
    value = json.loads(path.read_text(encoding="utf-8"))
    if (value.get("format") != "mochi-offline-win-amd64-cp313/1"
            or not isinstance(value.get("files"), list)
            or not 1 <= len(value["files"]) <= MAX_ENTRIES):
        raise ValueError("Unrecognized offline kit manifest")
    seen, total = set(), 0
    for row in value["files"]:
        if not isinstance(row, dict) or set(row) != {"file", "bytes", "sha256"}:
            raise ValueError("Invalid offline kit entry")
        name = row["file"]
        if (not isinstance(name, str) or name in seen or type(row["bytes"]) is not int
                or not 0 < row["bytes"] <= MAX_FILE
                or not isinstance(row["sha256"], str) or not re.fullmatch(r"[a-f0-9]{64}", row["sha256"])):
            raise ValueError("Invalid or duplicate offline kit entry")
        if not (name == LOCK or (name.startswith("wheels/") and name.endswith(".whl")
                                 and name.count("/") == 1)
                or name.startswith(ALLOWED_ASSET_PREFIXES)
                or name in ("prerequisites/python-3.13.16-amd64.exe",
                            "prerequisites/vc_redist.x64.exe")):
            raise ValueError("Unsupported offline kit entry")
        seen.add(name)
        total += row["bytes"]
    if LOCK not in seen or total > MAX_TOTAL:
        raise ValueError("Incomplete or oversized offline kit")
    return value["files"]


def verify(root, manifest=MANIFEST):
    root = Path(root).resolve(strict=True)
    rows = _manifest(manifest)
    for row in rows:
        path = _contained(root, row["file"])
        if (not path.is_file() or path.stat().st_size != row["bytes"]
                or _digest(path) != row["sha256"]):
            raise ValueError(f"Missing or modified offline kit file: {row['file']}")
    return rows


def compatible():
    return (sys.platform == "win32" and sys.version_info[:2] == (3, 13)
            and platform.machine().lower() in {"amd64", "x86_64"}
            and sys.maxsize > 2**32)


def destinations(root, data, rows):
    root, data = Path(root).resolve(), Path(data)
    if data.is_symlink() or getattr(data,"is_junction",lambda: False)():
        raise ValueError("Refusing redirected personal data directory")
    data = data.resolve()
    result = []
    for row in rows:
        if not row["file"].startswith("assets/"):
            continue
        source = _contained(root, row["file"])
        target = _contained(data, row["file"].removeprefix("assets/"))
        if target.exists():
            if not target.is_file() or target.stat().st_size != row["bytes"] or _digest(target) != row["sha256"]:
                raise ValueError(f"Existing personal asset differs; not replacing {target.relative_to(data)}")
            continue
        result.append((source, target, row))
    return result


def install_assets(pending):
    for source, target, row in pending:
        target.parent.mkdir(parents=True, exist_ok=True)
        fd, name = tempfile.mkstemp(prefix=".mochi-kit-", dir=target.parent)
        os.close(fd)
        tmp = Path(name)
        try:
            shutil.copyfile(source, tmp)
            if tmp.stat().st_size != row["bytes"] or _digest(tmp) != row["sha256"]:
                raise ValueError("Offline asset changed during copying")
            # The exclusive link creates the destination atomically without
            # ever replacing a concurrent/existing personal asset.
            os.link(tmp, target)
        finally:
            tmp.unlink(missing_ok=True)


def install(root, data, *, manifest=MANIFEST):
    if not compatible():
        raise RuntimeError("This kit requires 64-bit Windows and CPython 3.13. Use the matching interpreter in a fresh folder.")
    root = Path(root).resolve()
    rows = verify(root, manifest)
    pending = destinations(root, data, rows)
    print("Offline kit verified. Installing pinned CPU and speech wheels without an index...")
    subprocess.run([sys.executable, "-m", "pip", "--isolated", "--disable-pip-version-check",
                    "install", "--no-index", "--only-binary=:all:", "--require-hashes",
                    "--find-links", str(root / "wheels"), "-r", str(root / LOCK)], check=True)
    subprocess.run([sys.executable, "-m", "pip", "--isolated", "check"], check=True)
    install_assets(pending)
    print("Pinned Latin dictionary, Piper voice and Vosk speech assets are ready.")
