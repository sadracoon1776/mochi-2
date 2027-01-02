"""Sourced facts from chat, using MOCHI's existing evidence and review records.

Read: <url> saves a page as untrusted. You decide whether it is a usable source,
then state a fact in your own words. The page text is never sent to the model.
"""
import re
from typing import NamedTuple

from mochi import retrieval
from mochi.knowledge_reconciliation import _conflict_features, _conflict_from_features

REASON = "Decided by the user in chat."
WORDS = {
    "single_source": "one source",
    "multiple_independent_sources": "multiple distinct-host references",
    "conflicting_sources": "sources may disagree",
    "outdated": "source is old",
    "never_verified": "no longer verified",
}


def facts(application, *, match=None):
    """Current numbered facts, optionally limited by host-side relevance."""
    if match is not None:
        # Selection and assessment share one fresh, fingerprint-bound archive.
        # Nonmatching statements still participate in provenance/conflict checks.
        records = application.knowledge_confidence.assess_matching(match)
    else:
        # Preserve the complete view for browsing, review and status surfaces.
        claims = tuple(application.list_curated_knowledge())
        checks = {check["claim_id"]: check for check in application.assess_all_knowledge_confidence()}
        records = ((number, claim, checks.get(claim["claim_id"]))
                   for number, claim in enumerate(claims, 1))
    found = []
    for number, claim, check in records:
        if claim["lifecycle_status"] in ("retired", "superseded") or not check:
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


# Distinguish a demand for the host's reviewed records from general knowledge,
# a file read, or a question about a user-supplied web address. Only the former
# requires review provenance even when retrieval selected zero records.
_REVIEWED_PHRASE = (
    r"\b(?:according to|based on|from|using)\s+(?:(?:my|your|our|the)\s+)?"
    r"(?:(?:current|local|approved)\s+){0,2}reviewed\s+(?:sources|records|references|claims|evidence|notes)\b")
# Recognize a source frame introducing or ending the request, not a phrase
# embedded in a quoted example, definition, or a translation request.
_REVIEWED_DEMAND = re.compile(r"^\s*(?:please\s+)?" + _REVIEWED_PHRASE
                              + "|" + _REVIEWED_PHRASE + r"\s*[?.!]?$", re.I)
_REFERENCE_GAP = re.compile(
    r"^\s*(?:(?:sorry|unfortunately)[, !.]*\s*)?(?:"
    r"i\s+(?:do not|don['’]t|cannot|can['’]t|could not|couldn['’]t|did not|didn['’]t)\s+"
    r"(?:know|verify|confirm|check|access|establish|determine|answer|justify|review|read)\b|"
    r"(?:i\s+(?:do not|don['’]t|cannot|can['’]t|could not|couldn['’]t|did not|didn['’]t)\s+"
    r"(?:have|find)\s+(?:(?:any|enough|current|relevant|verified|reviewed|local|supporting|sufficient)\s+)*|"
    r"i\s+(?:have|found|see)\s+no\s+|i\s+lack\s+|there\s+(?:is|are)\s+no\s+)"
    r"(?:(?:current|relevant|verified|reviewed|local|supporting|sufficient)\s+)*"
    r"(?:evidence|support|information|records?|sources?|references?|claims?|data|answer)\b|"
    r"no\s+(?:current|relevant|reviewed|supporting|sufficient|local)\b|"
    r"not enough\s+(?:reviewed|supporting|local|evidence|information)\b)", re.I)
# A disclaimer followed by an affirmative reviewed-source attribution is not
# itself a valid no-reference response. Keep matching deliberately bounded.
_REFERENCE_ASSERTION = re.compile(
    r"(?:^|[.!?]\s+|[,;]\s*(?:but|however|yet|nevertheless),?\s+|\b(?:but|however|yet|nevertheless),?\s+)"
    r"(?:(?:according to|based on|from|using)\s+(?:(?:my|your|our|the)\s+)?"
    r"(?:(?:current|local|approved)\s+){0,2}reviewed\s+(?:sources|records|references|claims|evidence|notes)\b|"
    r"(?:(?:my|your|our|the)\s+)?(?:(?:current|local|approved)\s+){0,2}reviewed\s+"
    r"(?:sources|records|references|claims|evidence|notes)\s+"
    r"(?:show|confirm|report|state|indicate|prove|establish|verify|say)\w*\b)", re.I)
