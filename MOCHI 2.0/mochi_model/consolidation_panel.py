"""Owner controls for the derived memory compiler and reviewed aliases."""
import re

from mochi import consolidation, links, retrieval, claim_exchange
from . import consent, deferred_recall, knowledge
from mochi.governance import Registry

HELP = """Memory consolidation compiler (offline)
Memory lifecycle — read-only inventory of active, reusable, dormant, rejected and protected paths
Memory route: question, statement or record ID — classify without saving or promoting it
Memory compile — inspect the current concept index
Memory concept CODE — view original wordings and their sources
Memory candidates — preview possible wording aliases, not proof
Memory propose — queue up to ten possible aliases for review
Memory link MEM-ID MEM-ID — propose your own equivalence
Review — approve or reject an exact link
Memory links — list approved wording links
Memory unlink LINK-ID — retire an approved equivalence link

Original records remain intact. Exact duplicate chat notes are rejected; wording
variants can be kept. Compiled retrieval uses one slot per concept, with no
confidence boost, no automatic weight training and no authority transfer.
Only conservative rules group automatically; uncertain links require review."""


def _protected_memory(record):
    content=record.get("content","")
    return consent.protected_memory_text(content)


def _eligible_concepts(store, owner):
    records=[r for r in retrieval.owned(store,owner) if not _protected_memory(r)]
    groups = consolidation.compile_owned(store, owner, records=records)
    eligible = [c for c in groups if all(consolidation.eligible(r, owner) for r in c.records)]
    return sorted(eligible, key=lambda c: (c.variant_count > 1, str(c.representative.get("created_at", ""))), reverse=True)


def _preview(record, size=140):
    if _protected_memory(record):
        return "[protected legacy content withheld]"
    text = " ".join(record["content"].split())
    return text[:size] + ("…" if len(text) > size else "")


def lifecycle_command(prompt):
    return isinstance(prompt,str) and (consolidation.normalized(prompt)=="memory lifecycle"
           or bool(re.match(r"^\s*memory route:",prompt,re.I)))


def _record_route(record):
    if _protected_memory(record):
        return "protected legacy", "Withheld from ordinary recall; retain only for explicit owner disposition, not training."
    if record.get("category")=="superseded":
        return "inactive lineage", "A replaced version is kept for history, not active retrieval."
    if record.get("category") in retrieval.HIDDEN:
        return "bookkeeping only", "This is a control or review record, not reusable knowledge."
    if record.get("trust")!="local":
        return "untrusted/reference", "Requires review; not independent evidence or a verified answer."
    return "owner reusable", "An owner-scoped record may assist recall; recording it is not proof of truth."


