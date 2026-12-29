"""Keeping the user's notes straight: replacing, correcting and recalling them."""
import re
from collections import Counter

from . import documents
from mochi import retrieval

# Things a person has one of, so a new value replaces the old one. Pets and friends can be several.
ONE_ONLY = re.compile(r"(my (?:name|birthday|job|car|favou?rite \w+)) is |(call me) |(i live) (?:in|at|on|near) ", re.I)


def _same(a, b):
    tidy = lambda text: " ".join(text.lower().replace("’", "'").split()).rstrip(".! ")
    return tidy(a) == tidy(b)


def _slot(content):
    found = ONE_ONLY.match(content.strip())
    if not found:
        return None
    key = next(g for g in found.groups() if g).lower().replace("favorite", "favourite")
    return "my name" if key == "call me" else key


def notes(application, agent_id):
    """Every note, oldest first, so its number stays put as new ones arrive."""
    return [r for r in retrieval.owned(application.runtime.memory, agent_id)
            if r.get("category") == "note" and r.get("trust") == "local"]


def save(application, agent_id, content):
    """Save a note. Return the notes it replaced, or None if it was already saved."""
    content = content.strip()
    saved = notes(application, agent_id)
    if saved and any(_same(item["content"], content) for item in saved):
        return None
    slot = _slot(content)
    old = [item for item in saved if slot and _slot(item["content"]) == slot]
    new = application.remember(agent_id, content, category="note", source="chat_command")
    for item in old:  # only after the new one is safely written
        retrieval.supersede(application.runtime.memory, item, new)
    return [item["content"] for item in old]


def take_back(application, agent_id, text):
    """'My dog is not Max' or 'I no longer like tea' removes the note that says so, and only that."""
    said = text.strip().rstrip(".! ").replace("’", "'")
    said = re.sub(r"^(?:actually,? |no,? )", "", said, flags=re.I)
    if found := re.fullmatch(r"(my [\w' ]{1,40}?) (?:is not|isn't|is no longer) (.{1,60}?)(?: any ?more)?", said, re.I):
        claims = [f"{found.group(1)} is {found.group(2)}"]
    elif found := re.fullmatch(r"i (?:don't|do not|no longer) (?:like|love) (.{1,40}?)(?: any ?more)?", said, re.I):
        claims = [f"i like {found.group(1)}", f"i love {found.group(1)}"]
    else:
        return None
    gone = [item for item in notes(application, agent_id)
            if any(_same(item["content"], claim) for claim in claims)]
    for item in gone:
        retrieval.erase(application.runtime.memory, item["memory_id"], agent_id)
    return "Okay, I no longer remember: " + "; ".join(i["content"] for i in gone) if gone else None


def handle(application, agent_id, text, command):
    """Numbered notes and conversation history. Return None for anything else."""
    if command == "what do you remember":
        saved = notes(application, agent_id)
        if not saved:
            return "I have no notes yet."
        shown = saved[-100:]
        first = len(saved) - len(shown) + 1
        lines = [f"{n}. {item['content']} (saved {item.get('created_at', '')[:10]})"
                 for n, item in enumerate(shown, first)]
        return ("You asked me to remember:\n" + "\n".join(lines)
                + "\nTo change one: correct note 1: ...   To remove one: forget note 1")
    drop = re.fullmatch(r"forget note (\d{1,4})", command)
    change = re.fullmatch(r"(?:correct|change|update) note (\d{1,4})\s*:\s*(.+)", text, re.I | re.S)
    if drop or change:
        saved = notes(application, agent_id)
        number = int((drop or change).group(1))
        if not 1 <= number <= len(saved):
            return "There's no note with that number. Say 'what do you remember'."
        old = saved[number - 1]
        if change:
            new = application.remember(
                agent_id, change.group(2).strip(),
                category="note", source="chat_correction",
            )
            retrieval.supersede(application.runtime.memory, old, new)
        else:
            retrieval.erase(application.runtime.memory, old["memory_id"], agent_id)
        done = (f"Corrected. Was: {old['content']}. Now: {change.group(2).strip()}" if change
                else f"I forgot: {old['content']}")
        # Numbers move after a change, so show them again before the next one
        return done + "\n" + handle(application, agent_id, "", "what do you remember")
    if command in ("what did we talk about", "what were we talking about", "what have we talked about",
                   "conversation history"):
        return _history(application, agent_id)
    return None


# Housekeeping, not things you were talking about
COMMAND = re.compile(r"(teach:|forget\b|correct note|change note|update note|what did i teach|what do you remember"
                     r"|show |done \d|blocked \d|where did that|pack |help$|status$)", re.I)


def _history(application, agent_id):
    """What you said lately, from saved conversations. No guesses about what it meant."""
    skip = ("what did we talk about", "what were we talking about", "what have we talked about",
            "conversation history", "hi", "hello", "hey")
    said = [line for line in application.said(agent_id)
            if line.lower().rstrip("?.! ") not in skip and not COMMAND.match(line)]
    if not said:
        return "I have no saved conversation to look back on."
    lines = ["Lately you said:"] + [f"- {' '.join(line.split())[:100]}" for line in said[-8:]]
    often = Counter(word for line in said for word in documents._words(line))
    repeated = [word for word, count in often.most_common(5) if count >= 3]
    if repeated:
        lines.append("Words you keep coming back to: " + ", ".join(repeated))
    return "\n".join(lines)
