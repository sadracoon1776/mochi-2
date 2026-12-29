"""Keeping the user's notes straight: replacing, correcting and recalling them."""
import re
from collections import Counter

from . import documents
from mochi import consolidation, retrieval

# Things a person has one of, so a new value replaces the old one. Pets and friends can be several.
ONE_ONLY = re.compile(r"(my (?:name|birthday|job|car|favou?rite \w+|(?:morning|evening|daily|weekly) routine|preferred time for [\w -]{1,40}?)) is |(call me) |(i live) (in|at|on|near) ", re.I)
NAMED = re.compile(r"(?:my name is|call me) ([a-zA-Z][a-zA-Z' -]{0,30})[.!]*", re.I)
NATURAL = re.compile(
    r"(my (?:name|birthday|job|hobby|car|favou?rite \w+|(?:dog|cat|pet|friend)(?:'s name)?"
    r"|(?:morning|evening|daily|weekly) routine|preferred time for [\w -]{1,40}?) is [^?]{1,60}"
    r"|i (?:usually|normally) [^?]{1,60}"
    r"|i (?:like|love|enjoy) (?!you\b|it\b|that\b|this\b)[^?]{1,40}"
    r"|i live (?:in|at|on|near) [^?]{1,60})", re.I)


def _same(a, b):
    tidy = lambda text: " ".join(text.lower().replace("’", "'").split()).rstrip(".! ")
    return tidy(a) == tidy(b)


def slot_value(content):
    """Identify a configured single-value fact without rewriting its wording.

    Only known slot spelling aliases are canonicalized; values are compared
    separately. Same-value phrasings may coexist, changed values supersede.
    """
    signature = consolidation.note_signature(content)
    if signature[0] == "favorite":
        if re.search(r"\b(?:not|never|no longer|maybe|probably|possibly|might)\b", signature[2]):
            return None
        return ("my favorite " + signature[1], signature[2])
    found = ONE_ONLY.match(content.strip())
    if not found:
        return None
    key = (found.group(1) or found.group(2) or found.group(3)).lower()
    key = key.replace("favourite", "favorite")
    if key == "my favorite colour":
        key = "my favorite color"
    if key == "call me":
        key = "my name"
    value = content.strip()[found.end():]
    if found.group(4):
        value = found.group(4) + " " + value  # in/near/at are distinct
    value = consolidation.statement_normalized(value)
    if not value or value.endswith("?") or re.search(r"\b(?:not|never|no longer|maybe|probably|possibly|might)\b", value):
        return None  # negative or uncertain statements are not replacement values
    return (key, value)


def natural_name(text):
    match = NAMED.fullmatch(text.strip())
    if not match:
        return None
    name = match[1].strip()
    return name.title() if name.islower() else name


def natural_note(text):
    """Recognize a narrow set of durable chat facts without writing anything.

    Use this same recognizer before consent and before automatic capture.
    Other ordinary sentences remain conversation history, not implicit notes.
    """
    if not isinstance(text, str) or len(text) > 140 or "?" in text or "\n" in text:
        return None
    if name := natural_name(text):
        return f"my name is {name}"
    clean = re.sub(r"^actually,? ", "", text.strip(), flags=re.I).rstrip(".! ")
    if not clean or re.search(r"\b(is not|is no longer|isn't)\b", clean, re.I):
        return None
    signature = consolidation.note_signature(clean)
    if signature[0] in {"liking", "not-liking"}:
        # Preserve the user's wording (including safe reversed aliases), but
        # avoid automatically recording casual praise addressed to the agent.
        if not re.match(r"^(you|it|that|this)\b", signature[1]):
            return clean
        return None
    if signature[0] == "favorite":
        return clean
    if (negative := re.fullmatch(r"i (?:dislike|hate) (.+)", clean, re.I)):
        target = consolidation.statement_normalized(negative[1])
        if consolidation._plain_object(target) and not re.match(r"^(you|it|that|this)\b", target):
            return clean
        return None
    if NATURAL.fullmatch(clean):
        return clean
    return None


def notes(application, agent_id):
    """Every note, oldest first, so its number stays put as new ones arrive."""
    return [r for r in retrieval.owned(application.runtime.memory, agent_id)
            if r.get("category") == "note" and r.get("trust") == "local"]


def save(application, agent_id, content):
    """Save a note. Return the notes it replaced, or None if it was already saved."""
    content = content.strip()
    saved = notes(application, agent_id)
    duplicate = next((item for item in reversed(saved) if _same(item["content"], content)), None)
    slot = slot_value(content)
    old = []
    if slot:
        for item in saved:
            existing = slot_value(item["content"])
            if existing and existing[0] == slot[0] and existing[1] != slot[1]:
                old.append(item)
    if duplicate and not old:
        return None
    # If a repeated exact statement confirms a corrected slot, reuse its
    # existing active record rather than append another copy.
    if duplicate and old and application.runtime.consent_ledger is not None:
        raise PermissionError("Explicit memory.write consent is required.")
    new = duplicate or application.remember(agent_id, content, category="note", source="chat_command")
    # Retire all older versions together after the new one is safely written.
    retrieval.supersede_many(application.runtime.memory, old, new)
    return [item["content"] for item in old]


def take_back(application, agent_id, text):
    """'My dog is not Max' or 'I no longer like tea' removes the note that says so, and only that."""
    said = text.strip().rstrip(".! ").replace("’", "'")
    said = re.sub(r"^(?:actually,? |no,? )", "", said, flags=re.I)
    if found := re.fullmatch(r"(my [\w' ]{1,40}?) (?:is not|isn't|is no longer) (.{1,60}?)(?: any ?more)?", said, re.I):
        claims = [f"{found.group(1)} is {found.group(2)}"]
    elif found := re.fullmatch(r"i (?:don't|do not|no longer) (?:like|love|enjoy) (.{1,40}?)(?: any ?more)?", said, re.I):
        object_text = found.group(1)
        claims = [f"i like {object_text}", f"i love {object_text}", f"i enjoy {object_text}"]
    else:
        return None
    def matches(content, claim):
        if _same(content, claim):
            return True
        left, right = consolidation.note_signature(content), consolidation.note_signature(claim)
        if left[0] == right[0] == "liking" and left == right:
            return True
        old, target = slot_value(content), slot_value(claim)
        return bool(old and target and old == target)

    gone = [item for item in notes(application, agent_id)
            if any(matches(item["content"], claim) for claim in claims)]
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
