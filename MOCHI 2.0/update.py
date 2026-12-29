"""Safely check, stage, back up, and install MOCHI source updates from GitHub."""
from __future__ import annotations

import argparse
import io
import os
import stat
import tempfile
import urllib.error
import urllib.request
import zipfile
from datetime import datetime
from pathlib import Path, PurePosixPath

HERE = Path(__file__).resolve().parent
SOURCE = "https://github.com/sadracoon1776/mochi-2/archive/refs/heads/main.zip"
FOLDER = "MOCHI 2.0"
INTERFACE = "Mochi-2 Interface.html"
MAX_ARCHIVE_BYTES = 512 * 1024 * 1024
MAX_TOTAL_UNPACKED = 768 * 1024 * 1024
MAX_ARCHIVE_ENTRIES = 20_000
MAX_COMPRESSION_RATIO = 1_000


def wanted(name: str) -> bool:
    """Allow program files only; never replace runtime data, models, or user notes."""
    path = PurePosixPath(name)
    if (not name or name.endswith("/") or ".." in path.parts or path.is_absolute()
            or ":" in name or "\\" in name or not path.parts):
        return False
    if path.parts[0] == "packs":
        return len(path.parts) == 2 and path.suffix == ".zip"
    if path.parts[0] in ("mochi", "mochi_model"):
        if any(part.lower() in {"build", "data", "__pycache__"} for part in path.parts):
            return False
        keep_yours = path.suffix == ".txt" and (HERE / name).exists()
        return path.suffix.lower() in {".py", ".json", ".html", ".js", ".txt"} and not keep_yours
    if len(path.parts) == 1:
        if name in (INTERFACE, "requirements.txt"):
            return True
        if path.suffix.lower() in {".py", ".bat"} and name in {
            "run.py", "update.py", "bootstrap.py", "MOCHI.bat", "UPDATE.bat"
        }:
            return True
    return False


def _target(name: str) -> Path:
    """Resolve an allowed path without following any local symlink outside the install."""
    if not wanted(name):
        raise ValueError(f"Refusing to access an unapproved path: {name}")
    root = HERE.resolve()
    parts = PurePosixPath(name).parts
    target = HERE.joinpath(*parts)
    if target.is_symlink():
        raise ValueError(f"Refusing to replace a symbolic link: {name}")
    parent = HERE
    for part in parts[:-1]:
        parent = parent / part
        if parent.is_symlink():
            raise ValueError(f"Refusing to follow a symbolic-link directory: {parent}")
        if parent.exists() and not parent.is_dir():
            raise ValueError(f"An update parent path is not a directory: {parent}")
    resolved_parent = target.parent.resolve()
    if resolved_parent != root and root not in resolved_parent.parents:
        raise ValueError(f"Update path escapes the installation folder: {name}")
    return target


def newer_files(data: bytes) -> dict[str, bytes]:
    """Validate the archive and return only approved, changed program files."""
    if len(data) > MAX_ARCHIVE_BYTES:
        raise ValueError("The update archive is larger than the allowed limit.")
    changed: dict[str, bytes] = {}
    seen: set[str] = set()
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        entries = archive.infolist()
        if len(entries) > MAX_ARCHIVE_ENTRIES:
            raise ValueError("The update archive contains too many entries.")
        if archive.testzip() is not None:
            raise ValueError("The update archive failed its CRC integrity check.")
        total = sum(item.file_size for item in entries)
        if total > MAX_TOTAL_UNPACKED:
            raise ValueError("The update archive expands beyond the allowed size.")
        for entry in entries:
            unix_mode = entry.external_attr >> 16
            if stat.S_ISLNK(unix_mode):
                raise ValueError(f"The update archive contains a symbolic link: {entry.filename}")
            if entry.flag_bits & 0x1:
                raise ValueError("Encrypted update archive entries are not supported.")
            if entry.file_size and (
                entry.compress_size == 0
                or entry.file_size / entry.compress_size > MAX_COMPRESSION_RATIO
            ):
                raise ValueError(f"The update archive contains an unsafe compression ratio: {entry.filename}")
            if entry.is_dir():
                continue
            parts = entry.filename.split("/", 2)
            if len(parts) == 2 and parts[1] == INTERFACE:
                name = INTERFACE
            elif len(parts) == 3 and parts[1] == FOLDER and wanted(parts[2]):
                name = parts[2]
                # Knowledge packs may be user-installed or customized; only add missing packs.
                if name.startswith("packs/") and (HERE / name).exists():
                    continue
            else:
                continue
            if name in seen:
                raise ValueError(f"The update archive contains a duplicate path: {name}")
            seen.add(name)
            new = archive.read(entry)
            target = _target(name)
            if not target.exists() or target.read_bytes().replace(b"\r\n", b"\n") != new.replace(b"\r\n", b"\n"):
                changed[name] = new
    return changed


def _atomic_write(target: Path, data: bytes) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(prefix=target.name + ".", suffix=".tmp", dir=target.parent)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, target)
    finally:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass


def install_files(changed: dict[str, bytes]) -> Path | None:
    """Install as one recoverable transaction; restore every touched file on failure."""
    if not changed:
        return None
    backup_root = HERE / "backups"
    if backup_root.is_symlink():
        raise ValueError("Refusing to write backups through a symbolic link.")
    backup = backup_root / datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    originals: dict[str, bytes | None] = {}
    try:
        for name, new in changed.items():
            target = _target(name)
            old = target.read_bytes() if target.is_file() else None
            originals[name] = old
            if old is not None:
                _atomic_write(backup / name, old)
            _atomic_write(target, new)
    except Exception:
        for name, old in originals.items():
            target = HERE / name
            if old is None:
                try:
                    target.unlink()
                except FileNotFoundError:
                    pass
            else:
                _atomic_write(target, old)
        raise
    return backup if any(value is not None for value in originals.values()) else None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--yes", action="store_true", help="Install without an interactive confirmation.")
    args = parser.parse_args(argv)

    print("Checking GitHub for MOCHI updates...")
    request = urllib.request.Request(SOURCE, headers={"User-Agent": "MOCHI-Updater/2.0"})
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            data = response.read(MAX_ARCHIVE_BYTES + 1)
        changed = newer_files(data)
    except (OSError, urllib.error.URLError, zipfile.BadZipFile) as error:
        print(f"Update check unavailable; continuing with the installed version: {error}")
        return 0
    except ValueError as error:
        print(f"Update rejected; no local files were changed: {error}")
        return 0

    if not changed:
        print("MOCHI is already up to date.")
        return 0
    print("Updates are available:")
    print("\n".join("  " + name for name in sorted(changed)))
    if not args.yes:
        try:
            answer = input("Install these updates? (y/n) ").strip().lower()
        except EOFError:
            answer = "n"
        if answer != "y":
            print("Update skipped; installed files were not changed.")
            return 0
    try:
        backup = install_files(changed)
    except (OSError, ValueError) as error:
        print(f"Update failed and rollback was attempted: {error}")
        return 1
    print("Update installed.")
    if backup:
        print(f"Previous files backed up to: {backup}")
    print("Dependencies will be checked by the launcher before MOCHI starts.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
