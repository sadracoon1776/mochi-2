"""Bounded unresolved-demand journal, separate from facts and learned answers.

Two matching attempts with the same evidence-gap signature park a question.
This is evidence of no progress across bounded checks, not a claim that a
mathematical infinite loop occurred. Relevant updates re-open only exact
typed relationships. No automatic action, provider call, source admission or
answer write follows from a parked record.
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from threading import RLock

from mochi import consolidation
from mochi.core import atomic_json_write, read_json, utc_now
from . import consent, offline_reasoning

STATES={"observed","parked","ready","resolved_reference","addressed_teaching"}
GAPS={"information_gap","conflicting_evidence","insufficient_evidence"}
LIMIT=40
_LOCK=RLock()


def _allowed(application,owner):
    return owner=="mochi-local" and application.runtime.consent_ledger is None


def _path(application,owner):
    return Path(application.runtime.registry_path).parent/"deferred_by_owner"/(hashlib.sha256(owner.encode()).hexdigest()+".json")


def _key(question):
    if not isinstance(question,str) or not 0<len(question)<=200 or consent.sensitive(question):
        return None
    if any(c in question for c in "\r\n") or re.match(
            r"^(?:analyze|teach|remember|interpret|draft|write|recall|deferred|recheck|discard)\b",question.strip(),re.I):
        return None
    demand=offline_reasoning.reviewed_demand(question)
    if demand:
        (relation,subject),requested,explicit=demand
        return ["reviewed",relation,subject,requested or "",bool(explicit)]
    if not question.rstrip().endswith("?"):
        return None
    return ["question",*consolidation.question_signature(question)]


def _digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,ensure_ascii=False,separators=(",",":")).encode()).hexdigest()


def _records(application,owner):
    path=_path(application,owner)
    if path.exists() and path.stat().st_size>128000:
        raise ValueError("Deferred recall archive is too large.")
    value=read_json(path,{"schema":1,"records":[]})
    if not isinstance(value,dict) or value.get("schema")!=1 or not isinstance(value.get("records"),list) or len(value["records"])>LIMIT:
        raise ValueError("Invalid deferred recall archive.")
    seen=set()
    for row in value["records"]:
        if (not isinstance(row,dict) or set(row)!={"id","key","question","attempts","fingerprint","history","state"} or row.get("key") is None or row.get("key")!=_key(row.get("question"))
                or not isinstance(row.get("id"),str) or row["id"]!=_digest(row["key"])[:12]
                or row["id"] in seen or row.get("state") not in STATES
                or type(row.get("attempts")) is not int or not 1<=row["attempts"]<=3
                or not isinstance(row.get("fingerprint"),str) or not re.fullmatch(r"[a-f0-9]{64}",row["fingerprint"])
                or not isinstance(row.get("history"),list) or len(row["history"])>6
                or any(not isinstance(event,dict) or event.get("state") not in STATES
                       or not isinstance(event.get("at"),str) or not isinstance(event.get("reason"),str)
                       or len(event["reason"])>160 for event in row["history"])):
            raise ValueError("Invalid deferred recall record.")
        seen.add(row["id"])
    return value


def _write(application,owner,data):
    application.runtime._assert_audit_healthy()
    atomic_json_write(_path(application,owner),data)


def _event(row,state,reason):
    row["state"]=state
    row["history"]=(row["history"]+[{"state":state,"reason":reason[:160],"at":utc_now()}])[-6:]


def _gap_fingerprint(result):
    proof=result.get("reasoning",{})
    # No raw answers, model trace, proposal or document content in the store.
    refs=sorted((str(r.get("claim_id","")),str(r.get("content_hash","")),str(r.get("review_id","")))
                for r in proof.get("evidence",()) if isinstance(r,dict))
    return _digest([result.get("decision",{}).get("code",""),refs])


def observe(application,owner,question,result):
    """Record only a bounded unresolved question; return a notice on parking."""
    if not _allowed(application,owner) or not isinstance(result,dict):
        return ""
    key=_key(question)
    if not key:
        return ""
    proof=result.get("reasoning") or {}
    if not isinstance(proof,dict):
        return ""
    supported=proof.get("source")=="reviewed_reference" and proof.get("status")=="supported"
    code=result.get("decision",{}).get("code")
    if not supported and code not in GAPS:
        return ""
    if not supported and key[0]!="reviewed" and not str(result.get("text","")).startswith("I don't know that yet."):
        return ""
    try:
        with _LOCK:
            data=_records(application,owner)
            ident=_digest(key)[:12]
            row=next((r for r in data["records"] if r["id"]==ident),None)
            if supported:
                if row and row["state"] not in {"resolved_reference","addressed_teaching"}:
                    _event(row,"resolved_reference","Current reviewed support rechecked successfully.")
                    _write(application,owner,data)
                    return "\nDeferred recall "+ident+" now has current reviewed support."
                return ""
            fingerprint=_gap_fingerprint(result)
            if row is None:
                # Keep parked and ready records preferentially; never silently
                # evict an unresolved path to make room for a first observation.
                if len(data["records"])>=LIMIT:
                    expendable=next((r for r in data["records"] if r["state"] in {"observed","resolved_reference","addressed_teaching"}),None)
                    if expendable is None:
                        return ""
                    data["records"].remove(expendable)
                row={"id":ident,"key":key,"question":question,"attempts":1,"fingerprint":fingerprint,"history":[]}
                _event(row,"observed",code)
                data["records"].append(row)
                _write(application,owner,data)
                return ""
            if row["fingerprint"]!=fingerprint or row["state"] in {"resolved_reference","addressed_teaching","ready"}:
                row["fingerprint"]=fingerprint;row["attempts"]=1
                _event(row,"observed","Evidence state or outcome changed; recheck before parking.")
                _write(application,owner,data)
                return ""
            if row["attempts"]>=3:
                return ""
            row["attempts"]+=1
            if row["state"]=="observed":
                _event(row,"parked","No progress on repeated bounded checks with the same evidence gap.")
                _write(application,owner,data)
                return "\nI've parked this unresolved question as deferred recall "+ident+". I won't spin on it; relevant new evidence can reopen it."
            _write(application,owner,data)
    except (ValueError,KeyError,TypeError,OSError,PermissionError):
        return ""
    return ""


def teaching_update(application,owner,question):
    """Exact lesson alignment is a recheck cue, not factual verification."""
    if not _allowed(application,owner):
        return ""
    signature=consolidation.question_signature(question)
    demand=offline_reasoning.reviewed_demand(question)
    try:
        with _LOCK:
            data=_records(application,owner)
            matched=[r for r in data["records"] if r["state"]=="parked"
                     and (consolidation.question_signature(r["question"])==signature
                          or (demand and r["key"][0]=="reviewed" and r["key"][1:3]==list(demand[0])))]
            if not matched:
                return ""
            for row in matched:
                _event(row,"ready","Matching owner teaching added; not independently verified.")
            _write(application,owner,data)
        return "\nRelated deferred recall is ready to recheck: "+", ".join(r["id"] for r in matched[:3])+". Your teaching is not independent source proof."
    except (ValueError,KeyError,TypeError,OSError,PermissionError):
        return ""


def source_update(application,owner,statement):
    """Re-open only parked exact relations affected by a newly admitted record."""
    if not _allowed(application,owner):
        return ""
    from mochi.knowledge_reconciliation import reviewed_relation
    sig=reviewed_relation(statement)
    if sig is None:
        return ""
    try:
        with _LOCK:
            data=_records(application,owner)
            matched=[r for r in data["records"] if r["state"]=="parked"
                     and r["key"][0]=="reviewed" and r["key"][1:3]==list(sig[:2])]
            for row in matched:
                _event(row,"ready","Relevant reviewed source admitted; current support must be rechecked.")
            if matched:
                _write(application,owner,data)
        if matched:
            # At most three current exact checks, never a recursive path.
            # The source/admission itself is not verifier output.
            resolved=[]
            pending=[]
            for row in matched[:3]:
                response=offline_reasoning.reviewed_answer(application,owner,row["question"])
                if response and response["reasoning"]["status"]=="supported":
                    notice=observe(application,owner,row["question"],response)
                    if notice:
                        resolved.append(row["id"])
                else:
                    pending.append(row["id"])
            pending.extend(r["id"] for r in matched[3:])
            return ("\nDeferred recall revalidated against current reviewed sources: "+", ".join(resolved)+"." if resolved else "")+(
                "\nRelated deferred recall still needs a check: "+", ".join(pending[:3])+". Ask Recheck deferred ID." if pending else "")
    except (ValueError,KeyError,TypeError,OSError,PermissionError):
        return ""
    return ""


def handle(application,owner,text):
    """Owner-visible journal and explicit current recheck; no provider calls."""
    q=" ".join(text.strip().lower().split()).rstrip("?.!")
    matched=re.fullmatch(r"(recheck|discard) deferred ([a-f0-9]{12})",q)
    if q not in {"deferred recall","deferred history"} and not matched:
        return None
    if not _allowed(application,owner):
        return "Deferred recall requires authorized local owner access."
    try:
        application.runtime._require_operator_session(None,"knowledge.review",legacy_authorized=True)
        application.runtime._assert_audit_healthy()
        with _LOCK:
            data=_records(application,owner)
            if not matched:
                rows=data["records"] if q=="deferred history" else [r for r in data["records"] if r["state"] in {"parked","ready"}]
                lines=[f"- {r['id']} [{r['state']}; {r['attempts']} bounded check(s)] {r['question']}"
                       for r in rows[-10:]]
                if q=="deferred history":
                    lines=[]
                    for r in rows[-5:]:
                        lines.append(f"- {r['id']} [{r['state']}; {r['attempts']} bounded check(s)] {r['question']}")
                        lines.extend(f"  {event['state']}: {event['reason']}" for event in r["history"][-3:])
                return ("\n".join(lines) if lines else "No deferred questions ready or parked.")+"\nUse Recheck deferred ID, Discard deferred ID, or Deferred history. These are unresolved demands, not facts."
            row=next((r for r in data["records"] if r["id"]==matched[2]),None)
            if not row:
                return "No exact deferred recall ID. Nothing changed."
            if matched[1]=="discard":
                data["records"].remove(row);_write(application,owner,data)
                return "Deferred record discarded. No knowledge or memory facts changed."
            question=row["question"]
            # Re-evaluate exact reviewed support before using any old record.
            result=offline_reasoning.reviewed_answer(application,owner,question)
            if result and result["reasoning"]["status"]=="supported":
                _event(row,"resolved_reference","Current reviewed support rechecked successfully.")
                _write(application,owner,data)
                return result["text"]+"\nDeferred recall resolved against current reviewed references."
            if not result and (row["key"][0]!="reviewed" or not row["key"][-1]):
                from . import memory
                lesson=memory.lesson_answer(application,owner,question)
                if lesson and not lesson.startswith("I have conflicting"):
                    _event(row,"addressed_teaching","An exact owner teaching is available; not independent proof.")
                    _write(application,owner,data)
                    return "Owner teaching (not independently verified): "+lesson+"\nDeferred question addressed as a teaching."
            # An explicit recheck is one bounded attempt; no recursive loop.
            _event(row,"parked","Recheck did not establish current support.")
            row["attempts"]=min(3,row["attempts"]+1)
            if result:
                row["fingerprint"]=_gap_fingerprint(result)
            _write(application,owner,data)
            return (result["text"]+"\n" if result else "")+"Still deferred: no supported current answer. I will wait for relevant new information."
    except (ValueError,KeyError,TypeError,OSError,PermissionError):
        return "Deferred recall could not be safely checked. Nothing was promoted to knowledge."
