"""Relationships between memories. A link is a pointer, never proof."""
from __future__ import annotations

import re
from typing import Any

from . import retrieval
from .governance import Registry

TYPES = ("related_to", "supports", "contradicts", "derived_from", "supersedes", "depends_on", "part_of")


def _live(store: Any, owner: str) -> dict[str, dict]:
    return {r["memory_id"]: r for r in retrieval.owned(store, owner) if r.get("category") not in retrieval.HIDDEN}


def add(store: Any, owner: str, a: str, b: str, kind: str, *, by: str, why: str) -> dict | None:
    live = _live(store, owner)
    if kind not in TYPES or a == b or a not in live or b not in live:
        raise ValueError("A link needs two of your own current memories and a known type.")
    return Registry(store).propose(owner, "link", {"a": a, "b": b, "type": kind}, by=by, why=why, key=[a, b, kind])


def active(store: Any, owner: str) -> list[dict]:
    """Approved links whose two ends still exist and are current."""
    live = _live(store, owner)
    return [i for i in Registry(store).items(owner, "link", "approved")
            if i["data"]["a"] in live and i["data"]["b"] in live]


def neighbours(store: Any, owner: str, start: str, depth: int = 2) -> list[tuple[str, str, str]]:
    links, seen, edge, found = active(store, owner), {start}, {start}, []
    for _ in range(depth):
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


def context(store: Any, owner: str, message: str) -> list[str]:
    live = _live(store, owner)
    best = retrieval.rank(list(live.values()), message)[:3]
    edges = dict.fromkeys(e for r in best for e in neighbours(store, owner, r["memory_id"], 1))
    return [f"- {retrieval.preview(live[a]['content'], message, 160)} [{kind}] "
            f"{retrieval.preview(live[b]['content'], message, 160)}" for a, kind, b in list(edges)[:4]]


def find_contradictions(store: Any, owner: str) -> int:
    """Only the plain case: two notes that differ by a negation. Proposes; changes nothing."""
    seen: dict[tuple, tuple[str, bool]] = {}
    added = 0
    for memory_id, record in _live(store, owner).items():
        if record.get("category") != "note":
            continue
        text = record["content"].casefold().replace("’", "'").replace("isn't", "is not")
        negative = bool(re.search(r"\b(not|never|no longer)\b", text))
        core = tuple(re.findall(r"[a-z0-9]+", re.sub(r"\b(not|never|no longer)\b", "", text)))
        if core in seen and seen[core][1] != negative:
            added += bool(add(store, owner, seen[core][0], memory_id, "contradicts",
                              by="mochi", why="One note negates the other."))
        seen[core] = (memory_id, negative)
    return added
