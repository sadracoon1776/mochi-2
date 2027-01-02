"""Bounded native task execution for explicit read-only chapter discovery.

The goal is immutable; attempts select only fixed, local reader routes.
A lookup miss permits the next title strategy, never a different edition
or a protected operation. Source/permission failures stop the task. No
model, arbitrary code, network, durable plan, lesson or memory writes.
"""
from dataclasses import dataclass
import re
import unicodedata

from . import academy, consent, documents, packs, reference_preflight as refs
from .collective import local_owner

_PREFIX = re.compile(r"(?:infinity chess\s*:\s*)?(?:(?:can|could) you |please )?find (?:chapter|section)\b", re.I)
_REQUEST = re.compile(
    r"(?:infinity chess\s*:\s*)?(?:(?:can|could) you |please )?"
    r"find (chapter|section) ([1-9]\d{0,2}) (?:of|from|in) (.{1,180}?)",
    re.I,
)
_ERRORS = (OSError, ValueError, KeyError, TypeError, UnicodeError, EOFError,
           RuntimeError, RecursionError)
_MAX_STRATEGIES = 3


@dataclass(frozen=True)
class Goal:
    unit: str
    number: int
    title: str


@dataclass(frozen=True)
class Edition:
    kind: str
    ident: str
    title: str
    labels: tuple[str, ...]


def _canonical(value):
    value = unicodedata.normalize("NFKC", value).casefold().replace("&", " and ")
    return " ".join(re.findall(r"[^\W_]+", value, flags=re.UNICODE))


def _shelf():
    """Only the canonical, pinned local shelf; no private document scan."""
    root = academy.ROOT.parent.parent
    manifest = refs.parse(refs.local_bytes(root, refs.MANIFEST, 32_000))
    path = "mochi_model/academy_data/catalog.json"
    refs.verify_bytes(path, refs.local_bytes(root, path, 100_000), manifest[path])
    catalog = academy.catalog()
    editions = []
    for ident, info in catalog.items():
        if not re.fullmatch(r"[a-z0-9-]{1,80}", ident):
            raise ValueError("Invalid local book ID")
        if not info.get("archive"):
            name = info["file"]
            if name not in {ident+".txt", ident+".txt.gz"}:
                raise ValueError("Invalid catalog source")
            if manifest["mochi_model/academy_data/"+name] != (info["bytes"], info["sha256"]):
                raise ValueError("Catalog edition differs from pinned manifest")
        labels = (ident, info["title"], f"{info['title']} — {info['author']}",
                  *info.get("title_aliases", ()))
        editions.append(Edition("academy", ident, info["title"], labels))
    for ident, title in packs.ORIGINAL_TITLES.items():
        editions.append(Edition("original", ident, title, (ident, title)))
    return tuple(editions), catalog


def _resolve(goal, editions):
    """Run distinct title strategies, preserving ambiguity and identity."""
    attempts = []
    lookup = goal.title.casefold()
    canonical = _canonical(goal.title)
    # The third strategy is the existing original archive's declared alias
    # index. It cannot override a conflicting canonical Academy identity.
    original_alias = packs._full_book_name(goal.title)
    strategies = (
        ("exact title / ID", lambda book: any(lookup == label.casefold() for label in book.labels)),
        ("normalized title", lambda book: any(canonical == _canonical(label) for label in book.labels)),
        ("original archive alias", lambda book: book.kind == "original" and book.ident == original_alias),
    )
    assert len(strategies) == _MAX_STRATEGIES
    for name, matches in strategies:
        selected = tuple(book for book in editions if matches(book))
        # Never let a cheaper match hide a second declared alias.
        if selected and original_alias:
            selected = tuple(dict.fromkeys((*selected, *(book for book in editions
                if book.kind == "original" and book.ident == original_alias))))
        if len(selected) > 1:
            attempts.append((name, "ambiguous"))
            return None, attempts, "More than one local edition matches. Specify its exact title or ID."
        if selected:
            attempts.append((name, "matched"))
            return selected[0], attempts, None
        attempts.append((name, "no match"))
    return None, attempts, "No exact or declared title match. I won't substitute a related book."


