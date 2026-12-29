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
}
KINDS = {"note": "preference_or_fact", "lesson": "procedural", "approved_suggestion": "reflective",
         "shared": "semantic", "objective": "objective", "episode": "episodic"}
STOP = set("""the and for are was were you your our its his her their this that these those with from what when
where which who whom why how did does done can could would should will shall may might have has had not but
about into over than then them they she him all any some more most just also been being there here tell me my we
is it of to in on at an as be do so if or by am us""".split())
LIMIT, BUDGET, PREVIEW = 5, 2000, 500


def stem(word: str) -> str:
    if len(word) > 4 and word.endswith("ies"):
        return word[:-3] + "y"
    if len(word) > 3 and word.endswith("s") and not word.endswith("ss"):
        return word[:-1]
    return word


def words(text: str) -> set[str]:
    return {stem(w) for w in re.findall(r"[a-z0-9]+", text.casefold()) if len(w) > 1 and w not in STOP}


def owned(store: Any, owner: str) -> list[dict[str, Any]]:
    """Read every record for this owner from the bounded archive."""
    return store.records_for_agent(owner)


def rank(records: list[dict[str, Any]], message: str) -> list[dict[str, Any]]:
    """Matching records, best first: relevance, then trust, then recency."""
    query = words(message)
    visible = [r for r in records if r.get("category") not in HIDDEN]
    tokens = [words(f"{r.get('content', '')} {' '.join(r.get('tags', []))}") for r in visible]
    seen = Counter(w for t in tokens for w in t & query)
    scored = []
    for record, found in zip(visible, tokens):
        score = sum(math.log(1 + len(visible) / seen[w]) for w in query & found)
        if score:
            scored.append((
                (round(score, 6), record.get("trust") == "local",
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


def context(store: Any, owner: str, message: str) -> list[str]:
    from . import consolidation
    lines, used = [], 0
    for number, (concept, record) in enumerate(consolidation.ranked(store, owner, message)[:LIMIT]):
        content = str(record.get("content", ""))
        # only the best two are expanded in full
        text = " ".join(content.split()) if number < 2 and len(content) <= 1200 else preview(content, message)
        kind = record.get("category", "general")
        line = (f"- [{record.get('trust', 'untrusted')}; {KINDS.get(kind, kind)}] {text} "
                f"(source: {record.get('source', 'unknown')}, {record.get('memory_id')})")
        if concept.variant_count > 1:
            line += f" [compiled concept {concept.concept_id}; {concept.variant_count} wordings, not independent proof]"
        if used + len(line) <= BUDGET:
            lines.append(line)
            used += len(line)
    return lines


def supersede(store: Any, old: dict[str, Any], new: dict[str, Any]) -> None:
    """Keep the old version for history, out of retrieval."""
    current = next(
        (item for item in owned(store, new["agent_id"])
         if item.get("memory_id") == new["memory_id"]),
        new,
    )
    tags = list(current.get("tags", []))
    replacement_tag = f"replaces:{old['memory_id']}"
    if replacement_tag not in tags:
        tags.append(replacement_tag)
    store.update(new["memory_id"], agent_id=new["agent_id"], tags=tags[-30:])
    store.update(old["memory_id"], agent_id=old["agent_id"], category="superseded")


def erase(store: Any, memory_id: str, owner: str) -> None:
    """Forget means gone: the record and every older version of it."""
    by_id = {r["memory_id"]: r for r in owned(store, owner)}
    pending = [memory_id]
    while pending:
        current = pending.pop()
        record = by_id.pop(current, None)
        if record:
            pending += [t[9:] for t in record.get("tags", []) if t.startswith("replaces:")]
            store.forget(current, agent_id=owner)
