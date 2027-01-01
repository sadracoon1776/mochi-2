"""Route narrowly recognized assertions, corrections and source checks.

The claim journal is not a truth classifier. It never writes knowledge, a
lesson, reward, permission, or a model prompt. Only current reviewed source
roots can enter the existing Infinity Chess proof.
"""
from __future__ import annotations

import re
from mochi import claim_exchange as journal
from . import consent, offline_reasoning

_CORRECTION = re.compile(
    r"(?:(?:oh|sorry)[ ,]+)?(?:i (?:was lying|lied|made that up|was wrong)|that was a lie)"
    r"(?: (?:again|a second time))?(?:[,.!;:]\s*(.+?))?[.! ]*", re.I)
_ROUTES = {
    "possible_self_harm": ("safety_stop", "support_and_stop", "fresh safe request"),
    "possible_harm_to_others": ("safety_stop", "support_and_stop", "fresh safe request"),
    "information_gap": ("missing_information", "defer_or_teach", "new relevant evidence"),
    "insufficient_evidence": ("missing_information", "request_evidence", "new relevant evidence"),
    "conflicting_evidence": ("disagreement", "compare_current_sources", "changed source or context"),
    "interpretation_conflict": ("ambiguity", "clarify", "explicit intended interpretation"),
    "clarify_context": ("ambiguity", "clarify", "explicit context"),
    "clarify_subject": ("ambiguity", "clarify", "exact subject"),
    "evidence_budget": ("bounded_stop", "review_or_narrow", "smaller evidence set"),
    "reference_check_failed": ("verification_failure", "rehabilitate_or_recheck", "repaired source state"),
    "writing_unavailable": ("capability_gap", "offer_supported_alternative", "supported capability"),
    "capability_unavailable": ("capability_gap", "stop_or_offer_supported_help", "actual authorized capability"),
    "conversation_pause": ("await_input", "pause", "new user input"),
    "explicit_self_report": ("affect", "acknowledge_not_evidence", "new user input"),
    "communication_context": ("communication", "respond_without_learning", "fresh user input"),
    "incomplete_action": ("communication", "clarify_no_execution", "explicit user input"),
    "verse_constraint_check": ("bounded_operation", "read_only_text_structure", "new explicit instruction"),
    "song_structure_check": ("bounded_operation", "read_only_text_structure", "new explicit instruction"),
    "bounded_text_transform": ("bounded_operation", "read_only_transform", "new explicit instruction"),
    "claim_unverified": ("unverified_assertion", "hold_for_review", "current reviewed evidence"),
    "claim_retracted": ("withdrawn_assertion", "recheck_sources", "new relevant evidence"),
    "claim_scope_required": ("ambiguity", "clarify", "exact claim"),
    "claim_context_conflict": ("disagreement", "clarify_and_review", "explicit context or independent evidence"),
    "claim_review_failed": ("verification_failure", "rehabilitate_or_recheck", "repaired claim state"),
    "claim_reference_supported": ("reference_supported", "report_current_sources", "source revision or context change"),
    "claim_permission_required": ("permission_required", "stop", "explicit authorized local access"),
    "translation_unsupported": ("capability_gap", "request_clearer_language", "supported wording or new grammar"),
    "translation_ambiguous": ("ambiguity", "clarify", "unambiguous wording"),
    "translation_meaning_mismatch": ("disagreement", "rehabilitate_or_recheck", "reviewed language correction"),
    "translation_source_stale": ("missing_information", "recheck_source", "new reviewed source revision"),
    "translation_rules_stale": ("verification_failure", "recheck_translation", "current grammar"),
    "translation_flagged": ("disagreement", "hold_for_review", "explicit review or revised grammar"),
    "translation_review_failed": ("verification_failure", "rehabilitate_or_recheck", "repaired source or translation state"),
    "translation_permission_required": ("permission_required", "stop", "authorized local access"),
    "translation_budget": ("bounded_stop", "review_or_narrow", "available journal capacity"),
    "translation_missing": ("missing_information", "clarify", "exact translation ID"),
}


