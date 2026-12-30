"""Read-only translation derivations linked to the exact reviewed source.

Comprehension proposes with the house grammar. A separate finite morphology
check verifies role/number preservation, then the core may project a derived
rendering through the existing Infinity Chess support kernel. This is internal
consistency, not an independent linguistic authority or a new source.
"""
from __future__ import annotations

from dataclasses import asdict
from functools import lru_cache
import hashlib
import json
from pathlib import Path
import re
from threading import RLock

from mochi.core import atomic_json_write, read_json
from mochi.knowledge_confidence import Justification, reason_snapshot
from . import bilingual, consent

VERSION = "house-en-la-morphology-review-v1"
LIMIT = 128
MAX_BYTES = 768 * 1024
_LOCK = RLock()


def digest(value):
    return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(",",":")).encode()).hexdigest()


@lru_cache(maxsize=1)
def rule_digest():
    # Normalized code identity binds the proposer and reviewer even if a
    # checkout converts line endings. No user text or model weights involved.
    return digest([VERSION,Path(bilingual.__file__).read_text(encoding="utf-8"),
                   Path(__file__).read_text(encoding="utf-8")])


def _semantics(text, language):
    """Independent parser over the fixed lexicon; reject ambiguity or drift."""
    if not isinstance(text,str) or not 0<len(text)<=200 or "\n" in text or "\r" in text:
        return set()
    words=bilingual.normalize(text).split()
    normalized=" ".join(words)
    for english,latin in bilingual.PHRASES.items():
        if normalized==(english if language=="en" else latin):
            return {("phrase",english)}
    if language=="en":
        match=re.fullmatch(r"the ([a-z]+) ([a-z]+) the ([a-z]+)",normalized)
        if not match: return set()
        subject,verb,obj=match.groups()
        orders=[(subject,verb,obj)]
    elif language=="la" and len(words)==3:
        orders=[(words[0],words[2],words[1]),(words[0],words[1],words[2])]
    else:
        return set()
    candidates=set()
    for subject,verb,obj in orders:
        for s in bilingual.NOUNS:
            if s.kind!="person": continue
            for sp in (False,True):
                if subject!=(s.en(sp) if language=="en" else s.la(sp)): continue
                for v in bilingual.VERBS:
                    if verb!=(v.en(sp) if language=="en" else v.la(sp)): continue
                    for o in bilingual.NOUNS:
                        if o==s or o.kind not in v.objects: continue
                        for op in (False,True):
                            if obj==(o.en(op) if language=="en" else o.la(op,True)):
                                candidates.add(("sentence",s.singular,sp,v.plural,o.singular,op))
    return candidates


def evaluate(original, direction, *, proposer=None):
    """A proposed translation must match the same unique full role signature."""
    languages={"en-la":("en","la"),"la-en":("la","en")}
    if direction not in languages:
        raise ValueError("Unsupported language direction.")
    source,target=languages[direction]
    meanings=_semantics(original,source)
    if len(meanings)!=1:
        return {"status":"ambiguous" if meanings else "unsupported","translation":None,
                "source_language":source,"target_language":target}
    answer=(proposer or bilingual.translate)(original,direction)
    if not answer:
        return {"status":"unsupported","translation":None,"source_language":source,"target_language":target}
    output=_semantics(answer,target)
    if output!=meanings or len(output)!=1:
        return {"status":"meaning_mismatch","translation":None,"source_language":source,"target_language":target}
    return {"status":"meaning_preserved","translation":answer,"source_language":source,"target_language":target,
            "semantic_signature":list(next(iter(meanings))),
            "limitations":["Bounded grammar only; no external source verifies the language equivalence.",
                           "The English definite article is an exercise convention; Latin has no definite article.",
                           "Macron-free Latin; no inference of vowel quantity or unsupported context."]}


def _path(application):
    return Path(application.runtime.registry_path).with_name("translation_provenance.json")


def _allowed(application,owner):
    return owner=="mochi-local" and application.runtime.consent_ledger is None


def _identity(record):
    return digest([record["lineage"],record["direction"],record["version"],record["rules"]])[:24]