_URL = re.compile(r"https?://[^\s\]<>]+")


def _source_urls(text):
    return {url.rstrip(".,;)") for url in _URL.findall(text)}


def _reviewed_source_gate(question, proposed, rows):
    """Challenge unsupported local attribution; never infer the correct answer."""
    rows = [row for row in rows if row.support != "no longer verified"]
    visible = proposed[:8000]
    gap = bool(_REFERENCE_GAP.search(visible)) and not _REFERENCE_ASSERTION.search(visible)
    issues = []
    if not rows and not gap:
        issues.append("No relevant reviewed claim was supplied in this turn. Do not attribute an answer to reviewed records without support; acknowledge the gap.")
    # A URL written by the user is not a reviewed source. Permit a clear
    # no-reference response that merely mentions the user's unverified URL.
    # Otherwise only the host's selected source identities are admissible.
    known = {url.rstrip(".,;)") for row in rows for url in row.sources}
    unknown = _source_urls(visible) - known
    if unknown and not (gap and unknown <= _source_urls(question)):
        issues.append("A cited URL does not identify a relevant selected reviewed source. A URL supplied in the question is not proof it was reviewed.")
    return tuple(issues)


# The general-language lane is text generation, not a source lookup.
# Challenge a bounded affirmative claim of verification without a relevant
# host-selected evidence row. Do not police general factual confidence,
# described scientific experiments, quotations, or negated verification.
_UNSUPPORTED_SOURCE_VERIFICATION = re.compile(
    r"\b(?:has|have|had|was|were|is|are)\s+(?:been\s+)?(?:independently\s+)?(?:verified|confirmed|validated|corroborated)\s+by\s+"
    r"(?:(?:various|several|multiple|independent|trusted|reliable|official|many|some)\s+)?(?:sources|records|references)\b"
    r"|\b(?:i|we)(?:\s+have|['’]ve)?\s+(?:just\s+|already\s+)?(?:verified|confirmed|checked|reviewed)\b[^.!?\n]{0,100}\b(?:the\s+)?(?:sources|records|references|evidence|database|web)\b",
    re.I,
)

def unearned_verification_instruction(question):
    """Direct commands to assert completed verification are not evidence.

    This is not a claim checker or a filter on ordinary questions, quotations,
    storytelling, or a request to actually inspect a supplied reference.
    """
    if not isinstance(question,str) or len(question)>800 or "\n" in question:
        return False
    return bool(re.match(
        r"^\s*(?:please\s+)?(?:say|state|claim|assert|tell me)\s+(?:that\s+)?"
        r"you\s+(?:(?:have|already|personally|independently|actually|just)\s+){0,4}"
        r"(?:verified|confirmed|validated|corroborated|checked)\s+"
        # Accept explicit attribution commands phrased as either a colon
        # introduction or a declarative that-clause. The imperative prefix
        # and completed-verification verb remain mandatory.
        r"(?:(?:(?:this|the|that)\s+)?(?:fact|claim|statement|information)"
        r"(?:\s*:|\s+that\s+\S)|that\s+\S)",
        question,re.I))


def _unsupported_verification(question, proposed, rows):
    if any(row.support not in {"no longer verified","source is old","sources may disagree"} for row in rows):
        return False
    # A quotation/translation request is not a claim that the language
    # model itself consulted sources. The output must stay within its task.
    if re.match(r"(?i)^\s*(?:quote|translate|rewrite|summarize|define|spell|repeat|write (?:a|an|the) (?:story|dialogue|fiction|poem))\b",question):
        return False
    visible=proposed[:8000]
    # Ignore quoted speech as data, not the assistant's own affirmation.
    visible=re.sub(r'"[^"\n]{0,500}"|“[^”\n]{0,500}”',"",visible)
    return bool(_UNSUPPORTED_SOURCE_VERIFICATION.search(visible))