def _inventory(application,owner):
    store=application.runtime.memory
    records=retrieval.owned(store,owner)
    kinds={}
    for r in records:
        category,_=_record_route(r)
        kinds[category]=kinds.get(category,0)+1
    concepts=_eligible_concepts(store,owner)
    slots=sum(c.variant_count-1 for c in concepts)
    sessions=[s for s in application._sessions.values() if s["agent_id"]==owner]
    receipts=sum(agent==owner for agent in application._session_owners.values())
    reports_withdrawn=0
    unavailable_journals=0
    for s in sessions:
        journal=s.get("claim_exchange")
        if journal is None:
            continue
        try:
            checked=claim_exchange.checked(journal)
            reports_withdrawn+=sum(event[0]=="retracted" for row in checked["topics"] for event in row["events"])
        except (ValueError,KeyError,TypeError,RecursionError):
            unavailable_journals+=1
    protected_ids=[r.get("memory_id") for r in records if _protected_memory(r)
                   and isinstance(r.get("memory_id"),str) and re.fullmatch(r"mem-[a-f0-9]{12}",r["memory_id"])]
    lines=[
        "Memory lifecycle — read-only, owner-scoped counts. No record moved, merged, learned or deleted.",
        f"Active context: {len(sessions)} conversation(s), {sum(len(s['messages']) for s in sessions)} message(s). Eviction releases dialogue; it does not create memory.",
        f"Reusable owner records: {kinds.get('owner reusable',0)}; recorded, not independently verified. Compiled note/lesson concepts: {len(concepts)}.",
        f"Disposable retrieval redundancy: {slots} additional wording slot(s) avoided. Original contextual variants survive; do not delete them automatically.",
        f"Inactive lineage: {kinds.get('inactive lineage',0)} replaced record(s); bookkeeping: {kinds.get('bookkeeping only',0)}; untrusted references: {kinds.get('untrusted/reference',0)}.",
        f"Ownership-only receipts: {receipts} hashed bindings. They contain no dialogue and cannot become knowledge.",
        f"Protected legacy memory records: {kinds.get('protected legacy',0)}; withheld, not reusable.",
    ]
    if unavailable_journals:
        lines.append(f"Unavailable session claim journals: {unavailable_journals}; unrelated counts remain readable.")
    if protected_ids:
        lines.append("Protected memory IDs (no contents): "+", ".join(protected_ids[:10])+".")
    try:
        d=deferred_recall.lifecycle_counts(application,owner)
        lines.append(f"Dormant: {d['parked']} parked, {d['ready']} ready, {d['observed']} first/changed-gap observations (not yet parked); {d['reports_unresolved']} unresolved reports. Reconnect only on relevant evidence.")
        lines.append(f"Deferred resolved/owner-taught: {d['resolved_reference']+d['addressed_teaching']} questions; {d['reports_supported']} supported reports. Protected legacy deferred: {d['protected_questions']+d['protected_reports']} (no content displayed).")
    except (ValueError,KeyError,TypeError,OSError,PermissionError):
        lines.append("Dormant inventory unavailable; no claim of zero records and no automatic repair.")
    try:
        claims=application.list_curated_knowledge()
        assessed=knowledge.facts(application)
        protected_claims=sum(consent.protected_memory_text(r.get("statement","")) for r in claims)
        usable=[r for r in assessed if not consent.protected_memory_text(r.get("statement",""))]
        lines.append(f"Reviewed references: {sum(f['confidence_status'] not in {'never_verified','outdated','conflicting_sources'} for f in usable)} currently supported claim(s), {sum(f['confidence_status'] in {'never_verified','outdated','conflicting_sources'} for f in usable)} withheld/outdated/conflicting; {protected_claims} protected legacy claim(s). Review is not proof.")
        inactive=sum(r.get('lifecycle_status') in {'retired','superseded'} for r in claims)
        rejected_sources=len(application.list_evidence_reviews(status="reject"))
        rejected_proposals=len(application.list_learning_proposals(status="rejected"))
        rejected_links=len(Registry(store).items(owner,status="rejected"))
        lines.append(f"Rejected/withdrawn history (not facts): {rejected_sources} source decision(s), {rejected_proposals} proposal(s), {rejected_links} governance item(s), {inactive} retired/superseded claims, {reports_withdrawn} session withdrawal event(s). Reasons remain in their original review records.")
    except (ValueError,KeyError,TypeError,OSError,PermissionError):
        lines.append("Reviewed/rejected inventory unavailable; no record changed.")
    lines.append("Use Memory route: TEXT or an exact record ID for an advisory classification. Forget our conversation clears dialogue; Discard deferred ID or Discard report ID removes a separate deferred record.")
    return "\n".join(lines)