def annotate(result):
    """Explain the route without performing a retry or granting permission."""
    decision=result.get("decision")
    if not isinstance(decision,dict):
        return result
    code=decision.get("code")
    category,route,trigger=_ROUTES.get(code,("unclassified","hold","explicit review"))
    return {**result,"review_route":{"category":category,"route":route,"reopen_when":trigger,
              "automatic_retry":False,"authority":"none"}}


def handle(application,owner,session,text):
    prompt=text.strip()
    command=re.fullmatch(r"(claim|retract claim|review claim):\s*(.{1,160})",prompt,re.I)
    correction=_CORRECTION.fullmatch(prompt) if len(prompt)<=240 and "\n" not in prompt else None
    # Ordinary claims are deliberately limited to the color frame, with no
    # pronouns, emotions, instructions, personal preferences or arbitrary prose.
    household=journal.household_color(prompt)
    household_query=journal.household_demand(prompt) if prompt.endswith("?") else None
    natural=journal.color_relation(prompt) if re.search(r"\bare\b",prompt,re.I) else None
    if owner!="mochi-local" or application.runtime.consent_ledger is not None:
        if command or correction:
            return _result("Claim review needs authorized local owner access. Nothing changed.","claim_permission_required")
        return None
    try:
        data=journal.checked(application.claim_exchange_state(owner,session))
    except (ValueError,KeyError,TypeError,PermissionError):
        if command or correction or natural or household:
            return _result("The claim journal needs review. No claim was accepted or changed.","claim_review_failed")
        return None
    if household or household_query:
        if consent.sensitive(prompt):
            return _result("No report was saved.","claim_permission_required")
        try:
            key=household[:2] if household else household_query
            row=journal.row_for(data,key)
            if household:
                if row is None or journal.active_values(row)!={household[2]}:
                    draft=journal.transition(data,None,"latest-household-report",household)
                    application.save_claim_exchange(owner,session,draft)
                    row=journal.row_for(draft,key)
                elif data["current"] is not None:
                    application.clear_claim_latch(owner,session)
            elif row is None:
                # Preserve the existing reviewed/public claim route; an
                # absent conversation report must never hide reviewed facts.
                explicit=journal.row_for(data,("reported-color",key[1]))
                application.clear_claim_latch(owner,session)
                if explicit is not None:
                    return _review(application,owner,explicit,"Reviewing the exact claim topic.","claim_unverified")
                if checked:=offline_reasoning.reviewed_answer(application,owner,prompt):
                    return checked
                return _result("You haven't told me a color for that animal in this conversation.","claim_unverified")
            elif data["current"] is not None:
                application.clear_claim_latch(owner,session)
            values=journal.active_values(row)
            if len(values)!=1:
                return _result("Which animal or color report is current?","claim_scope_required")
            return _result(f"Your latest report in this conversation is that the {key[1]} is {next(iter(values))}. I haven't independently verified it.","claim_unverified")
        except (ValueError,KeyError,TypeError,OSError,PermissionError,RecursionError):
            return _result("I couldn't safely update the report. Nothing was promoted to knowledge.","claim_review_failed")
    previous=tuple(data["current"]) if data["current"] else None
    if not (data["topics"] or command or correction or natural):
        return None
    demand=offline_reasoning.reviewed_demand(prompt) if data["topics"] and prompt.endswith("?") and len(prompt)<=160 else None
    existing=journal.row_for(data,demand[0]) if demand else None
    # Every intervening turn consumes the implicit correction target; even a
    # sensitive or unsupported correction cannot strike a stale earlier claim.
    application.clear_claim_latch(owner,session)
    if not (command or correction or natural or existing):
        return None
    if consent.sensitive(prompt):
        return _result("This may contain sensitive information. No claim was saved or retracted.","claim_permission_required")
    try:
        if correction:
            tail=correction[1]
            sig=journal.frame(tail) if tail else None
            if not previous or (tail and (not sig or sig[:2]!=previous[:2] or sig[2]==previous[2])):
                return _result("Which exact claim are you withdrawing? Use Retract claim: followed by the original statement. I won't guess or reverse an earlier withdrawal.","claim_scope_required")
            draft=journal.transition(data,previous,"correct",sig)
            if draft is None:
                return _result("No eligible current claim. Nothing changed.","claim_scope_required")
            application.save_claim_exchange(owner,session,draft)
            row=journal.row_for(draft,previous[:2])
            message=f"Withdrawn report: {previous[1]} = {previous[2]}. This does not establish the opposite."
            if sig:
                message+=f" Replacement report: {sig[1]} = {sig[2]} (unverified)."
            return _review(application,owner,row,message,"claim_retracted")
        if command:
            kind=command[1].casefold()
            sig=journal.frame(command[2])
            if sig is None:
                return _result("Use an exact simple color, open/closed or capital statement; I won't interpret an ambiguous claim.","claim_scope_required")
            if kind=="review claim":
                row=journal.row_for(data,sig[:2])
                if row is None:
                    return _result("No matching claim exchange in this conversation. Nothing changed.","claim_scope_required")
                return _review(application,owner,row,"Reviewing the exact claim topic.","claim_unverified")
            draft=journal.transition(data,None,"retract" if kind=="retract claim" else "assert",sig)
            if draft is None:
                return _result("That exact assertion is not active here. Nothing changed.","claim_scope_required")
            application.save_claim_exchange(owner,session,draft)
            row=journal.row_for(draft,sig[:2])
            return _review(application,owner,row,
                  "Withdrawn exact report; other claims are not reinstated." if kind=="retract claim" else "Recorded as your unverified report, not a fact.",
                  "claim_retracted" if kind=="retract claim" else "claim_unverified")
        if natural:
            draft=journal.transition(data,None,"assert",natural)
            application.save_claim_exchange(owner,session,draft)
            return _review(application,owner,journal.row_for(draft,natural[:2]),"Recorded as your unverified report, not a fact.","claim_unverified")
        return _review(application,owner,existing,"Reviewing the exact claim topic.","claim_unverified")
    except (ValueError,KeyError,TypeError,OSError,PermissionError,RecursionError):
        return _result("I couldn't safely update or recheck the claim journal; review the state or start a fresh topic. No statement was promoted to knowledge.","claim_review_failed")


