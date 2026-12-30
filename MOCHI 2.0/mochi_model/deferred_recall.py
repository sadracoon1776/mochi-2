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
from uuid import uuid4

from mochi import consolidation
from mochi.core import atomic_json_write, read_json, utc_now
from . import consent, offline_reasoning

STATES={"observed","parked","ready","resolved_reference","addressed_teaching"}
GAPS={"information_gap","conflicting_evidence","insufficient_evidence"}
LIMIT=40
REPORT_LIMIT=20
REPORT_HISTORY=8
REPORT_KINDS={"unknown","fictional","real"}
REPORT_STATES={"parked","owner_clarified","supported_reference","conflicting_reference","reference_missing"}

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


def _report_path(application,owner):
    return _path(application,owner).with_name("reports-"+_path(application,owner).name)


def _report_records(application,owner):
    path=_report_path(application,owner)
    if path.exists() and path.stat().st_size>128000:
        raise ValueError("Deferred report archive is too large.")
    value=read_json(path,{"schema":1,"reports":[]})
    if not isinstance(value,dict) or value.get("schema")!=1 or set(value)!={"schema","reports"}:
        raise ValueError("Invalid deferred report archive.")
    reports=value.get("reports")
    if not isinstance(reports,list) or len(reports)>REPORT_LIMIT:
        raise ValueError("Invalid deferred report archive.")
    report_ids=set()
    for row in reports:
        if (not isinstance(row,dict) or set(row)!={"id","label","initial","created_at","history","owner_classification"}
                or not isinstance(row["id"],str) or not re.fullmatch(r"[a-f0-9]{12}",row["id"])
                or row["id"] in report_ids
                or not isinstance(row["label"],str) or not 0<len(row["label"])<=80
                or not isinstance(row["initial"],str) or not 0<len(row["initial"])<=240
                or not isinstance(row["created_at"],str) or len(row["created_at"])>64
                or not isinstance(row["history"],list) or not 1<=len(row["history"])<=REPORT_HISTORY):
            raise ValueError("Invalid deferred report record.")
        owner_classification=row["owner_classification"]
        if (not isinstance(owner_classification,dict) or set(owner_classification)!={"kind","reason","at"}
                or owner_classification["kind"] not in REPORT_KINDS
                or not isinstance(owner_classification["reason"],str) or len(owner_classification["reason"])>200
                or not isinstance(owner_classification["at"],str) or len(owner_classification["at"])>64):
            raise ValueError("Invalid deferred report owner classification.")
        report_ids.add(row["id"])
        for event in row["history"]:
            if (not isinstance(event,dict) or set(event)!={"at","state","kind","reason","claims"}
                    or event["state"] not in REPORT_STATES or event["kind"] not in REPORT_KINDS
                    or not isinstance(event["reason"],str) or len(event["reason"])>200
                    or not isinstance(event["at"],str) or len(event["at"])>64
                    or not isinstance(event["claims"],list) or len(event["claims"])>32
                    or any(not isinstance(cid,str) or not 0<len(cid)<=128 for cid in event["claims"])):
                raise ValueError("Invalid deferred report history.")
    return value


def _write_reports(application,owner,data):
    application.runtime._assert_audit_healthy()
    atomic_json_write(_report_path(application,owner),data)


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
    if sig[0]=="report-kind":
        # Exact ID linkage only; no fuzzy association with another incident.
        try:
            with _LOCK:
                data=_report_records(application,owner)
                row=next((r for r in data["reports"] if r["id"]==sig[1]),None)
                return "\n"+_recheck_report(application,owner,data,row) if row else ""
        except (ValueError,KeyError,TypeError,OSError,PermissionError,AttributeError):
            return "\nDeferred report needs explicit recheck; no conclusion promoted."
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


# A report is not a claim in the verified fact store. Anonymous natural
# incident wording is narrowly recognized; other topics require explicit intake.
_ANONYMOUS_INCIDENT=re.compile(
    r"(?:(?:oh|apparently)[ ,]+)?(?:that|a|the|some) (?:kid|child|boy|girl|person) "
    r"(?:got|was) hit by (?:a|the) (?:bus|car)[.! ]*",re.I)