def _route(application,owner,value):
    if not value or len(value)>8000:
        return "Memory route needs a bounded candidate or exact record ID. Nothing saved."
    if consent.credential_disclosure(value) or consent.credential_request(value) or consent.internal_surface(value):
        return "Route: protected. Credential or private implementation content is withheld, not retained or passed to a model."
    if consent.sensitive(value):
        return "Route: protected/private. No automatic retention; approved personal notes require the existing owner consent path."
    records=retrieval.owned(application.runtime.memory,owner)
    match=re.fullmatch(r"mem-[a-f0-9]{12}",value,re.I)
    if match:
        record=next((r for r in records if r.get("memory_id")==value.casefold()),None)
        if record is None:
            return "No matching owner-scoped memory ID. Nothing changed."
        route,reason=_record_route(record)
        return f"Route: {route}. {reason}"
    if match:=re.fullmatch(r"review ([a-f0-9]{12}|(?:obs|proposal)-[a-f0-9]{12})",value,re.I):
        ident=match[1].casefold()
        items=Registry(application.runtime.memory).items(owner)
        item=next((r for r in items if r.get("id")==ident),None)
        if item:
            if item["status"]=="rejected":
                event=next((r for r in reversed(Registry(application.runtime.memory).history(owner))
                            if r.get("item")==ident and str(r.get("change","")).endswith("-> rejected")),None)
                reason=event.get("decision_reason") if event else None
                detail=(" Reason: "+" ".join(reason.split())[:160]+".") if isinstance(reason,str) and not deferred_recall._protected_text(reason) else ""
                return "Route: rejected governance decision. Repetition cannot reactivate it."+detail
            return f"Route: governance {item['status']}. This is a decision record, not a fact."
        proposal=next((r for r in application.list_learning_proposals() if r.get("proposal_id")==ident),None)
        if proposal:
            if proposal["status"]=="rejected":
                reason=proposal.get("decision_reason")
                detail=(" Reason: "+" ".join(reason.split())[:160]+".") if isinstance(reason,str) and not deferred_recall._protected_text(reason) else ""
                return "Route: rejected learning proposal. No active learning or recall."+detail
            return f"Route: learning proposal {proposal['status']}. Not automatic memory."
        review=next((r for r in application.list_evidence_reviews() if r.get("observation_id")==ident or r.get("review_id")==ident),None)
        if review:
            return f"Route: evidence review {review['status']}. A rejection remains a review decision; it is not proof of falsity."
        return "No exact current review ID. Nothing changed."
    if match:=re.fullmatch(r"(deferred|report) ([a-f0-9]{12})",value,re.I):
        is_report=match[1].casefold()=="report"
        rows=(deferred_recall._report_records(application,owner)["reports"] if is_report else
              deferred_recall._records(application,owner)["records"])
        row=next((r for r in rows if r["id"]==match[2].casefold()),None)
        if row is None:
            return "No exact owner-scoped dormant ID. Nothing changed."
        if (deferred_recall.protected_report(row) if is_report else deferred_recall.protected_question(row)):
            return "Route: protected legacy. Contents withheld; an explicit discard is available by ID. No recheck attempted."
        state=row["history"][-1]["state"] if is_report else row["state"]
        return f"Route: deferred/report history ({state}). Unverified or incomplete until current exact support is checked. No recheck attempted."
    normalized=consolidation.statement_normalized(value)
    matches=[r for r in records if isinstance(r.get("content"),str)
             and consolidation.statement_normalized(r["content"])==normalized]
    if matches:
        safe=[r for r in matches if not _protected_memory(r)]
        if not safe:
            return "Route: protected legacy. No content displayed."
        reusable=[r for r in safe if _record_route(r)[0]=="owner reusable"]
        if reusable:
            return "Route: existing/redundant wording. Reuse the owner record; do not create a duplicate or count repetition as proof. A genuinely different source or context needs review."
        route,reason=_record_route(safe[0])
        return f"Route: {route}. Exact existing record; {reason}"
    # A deterministic wording relationship is a possible shared retrieval
    # slot, not deletion authority or independent evidence.
    candidate={"agent_id":owner,"category":"note","trust":"local","content":value,"memory_id":"mem-advisory"}
    if any(consolidation.eligible(r,owner) and r.get("category")=="note" and not _protected_memory(r)
           and consolidation.signature(r)==consolidation.signature(candidate) and consolidation.compatible(r,candidate)
           for r in records):
        return "Route: contextual wording variant of an existing concept. Preserve a genuinely distinct source or context; do not count wording repetition as proof."
    claim_id=re.fullmatch(r"claim-[a-f0-9]{12}",value,re.I)
    claims=application.list_curated_knowledge()
    matched_claims=[r for r in claims if (r.get("claim_id")==value.casefold() if claim_id else
                    consolidation.statement_normalized(r.get("statement",""))==normalized)]
    if matched_claims:
        if any(consent.protected_memory_text(r.get("statement","")) for r in matched_claims):
            return "Route: protected legacy reference. Contents withheld."
        statuses={r.get("lifecycle_status") for r in matched_claims}
        if statuses<={"retired","superseded"}:
            return "Route: rejected/retired reference history. A new review is required; old evidence cannot be silently reactivated."
        assessed={r["claim_id"]:r["confidence_status"] for r in knowledge.facts(application)}
        current=[assessed.get(r["claim_id"]) for r in matched_claims if r.get("lifecycle_status") not in {"retired","superseded"}]
        if any(s in {None,"never_verified","outdated","conflicting_sources"} for s in current):
            return "Route: reviewed reference requiring recheck. Stale, missing or conflicting evidence is not reusable proof."
        return "Route: existing reviewed reference. Use current source support, not repetition as independent proof."
    if claim_id:
        return "No matching reviewed claim ID. Nothing changed."
    key=deferred_recall._key(value)
    if key:
        question=next((r for r in deferred_recall._records(application,owner)["records"] if r["key"]==key and not deferred_recall.protected_question(r)),None)
        if question:
            return f"Route: deferred history ({question['state']}). Recheck exact current evidence; no fact or new memory was created."
        return "Route: active question. A repeated matching evidence gap may become dormant; this wording alone does not justify retention."
    return "Route: active context only. Retain as reusable knowledge only through explicit teaching/review; do not automatically store or park unfamiliar text."