def _load(application):
    path=_path(application)
    if path.exists() and path.stat().st_size>MAX_BYTES: raise ValueError("Translation archive exceeds bound.")
    data=read_json(path,{"schema":1,"records":[]})
    if not isinstance(data,dict) or set(data)!={"schema","records"} or type(data["schema"]) is not int or data["schema"]!=1 or not isinstance(data["records"],list) or len(data["records"])>LIMIT:
        raise ValueError("Invalid translation archive.")
    seen=set()
    for r in data["records"]:
        if not isinstance(r,dict) or set(r)!={"id","lineage","direction","version","rules","evaluation","flagged"} or not isinstance(r["lineage"],dict) or set(r["lineage"])!={"claim_id","claim_key","statement","source_url","observation_id","source_revision","content_hash","review_id","proposal_id"}:
            raise ValueError("Invalid translation record.")
        ln=r["lineage"]
        if not all(isinstance(v,str) and 0<len(v)<=512 for k,v in ln.items() if k!="source_revision") or type(ln["source_revision"]) is not int or ln["source_revision"]<1 or len(ln["statement"])>200 or not re.fullmatch(r"[a-f0-9]{64}",ln["content_hash"]):
            raise ValueError("Invalid translation lineage.")
        if (r["direction"] not in {"en-la","la-en"} or not isinstance(r["version"],str) or not 0<len(r["version"])<=80 or not isinstance(r["rules"],str)
                or not re.fullmatch(r"[a-f0-9]{64}",r["rules"]) or type(r["flagged"]) is not bool
                or r["id"]!=_identity(r) or r["id"] in seen):
            raise ValueError("Invalid translation identity.")
        e=r["evaluation"]
        if not isinstance(e,dict) or e.get("status") not in {"meaning_preserved","ambiguous","unsupported","meaning_mismatch"} or not isinstance(e.get("source_language"),str) or not isinstance(e.get("target_language"),str):
            raise ValueError("Invalid translation evaluation.")
        if r["direction"]!=e["source_language"]+"-"+e["target_language"]:
            raise ValueError("Invalid translation direction.")
        if e["status"]=="meaning_preserved":
            if (set(e)!={"status","translation","source_language","target_language","semantic_signature","limitations"}
                    or not isinstance(e["translation"],str) or not 0<len(e["translation"])<=200
                    or not isinstance(e["semantic_signature"],list) or len(e["semantic_signature"]) not in {2,6}
                    or not isinstance(e["limitations"],list) or len(e["limitations"])!=3
                    or not all(isinstance(x,str) and len(x)<=300 for x in e["limitations"])):
                raise ValueError("Invalid translation result.")
        elif set(e)!={"status","translation","source_language","target_language"} or e["translation"] is not None:
            raise ValueError("Invalid withheld transformation.")
        seen.add(r["id"])
    return data


def _save(application,data):
    application.runtime._assert_audit_healthy()
    if len(json.dumps(data,ensure_ascii=False,indent=2).encode())+1>MAX_BYTES:
        raise ValueError("Translation archive capacity reached.")
    atomic_json_write(_path(application),data)


def _decision(code,text,metadata=None):
    return {"text":text,"decision":{"code":code,"reason":text,"action":"withhold_conclusion"},
            "language_reference":{"authority":"read_only","learned":False},
            **({"translation_provenance":metadata} if metadata is not None else {})}


def _projection(application,claim_id):
    confidence=application.knowledge_confidence
    before=confidence.archive_fingerprint()
    scope="source-translation:"+claim_id
    view=confidence.reviewed_focus(scope,(claim_id,),operator_authorized=True)
    if confidence.archive_fingerprint()!=before:
        raise ValueError("Source revision changed during review.")
    return before,view


def _metadata(record,status,*,support_paths=(),steps=0):
    return {"id":record["id"],"status":status,"lineage":record["lineage"],"direction":record["direction"],
            "translator_version":record["version"],"rule_digest":record["rules"],"independent_sources_added":0,
            "support_paths":list(support_paths),"graph_steps":steps,"flagged":record["flagged"],
            "evaluation":record["evaluation"] if status in {"meaning_preserved","unsupported","ambiguous","meaning_mismatch"} else None,
            "authority":"reference_rendering_only" if status=="meaning_preserved" else "none"}


