"""Sourced facts from chat, using MOCHI's existing evidence and review records.

Read: <url> saves a page as untrusted. You decide whether it is a usable source,
then state a fact in your own words. The page text is never sent to the model.
"""
import re

REASON = "Decided by the user in chat."
WORDS = {
    "single_source": "one source",
    "multiple_independent_sources": "more than one independent source",
    "conflicting_sources": "sources may disagree",
    "outdated": "source is old",
    "never_verified": "no longer verified",
}


def facts(application):
    """Current facts with their number, support and sources. Retired ones are left out."""
    found = []
    for number, claim in enumerate(application.list_curated_knowledge(), 1):
        if claim["lifecycle_status"] in ("retired", "superseded"):
            continue
        check = application.assess_knowledge_confidence(claim["claim_id"])
        found.append({
            "number": number, "claim_id": claim["claim_id"], "statement": claim["statement"],
            "support": WORDS.get(check["confidence_status"], check["confidence_status"]),
            "sources": [s["source_url"] for s in check["sources"]] or [claim["source_url"]],
        })
    return found


def _show(items):
    return "\n".join(
        f"{f['number']}. {f['statement']} ({f['support']})\n" +
        "\n".join(f"   from {url}" for url in f["sources"]) for f in items[-10:])


def _page(application, number):
    pages = application.knowledge_ledger.list_observations()
    if not 1 <= number <= len(pages):
        raise ValueError("There's no source with that number. Type 'show sources'.")
    return pages[number - 1]


def _status(application, page):
    return next(i["status"] for i in application.list_evidence_reviews()
                if i["observation_id"] == page["observation_id"])


def _add(application, number, statement):
    page = _page(application, number)
    if _status(application, page) != "accept_for_reference":
        return f"Check the page first, then type 'trust source {number}'."
    if any(f["statement"].casefold() == statement.casefold() and page["source_url"] in f["sources"]
           for f in facts(application)):
        return "I already have that fact from that source."
    proposal = application.create_learning_proposal(
        page["observation_id"], statement, rationale=REASON, operator_authorized=True)
    application.decide_learning_proposal(
        proposal["proposal_id"], "approve_for_manual_use", reason=REASON, operator_authorized=True)
    application.admit_learning_proposal(proposal["proposal_id"], operator_authorized=True)
    return "Fact saved with its source. Type 'facts' to see it."


def handle(application, prompt):
    """Return a reply if this is a knowledge command, otherwise None."""
    text = prompt.strip()
    command = text.lower().rstrip(".?! ")
    try:
        if command == "show sources":
            pages = application.knowledge_ledger.list_observations()
            names = {"pending_review": "not checked", "accept_for_reference": "trusted as a source",
                     "reject": "rejected"}
            lines = [f"{n}. {p['source_url']} ({names.get(_status(application, p), 'set aside')})"
                     for n, p in enumerate(pages, 1)]
            return "\n".join(lines[-10:]) or "No pages saved yet."
        found = re.fullmatch(r"(show|trust|reject) source (\d{1,4})", command)
        if found:
            action, number = found.group(1), int(found.group(2))
            page = _page(application, number)
            if action == "show":
                return f"{page['source_url']}\n\n{page['content'][:600]}"
            application.review_evidence(
                page["observation_id"], "accept_for_reference" if action == "trust" else "reject",
                reason=REASON, operator_authorized=True)
            if action == "reject":
                return "Rejected. I won't use it for facts."
            return f"Trusted as a source. Now type: fact from {number} = what it says"
        found = re.fullmatch(r"fact from (\d{1,4})\s*=\s*(.+)", text, re.I | re.S)
        if found:
            return _add(application, int(found.group(1)), " ".join(found.group(2).split()))
        if command == "facts":
            return _show(facts(application)) or "No sourced facts yet. Start with Read: https://..."
        found = re.fullmatch(r"facts about (.+)", command)
        if found:
            matching = [f for f in facts(application) if found.group(1) in f["statement"].casefold()]
            return _show(matching) or "I have no sourced facts about that."
        found = re.fullmatch(r"retire fact (\d{1,4})", command)
        if found:
            fact = next((f for f in facts(application) if f["number"] == int(found.group(1))), None)
            if not fact:
                return "There's no fact with that number. Type 'facts'."
            application.decide_knowledge_lifecycle(
                fact["claim_id"], "retire", reason=REASON, operator_authorized=True)
            return "Retired: " + fact["statement"]
    except (ValueError, KeyError, PermissionError) as error:
        return f"I couldn't do that. {str(error).strip(chr(39))}"
    return None
