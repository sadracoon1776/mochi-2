"""Bounded native retrieval and planning, with no model/provider/network calls.

The tiny transformer is intentionally small. These routines expose relevant
approved or owner-authored records as evidence instead of fabricating a
general-purpose model answer. They do not execute a plan or promote data to a
lesson. Private records are owner scoped and respect strict consent mode.
"""
from __future__ import annotations

import re

from mochi import consolidation, retrieval, skills
from . import knowledge

_ALLOWED_MEMORY = {"note", "lesson", "approved_suggestion", "shared", "general"}
_NOISE = {"know", "recall", "remember", "information", "question", "answer", "fact", "detail",
          "give", "explain", "say", "think", "help", "show", "about", "please", "topic"}


def _terms(text):
    return retrieval.words(text) - _NOISE


def _matches(a, b):
    left, right = _terms(a), _terms(b)
    overlap = left & right
    if not left or not overlap:
        return 0.0
    # Require most meaningful query words, or a distinctive single-topic query.
    if len(left) == 1:
        return 1.0 if len(next(iter(left))) >= 4 else 0.0
    if len(overlap) < 2 or len(overlap) / len(left) < .5:
        return 0.0
    return len(overlap) / len(left)


def answer(application, owner, question):
    """Return an attributed evidence brief, or None when support is too weak."""
    if owner != "mochi-local":
        return None
    runtime = application.runtime
    # The ordinary chat endpoint has no explicit strict-mode memory consent
    # field. Do not introduce a new route around the runtime's gate.
    if runtime.consent_ledger is not None:
        return None
    if not _terms(question):
        return None
    entries = []
    records = [r for r in retrieval.owned(runtime.memory, owner)
               if r.get("trust") == "local" and r.get("category") in _ALLOWED_MEMORY]
    for concept, matched in consolidation.ranked(runtime.memory, owner, question, records=records):
        # Match taught questions rather than unrelated answer-word coincidences.
        # The concept may have multiple phrasings; take the best qualifying
        # original, but allocate only one evidence slot to the whole concept.
        candidates = []
        for record in concept.records:
            content = str(record.get("content", ""))
            target = content.partition(" = ")[0] if record["category"] == "lesson" and " = " in content else content
            score = _matches(question, target)
            if score:
                candidates.append((score, record is matched, record))
        if not candidates:
            continue
        score, _, record = max(candidates, key=lambda row: (row[0], row[1]))
        line = (f"[Owner {record['category']}; {record.get('source', 'saved locally')}; "
                f"{record.get('memory_id', '')}] {retrieval.preview(record['content'], question)}")
        if concept.variant_count > 1:
            line += f" [compiled concept {concept.concept_id}; {concept.variant_count} wordings, not independent proof]"
        entries.append((score, line))
    for fact in knowledge.facts(application):
        score = _matches(question, fact["statement"])
        if score:
            sources = ", ".join(fact["sources"])[:400]
            entries.append((score, f"[Reviewed claim; {fact['support']}; {sources}] "
                            f"{retrieval.preview(fact['statement'], question)}"))
    if not entries:
        return None
    ranked = sorted(entries, key=lambda item: item[0], reverse=True)
    evidence = list(dict.fromkeys(line for _, line in ranked))[:3]
    return ("Here is what my local records support about that. These are related records, not a new verified conclusion:\n"
            + "\n".join("- " + line for line in evidence)
            + "\nI have not checked external sources or inferred missing facts.")


def draft_plan(application, owner, goal):
    """Build a reviewable proposal from a related approved skill or a generic scaffold."""
    if owner != "mochi-local":
        return None
    runtime = application.runtime
    relevant = [] if runtime.consent_ledger is not None else skills.relevant(runtime.memory, owner, goal)
    found = next((item for item in relevant if _matches(item["data"]["name"], goal)), None)
    if found:
        detail = found["data"]
        steps = [str(step)[:200] for step in detail["steps"][:10]]
        if len(steps) >= 2:
            return steps, f"Reusing approved local skill {detail['name']} v{detail['version']}; review its suitability."
    # Explicitly label the deterministic framework. It is not domain expertise,
    # does not presume external permissions, and no step is ever performed.
    return [
        f"Define the expected outcome for: {goal}"[:200],
        "List current resources, constraints, prerequisites and unknowns.",
        "Break the work into the smallest reversible next steps.",
        "Review risks and test the result against the expected outcome.",
    ], "Native planning scaffold; add domain-specific details before relying on it."
