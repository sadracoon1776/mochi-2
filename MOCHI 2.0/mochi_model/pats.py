"""Friendly pats from the interface. Counted in memory only, so a restart forgets them."""
import re
import time

SPOTS = {"head": "my head", "forehead": "my forehead", "ear-left": "my left ear", "ear-right": "my right ear",
         "cheek-left": "my left cheek", "cheek-right": "my right cheek", "hand-left": "my left hand",
         "hand-right": "my right hand"}
RECENT = 600  # seconds
ASKING = re.compile(r"\b(pat|pats|patted|petted|headpats?)\b", re.I)


def _seen(application):
    if not hasattr(application, "pats"):
        application.pats = {}
        application.context_sources.append(lambda owner, message: _context(application, owner, message))
    return application.pats


def _total(entry):
    return ", ".join(f"{SPOTS[zone]} {count} time{'s' if count != 1 else ''}"
                     for zone, count in entry["spots"].items())


def _context(application, owner, message):
    entry = application.pats.get(owner)
    if not entry or (time.time() - entry["at"] > RECENT and not ASKING.search(message)):
        return []
    return [f"Since you started, the user has gently patted you on: {_total(entry)}."]


def record(application, owner, zone):
    """False for anything that isn't a friendly spot; nothing about it is kept."""
    if zone not in SPOTS:
        return False
    entry = _seen(application).setdefault(owner, {"spots": {}, "at": 0})
    entry["spots"][zone] = entry["spots"].get(zone, 0) + 1
    entry["at"] = time.time()
    return True


def handle(application, owner, text):
    if " ".join(text.lower().split()).rstrip(".!? ") not in ("did i pat you", "did i just pat you"):
        return None
    entry = getattr(application, "pats", {}).get(owner)
    return f"Yes: {_total(entry)} since I started." if entry else "Not since I started."
