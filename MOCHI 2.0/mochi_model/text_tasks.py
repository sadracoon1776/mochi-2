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

# Explicit one-word spelling operations. Keep list reversal, arbitrary text,
# grapheme clusters, and ambiguous referents on their existing routes.
_WORD = r"""(?:"(?P<double>[A-Za-z]{1,160})"|“(?P<curly>[A-Za-z]{1,160})”|'(?P<single>[A-Za-z]{1,160})'|‘(?P<smart>[A-Za-z]{1,160})’|(?P<bare>[A-Za-z]{1,160}))"""
_REVERSED_SPELLING = re.compile(_PREFIX + r"(?:(?:spell|write the letters of) (?:the word )?)" + _WORD + r" (?:backwards?|in reverse)(?: please)?[?.!]?", re.I)
_REVERSE_LETTERS = re.compile(_PREFIX + r"reverse the letters (?:of|in) (?:the word )?" + _WORD + r"(?: please)?[?.!]?", re.I)


def demand(prompt):
    """Single bounded operation, explicit current-turn data only.

    Colon/newline is the primary data boundary. Quoted text is accepted only
    for an explicit one-span case change. A generic conversion request,
    complex compound action, negation, or absent criterion does not match.
    """
    if not isinstance(prompt, str):
        return None
    text = prompt.strip()
    if len(text) <= MAX_ITEM+180:
        spelling = _REVERSED_SPELLING.fullmatch(text) or _REVERSE_LETTERS.fullmatch(text)
        if spelling:
            payload = next(value for value in spelling.groupdict().values() if value is not None)
            # Pronouns are referents unless the caller explicitly quoted a word.
            if spelling["bare"] is None or payload.casefold() not in {"it","this","that","them","these","those","word"}:
                return "reverse_letters", payload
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
    if operation == "reverse_letters":
        return operation, payload[::-1], "completed"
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

# Explicitly invoked, approved text-only procedures. These are compositions
# of the existing pure text transformations, never arbitrary executable code.
# A skill approval remains permission-free guidance. The separate current
# user request supplies the only authority to transform this literal input.
_SKILL_CALL = re.compile(r"(?is)^use skill[ \t]+([^:\r\n]{1,80}):([\s\S]*)$")
_COMPOSE_OPS = {
    "alphabetical": "sort this list alphabetically",
    "alphabetical_desc": "sort this list in reverse alphabetical order",
    "reverse": "reverse the order",
    "unique": "remove exact duplicates from this list",
    "bullets": "format this list as bullet points",
    "numbered": "format this list as a numbered list",
    "commas": "join this list with commas",
}
_COMPOSE_LIST = {"alphabetical", "alphabetical_desc", "reverse", "unique"}
_COMPOSE_OUTPUT = {"bullets", "numbered", "commas"}


def skill_invocation(prompt):
    if not isinstance(prompt,str):
        return False
    request=prompt.strip()
    # Do not turn ordinary discussion of a skill into a procedure command.
    return request.casefold()=="use skill" or bool(re.match(r"(?i)^use skill[ \t]+[^:\r\n]+:",request))


def resolve_approved_list_skill(application, owner, name):
    """Resolve only existing approved text-list procedures, never grant authority."""
    from .collective import local_owner
    from mochi import skills
    if not local_owner(application, owner):
        return None, (), "Approved local skill use is unavailable in this session."
    records = [record for record in skills.versions(application.runtime.memory, owner, name)
               if record.get("status") == "approved"]
    if len(records) != 1:
        return None, (), "There is no single current approved skill with that exact name."
    item, = records
    data = item["data"]
    permitted, _ = skills.support_status(application, owner, item)
    if not permitted:
        return None, (), "The current skill's reference support needs review."
    operations, error = list_skill_operations(item)
    return (item, operations, None) if error is None else (None, (), error)


def list_skill_operations(item):
    """Pure structural check; not an approval, reference or permission check."""
    steps = item["data"]["steps"]
    if not isinstance(steps, list) or not 2<=len(steps)<=4 or any(not isinstance(step,str) or len(step)>200 for step in steps):
        return (), "This skill is not a bounded list procedure."
    operations = tuple(_header_match(step) for step in steps)
    if operations[-1] not in _COMPOSE_OUTPUT or any(op not in _COMPOSE_LIST for op in operations[:-1]):
        return (), "This skill is guidance only. Only exact list transformations followed by an explicit output format can run here."
    return operations, None


def approved_list_skill(application, owner, prompt):
    """Dispatch an exact, currently approved 2–4 step list skill on this input.

    No model, tools, file/task execution, implicit skill selection, or learning.
    All steps are validated before the first calculation, and all intermediate
    values are disposable. Reject any non-list, mixed, unavailable, or revoked
    procedure rather than letting arbitrary prose reach a dispatcher.
    """
    if not skill_invocation(prompt):
        return None
    from . import collective, consent
    def reject(text):
        return {"text": text + " Nothing ran.", "status": "clarify"}
    if not collective.local_owner(application, owner):
        return reject("Approved local skill use is unavailable in this session.")
    found = _SKILL_CALL.fullmatch(prompt.strip())
    if not found:
        return reject("Use: Use skill exact name: comma-separated list.")
    name, payload = found.groups()
    if (len(payload) > MAX_PAYLOAD or consent.sensitive(name) or consent.sensitive(payload)
            or consent.protected_memory_text(payload)):
        return reject("Use a bounded, non-protected list of text items.")
    try:
        item, operations, error = resolve_approved_list_skill(application, owner, name)
        if error:
            return reject(error)
        data = item["data"]
        for op in operations:
            result = transform(_COMPOSE_OPS[op] + ": " + payload)
            if result is None or result[2] != "completed":
                return reject("The list does not meet this procedure's input requirements.")
            # Nonfinal list transforms render normalized comma-space separators.
            # Keep those separators compact internally so a valid input cannot
            # exceed MAX_PAYLOAD merely because of intermediate presentation.
            # transform already rejected mixed delimiters and validated each item.
            payload = result[1].replace(", ", ",") if op in _COMPOSE_LIST else result[1]
        return {"text":payload, "status":"completed", "skill_id":item["id"],
                "version":data["version"], "steps":len(operations)}
    except (KeyError, ValueError, TypeError, PermissionError, OSError):
        return reject("The approved skill could not be safely verified.")
