"""Copy MOCHI's saved data to a dated folder. Nothing is changed or sent anywhere."""
import shutil
from datetime import datetime
from pathlib import Path


def handle(application, text):
    """Return None unless the owner asked for a backup."""
    if " ".join(text.lower().split()).rstrip(".!? ") not in ("back up", "backup"):
        return None
    data = Path(application.runtime.registry_path).resolve().parent
    target = data.parent / "backups" / datetime.now().strftime("data-%Y%m%d-%H%M%S-%f")
    # Voice models are large downloads, not your data
    shutil.copytree(data, target, ignore=shutil.ignore_patterns("voice", ".mochi-atomic.lock", ".mochi-atomic.stage"))
    return (f"Saved a copy of my data to: {target}\n"
            "To restore it, close MOCHI and put its contents back in the data folder.\n"
            "The copy isn't encrypted, and forgetting something later won't remove it from the copy.")