def lifecycle_handle(application,owner,prompt,session_id=None):
    if not lifecycle_command(prompt):
        return None
    if owner!="mochi-local" or application.runtime.consent_ledger is not None or application.runtime.require_operator_sessions:
        return "Memory lifecycle requires authorized local owner access; no records shown."
    application.validate_readonly_session(owner,session_id)
    try:
        if consolidation.normalized(prompt)=="memory lifecycle":
            return _inventory(application,owner)
        return _route(application,owner,prompt.partition(":")[2].strip())
    except (ValueError,KeyError,TypeError,OSError,PermissionError):
        return "Memory classification could not be safely checked. Nothing was changed or promoted."


def handle(application, owner, prompt):
    if not isinstance(prompt, str):
        return None
    if lifecycle_command(prompt):
        return lifecycle_handle(application,owner,prompt)
    command = " ".join(prompt.lower().split())
    if command not in {"memory compiler", "memory compile", "memory concepts", "memory candidates",
                       "memory propose", "memory links"} and not re.match(
            r"^memory (?:concept|link|unlink)\b", command):
        return None
    if owner != "mochi-local" or application.runtime.consent_ledger is not None:
        return "Memory compiler requires an authorized local owner session; this panel cannot bypass strict memory consent."
    if command == "memory compiler":
        return HELP
    store = application.runtime.memory
    if command in {"memory compile", "memory concepts"}:
        concepts = _eligible_concepts(store, owner)
        records = sum(c.variant_count for c in concepts)
        merged = sum(c.variant_count > 1 for c in concepts)
        header = (f"Memory compiled: {records} current local records → {len(concepts)} concept(s); "
                  f"{merged} multi-wording groups. Original records unchanged. "
                  "The number of wordings is not independent evidence.")
        if not concepts:
            return header + "\nSave a note first: Remember I like coffee."
        output = [header]
        for c in concepts[:12]:
            output.append(f"- {c.concept_id}: {c.variant_count} wording(s) [{c.method}] — {_preview(c.representative)}")
        return "\n".join(output) + "\nUse Memory concept CODE to inspect the original variants."
    if match := re.fullmatch(r"memory concept ([a-f0-9]{16})(?: page (\d{1,5}))?", command):
        concept = next((c for c in _eligible_concepts(store, owner) if c.concept_id == match[1]), None)
        if not concept:
            return "That concept is no longer current. Run Memory compile."
        page = int(match[2] or "1")
        if not 1 <= page <= (concept.variant_count + 7) // 8:
            return "That concept page is outside the available range."
        lines = [f"Concept {concept.concept_id}: {concept.variant_count} original wordings [{concept.method}]. "
                 f"Recorded source labels: {' '.join(', '.join(concept.source_labels).split())[:300]}. "
                 "Labels are not verified independent sources."]
        for r in concept.records[(page-1)*8:page*8]:
            lines.append(f"- {r['memory_id']} [{r.get('category')}; {r.get('source')}; {str(r.get('created_at',''))[:10]}]: {_preview(r, 280)}")
        if page * 8 < concept.variant_count:
            lines.append(f"Next: Memory concept {concept.concept_id} page {page+1}")
        return "\n".join(lines)
    if command in {"memory candidates", "memory propose"}:
        pairs = consolidation.candidates(store,owner,
                                         records=[r for r in retrieval.owned(store,owner) if not _protected_memory(r)])
        if not pairs:
            return "No new close-wording candidates found in the bounded scan. Nothing was changed."
        if command == "memory candidates":
            return ("Possible wording variants (similarity only; not automatically joined):\n" +
                    "\n".join(f"- {a['memory_id']}: {_preview(a)} <-> {b['memory_id']}: {_preview(b)}" for a, b in pairs)
                    + "\nUse Memory propose to send suggestions to Review, or Memory link ID ID to propose one.")
        count = 0
        for a, b in pairs:
            item = links.add(store, owner, a["memory_id"], b["memory_id"], "equivalent_to",
                             by="mochi", why="Close lexical wording only; the owner must verify meaning. Does not establish truth or independent evidence.")
            count += bool(item)
        return f"Queued {count} possible equivalence links for Review. Nothing merged or deleted."
    if match := re.fullmatch(r"memory link (mem-[a-f0-9]{12}) (mem-[a-f0-9]{12})", command):
        try:
            endpoints=[r for r in retrieval.owned(store,owner) if r.get("memory_id") in {match[1],match[2]}]
            if any(_protected_memory(r) for r in endpoints):
                return "Protected legacy memory cannot be linked into active retrieval. Original records unchanged."
            item = links.add(store, owner, match[1], match[2], "equivalent_to",
                             by="owner", why="Owner proposed that these two original wordings express the same meaning; not proof.")
        except ValueError as exc:
            return str(exc)
        return "Equivalence proposal saved. Say Review." if item else "That exact proposal already exists or was turned down."
    if command == "memory links":
        active = [i for i in links.active(store, owner) if i["data"]["type"] == "equivalent_to"]
        return ("\n".join(f"- {i['id']}: {i['data']['a']} <-> {i['data']['b']}" for i in active[:30])
                or "No approved manual wording links yet.")
    if match := re.fullmatch(r"memory unlink ([a-f0-9]{12})", command):
        registry = Registry(store)
        link = next((i for i in registry.items(owner, "link", "approved")
                     if i["id"] == match[1] and i["data"].get("type") == "equivalent_to"), None)
        if not link:
            return "No current approved equivalence link with that ID. Say Memory links."
        registry.set_status(owner, link["id"], "retired", reason="Owner retired the wording link.")
        return "Retired equivalence link. Original records are intact; deterministic wording rules may still group matching text."
    return HELP