def _recheck(application,record,*,projection=None):
    before,view=projection or _projection(application,record["lineage"]["claim_id"])
    if not view.lineage or asdict(view.lineage[0])!=record["lineage"]:
        return _decision("translation_source_stale","The original reviewed claim is no longer current. This translation is withheld. Review the new source, then request a new translation.",
                         _metadata(record,"source_stale"))
    if record["version"]!=VERSION or record["rules"]!=rule_digest():
        return _decision("translation_rules_stale","The translation rules changed. Re-run translation against the current reviewed claim; the old rendering is withheld.",
                         _metadata(record,"rules_stale"))
    current=evaluate(record["lineage"]["statement"],record["direction"])
    if current!=record["evaluation"]:
        return _decision("translation_review_failed","The current language check disagrees with the recorded rendering. It is withheld pending review.",
                         _metadata(record,"review_failed"))
    if application.knowledge_confidence.archive_fingerprint()!=before:
        raise ValueError("Source state changed during translation.")
    if record["flagged"]:
        return _decision("translation_flagged","The owner flagged this rendering for review. The original source remains intact; no translated claim is used. A current check or new rule version may help.",
                         _metadata(record,"flagged"))
    if current["status"]!="meaning_preserved":
        status=current["status"]
        return _decision("translation_"+status,
            "The reviewed claim cannot be translated with a single meaning-preserving parse in our bounded grammar. No rendering was admitted. Translation review "+record["id"]+" remains available.",
            _metadata(record,status))
    # The derived node depends on the exact original root. Support paths
    # contain the original origin/revision/claim triple, never a second origin.
    root=view.lineage[0]
    derived="translation:"+digest([record["id"],current["translation"]])
    snapshot=reason_snapshot(view.scope,view.premises,view.current_revisions,
              (Justification(view.scope,derived,(root.claim_key,)),),focus=(derived,))
    if not snapshot.complete or snapshot.status(derived)!="supported" or application.knowledge_confidence.archive_fingerprint()!=before:
        raise ValueError("Translation support projection incomplete or stale.")
    paths=snapshot.support[derived]
    evidence=_metadata(record,"meaning_preserved",support_paths=paths,steps=snapshot.evaluations)
    return {"text":current["translation"]+"\nTranslation "+record["id"]+" of the reviewed statement: "+root.statement+
            "\nSource: "+root.source_url+" (revision "+str(root.source_revision)+"). Same original evidence; 0 new independent sources. Internal grammar check only, not verification of the underlying fact.",
            "language_reference":{"authority":"read_only","learned":False},"translation_provenance":evidence}


def _answer_from_translation(application,record,question):
    """A thin, exact role query with the original source as its sole root."""
    projection=_projection(application,record["lineage"]["claim_id"])
    checked=_recheck(application,record,projection=projection)
    meta=checked.get("translation_provenance",{})
    if meta.get("status")!="meaning_preserved":
        return checked
    sig=record["evaluation"]["semantic_signature"]
    if sig[0]!="sentence":
        return _decision("translation_ambiguous","This greeting has no subject–verb–object relationship to answer from.")
    _,subject,sp,verb,obj,op=sig
    s=next(n for n in bilingual.NOUNS if n.singular==subject)
    o=next(n for n in bilingual.NOUNS if n.singular==obj)
    v=next(v for v in bilingual.VERBS if v.plural==verb)
    subj="the "+s.en(sp); object_text="the "+o.en(op)
    aux="do" if sp else "does"
    q=bilingual.normalize(question)
    candidates={
      f"what {aux} {subj} {v.plural}":object_text.capitalize()+".",
      f"what {aux} {subj} do":v.en(sp).capitalize()+" "+object_text+".",
      f"{aux} {subj} {v.plural} {object_text}":"Yes, according to the reviewed statement.",
      (f"which people {v.plural} {object_text}" if sp else f"who {v.singular} {object_text}"):subj.capitalize()+"."
    }
    answer=candidates.get(q)
    if not answer:
        return _decision("translation_ambiguous","The selected translation does not establish an answer to that exact question. Ask a matching subject, object, or action question; I won't infer a missing relationship.")
    before,view=projection
    root=view.lineage[0]
    derived="translation:"+digest([record["id"],record["evaluation"]["translation"]])
    conclusion="translation-answer:"+digest([record["id"],q,answer])
    snap=reason_snapshot(view.scope,view.premises,view.current_revisions,
      (Justification(view.scope,derived,(root.claim_key,)),Justification(view.scope,conclusion,(derived,))),focus=(conclusion,))
    if not snap.complete or snap.status(conclusion)!="supported" or application.knowledge_confidence.archive_fingerprint()!=before:
        raise ValueError("Translation answer support changed during review.")
    text=answer+" According to the reviewed translated statement (not independently verified). Source: "+root.source_url+"; revision "+str(root.source_revision)+"."
    return {"text":text,"language_reference":{"authority":"read_only","learned":False},
            "translation_provenance":{**meta,"support_paths":list(snap.support[conclusion]),"graph_steps":snap.evaluations},
            "reasoning":{"source":"reviewed_translation","operation":"translated_role_retrieval","status":"supported",
                         "evidence":[asdict(root)],"explanation":text,"independent_sources_added":0}}


