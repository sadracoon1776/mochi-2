"""Sourced facts from chat, using MOCHI's existing evidence and review records.

Read: <url> saves a page as untrusted. You decide whether it is a usable source,
then state a fact in your own words. The page text is never sent to the model.
"""
import re

from mochi import retrieval
from mochi.knowledge_reconciliation import _possible_conflict

REASON = "Decided by the user in chat."
WORDS = {
    "single_source": "one source",
    "multiple_independent_sources": "multiple distinct-host references",
    "conflicting_sources": "sources may disagree",
    "outdated": "source is old",
    "never_verified": "no longer verified",
}


def facts(application):
    """Current facts with their number, support and sources. Retired ones are left out."""
    found = []
    # One confidence assessment snapshot for these records; never use a claim
    # whose current assessment is absent (e.g. concurrent lifecycle change).
    claims = tuple(application.list_curated_knowledge())
    checks = {check["claim_id"]: check for check in application.assess_all_knowledge_confidence()}
    for number, claim in enumerate(claims, 1):
        if claim["lifecycle_status"] in ("retired", "superseded"):
            continue
        check = checks.get(claim["claim_id"])
        if not check:
            continue
        found.append({
            "number": number, "claim_id": claim["claim_id"], "statement": claim["statement"],
            "support": WORDS.get(check["confidence_status"], check["confidence_status"]),
            "confidence_status": check["confidence_status"],
            "conflicts_with": tuple(check.get("conflicts_with", ())),
            "sources": [s["source_url"] for s in check["sources"]] or [claim["source_url"]],
        })
    return found


# Only structured, displayed reviewed-claim rows are read for these checks.
# Review approval does not establish truth, and ordinary contextual records
# are not treated as verified independent sources.
_CLAIM_ROW = re.compile(r"^- (.+?) \[(one source|multiple distinct-host references|sources may disagree|source is old|no longer verified); ([^\]\n]+)\]$")
_OVERCONFIDENT = re.compile(r"\b(?:undeniably|incontrovertibly|guaranteed|definitively proven|independently verified|conclusively proven|proven fact)\b", re.I)


def scrutinize_response(question, proposed, context):
    """Identify narrow evidentiary deficiencies in a retrieval-backed draft.

    No additional retrieval or model call. The text is the actual bounded
    context sent to the selected provider, so no unseen claim becomes evidence.
    Returned issues challenge the draft but do not establish the correct answer.
    """
    query = retrieval.words(question)
    if not query:
        return ()
    rows = []
    in_facts = False
    for line in context.splitlines():
        if line == "Facts with their sources. Name the source when you use one:":
            in_facts = True
            continue
        if in_facts and not line.startswith("- "):
            in_facts = False
        if in_facts and (match := _CLAIM_ROW.fullmatch(line)):
            statement, support, sources = match.groups()
            relevant = retrieval.words(statement) & query
            if relevant and len(relevant) >= min(2, len(query)):
                rows.append((statement, support, sources))
    if not rows:
        return ()
    issues = []
    sentences = re.split(r"(?<=[.!?])\s+|\n+", proposed[:8000])
    if any(_possible_conflict(statement, sentence) for statement, _, _ in rows for sentence in sentences[:60]):
        issues.append("The draft may contradict a relevant reviewed claim. Reconcile or state the disagreement.")
    certainty = any(not re.search(r"\b(?:not|never|hardly|isn't|aren't)\b[^.!?\n]{0,18}$",
                                    proposed[max(0, match.start() - 30):match.start()], re.I)
                    for match in _OVERCONFIDENT.finditer(proposed[:8000]))
    if certainty:
        issues.append("Source review and distinct hostnames or content do not by themselves prove the draft's conclusion. Qualify the certainty.")
    # Only police asserted source URLs on explicitly retrieval-grounded tasks;
    # general knowledge questions may legitimately mention unrelated links.
    if re.search(r"\b(?:according to|based on|from (?:my|the) (?:records|sources|notes)|cite (?:my|the) sources)\b", question, re.I):
        known = set(re.findall(r"https?://[^\s\]<>]+", question + "\n" + "\n".join(source for _, _, source in rows)))
        for url in re.findall(r"https?://[^\s\]<>]+", proposed):
            if url.rstrip(".,;)") not in {item.rstrip(".,;)") for item in known}:
                issues.append("A cited URL is not in the relevant supplied evidence. Do not invent citations.")
                break
        if not re.search(r"\b(?:calculate|compute|convert|sum|average|difference|multiply|divide)\b", question, re.I):
            # An unsupported digit-based quantity in a source-bound answer
            # warrants reconsideration. Ignore numbered list formatting and URLs.
            def numbers(text):
                text = re.sub(r"https?://[^\s\]<>]+", "", text)
                text = re.sub(r"(?m)^\s*\d+[.)]\s+", "", text)
                return {n.replace(",", "") for n in re.findall(r"(?<!\w)\d+(?:[,.]\d+)*(?!\w)", text)}
            supplied = numbers(question + "\n" + "\n".join(statement for statement, _, _ in rows))
            if numbers(proposed[:8000]) - supplied:
                issues.append("The draft introduces a numerical detail not present in the cited evidence. Omit it or acknowledge it is unsupported.")
    return tuple(issues)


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
    # A URL alone is not a revision. An old claim from a replaced page
    # must not prevent the owner admitting the same statement from its
    # newly reviewed revision (or after its review was renewed).
    checks = {row["claim_id"]: row for row in application.assess_all_knowledge_confidence()}
    for claim in application.list_curated_knowledge():
        if (claim["lifecycle_status"] == "active"
                and claim["observation_id"] == page["observation_id"]
                and claim["statement"].casefold() == statement.casefold()
                and checks.get(claim["claim_id"], {}).get("confidence_status") in
                {"single_source", "multiple_independent_sources", "conflicting_sources"}):
            return "I already have that fact from this reviewed revision."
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
