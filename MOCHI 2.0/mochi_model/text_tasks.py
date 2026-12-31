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
# Demonstratives/ellipsis are valid only with a clear data boundary and a
# specific operation. Never use an earlier conversational referent implicitly.
_PREFIX = r"(?:(?:(?:can|could|would|will) you )?(?:please )?)"
_LIST = r"(?:this list|(?:these|the following) (?:words|names|items|entries|lines)|the list|the following list|these|this|them|it|the following)"
_TEXT = r"(?:this(?: (?:text|phrase|sentence|string|line))?|the following(?: (?:text|phrase|sentence|string|line))?|the (?:text|phrase|sentence|string|line)|it)"
_FORMAT_VERB = r"(?:format|turn|convert|make|rewrite|write|put|render)"
_GOAL = r"(?:as|in|into|to)"
_ASCENDING = r"(?:alphabetically|in alphabetical order|in ascending alphabetical order|(?:from )?(?:a to z|a-z)|in a-z order)"
_DESCENDING = r"(?:in reverse alphabetical order|in descending alphabetical order|reverse alphabetically|(?:from )?(?:z to a|z-a)|in z-a order)"
_BULLETS = r"(?:bullet points|a bulleted list|a bullet list|bullets)"
_NUMBERS = r"(?:a numbered list|numbered items|numbered points|numbered lines)"
_COMMAS = r"(?:a comma-separated list|comma-separated items|comma-separated text)"
_UPPER = r"(?:uppercase|upper case|all caps|capital letters)"
_LOWER = r"(?:lowercase|lower case|small letters)"
_SORT = r"(?:sort|put|arrange|order)"
# Action-object-goal and concise action-goal are the same grammatical
# relation when the following payload is explicitly marked. Bare 'sort'
# cannot infer alphabetical vs numerical ordering; bare 'number' is
# similarly ambiguous. Only a uniquely named format is accepted.
_COMMANDS = (
    ("alphabetical", rf"alphabeti[sz]e(?: {_LIST})?|{_SORT}(?: {_LIST})? {_ASCENDING}|alphabetically {_SORT}(?: {_LIST})?"),
    ("alphabetical_desc", rf"{_SORT}(?: {_LIST})? {_DESCENDING}"),
    ("reverse", rf"reverse (?:(?:the order of )?{_LIST})|(?:put|arrange)(?: {_LIST})? in reverse order|reverse the order"),
    # A bare or singular "reverse" can also mean reverse characters;
    # use a separate payload shape check rather than guessing.
    ("reverse_elliptical", r"reverse(?: this| it)?"),
    ("unique", rf"deduplicate(?: {_LIST})?|(?:remove|delete|drop) (?:exact )?(?:duplicates|duplicate (?:items|entries|words))(?: from {_LIST})?|(?:remove|delete|drop) repeated (?:items|entries|words)(?: from {_LIST})?"),
    ("bullets", rf"{_FORMAT_VERB}(?: {_LIST})? {_GOAL} {_BULLETS}|make {_BULLETS}(?: (?:from|out of)(?: {_LIST})?)?|bullet(?:-point)? {_LIST}"),
    ("numbered", rf"number {_LIST}|{_FORMAT_VERB}(?: {_LIST})? {_GOAL} {_NUMBERS}|make {_NUMBERS}(?: (?:from|out of)(?: {_LIST})?)?"),
    ("commas", rf"{_FORMAT_VERB}(?: {_LIST})? {_GOAL} {_COMMAS}|(?:join|separate)(?: {_LIST})? with commas|comma-separate(?: {_LIST})?"),
    ("upper", rf"{_FORMAT_VERB}(?: {_TEXT})? (?:{_GOAL} )?{_UPPER}|(?:convert|change) {_TEXT} to {_UPPER}|(?:upper ?case|all caps)"),
    ("lower", rf"{_FORMAT_VERB}(?: {_TEXT})? (?:{_GOAL} )?{_LOWER}|(?:convert|change) {_TEXT} to {_LOWER}|lower ?case"),
)
_MATCHERS = tuple((op, re.compile(_PREFIX + r"(?:" + grammar + r")(?: please)?", re.I))
                  for op, grammar in _COMMANDS)


def _header_match(header):
    # Normalize typographic range dash in command only; preserve every
    # character of the supplied data.
    header = " ".join(header.split()).replace("–","-").replace("—","-")
    header = header.removesuffix("?").strip()
    # A singular reverse without an explicit order qualifier is ambiguous.
    if re.fullmatch(_PREFIX + r"reverse(?: this| it)?(?: please)?",header,re.I):
        return "reverse_elliptical"
    for operation, matcher in _MATCHERS:
        if matcher.fullmatch(header):
            return operation
    return None


# A single paired quoted span may serve as a text object when it is followed
# by the explicit case format. No list, numerical conversion, quotation
# interpretation or history reference is inferred. Only paired quote styles.
_QUOTED_TEXT = re.compile(_PREFIX + _FORMAT_VERB + ' (?:"(?P<double>[^"\\n]+)"|“(?P<curly>[^”\\n]+)”|\'(?P<single>[^\'\\n]+)\'|‘(?P<smart>[^’\\n]+)’) (?:' + _GOAL + r" )?(?P<case>" + _UPPER + "|" + _LOWER + r")(?: please)?[?.!]?" ,re.I)


def demand(prompt):
    """Single bounded operation, explicit current-turn data only.

    Colon/newline is the primary data boundary. Quoted text is accepted only
    for an explicit one-span case change. A generic conversion request,
    complex compound action, negation, or absent criterion does not match.
    """
    if not isinstance(prompt, str):
        return None
    text = prompt.strip()
    boundary = re.search(r"[:\n]", text)
    if boundary and boundary.start() <= 180:
        if operation:=_header_match(text[:boundary.start()]):
            return operation, text[boundary.end():]
    # Bound the quote matcher; the payload is not a second command.
    if len(text)<=MAX_PAYLOAD+180 and (quoted:=_QUOTED_TEXT.fullmatch(text)):
        payload=next(quoted[name] for name in ("double","curly","single","smart") if quoted[name] is not None)
        return ("quoted_upper" if re.fullmatch(_UPPER,quoted["case"],re.I) else "quoted_lower"),payload
    return None


def transform(prompt):
    """Return (operation, text, status) or None for an unrelated request."""
    parsed = demand(prompt)
    if parsed is None:
        return None
    operation, raw = parsed
    elliptical = operation == "reverse_elliptical"
    quoted = operation.startswith("quoted_")
    if quoted:
        operation = operation.removeprefix("quoted_")
    if elliptical:
        operation = "reverse"
    # Trim outer whitespace as the command/data separator, but preserve
    # characters, item spelling, duplicates (unless requested), and case.
    payload = (raw if quoted else raw.strip()).replace("\r\n", "\n")
    if not payload or len(payload) > MAX_PAYLOAD:
        return operation, f"Provide text after the colon (1–{MAX_PAYLOAD} characters). Nothing changed.", "clarify"
    if elliptical and not any(d in payload for d in (",",";","\n")):
        return operation, "Do you mean reverse list order or reverse text characters? Provide a separated list for the former. Nothing changed.", "clarify"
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
