"""Bounded native retrieval and planning, with no model/provider/network calls.

The tiny transformer is intentionally small. These routines expose relevant
approved or owner-authored records as evidence instead of fabricating a
general-purpose model answer. They do not execute a plan or promote data to a
lesson. Private records are owner scoped and respect strict consent mode.
"""
from __future__ import annotations

import hashlib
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
    if not left:
        return 0.0
    # Exact terms and recognized relations take precedence over associations.
    if len(left) == 1 and overlap and len(next(iter(left))) >= 4:
        return 1.0
    if len(overlap) >= 2 and len(overlap) / len(left) >= .5:
        return len(overlap) / len(left)
    associated = retrieval.associative_matches(left, right)
    if associated:
        if len(left) == 1:
            return .35
        combined = overlap | associated
        if len(combined) >= 2 and len(combined) / len(left) >= .5:
            return .35 * len(combined) / len(left)
    return 0.0


def evidence_page(application, owner, question, *, seen=()):
    """Snapshot one bounded page of relevant original evidence.

    Meaning determines relevance and concept grouping; source status determines
    how a record is presented. Seeing multiple wordings is never corroboration.
    The caller retains only shown concept keys, not a stale copy of evidence.
    """
    seen = frozenset(seen)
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
            score = 2.0 if consolidation.eligible(record, owner) and consolidation.meaning_match(question, record) else _matches(question, target)
            if score:
                candidates.append((score, record is matched, record))
        if not candidates:
            continue
        score, _, record = max(candidates, key=lambda row: (row[0], row[1]))
        line = (f"[Owner {record['category']}; {record.get('source', 'saved locally')}; "
                f"{record.get('memory_id', '')}] {retrieval.preview(record['content'], question)}")
        if score < .5:
            line += " [related work vocabulary; relevance uncertain]"
        if concept.variant_count > 1:
            line += f" [compiled concept {concept.concept_id}; {concept.variant_count} wordings, not independent proof]"
        entries.append((score, "memory:" + concept.concept_id, line))
    facts = tuple(knowledge.facts(application))
    by_claim = {fact["claim_id"]: fact for fact in facts}
    relevant_facts = []
    for fact in facts:
        score = _matches(question, fact["statement"])
        if consolidation.meaning_match(question, {"category": "note", "content": fact["statement"]}):
            score = max(score, 2.0)
        if score:
            relevant_facts.append((score, fact))
    # Include the other side of a flagged source disagreement, even if it
    # would rank lower lexically. Conflicting claims are not resolved by age.
    for score, fact in tuple(relevant_facts):
        for other_id in fact.get("conflicts_with", ()):
            if other_id in by_claim:
                relevant_facts.append((score, by_claim[other_id]))
    for score, fact in relevant_facts:
        status = fact.get("confidence_status", "never_verified")
        sources = ", ".join(sorted(set(fact["sources"])))[:400]
        if status == "never_verified":
            qualifier = "No current verified support; historical claim only"
            sources = ""  # do not present a rejected/invalid URL as proof
        elif status == "outdated":
            qualifier = "Outdated claim; do not assume it is current"
        elif status == "conflicting_sources":
            qualifier = "Disputed claim; other reviewed evidence may disagree"
        else:
            qualifier = "Reviewed claim; " + fact["support"]
        key_material = repr((consolidation.statement_normalized(fact["statement"]), status,
                             tuple(sorted(set(fact["sources"])))))
        key = "claim:" + hashlib.sha256(key_material.encode("utf-8")).hexdigest()[:24]
        line = f"[{qualifier}{'; ' + sources if sources else ''}] {retrieval.preview(fact['statement'], question)}"
        if score < .5:
            line += " [related work vocabulary; relevance uncertain]"
        entries.append((score, key, line))
    if not entries:
        return None
    # Stable, immutable page. Equivalent source claims consume only one slot;
    # different evidence status/source sets are substantive changes.
    ranked = sorted(tuple(entries), key=lambda item: item[0], reverse=True)
    page = []
    used = set(seen)
    for _, key, line in ranked:
        if key in used:
            continue
        used.add(key)
        page.append((key, line))
        if len(page) == 3:
            break
    if not page:
        return None
    header = ("Here is what my local records contain about that. These are related records, not a new verified conclusion:"
              if not seen else "Here are additional related local records, not repeated wording or a new verified conclusion:")
    text = (header + "\n" + "\n".join("- " + line for _, line in page)
            + "\nI have not checked external sources or inferred missing facts.")
    return text, tuple(key for key, _ in page)


def answer(application, owner, question):
    """Backward-compatible read-only initial evidence brief."""
    page = evidence_page(application, owner, question)
    return page[0] if page else None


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