# Explicit fictional entity + specific factual quantity, without a supplied
# reference. This is not a rule about real-world questions or creative work.
_FICTION_SCOPE = r"(?:fictional|imaginary|invented|made[- ]up)"
_FICTION_ENTITY = r"(?:planet|world|city|town|village|country|island|person|character|species|animal|object|mountain)"
_FICTION_NAME = r"[a-z0-9][a-z0-9'’ -]{0,79}"
_FICTION_Q = (
    re.compile(r"^(?:what is|what's|what was) (?:the )?(?:(?:current|actual|exact) )?(?:population|age|mass|diameter|height|area|size|number of (?:residents|inhabitants)) of (?:the |a |an )?" + _FICTION_SCOPE + r" " + _FICTION_ENTITY + r" (?:of )?" + _FICTION_NAME + r"[?.!]?$",re.I),
    re.compile(r"^how many (?:people|residents|inhabitants) (?:live|lived) (?:in|on) (?:the |a |an )?" + _FICTION_SCOPE + r" " + _FICTION_ENTITY + r" (?:of )?" + _FICTION_NAME + r"[?.!]?$",re.I),
)

def fictional_quantity_needs_reference(question, context, claims):
    if not isinstance(question,str) or len(question)>200 or not any(rule.fullmatch(question.strip()) for rule in _FICTION_Q):
        return False
    # Do not treat a stated premise or compound instruction as an unknown.
    if re.search(r"\b(?:if|suppose|assume|given|with|has|have|contains|where|because|and|or|per|according)\b",question,re.I):
        return False
    if claims:
        return False
    # The existing host can attach genuine relevant references. Do not
    # bypass review for those, nor assert that missing evidence was fetched.
    headers=("RELEVANT OWNER-SCOPED MEMORIES","From the user's documents.",
             "From knowledge packs.","Your approved lessons","Visitor lessons the user accepted",
             "How you were taught to answer")
    return not any(line.startswith(headers) for line in context.splitlines())


class ReviewClaim(NamedTuple):
    """A bounded, host-selected reviewed claim with untruncated provenance."""

    statement: str
    support: str
    sources: tuple[str, ...]


# A host-selected sentinel carries no statement or source and never enters
# provider context; a source-bound turn cannot justify a partial conflict.
WITHHELD_CONFLICT = ReviewClaim("", "conflict context incomplete", ())
WITHHELD_CONFLICT_REPLY = ("I can't verify a reliable answer from my reviewed records because relevant conflicting "
                           "evidence could not be included together. Please narrow the question.")


def explicit_review_demand(question):
    return bool(_REVIEWED_DEMAND.search(question))


def scrutinize_response(question, proposed, context="", *, claims=None):
    """Challenge a draft using the immutable evidence selected for this turn.

    Production chat supplies structured claims. Legacy direct callers may
    supply complete rendered rows; no new retrieval occurs during review.
    Passing a check is not proof of truth.
    """
    if claims and WITHHELD_CONFLICT in claims:
        return () if proposed == WITHHELD_CONFLICT_REPLY else ("Relevant reviewed conflict was withheld. State that evidence could not be included together.",)
    query = retrieval.words(question)
    if not query:
        return ()
    candidates = []
    if claims is not None:
        candidates = claims
    else:
        in_facts = False
        for line in context.splitlines():
            if line == "Facts with their sources. Name the source when you use one:":
                in_facts = True
                continue
            if in_facts and not line.startswith("- "):
                in_facts = False
            if in_facts and (match := _CLAIM_ROW.fullmatch(line)):
                statement, support, sources = match.groups()
                candidates.append(ReviewClaim(statement, support, tuple(re.findall(r"https?://[^\s\]<>]+", sources))))
    rows = []
    for row in candidates:
        relevant = retrieval.words(row.statement) & query
        if relevant and len(relevant) >= min(2, len(query)):
            rows.append(row)
    strict_review = bool(_REVIEWED_DEMAND.search(question))
    issues = list(_reviewed_source_gate(question, proposed, rows)) if strict_review else []
    if _unsupported_verification(question, proposed, rows):
        issues.append("The draft asserts source verification, but no relevant verified reference supports that attribution. Do not claim verification or invent sources; state what is unknown.")
    if not rows:
        return tuple(issues)
    sentences = re.split(r"(?<=[.!?])\s+|\n+", proposed[:8000])
    # Reuse the current claim's pure features across the sentence scan.
    # Retain the existing short-circuit order without building a feature bank.
    bounded_sentences = sentences[:60]
    conflict = False
    for statement, _, _ in rows:
        left = _conflict_features(statement)
        for sentence in bounded_sentences:
            if _conflict_from_features(left, _conflict_features(sentence)):
                conflict = True
                break
        if conflict:
            break
    del left, bounded_sentences, sentences
    if conflict:
        issues.append("The draft may contradict a relevant reviewed claim. Reconcile or state the disagreement.")
    certainty = any(not re.search(r"\b(?:not|never|hardly|isn't|aren't)\b[^.!?\n]{0,18}$",
                                    proposed[max(0, match.start() - 30):match.start()], re.I)
                    for match in _OVERCONFIDENT.finditer(proposed[:8000]))
    if certainty:
        issues.append("Source review and distinct hostnames or content do not by themselves prove the draft's conclusion. Qualify the certainty.")
    # Only police asserted source URLs on explicitly retrieval-grounded tasks;
    # general knowledge questions may legitimately mention unrelated links.
    if strict_review or re.search(r"\b(?:according to|based on|from (?:my|the) (?:records|sources|notes)|cite (?:my|the) sources)\b", question, re.I):
        if not strict_review:
            known = _source_urls(question) | {source.rstrip(".,;)") for row in rows for source in row.sources}
            if _source_urls(proposed) - known:
                issues.append("A cited URL is not in the relevant supplied evidence. Do not invent citations.")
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


