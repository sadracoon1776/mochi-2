"""One active backend or updater per installation, without stale PID locks."""
from contextlib import contextmanager
import os
from pathlib import Path
import stat


INCOMPLETE_UPDATE_NAME = ".mochi-update-incomplete"


class RuntimeBusyError(OSError):
    """Another process holds the installation lease."""


@contextmanager
def installation_lease(root):
    """Hold a nonblocking, OS-released file lock for the operation's lifetime.

    Keep the lock file itself in place: deleting it could let two processes
    lock different inodes. It holds no credentials or application data.
    Separate installation directories remain independent.
    """
    path = Path(root) / ".mochi-runtime.lock"
    if path.is_symlink():
        raise OSError("Refusing a symbolic-link runtime lock.")
    flags = os.O_CREAT | os.O_RDWR | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(path, flags, 0o600)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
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
