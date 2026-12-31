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

_PREFIX = r"(?:(?:please|can you|could you|would you)\s+)?"
# Every recognizer has an explicit colon separating command from supplied data.
# No imperative verbs inside the data are ever parsed as commands.
_COMMANDS = (
    ("alphabetical", r"alphabeti[sz]e|(?:sort|put) (?:this list|these (?:words|names|items)) (?:alphabetically|in alphabetical order)"),
    ("reverse", r"reverse (?:this list|the order of (?:this list|these (?:words|names|items)))"),
    ("unique", r"deduplicate|remove duplicates from (?:this list|these items)|remove duplicate items"),
    ("bullets", r"(?:turn|convert) this list into bullet points|make a bulleted list from"),
    ("numbered", r"number these items|make a numbered list from"),
    ("commas", r"(?:turn|convert) this list (?:to|into) a comma-separated list"),
    ("upper", r"(?:write|convert|make) this (?:(?:in|to) )?uppercase"),
    ("lower", r"(?:write|convert|make) this (?:(?:in|to) )?lowercase"),
)
_MATCHERS = tuple((op, re.compile(_PREFIX + r"(?:" + pattern + r")\s*:[ \t]*(.*)", re.I | re.S))
                  for op, pattern in _COMMANDS)


def transform(prompt):
    """Return (operation, text, status) or None for an unrelated request."""
    if not isinstance(prompt, str):
        return None
    for operation, matcher in _MATCHERS:
        match = matcher.fullmatch(prompt.strip())
        if match:
            break
    else:
        return None
    # Trim outer whitespace as the command/data separator, but preserve
    # characters, item spelling, duplicates (unless requested), and case.
    payload = match[1].strip().replace("\r\n", "\n")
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
    if operation == "alphabetical":
        # Stable, case-insensitive Unicode ordering, not locale-dependent
        # collation. Keep duplicate entries and the original spelling.
        items.sort(key=str.casefold)
    elif operation == "reverse":
        items.reverse()
    elif operation == "unique":
        items = list(dict.fromkeys(items))  # exact duplicates, stable first occurrence
    elif operation == "bullets":
        return operation, "\n".join("- " + item for item in items), "completed"
    elif operation == "numbered":
        return operation, "\n".join(f"{i}. {item}" for i, item in enumerate(items, 1)), "completed"
    return operation, ", ".join(items), "completed"
