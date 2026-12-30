"""Before starting, name any saved file that is damaged. Nothing is changed or deleted."""
import json
import sqlite3
from pathlib import Path

# Conversations, missed questions and outcome rewards are optional support
# state. Rewards fail closed to neutral ordering if unreadable; do not block
# the entire assistant or silently replace damaged evidence.
OPTIONAL = {"sessions.json", "unknown.json", "outcome_rewards.json", "translation_provenance.json"}
OPTIONAL_DATABASES = {"outcome_rewards.sqlite3"}


def damaged(folder):
    """Return the saved files that can't be read."""
    bad = []
    for path in sorted(Path(folder).glob("*.json")):
        if path.name not in OPTIONAL:
            try:
                json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError, RecursionError):
                bad.append(path)
    for path in sorted(Path(folder).glob("*.sqlite3")):
        if path.name in OPTIONAL_DATABASES:
            continue
        try:
            connection = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=1.0)
            try:
                result = connection.execute("PRAGMA quick_check").fetchone()[0]
            finally:
                connection.close()
        except sqlite3.DatabaseError as error:
            if "locked" in str(error):
                continue
            result = str(error)
        if result != "ok":
            bad.append(path)
    return bad


def message(bad):
    listed = "\n".join(f"  {path}" for path in bad)
    if any(Path(path).name == "session_owners.json" for path in bad):
        return ("MOCHI can't start because session ownership receipts are damaged:\n" + listed +
                "\nNothing was changed. Restore the verified local backup; do not rename or discard ownership receipts, "
                "because they prevent old conversation identities being reassigned.")
    return ("MOCHI can't start because saved data is damaged:\n" + listed +
            "\nNothing was changed. Keep a copy of the file, since it may be repairable."
            "\nTo start without it, add .damaged to the end of its name, then start MOCHI again."
            "\nWhatever that file held will be missing until it is repaired.")