def _report_event(row,state,kind,reason,claims=()):
    event={"at":utc_now(),"state":state,"kind":kind,"reason":reason[:200],"claims":list(claims)}
    last=row["history"][-1] if row["history"] else None
    if last and all(last[field]==event[field] for field in ("state","kind","reason","claims")):
        return False
    # Preserve the original report in its own field; recent state transitions
    # are bounded rather than letting a recurring question grow forever.
    row["history"]=(row["history"]+[event])[-REPORT_HISTORY:]
    return True


def _report_summary(row):
    last=row["history"][-1]
    details=f"Report {row['id']} [{last['state']}; {last['kind']}]: {row['label']}. Initial unverified report: {row['initial']}."
    owner_kind=row["owner_classification"]["kind"]
    if last["state"]=="owner_clarified":
        details+=" The owner clarified: "+last["reason"]+". This is not independent verification."
    elif last["state"]=="supported_reference":
        details+=" Current reviewed reference support: "+last["kind"]+". Review is not proof of truth."
        if last["claims"]:
            details+=" Claim IDs: "+", ".join(last["claims"][:3])+"."
    elif last["state"]=="conflicting_reference":
        details+=" "+last["reason"]+" I will not choose a conclusion."
    elif last["state"]=="reference_missing":
        details+=" Previous reference support is no longer current. The conclusion is withheld."
    else:
        details+=" Missing identity/context or supporting evidence; no conclusion."
    if owner_kind!="unknown" and last["state"]!="owner_clarified":
        details+=f" Owner-reported classification: {owner_kind} (not independent verification)."
    return details


def _recheck_report(application,owner,data,row):
    from mochi.knowledge_reconciliation import reviewed_relation
    confidence=application.knowledge_confidence
    before=confidence.archive_fingerprint()
    claims=[]
    for claim in application.list_curated_knowledge():
        sig=reviewed_relation(claim["statement"])
        if sig and sig[:2]==("report-kind",row["id"]) and claim.get("lifecycle_status") not in {"retired","superseded"}:
            claims.append(claim)
    if len(claims)>32:
        raise ValueError("Too many report references for bounded review.")
    supported={}
    if claims:
        from mochi.knowledge_confidence import Justification, reason_snapshot
        scope="report:"+row["id"]
        projected=confidence.reviewed_focus(scope,tuple(c["claim_id"] for c in claims),operator_authorized=True)
        rules=[]
        for root in projected.lineage:
            sig=reviewed_relation(root.statement)
            if sig and sig[:2]==("report-kind",row["id"]):
                supported.setdefault(sig[2],[]).append(root.claim_id)
                rules.append(Justification(scope,"report-"+sig[2],(root.claim_key,)))
        # Route the exact, current reviewed roots into the existing Infinity
        # Chess support kernel; the keyword gate cannot create a premise.
        snapshot=reason_snapshot(scope,projected.premises,projected.current_revisions,tuple(rules),
                                 (("report-fictional","report-real"),),focus=("report-fictional","report-real"))
        if not snapshot.complete:
            raise ValueError("Bounded report proof did not complete.")
        supported={kind:ids for kind,ids in supported.items()
                   if snapshot.status("report-"+kind) in {"supported","conflict"}}
    if confidence.archive_fingerprint()!=before:
        raise ValueError("Report evidence changed during review.")
    last=row["history"][-1]
    owner_kind=row["owner_classification"]["kind"]
    if len(supported)>1 or (supported and owner_kind!="unknown" and owner_kind not in supported):
        reason=("Current reviewed references disagree." if len(supported)>1 else
                "Current reviewed reference conflicts with the owner's unverified classification.")
        change=_report_event(row,"conflicting_reference","unknown",reason,
                             sorted(cid for ids in supported.values() for cid in ids))
    elif supported:
        kind,ids=next(iter(supported.items()))
        change=_report_event(row,"supported_reference",kind,"Current exact reviewed claim support (not independent proof).",sorted(ids))
    elif last["state"] in {"supported_reference","conflicting_reference","reference_missing"}:
        change=_report_event(row,"reference_missing","unknown","No current exact reviewed support; previous conclusion withheld.")
    else:
        change=False
    if change:
        _write_reports(application,owner,data)
    return _report_summary(row)


