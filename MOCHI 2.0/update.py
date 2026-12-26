"""Install the newest MOCHI zip from Downloads, backing up replaced files."""
import zipfile
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
DOWNLOADS = Path.home() / "Downloads"


def wanted(name):
    """Only program files. Training text, notes and models are never replaced."""
    path = Path(name)
    if name.endswith("/") or ".." in path.parts or path.is_absolute() or ":" in name:
        return False
    if path.parts[0] in ("mochi", "mochi_model"):
        keep_yours = path.suffix == ".txt" and (HERE / path).exists()
        return path.suffix in (".py", ".json", ".html", ".js", ".txt") and not keep_yours
    return name in ("run.py", "MOCHI.bat")


def main():
    zips = [p for p in DOWNLOADS.glob("*.zip") if p.name.lower().startswith(("mochi_", "mochi wired"))]
    if not zips:
        print(f"No MOCHI zip found in {DOWNLOADS}")
        return
    newest = max(zips, key=lambda p: p.stat().st_mtime)
    with zipfile.ZipFile(newest) as archive:
        changed = [n for n in archive.namelist() if wanted(n)
                   and (not (HERE / n).exists() or (HERE / n).read_bytes() != archive.read(n))]
        if not changed:
            print(f"{newest.name}: you are already up to date.")
            return
        print(f"Found {newest.name}. These files will change:")
        print("\n".join("  " + n for n in changed))
        if input("Close MOCHI first. Install? (y/n) ").strip().lower() != "y":
            print("Nothing changed.")
            return
        backup = HERE / "backups" / datetime.now().strftime("%Y%m%d-%H%M%S")
        for name in changed:
            target = HERE / name
            if target.exists():
                (backup / name).parent.mkdir(parents=True, exist_ok=True)
                (backup / name).write_bytes(target.read_bytes())
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(archive.read(name))
    print("Updated. Old files are in the backups folder.")


if __name__ == "__main__":
    main()
