"""Download the newest MOCHI from GitHub, backing up any file it replaces."""
import io
import urllib.request
import zipfile
from datetime import datetime
from pathlib import Path, PurePosixPath

HERE = Path(__file__).resolve().parent
SOURCE = "https://github.com/sadracoon1776/mochi-2/archive/refs/heads/main.zip"
FOLDER = "MOCHI 2.0"
INTERFACE = "Mochi-2 Interface.html"  # kept beside the folder on GitHub


def wanted(name):
    """Only program files. Training text, notes and models are never replaced."""
    path = PurePosixPath(name)
    if not name or name.endswith("/") or ".." in path.parts or path.is_absolute() or ":" in name or "\\" in name:
        return False
    if path.parts[0] == "packs":  # knowledge packs ready to add, not their source files
        return len(path.parts) == 2 and path.suffix == ".zip"
    if path.parts[0] in ("mochi", "mochi_model"):
        if "build" in path.parts or "data" in path.parts:
            return False
        keep_yours = path.suffix == ".txt" and (HERE / path).exists()
        return path.suffix in (".py", ".json", ".html", ".js", ".txt") and not keep_yours
    return name in ("run.py", "update.py", "MOCHI.bat")


def newer_files(data):
    """Return {name: new contents} for program files that differ from yours."""
    changed = {}
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        for entry in archive.namelist():
            parts = entry.split("/", 2)  # mochi-2-main / MOCHI 2.0 / file
            if len(parts) == 2 and parts[1] == INTERFACE:
                name = INTERFACE
            elif len(parts) == 3 and parts[1] == FOLDER and wanted(parts[2]):
                name = parts[2]
            else:
                continue
            new, target = archive.read(entry), HERE / name
            # Windows and GitHub end lines differently; that alone is not a change
            if not target.exists() or target.read_bytes().replace(b"\r\n", b"\n") != new.replace(b"\r\n", b"\n"):
                changed[name] = new
    return changed


def main():
    print("Checking GitHub for a newer MOCHI...")
    try:
        with urllib.request.urlopen(SOURCE, timeout=60) as response:
            changed = newer_files(response.read())
    except (OSError, zipfile.BadZipFile) as error:
        print(f"Couldn't download the update: {error}")
        return
    if not changed:
        print("You are already up to date.")
        return
    print("These files will change to match GitHub:")
    print("\n".join("  " + name for name in changed))
    if input("Close MOCHI first. Install? (y/n) ").strip().lower() != "y":
        print("Nothing changed.")
        return
    backup = HERE / "backups" / datetime.now().strftime("%Y%m%d-%H%M%S")
    for name, new in changed.items():
        target = HERE / name
        if target.exists():
            (backup / name).parent.mkdir(parents=True, exist_ok=True)
            (backup / name).write_bytes(target.read_bytes())
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(new)
    print("Updated. Old files are in the backups folder.")


if __name__ == "__main__":
    main()
