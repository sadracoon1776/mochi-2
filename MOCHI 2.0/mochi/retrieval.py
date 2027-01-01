"""Owner-scoped memory retrieval: rank everything, expand little, keep the source."""
from __future__ import annotations

import math
import re
from collections import Counter
from typing import Any

# Records MOCHI keeps about itself, or has replaced. They are never context.
HIDDEN = {
    "setting", "reviewed_suggestion", "superseded",
    "system", "internal", "bookkeeping", "metadata", "audit", "approval", "review",
    "task_verification_ref",
}
KINDS = {"note": "preference_or_fact", "lesson": "procedural", "approved_suggestion": "reflective",
         "shared": "semantic", "objective": "objective", "episode": "episodic"}
STOP = set("""the and for are was were you your our its his her their this that these those with from what when
where which who whom why how did does done can could would should will shall may might have has had not but
about into over than then them they she him all any some more most just also been being there here tell me my we
is it of to in on at an as be do so if or by am us""".split())
LIMIT, BUDGET, PREVIEW = 5, 2000, 500
_WORD_TOKEN = re.compile(r"[a-z0-9]+")


def stem(word: str) -> str:
    if word in {"processes", "statuses"}:
        return word[:-2]
    if word == "status":
        return word
    if len(word) > 4 and word.endswith("ies"):
        return word[:-3] + "y"
    if len(word) > 3 and word.endswith("s") and not word.endswith("ss"):
        return word[:-1]
    return word


def words(text: str) -> set[str]:
    return {stem(w) for w in _WORD_TOKEN.findall(text.casefold()) if len(w) > 1 and w not in STOP}


# Small context-oriented vocabulary, not a thesaurus or equivalence table.
# Keep task/assignment distinct from project, and process distinct from task.
# These associations affect retrieval only: never write them into memory,
# normalize assertions, or count them as scientific corroboration.
_RELATED_WORK_TERMS = (
    frozenset({"process", "procedure", "workflow", "pipeline", "method", "routine"}),
    frozenset({"task", "assignment", "chore", "errand", "duty"}),
)


def associative_matches(query: set[str], record: set[str]) -> set[str]:
    """Weak work-vocabulary cues; require shared context for multiword queries."""
    result = set()
    for group in _RELATED_WORK_TERMS:
        anchors = query & group
        missing = anchors - record
        if not missing or not (record & (group - anchors)):
            continue
        remaining = query - group
        if remaining and not remaining & record:
            continue
        # Do not inflate score when multiple related words repeat one idea.
        result.add(sorted(missing)[0])
    return result


def owned(store: Any, owner: str) -> list[dict[str, Any]]:
    """Read every record for this owner from the bounded archive."""
    return store.records_for_agent(owner)


def rank(records: list[dict[str, Any]], message: str) -> list[dict[str, Any]]:
    """Matching records, best first: relevance, then trust, then recency."""
    query = words(message)
    if not query:
        return []  # no lexical or associative anchor can match
    visible = [r for r in records if r.get("category") not in HIDDEN]
    tokens = [words(f"{r.get('content', '')} {' '.join(r.get('tags', []))}") for r in visible]
    seen = Counter(w for t in tokens for w in t & query)
    scored = []
    for record, found in zip(visible, tokens):
        direct = sum(math.log(1 + len(visible) / seen[w]) for w in query & found)
        associated = bool(associative_matches(query, found))
        if direct or associated:
            scored.append((
                (bool(query & found), round(direct, 6), associated, record.get("trust") == "local",
                 str(record.get("created_at", ""))),
                record,
            ))
    return [record for _, record in sorted(scored, key=lambda item: item[0], reverse=True)]


def preview(content: str, message: str, size: int = PREVIEW) -> str:
    """A window around the first match. The stored record is never changed."""
    text = " ".join(content.split())
    if len(text) <= size:
        return text
    found = [m.start() for w in words(message) for m in [re.search(re.escape(w), text, re.I)] if m]
    start = max(0, min(found, default=0) - size // 4)
    return ("…" if start else "") + text[start:start + size] + "…"


def context(store: Any, owner: str, message: str, *, records=None) -> list[str]:
    from . import consolidation
    lines, used = [], 0
    for number, (concept, record) in enumerate(consolidation.ranked(store, owner, message, records=records)[:LIMIT]):
        content = str(record.get("content", ""))
        # only the best two are expanded in full
        text = " ".join(content.split()) if number < 2 and len(content) <= 1200 else preview(content, message)
        kind = record.get("category", "general")
        line = (f"- [{record.get('trust', 'untrusted')}; {KINDS.get(kind, kind)}] {text} "
                f"(source: {record.get('source', 'unknown')}, {record.get('memory_id')})")
        if associative_matches(words(message), words(content)):
            line += " [related work vocabulary; relevance uncertain]"
        if concept.variant_count > 1:
            line += f" [compiled concept {concept.concept_id}; {concept.variant_count} wordings, not independent proof]"
        if used + len(line) <= BUDGET:
            lines.append(line)
            used += len(line)
    return lines


def supersede_many(store: Any, old: list[dict[str, Any]], new: dict[str, Any]) -> None:
    """Atomically preserve all replaced versions, outside active retrieval."""
    if any(row["agent_id"] != new["agent_id"] for row in old):
        raise PermissionError("Memory revision cannot cross owners.")
    store.supersede_owned(new["agent_id"],new["memory_id"],[row["memory_id"] for row in old])


def supersede(store: Any, old: dict[str, Any], new: dict[str, Any]) -> None:
    supersede_many(store,[old],new)


def erase(store: Any, memory_id: str, owner: str) -> None:
    """Forget means gone, including all explicitly replaced versions."""
    store.forget_lineage(memory_id,agent_id=owner)