def _handle_report(application,owner,text):
    text=text.strip()
    anonymous=bool(_ANONYMOUS_INCIDENT.fullmatch(text))
    park=re.fullmatch(r"park report:\s*([^=]{1,80})\s*=\s*(.{1,240})",text,re.I)
    update=re.fullmatch(r"update report ([a-f0-9]{12}):\s*(fictional|real|unknown)(?:\s+because\s+(.{1,180}))?",text,re.I)
    review=re.fullmatch(r"(recheck|show|discard) report ([a-f0-9]{12})[.!? ]*",text,re.I)
    list_command=text.casefold().rstrip(".!? ") in {"deferred reports","report history"}
    ambiguous_correction=bool(re.fullmatch(r"(?:(?:oh )?we found out what happened to that (?:boy|girl|kid|child|person),? )?"
                                           r"it was just a story(?: after all)?(?:,? and (?:nobody|no one) got hurt)?[.! ]*",text,re.I))
    if not (anonymous or park or update or review or list_command or ambiguous_correction):
        return None
    if not _allowed(application,owner):
        return "Deferred reports require authorized local owner access."
    try:
        application.runtime._require_operator_session(None,"knowledge.review",legacy_authorized=True)
        application.runtime._assert_audit_healthy()
        with _LOCK:
            data=_report_records(application,owner)
            rows=data["reports"]
            if list_command or ambiguous_correction:
                matched_ids={item["id"] for item in report_candidates(application,owner,text)} if ambiguous_correction else None
                selected=[row for row in rows if matched_ids is None or row["id"] in matched_ids]
                listing="\n".join(f"- {row['id']} [last checked: {row['history'][-1]['state']}] {row['label']}" for row in selected[-10:])
                return (("Which parked report do you mean? I won't guess that it is the same incident.\n" if ambiguous_correction else "")+
                        (listing or ("No exact candidate; use Deferred reports." if ambiguous_correction else "No deferred reports."))+
                        "\nUse Update report ID: fictional (or real/unknown) because reason; Recheck report ID checks current reviewed references. A reviewed source can be linked by an exact curated claim: Report ID is fictional / Report ID is a real incident.")
            if anonymous or park:
                if anonymous:
                    subject="person" if re.search(r"\bperson\b",text,re.I) else "child"
                    vehicle="bus" if re.search(r"\bbus\b",text,re.I) else "car"
                    label=f"unidentified {subject} vehicle incident"
                    initial=f"An unnamed {subject} was reportedly struck by a {vehicle}; context and outcome are unknown"
                else:
                    label,initial=park[1].strip(),park[2].strip()
                if not label or not initial or consent.sensitive(label+" "+initial):
                    return "Keep identifying or sensitive personal details out of parked reports. Nothing saved."
                duplicate=next((r for r in rows if r["label"].casefold()==label.casefold()
                                and r["initial"].casefold()==initial.casefold()),None)
                if duplicate:
                    if anonymous:
                        return f"A similarly worded unverified report already exists: {duplicate['id']}. I can't tell whether this is the same event. Recheck report ID, or use Park report: unique label = non-identifying details for a separate event."
                    return f"That exact labeled report already exists: {duplicate['id']}. No duplicate was saved."
                if len(rows)>=REPORT_LIMIT:
                    return "The deferred report store is full. Review or discard an exact report before adding another."
                ident=uuid4().hex[:12]
                row={"id":ident,"label":label,"initial":initial,"created_at":utc_now(),"history":[],
                     "owner_classification":{"kind":"unknown","reason":"","at":utc_now()}}
                _report_event(row,"parked","unknown","Unverified report; missing context and evidence.")
                rows.append(row)
                _write_reports(application,owner,data)
                safety=("If this is a real incident happening now and someone may need urgent help, contact local emergency services. " if anonymous else "")
                clarification=(" Is anyone known to be safe, or is the outcome still unclear?" if anonymous else "")
                return safety+f"Is this a real event or a story? What non-identifying detail or source would distinguish it?{clarification} Parked report {ident} as unverified, not a fact. I don't know who was involved or the outcome."
            ident=(update[1] if update else review[2]).casefold()
            row=next((r for r in rows if r["id"]==ident),None)
            if row is None:
                return "No exact deferred report ID. Nothing changed."
            if update:
                kind=update[2].casefold()
                reason=(update[3] or "The owner supplied a classification.").strip()
                if consent.sensitive(reason):
                    return "Keep sensitive personal details out of parked reports. Nothing changed."
                row["owner_classification"]={"kind":kind,"reason":reason,"at":utc_now()}
                _report_event(row,"owner_clarified" if kind!="unknown" else "parked",kind,reason)
                _write_reports(application,owner,data)
                # An owner correction cannot silently overrule current reviewed
                # contradictory evidence. Re-evaluate it against the ledger.
                try:
                    return _recheck_report(application,owner,data,row)
                except (ValueError,KeyError,TypeError,OSError,PermissionError,AttributeError):
                    return _report_summary(row)+" The owner update was saved, but the current source check failed. Nothing was promoted to knowledge."
            if review[1].casefold()=="discard":
                rows.remove(row)
                _write_reports(application,owner,data)
                return "Deferred report discarded. No verified knowledge or lessons changed."
            reply=_recheck_report(application,owner,data,row)
            if review[1].casefold()=="show":
                reply+="\nRecent revisions:\n"+"\n".join(f"- {event['at']}: {event['state']} ({event['kind']}) — {event['reason']}" for event in row["history"])
            return reply
    except (ValueError,KeyError,TypeError,OSError,PermissionError,AttributeError):
        return "Deferred report could not be safely saved or rechecked. Nothing was promoted to knowledge."


