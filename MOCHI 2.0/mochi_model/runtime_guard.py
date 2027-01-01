"""One active backend or updater per installation, without stale PID locks."""
from contextlib import contextmanager
import os
from pathlib import Path
import stat


INCOMPLETE_UPDATE_NAME = ".mochi-update-incomplete"


class RuntimeBusyError(OSError):
    """Another process holds the installation lease."""


@contextmanager
def installation_lease(root, *, purpose="runtime"):
    """Hold a nonblocking, OS-released file lock for the operation's lifetime.

    Keep the lock file itself in place: deleting it could let two processes
    lock different inodes. It holds no credentials or application data.
    Separate installation directories remain independent.
    """
    if purpose not in {"runtime","startup","venv","control"}:
        raise ValueError("Unknown installation lock purpose")
    path = Path(root) / f".mochi-{purpose}.lock"
    if path.is_symlink() or getattr(path,"is_junction",lambda: False)():
        raise OSError("Refusing a symbolic-link runtime lock.")
    flags = os.O_CREAT | os.O_RDWR | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(path, flags, 0o600)
    try:
        info=os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink!=1 or getattr(info,"st_file_attributes",0)&0x400:
            raise OSError("Runtime lock must be a regular file.")
        try:
            if os.name == "nt":
                import msvcrt
                # Windows supports locking a range beyond end-of-file.
                os.lseek(fd, 0, os.SEEK_SET)
                msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise RuntimeBusyError("MOCHI is already running or being updated in this installation. Close it first.") from None
        yield
    finally:
        # Closing releases the lease, including on exception/process exit.
        os.close(fd)
