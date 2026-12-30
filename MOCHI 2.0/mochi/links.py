"""Relationships between memories. A link is a pointer, never proof."""
from __future__ import annotations

import re
from typing import Any

from . import retrieval
from .governance import Registry

TYPES = ("related_to", "supports", "contradicts", "derived_from", "supersedes", "depends_on", "part_of", "equivalent_to")
CONTRACTIONS = {
    "isn't": "is not", "aren't": "are not", "wasn't": "was not", "weren't": "were not",
    "doesn't": "does not", "don't": "do not", "didn't": "did not",
    "can't": "can not", "couldn't": "could not", "won't": "will not",
    "wouldn't": "would not", "shouldn't": "should not", "hasn't": "has not",
    "haven't": "have not", "hadn't": "had not",
}


def _live(store: Any, owner: str) -> dict[str, dict]:
    """Only current memories owned by this agent can be link endpoints."""
    return {
        r["memory_id"]: r for r in retrieval.owned(store, owner)
        if r.get("category") not in retrieval.HIDDEN and isinstance(r.get("content"), str)
    }


def add(store: Any, owner: str, a: str, b: str, kind: str, *, by: str, why: str) -> dict | None:
    live = _live(store, owner)
    if kind not in TYPES or a == b or a not in live or b not in live:
        raise ValueError("A link needs two of your own current memories and a known type.")
    if kind == "equivalent_to":
        from . import consolidation
        consolidation.validate_pair(live[a], live[b], owner)
        a, b = sorted((a, b))
        data = {"a": a, "b": b, "type": kind,
                "a_sha256": consolidation.content_digest(live[a]),
                "b_sha256": consolidation.content_digest(live[b])}
        return Registry(store).propose(owner, "link", data, by=by, why=why, key=data)
    return Registry(store).propose(owner, "link", {"a": a, "b": b, "type": kind},
                                   by=by, why=why, key=[a, b, kind])


def active(store: Any, owner: str) -> list[dict]:
    """Approved links whose endpoints still exist, are current, and are well-formed."""
    live = _live(store, owner)
    result = []
    for item in Registry(store).items(owner, "link", "approved"):
        data = item.get("data", {})
        a, b, kind = data.get("a"), data.get("b"), data.get("type")
        if isinstance(a, str) and isinstance(b, str) and kind in TYPES and a != b and a in live and b in live:
            if kind == "equivalent_to":
                from . import consolidation
                try:
                    consolidation.validate_pair(live[a], live[b], owner)
                except ValueError:
                    continue
                if not consolidation.link_matches(data, live[a], live[b]):
                    continue
            result.append(item)
    return result


def neighbours(store: Any, owner: str, start: str, depth: int = 2) -> list[tuple[str, str, str]]:
    links, seen, edge, found = active(store, owner), {start}, {start}, []
    for _ in range(max(0, min(int(depth), 4))):
        following = set()
        for item in links:
            a, b, kind = item["data"]["a"], item["data"]["b"], item["data"]["type"]
            for near, far in ((a, b), (b, a)):
                if near in edge and far not in seen:
                    found.append((a, kind, b))
                    seen.add(far)
                    following.add(far)
        edge = following
    return found


def context(store: Any, owner: str, message: str, *, allowed_records=None) -> list[str]:
    """Add a small, source-labelled map of approved links; never assert they prove a claim."""
    live = _live(store, owner)
    if allowed_records is not None:
        live = {key:record for key,record in live.items() if key in allowed_records}
    best = retrieval.rank(list(live.values()), message)[:3]
    if not best:
        return []
    selected = {r["memory_id"] for r in best}
    lines, used = [], 0
    for item in active(store, owner):
        data = item["data"]
        a, b = data["a"], data["b"]
        if a not in live or b not in live:
            continue  # protected endpoints must not reappear through links
        if data["type"] == "equivalent_to":  # already folded into compiled memory context
            continue
        if a not in selected and b not in selected:
            continue
        left, right = live[a], live[b]
        line = (
            f"- RELATED MEMORY (approved link; not proof): "
            f"{retrieval.preview(left['content'], message, 120)} "
            f"[{data['type']}; memory {a}; source {left.get('source', 'unknown')}] "
            f"<-> {retrieval.preview(right['content'], message, 120)} "
            f"[memory {b}; source {right.get('source', 'unknown')}]"
        )
        if used + len(line) > 1400 or len(lines) >= 4:
            break
        lines.append(line)
        used += len(line)
    return lines


def _proposition(text: str) -> tuple[tuple[str, ...], bool]:
    """Conservative exact-text normalizer for simple positive/negative pairs."""
    value = text.casefold().replace("’", "'")
    for contraction, expanded in CONTRACTIONS.items():
        value = re.sub(rf"\b{re.escape(contraction)}\b", expanded, value)
    value = re.sub(r"\bnot only\b", "only", value)
    negative = bool(re.search(r"\b(?:not|never|no longer)\b", value))
    value = re.sub(r"\bno longer\b|\bnot\b|\bnever\b", " ", value)
    return tuple(re.findall(r"[a-z0-9]+", value)), negative


def find_contradictions(store: Any, owner: str) -> int:
    """Detect only exact notes differing by a simple negation; propose, never auto-resolve."""
    seen: dict[tuple[str, ...], tuple[str, bool]] = {}
    added = 0
    for memory_id, record in _live(store, owner).items():
        if record.get("category") != "note":
            continue
        core, negative = _proposition(record["content"])
        if not core:
            continue
        previous = seen.get(core)
        if previous and previous[1] != negative:
            added += bool(add(store, owner, previous[0], memory_id, "contradicts",
                              by="mochi", why="Two notes contain the same wording with opposite negation."))
        else:
            seen[core] = (memory_id, negative)
    return added