def handle(application,owner,prompt):
    source=re.fullmatch(r"translate (?:reviewed )?claim (claim-[0-9a-f]{12}) to (latin|english)[.! ]*",prompt.strip(),re.I)
    review=re.fullmatch(r"(review|flag|clear flag on|discard) translation ([0-9a-f]{24})[.! ]*",prompt.strip(),re.I)
    reasoning=re.fullmatch(r"reason from translation ([0-9a-f]{24}):\s*([^\r\n]{1,200})",prompt.strip(),re.I)
    simple=re.fullmatch(r"translate to (latin|english)\s*:\s*(.+)",prompt.strip(),re.I|re.S)
    listing=prompt.strip().casefold().rstrip(".!?")=="translation history"
    if not (source or review or reasoning or simple or listing):
        return None
    if not _allowed(application,owner):
        return _decision("translation_permission_required","Translation provenance requires authorized local owner access.")
    if consent.sensitive(prompt):
        return _decision("translation_permission_required","Sensitive content was not saved or translated through this provenance path.")
    if simple:
        direction="en-la" if simple[1].casefold()=="latin" else "la-en"
        e=evaluate(simple[2],direction)
        meta={"status":e["status"],"direction":direction,"original_text":simple[2] if len(simple[2])<=200 else None,"input_length":len(simple[2]),"translator_version":VERSION,
              "rule_digest":rule_digest(),"evaluation":e,"lineage":None,"independent_sources_added":0,"authority":"none","stored":False}
        if e["status"]=="meaning_preserved":
            return {"text":e["translation"]+" [Bounded in-house grammar; English uses the definite article by exercise convention. Internal meaning check only.]",
                    "language_reference":{"authority":"read_only","learned":False},"translation_provenance":meta}
        return _decision("translation_"+e["status"],"I don't have a verified translation for that wording in my bounded English/Latin grammar. I won't invent one.",meta)
    try:
        application.runtime._require_operator_session(None,"knowledge.review",legacy_authorized=True)
        application.runtime._assert_audit_healthy()
        with _LOCK:
            data=_load(application)
            if listing:
                lines=[f"- {r['id']} [{r['evaluation']['status']}; {'flagged' if r['flagged'] else 'unflagged'}] {r['lineage']['claim_id']} revision {r['lineage']['source_revision']}" for r in data["records"][-12:]]
                return {"text":"Recorded translations (historical statuses, not current proof):\n"+("\n".join(lines) if lines else "None.")+"\nReview translation ID rechecks live evidence.",
                        "language_reference":{"authority":"read_only","learned":False}}
            if reasoning:
                r=next((r for r in data["records"] if r["id"]==reasoning[1].casefold()),None)
                if r is None: return _decision("translation_missing","No matching translation ID. Nothing changed.")
                return _answer_from_translation(application,r,reasoning[2])
            if review:
                r=next((r for r in data["records"] if r["id"]==review[2].casefold()),None)
                if r is None: return _decision("translation_missing","No matching translation ID. Nothing changed.")
                cmd=review[1].casefold()
                if cmd=="discard":
                    data["records"].remove(r);_save(application,data)
                    return {"text":"Discarded that translation record only. Original reviewed knowledge is unchanged.",
                            "language_reference":{"authority":"read_only","learned":False}}
                if cmd=="flag" and not r["flagged"]:
                    r["flagged"]=True;_save(application,data)
                elif cmd=="clear flag on" and r["flagged"]:
                    r["flagged"]=False;_save(application,data)
                return _recheck(application,r)
            claim_id=source[1].casefold()
            direction="en-la" if source[2].casefold()=="latin" else "la-en"
            projection=_projection(application,claim_id)
            if not projection[1].lineage:
                return _decision("translation_source_stale","No current reviewed support for that claim. Nothing was translated or learned.")
            ln=asdict(projection[1].lineage[0])
            if len(ln["statement"])>200 or any(isinstance(v,str) and len(v)>512 for v in ln.values()) or consent.sensitive(ln["statement"]):
                return _decision("translation_unsupported","This reviewed statement exceeds the short grammar or contains sensitive content. Nothing was recorded.")
            r={"lineage":ln,"direction":direction,"version":VERSION,"rules":rule_digest(),
               "evaluation":evaluate(ln["statement"],direction),"flagged":False}
            r["id"]=_identity(r)
            existing=next((row for row in data["records"] if row["id"]==r["id"]),None)
            if existing is not None: return _recheck(application,existing,projection=projection)
            checked=_recheck(application,r,projection=projection)
            if checked["translation_provenance"]["status"] not in {"meaning_preserved","unsupported","ambiguous","meaning_mismatch"}:
                return checked
            if len(data["records"])>=LIMIT:
                return _decision("translation_budget","The translation journal is full. No existing record was discarded; review or explicitly discard an existing translation ID.")
            if application.knowledge_confidence.archive_fingerprint()!=projection[0]:
                raise ValueError("Source state changed before recording.")
            data["records"].append(r);_save(application,data)
            return checked
    except (ValueError,KeyError,TypeError,OSError,PermissionError,RecursionError):
        return _decision("translation_review_failed","The current source or translation archive could not be safely checked. I won't use a stale rendering or promote a claim.")