def _read(goal, edition, catalog):
    """The selected source is fixed before the reader runs."""
    if edition.kind == "academy":
        if goal.unit != "chapter":
            return None, "This Academy route verifies chapters, not numbered sections."
        info = catalog[edition.ident]
        if not info.get("archive"):
            path = academy.ROOT / info["file"]
            if academy.ROOT.is_symlink() or getattr(academy.ROOT, "is_junction", lambda: False)():
                raise ValueError("Redirected Academy directory")
            stamp = documents._ordinary_stamp(path)
        reply = academy.chapter_reference(edition.ident, goal.number)
        if not info.get("archive") and documents._ordinary_stamp(path) != stamp:
            raise ValueError("Source changed during chapter lookup")
        digest = info["sha256"]
    else:
        kind = packs.ORIGINAL_BOOKS[edition.ident][4]
        if (kind == "TEXT") != (goal.unit == "section"):
            return None, "This original has a different numbered structure. I won't equate chapters and sections."
        # The existing reader validates the archive and in-order headings.
        reply = packs._full_book_reader(f"Book: {edition.ident} {goal.unit} {goal.number}")
        digest = packs.ORIGINAL_BOOKS[edition.ident][2]
    if (not isinstance(reply, packs.PrivateReference)
            or reply.book_selection != (edition.kind, edition.ident)
            or not reply.source_text or not reply.presentation):
        return None, "The requested part is absent or could not be verified in that edition."
    return packs.PrivateReference(str(reply),
        display_text=reply.display_text,
        source_text=f"{reply.source_text}; selected edition SHA-256 {digest}",
        presentation=reply.presentation, book_selection=reply.book_selection), None


def matches_request(prompt):
    """Pure lexical routing predicate; no material access or permission grant."""
    return isinstance(prompt, str) and _PREFIX.match(prompt.strip()) is not None


def handle(application, agent_id, prompt):
    """Return the existing private-reference envelope with a short task receipt."""
    raw = prompt.strip().rstrip(".?!")
    match = _REQUEST.fullmatch(raw)
    if not matches_request(prompt):
        return None
    if not local_owner(application, agent_id):
        return packs.PrivateReference("Infinity Chess chapter discovery requires authorized local owner access.")
    if not match:
        return packs.PrivateReference("Use Find chapter 4 of BOOK TITLE or Find section 2 of BOOK TITLE (numbers 1–999). No task ran.")
    unit, number, title = match.groups()
    title = " ".join(title.split()).strip('"“”')
    if (not title or consent.protected_memory_text(title)
            or len(_canonical(title)) < 2):
        return packs.PrivateReference("Enter a non-sensitive local book title. No task ran.")
    goal = Goal(unit.casefold(), int(number), title)
    attempts = []
    try:
        editions, catalog = _shelf()
        edition, attempts, failure = _resolve(goal, editions)
        if failure:
            return packs.PrivateReference(_receipt(attempts)+"\n"+failure, book_selection=False, source_text="No verified source for this task.")
        # Completed identity lookup is not repeated, even if the reader fails.
        # Source verification errors must never trigger a different edition.
        reply, failure = _read(goal, edition, catalog)
        attempts.append(("verified edition headings", "unavailable" if failure else "verified"))
        if failure:
            return packs.PrivateReference(_receipt(attempts)+"\n"+failure, book_selection=False, source_text="No verified source for this task.")
        # A receipt is display-only; the original reader remains the source.
        return packs.PrivateReference(_receipt(attempts)+"\n\n"+str(reply),
            display_text=(_receipt(attempts)+"\n\n"+reply.display_text) if reply.display_text else None,
            source_text=reply.source_text, presentation=reply.presentation,
            book_selection=reply.book_selection)
    except _ERRORS:
        attempts.append(("source integrity", "blocked"))
        return packs.PrivateReference(_receipt(attempts)+"\nLocal source unavailable or unverified. I won't retry against a different edition.", book_selection=False, source_text="No verified source for this task.")


def _receipt(attempts):
    return "Infinity Chess: " + " → ".join(f"{name}: {status}" for name, status in attempts)