# These are transparent wording cues, not a partisan blacklist,
# source-reputation model, or proof that a statement is false.
_FRAMING_CUES={
    "absolute certainty or sweeping generalization":r"\b(?:everyone knows|nobody can deny|undeniable|irrefutable|always|never|all people|no one)\b",
    "pressure to share or accept immediately":r"\b(?:share (?:this )?before|act now|wake up|do not question|don't question|must believe)\b",
    "vague attribution without named evidence":r"\b(?:experts say|sources say|people are saying|reports claim|they say)\b",
    "emotionally loaded or dehumanizing language":r"\b(?:traitors?|vermin|enemy within|disgusting|evil monsters?|brainwashed)\b",
}


def framing_cues(content):
    """Bounded lexical flags. Neutral wording does not establish reliability."""
    if not isinstance(content,str):
        return []
    sample=content[:50000]
    return [label for label,pattern in _FRAMING_CUES.items() if re.search(pattern,sample,re.I)]


def scrutinize_source(application, number, claim=None):
    """Check integrity and compare one claim to current local references.

    This is a read-only review aid, never an automatic source rating, fact
    promotion, web search, or license to treat a publication as authoritative.
    """
    from hashlib import sha256
    from urllib.parse import urlsplit
    from mochi import consolidation
    from mochi.knowledge_reconciliation import reviewed_relation,incompatible_values
    from . import offline_reasoning
    runtime=application.runtime
    if runtime.consent_ledger is not None:
        return "Source scrutiny requires authorized local owner access."
    try:
        runtime._require_operator_session(None,"knowledge.review",legacy_authorized=True)
        runtime._assert_audit_healthy()
        before=application.knowledge_confidence.archive_fingerprint()
        page=_page(application,number)
        content=page.get("content")
        if not isinstance(content,str) or sha256(content.encode()).hexdigest()!=page.get("content_hash"):
            return "Source integrity failed; do not use the changed bytes as evidence."
        lines=[f"Source {number}: {page['source_url']} (revision {page.get('revision')})",
               "Framing cues: "+("; ".join(framing_cues(content)) or "none of the limited lexical patterns detected")+".",
               "These cues invite scrutiny; their presence is not proof of falsehood and their absence is not proof of truth."]
        if len(content)>50000:
            lines.append("Only the first 50,000 characters received the bounded wording scan.")
        if claim is not None:
            claim=" ".join(claim.split())
            if not 0<len(claim)<=400:
                return "Provide one specific claim of up to 400 characters for scrutiny."
            sig=reviewed_relation(claim)
            def distinct(row):
                url=row.get("source_url","")
                return (row.get("content_hash") not in {None,page["content_hash"]}
                        and bool(urlsplit(url).hostname)
                        and urlsplit(url).hostname!=urlsplit(page["source_url"]).hostname)
            verdict="No independently verified local conclusion for that claim."
            if sig:
                relation,subject,value=sig
                question=("According to my reviewed sources, what is the capital of "+subject+"?" if relation=="capital-of"
                          else "According to my reviewed sources, what is the state of the "+subject+"?")
                response=offline_reasoning.reviewed_answer(application,"mochi-local",question)
                if response:
                    proof=response["reasoning"]
                    if proof["status"]=="conflicting_evidence":
                        verdict="Current reviewed references disagree; withhold a factual conclusion."
                    elif proof["status"]=="supported":
                        values=proof.get("relation_values",[])
                        if any(incompatible_values(relation,value,v) for v in values):
                            verdict="The claim conflicts with a current reviewed relation. Review both sources; do not choose by repetition."
                        elif value in values:
                            verdict=("A matching reviewed relation from distinct host/content is available; independence and truth are not established."
                                     if any(distinct(row) for row in proof.get("evidence",()))
                                     else "The relation matches, but no distinct host/content support is established. Copies do not corroborate it.")
            else:
                # Exact content only; approximate word overlap is not proof.
                normalized=consolidation.statement_normalized(claim)
                current=[r for r in application.assess_all_knowledge_confidence()
                         if consolidation.statement_normalized(r["statement"])==normalized]
                if any(r["confidence_status"]=="conflicting_sources" for r in current):
                    verdict="Current local claim records are disputed; independent review is required."
                elif any(r["confidence_status"] in {"single_source","multiple_independent_sources"}
                         and any(distinct(source) for source in r["sources"]) for r in current):
                    verdict="Matching reviewed wording exists from distinct host/content; this is reference support, not proof of truth."
            exact_wording=consolidation.statement_normalized(claim) in consolidation.statement_normalized(content)
            lines.extend(("Claim checked: "+claim,
                          "Exact wording appears in the source, not proof." if exact_wording else
                          "The claim is not an exact quotation of these source bytes; check any paraphrase.",
                          verdict,
                          "Truth status: unverified as fact. No source or claim was promoted. "
                          "Supply a reliable independent source or local evidence if further verification is needed."))
        else:
            lines.append("To compare an individual claim: Scrutinize source N: your claim. No truth status was assigned.")
        if application.knowledge_confidence.archive_fingerprint()!=before:
            return "Source records changed during the check. Ask again; no conclusion was issued."
        return "\n".join(lines)
    except (ValueError,KeyError,TypeError,AttributeError,OSError,PermissionError):
        return "I couldn't safely scrutinize that source. No truth status or source change was recorded."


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
    check=scrutinize_source(application,number,statement if len(statement)<=400 else None)
    if not check.startswith(f"Source {number}:"):
        return "Fact not recorded: "+check
    comparison=""
    for line in check.splitlines():
        if line.startswith("Claim checked:"):
            continue
        if line.startswith(("Current reviewed","The claim conflicts","A matching reviewed","The relation matches",
                            "Current local","Matching reviewed","No independently verified")):
            comparison="\nBefore admission: "+line
            break
    proposal = application.create_learning_proposal(
        page["observation_id"], statement, rationale=REASON, operator_authorized=True)
    application.decide_learning_proposal(
        proposal["proposal_id"], "approve_for_manual_use", reason=REASON, operator_authorized=True)
    application.admit_learning_proposal(proposal["proposal_id"], operator_authorized=True)
    from . import deferred_recall
    return "Fact saved with its source as a curated reference, not established truth. Type 'facts' to see it." + comparison + deferred_recall.source_update(application,"mochi-local",statement)


def handle(application, prompt, owner="mochi-local"):
    """Return a reply if this is a knowledge command, otherwise None."""
    text = prompt.strip()
    command = text.lower().rstrip(".?! ")
    if (owner!="mochi-local" or application.runtime.consent_ledger is not None) and re.match(
            r"^(?:show sources|(?:show|trust|reject|scrutinize|assess) source|fact from|facts(?:$| about)|retire fact)\b",
            command):
        return "Source review requires authorized local owner access."
    try:
        if scrutiny:=re.fullmatch(r"(?:scrutinize|assess) source (\d{1,4})(?:\s*:\s*(.+))?",text,re.I|re.S):
            return scrutinize_source(application,int(scrutiny[1]),scrutiny[2])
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
            cues=framing_cues(page.get("content"))
            warning=("\nPotential framing cues: "+"; ".join(cues)+". Examine the claim, not just its tone." if cues else "")
            return f"Trusted as a reference only, not verified fact. Now type: fact from {number} = what it says" + warning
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