def _result(text,code,**extra):
    return {"text":text,"decision":{"code":code,"reason":text,"action":"withhold_conclusion"},**extra}


def _review(application,owner,row,prefix,code):
    relation,subject=row["key"]
    active=sorted(journal.active_values(row))
    withdrawn=sorted({v for k,v in row["events"] if k=="retracted"})
    checked=offline_reasoning.reviewed_answer(application,owner,journal.query(relation,subject))
    proof=(checked or {}).get("reasoning",{})
    sources=proof.get("relation_values",[]) if proof.get("status")=="supported" else []
    source_status=proof.get("status","reference_check_failed")
    if source_status=="conflicting_evidence" or len(active)>1 or (active and sources and any(v not in sources for v in active)):
        code="claim_context_conflict"
    elif source_status=="reference_check_failed":
        code="claim_review_failed"
    elif source_status=="supported" and code!="claim_retracted":
        code="claim_reference_supported"
    text=prefix+"\nActive unverified reports: "+(", ".join(active) if active else "none")+". Previously withdrawn report values: "+(", ".join(withdrawn) if withdrawn else "none")+"."
    if checked:
        text+="\n"+checked["text"]
    else:
        text+="\nCurrent reviewed source checking is unavailable. I won't infer a fact."
    if code=="claim_context_conflict":
        text+="\nThese reports need context or independent evidence; I won't choose by recency or repetition."
    return _result(text,code,claim_review={"topic":list(row["key"]),"active_unverified":active,
                  "withdrawn":withdrawn,"reference_status":source_status,"reference_values":sources,
                  "reference_evidence":proof.get("evidence",[]),"authority":"none"})