_KEYWORD_ALIASES={
    "kid":"child","boy":"child","girl":"child","children":"child",
    "youngster":"child","schoolchild":"child",
    # Preserve vehicle subtypes. A lorry is a truck; a bus is not a car.
    "automobile":"car","automobiles":"car","cars":"car",
    "lorry":"truck","lorries":"truck","trucks":"truck","buses":"bus","motorcoach":"bus",
    "hit":"collision","struck":"collision","crash":"collision","accident":"collision",
    "eroding":"erosion","eroded":"erosion","migratory":"migration","migrating":"migration","cranes":"crane",
    "timetable":"schedule","draught":"draft","inundated":"flood","flooded":"flood","flooding":"flood",
    "fiction":"fictional","story":"fictional","stories":"fictional",
}
_KEYWORD_STOP=set("the a an that this was is were been by to of for and or it in "
                  "unknown unidentified unnamed reportedly context outcome report incident person "
                  "what when which who where how new could would should found out after all "
                  "just really real got someone something about told i you they we "
                  "changed altered reported reportedly delayed observed allegedly damaged "
                  "happened update latest did has have had get hear heard any after still involved ".split())
_REPORT_INDEX={}


def _report_words(text):
    text=re.sub(r"\briverbanks?\b","river bank",text.casefold())
    # This established idiom is a different sense, not a river/finance bank.
    text=re.sub(r"\bbanks? of (?:fog|mist|clouds)\b","atmospheric fog",text)
    normalized={_KEYWORD_ALIASES.get(word,word) for word in re.findall(r"[a-z][a-z0-9-]{2,40}",text)
                if word not in _KEYWORD_STOP}
    # Classification and generic review words are cues to recheck, not topic
    # identity. Otherwise any unrelated fictional question wakes every story.
    return normalized-{"fictional","account","said","classification","verified","unverified"}


