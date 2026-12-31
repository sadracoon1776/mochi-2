"""Small, deterministic text transformations over an explicitly supplied payload.

These are text operations, not tools that execute, plan, save, or interpret
the payload as another request.  Keep output bounded and never guess item
boundaries or silently repair input.
"""
from __future__ import annotations

import re

MAX_PAYLOAD = 1600
MAX_ITEMS = 40
MAX_ITEM = 160

# Compose a bounded request header from action + explicit text object +
# intended format. Do not search for keywords inside an arbitrary sentence.
# The payload remains opaque: no instruction or clause inside it is run.
_PREFIX = r"(?:(?:(?:can|could|would|will) you )?(?:please )?)"
_LIST = r"(?:this list|(?:these|the following) (?:words|names|items|entries|lines)|the list|the following list)"
_TEXT = r"(?:this(?: (?:text|phrase|sentence|string|line))?|the following(?: (?:text|phrase|sentence|string|line))?|the (?:text|phrase|sentence|string|line))"
_FORMAT_VERB = r"(?:format|turn|convert|make|rewrite|write|put|render)"
_GOAL = r"(?:as|in|into|to)"
_ASCENDING = r"(?:alphabetically|in alphabetical order|in ascending alphabetical order|from a to z|a-z|in a-z order)"
_DESCENDING = r"(?:in reverse alphabetical order|in descending alphabetical order|from z to a|z-a|in z-a order)"
_BULLETS = r"(?:bullet points|a bulleted list|a bullet list|bullets)"
_NUMBERS = r"(?:a numbered list|numbered items|numbered points|numbered lines)"
_COMMAS = r"(?:a comma-separated list|comma-separated items|comma-separated text)"
_UPPER = r"(?:uppercase|upper case|all caps|capital letters)"
_LOWER = r"(?:lowercase|lower case|small letters)"
_COMMANDS = (
    ("alphabetical", rf"alphabeti[sz]e(?: {_LIST})?|(?:sort|put|arrange|order) {_LIST} {_ASCENDING}"),
    ("alphabetical_desc", rf"(?:sort|put|arrange|order) {_LIST} {_DESCENDING}"),
    ("reverse", rf"reverse (?:(?:the order of )?{_LIST})|(?:put|arrange) {_LIST} in reverse order"),
    ("unique", rf"deduplicate(?: {_LIST})?|(?:remove|delete|drop) (?:exact )?(?:duplicates|duplicate (?:items|entries|words)) from {_LIST}|remove duplicate items"),
    ("bullets", rf"{_FORMAT_VERB} {_LIST} {_GOAL} {_BULLETS}|make a bulleted list from|bullet(?:-point)? {_LIST}"),
    ("numbered", rf"number {_LIST}|{_FORMAT_VERB} {_LIST} {_GOAL} {_NUMBERS}|make a numbered list from"),
    ("commas", rf"{_FORMAT_VERB} {_LIST} {_GOAL} {_COMMAS}|(?:join|separate) {_LIST} with commas"),
    ("upper", rf"{_FORMAT_VERB} {_TEXT} (?:{_GOAL} )?{_UPPER}"),
    ("lower", rf"{_FORMAT_VERB} {_TEXT} (?:{_GOAL} )?{_LOWER}"),
)
_MATCHERS = tuple((op, re.compile(_PREFIX + r"(?:" + grammar + r")(?: please)?", re.I))
                  for op, grammar in _COMMANDS)


def demand(prompt):
    """Recognize a single operation over a safely delimited supplied payload.

    First colon or newline separates the command header from the exact data.
    An inline quote alone is not sufficient to infer what part to modify.
    Numerical conversions, history, personal subjects, compound instructions,
    and unsupported formatting requests fall through unchanged.
    """
    if not isinstance(prompt, str):
        return None
    text = prompt.strip()
    boundary = re.search(r"[:\n]", text)
    if not boundary or boundary.start() > 180:
        return None
    header = " ".join(text[:boundary.start()].split())
    # A command ending with a newline may include a polite question mark,
    # whereas punctuation inside a colon-terminated command is not rewritten.
    if boundary[0] == "\n":
        header = header.removesuffix("?")
    for operation, matcher in _MATCHERS:
        if matcher.fullmatch(header):
            return operation, text[boundary.end():]
    return None


def transform(prompt):
    """Return (operation, text, status) or None for an unrelated request."""
    parsed = demand(prompt)
    if parsed is None:
        return None
    operation, raw = parsed
    # Trim outer whitespace as the command/data separator, but preserve
    # characters, item spelling, duplicates (unless requested), and case.
    payload = raw.strip().replace("\r\n", "\n")
    if not payload or len(payload) > MAX_PAYLOAD:
        return operation, f"Provide text after the colon (1–{MAX_PAYLOAD} characters). Nothing changed.", "clarify"
    if operation in {"upper", "lower"}:
        value = payload.upper() if operation == "upper" else payload.lower()
        return operation, value, "completed"
    delimiters = [delimiter for delimiter in (",", ";", "\n") if delimiter in payload]
    if len(delimiters) > 1:
        # A newline might be an item separator, or merely a wrap between
        # comma-separated entries. Do not infer intent from mixed layouts.
        return operation, "Use one delimiter only: commas, semicolons, or one item per line. Nothing changed.", "clarify"
    items = [item.strip() for item in payload.split(delimiters[0])] if delimiters else [payload]
    if not 1 <= len(items) <= MAX_ITEMS or any(not item or len(item) > MAX_ITEM for item in items):
        return operation, f"Provide 1–{MAX_ITEMS} nonempty list items, each up to {MAX_ITEM} characters. Nothing changed.", "clarify"
    if operation in {"alphabetical", "alphabetical_desc"}:
        # Stable, case-insensitive Unicode ordering, not locale-dependent
        # collation. Keep duplicate entries and the original spelling.
        items.sort(key=str.casefold, reverse=operation == "alphabetical_desc")
    elif operation == "reverse":
        items.reverse()
    elif operation == "unique":
        items = list(dict.fromkeys(items))  # exact duplicates, stable first occurrence
    elif operation == "bullets":
        return operation, "\n".join("- " + item for item in items), "completed"
    elif operation == "numbered":
        return operation, "\n".join(f"{i}. {item}" for i, item in enumerate(items, 1)), "completed"
    return operation, ", ".join(items), "completed"