def _report_numbers(text):
    # Label numbers are discriminators, not evidence. Never let numbers alone
    # select a report or merge separately identified events.
    return set(re.findall(r"(?<!\w)\d{1,8}(?!\w)",text))


def report_candidates(application,owner,text):
    """Small independent wake-up gate; advisory only, no writes or model calls."""
    if not _allowed(application,owner) or not isinstance(text,str) or len(text)>800 or consent.sensitive(text):
        return []
    words=_report_words(text)
    numbers=_report_numbers(text)
    if not words:
        return []
    path=_report_path(application,owner)
    try:
        info=path.stat()
        key=str(path.resolve())
        stamp=(info.st_mtime_ns,info.st_size,info.st_ino)
        cached=_REPORT_INDEX.get(key)
        if cached is None or cached[0]!=stamp:
            with _LOCK:
                rows=_report_records(application,owner)["reports"]
                index=tuple((r["id"],r["history"][-1]["state"],_report_words(r["label"]+" "+r["initial"]),
                             _report_numbers(r["label"]),r["label"],r["initial"]) for r in rows)
            if len(_REPORT_INDEX)>=8:
                _REPORT_INDEX.pop(next(iter(_REPORT_INDEX)))
            _REPORT_INDEX[key]=(stamp,index)
        else:
            index=cached[1]
        # A generic "actually" or "story" does not identify an old event.
        # Only an explicit discovery/revision cue can admit a single topic word.
        correction=bool(re.search(r"\b(?:found out what happened|turns out|it was just a story|new evidence about|correction to)\b",text,re.I))
        vehicles={"bus","car","truck"}
        contrasted=({"guitar","drum","fish"}, {"bird","construction"}, {"marine","document"},
                    {"garden","hospital"}, {"window","letter"}, {"river","savings"})
        multi_topic=bool(re.search(r"\b(?:and|or|versus|vs|both|compare|between)\b",text,re.I))
        hits=[]
        for ident,state,known,label_numbers,label,initial in index:
            overlap=words&known
            if numbers and label_numbers and not numbers&label_numbers:
                continue
            # Related concepts are not interchangeable identities. Reject a
            # mismatching explicit subtype even if its broad class overlaps.
            asked_vehicle=words&vehicles
            saved_vehicle=known&vehicles
            if asked_vehicle and saved_vehicle and not asked_vehicle&saved_vehicle:
                continue
            if any(words&group and known&group and not (words&known&group) for group in contrasted):
                continue
            # Multiple senses in an unstructured phrase require clarification,
            # rather than pretending its shared word selects either report.
            if not multi_topic and any(len(words&group)>1 and known&group and (words&group)!=(known&group) for group in contrasted):
                continue
            # A draft can be a text or airflow. Require its distinguishing object
            # rather than activating a window report on a cold-drink draft.
            if "draft" in known and known&{"window","letter"} and not words&known&{"window","letter"}:
                continue
            if saved_vehicle and "collision" in known:
                if not (asked_vehicle or "vehicle" in words or "collision" in words or correction):
                    continue
                if "vehicle" in words and saved_vehicle:
                    overlap.add("vehicle")
            if len(overlap)>=2 or (len(overlap)==1 and correction):
                item={"id":ident,"state":state,"matched_keywords":sorted(overlap | (numbers & label_numbers)),
                      "label":label,"signal":"candidate_only","authority":"none"}
                # Equal relevance must not be decided by random UUIDs or
                # insertion order. Stable text keys are navigation only.
                hits.append(((-len(item["matched_keywords"]),label.casefold(),initial.casefold()),item))
        hits.sort(key=lambda pair:pair[0])
        count=len(hits)
        return [{**item,"total_matches":count,"additional_matches":max(0,count-3)}
                for _,item in hits[:3]]
    except (ValueError,KeyError,TypeError,OSError,PermissionError):
        return []


def handle(application,owner,text):
    """Owner-visible journal and explicit current recheck; no provider calls."""
    report=_handle_report(application,owner,text)
    if report is not None:
        return report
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
