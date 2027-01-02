"""Select temporary approved list paths, then optionally propose abstract memory.

No generated code or automatic persistent learning. A reviewed pathway
stores only desired effects and a synthetic verification receipt. Reuse
always chooses current approved procedures, never stored executable steps.
"""
import re
from mochi.governance import Registry
from mochi import pathways, skills
from . import collective, consent, infinity_skill_chain as chain, text_tasks

_GOAL=re.compile(r"(?is)^remix skills\s*:\s*([^|\r\n]{1,300})\|([\s\S]*)$")
_RETAIN=re.compile(r"(?i)^retain pathway\s*:\s*([^|\r\n]{1,300})$")
_USE=re.compile(r"(?is)^use pathway\s+([a-f0-9]{12})\s*:\s*([\s\S]*)$")
_RETIRE=re.compile(r"(?i)^retire pathway ([a-f0-9]{12})$")
_ALIASES={"deduplicate":"unique","alphabetize":"alphabetical","alphabetise":"alphabetical",
          "sort ascending":"alphabetical","sort descending":"alphabetical_desc",
          "reverse order":"reverse","bullets":"bullets","numbered":"numbered","commas":"commas"}
_MAX_APPROVED=64


def invocation(prompt):
    if not isinstance(prompt,str):return False
    text=prompt.strip().casefold()
    return (text in {"pathways","remix skills","retain pathway","use pathway"}
            or bool(re.match(r"^(?:remix skills|retain pathway)\s*:",text))
            or bool(re.match(r"^use pathway [^:\r\n]+:",text))
            or bool(_RETIRE.fullmatch(text)))


def _goal(text):
    pieces=tuple(x.strip() for x in text.split(";"))
    ops=tuple(_ALIASES.get(x.casefold()) or text_tasks._header_match(x) for x in pieces)
    if not pathways.goal_valid(ops):
        raise ValueError("Name 2–6 ordered list effects and one final format.")
    return ops


def _available(application,owner,goal=None):
    """One current registry snapshot. Filter irrelevant effects before
    expensive support checks; the selected chain is still independently
    re-resolved at execution and publication with the original gates.
    """
    if not collective.local_owner(application,owner):
        raise PermissionError("Owner pathway access required.")
    records=Registry(application.runtime.memory).items(owner,"skill","approved")
    if len(records)>_MAX_APPROVED:
        raise ValueError("Approved skill selection budget exceeded; use an explicit chain.")
    # Match the exact-name ambiguity rule in the existing resolver using
    # this one read. Duplicate approved normalized names are never selected.
    names={}
    for record in records:
        name=record["data"]["name"]
        if not isinstance(name,str):
            raise ValueError("Malformed approved skill name.")
        key=skills._key(name)
        names.setdefault(key,[]).append(record)
    options=[]
    for group in names.values():
        if len(group)!=1:continue
        record=group[0];name=record["data"]["name"]
        if (not 1<=len(name)<=80 or any(c in name for c in ":>\r\n")
                or consent.sensitive(name) or consent.protected_memory_text(name)):
            continue
        ops,error=text_tasks.list_skill_operations(record)
        if error:continue
        if goal is not None:
            effects=goal[:-1];piece=ops[:-1]
            # A whole skill can only consume a contiguous exact effect
            # subsequence; if it is final its output must match the goal.
            if not any(tuple(effects[i:i+len(piece)])==piece and
                       (i+len(piece)<len(effects) or ops[-1]==goal[-1])
                       for i in range(len(effects))):
                continue
        if not skills.support_status(application,owner,record)[0]:
            continue
        options.append(chain.Skill(name,record["id"],record["data"]["version"],ops))
    return tuple(sorted(options,key=lambda s:(s.name.casefold(),s.ident)))


def _choose(ops, options):
    """Bounded dynamic search by consumed effects and number of skills.
    Whole approved skills are selected, never sliced into unauthorized
    new operations. Only intermediate presentation formats are ignored.
    """
    effects=ops[:-1]
    # State (consumed effect count, number of skills) -> cheapest stable path.
    best={(0,0):()}
    for count in range(chain._MAX_SKILLS):
        for offset in range(len(effects)):
            current=best.get((offset,count))
            if current is None:continue
            for skill in options:
                piece=skill.ops[:-1]
                end=offset+len(piece)
                if not piece or tuple(effects[offset:end])!=piece:continue
                if end==len(effects) and skill.ops[-1]!=ops[-1]:continue
                candidate=current+(skill,)
                key=(end,count+1)
                old=best.get(key)
                # Equal effect count and skill count imply equal op count;
                # deterministic ordering avoids gratuitous work.
                if old is None or tuple(s.ident for s in candidate)<tuple(s.ident for s in old):
                    best[key]=candidate
    # An already adequate single approved procedure is cheaper than a remix.
    for count in range(1,chain._MAX_SKILLS+1):
        if result:=best.get((len(effects),count)):return result
    return None


def _run(application,owner,ops,payload,selected):
    if selected is None: return None
    if len(selected)==1:
        # Respect the existing single-skill path, not a needlessly duplicated
        # procedure. Bind only after exact approval is revalidated.
        item=selected[0]
        if chain._resolve(application,owner,item.name)!=item:return None
        # Preserve the original payload without inserting another separator byte.
        result=text_tasks.approved_list_skill(application,owner,"Use skill "+item.name+":"+payload)
        if (result["status"]!="completed" or result.get("skill_id")!=item.ident
                or result.get("version")!=item.version or chain._resolve(application,owner,item.name)!=item):return None
        # Verify the whole result independently of the older single handler.
        if result["text"]!=_oracle(ops,chain._split(payload)):return None
        return {"text":"Infinity Chess: one sufficient approved skill.\n\n"+result["text"],
                "status":"completed","steps":len(item.ops),"recovered":0,"trace":[]}
    command="Chain skills "+" > ".join(s.name for s in selected)+": "+payload
    result=chain.execute(application,owner,command,expected_procedures=selected)
    if result["status"]!="completed":return None
    if result["text"].partition("\n\n")[2]!=_oracle(ops,chain._split(payload)):return None
    return result


def _oracle(ops, items):
    # This checks final intent rather than the chosen skill identities.
    value=list(items)
    for op in ops[:-1]:
        if op=="unique":
            result=[]
            for x in value:
                if x not in result:result.append(x)
            value=result
        elif op=="reverse":value=list(reversed(value))
        elif op in {"alphabetical","alphabetical_desc"}:
            value=sorted(value,key=str.casefold,reverse=op=="alphabetical_desc")
    if ops[-1]=="numbered":return "\n".join(f"{i}. {x}" for i,x in enumerate(value,1))
    if ops[-1]=="bullets":return "\n".join("- "+x for x in value)
    return ", ".join(value)


def _saved(registry,owner):
    return [item for item in registry.items(owner,"pathway","approved") if pathways.valid_record(item)]


def handle(application,owner,prompt):
    if not invocation(prompt):return None
    def response(text,status="blocked",**fields):
        return {"text":text,"status":status,**fields}
    if not collective.local_owner(application,owner):return response("Pathway use requires authorized local owner access.")
    raw=prompt.strip()
    registry=Registry(application.runtime.memory)
    try:
        if raw.casefold()=="pathways":
            records=_saved(registry,owner)
            return response("\n".join(f"{i['id']}: {i['data']['name']}" for i in records) or
                            "No approved pathway memories. They retain effects, not executable skills or task data.","listed")
        if match:=_RETIRE.fullmatch(raw):
            item=next((r for r in _saved(registry,owner) if r["id"]==match[1].lower()),None)
            if not item:return response("No matching approved pathway.")
            registry.set_status(owner,item["id"],"retired",reason="Owner retired the abstract pathway.")
            return response("Pathway retired. Original skills are unchanged.","retired")
        retain=_RETAIN.fullmatch(raw)
        use=_USE.fullmatch(raw)
        remix=_GOAL.fullmatch(raw)
        if not (retain or use or remix):
            return response("Use Remix skills: deduplicate; alphabetize; numbered | list. Retain pathway: same effects. Use pathway ID: new list.")
        if use:
            record=next((r for r in _saved(registry,owner) if r["id"]==use[1].lower()),None)
            if not record:return response("No matching approved pathway.")
            ops=tuple(record["data"]["goal_effects"]);payload=use[2]
        else:
            match=retain or remix
            ops=_goal(match[1]);payload=remix[2] if remix else None
        if payload is not None:
            if consent.sensitive(payload) or consent.protected_memory_text(payload):
                return response("Protected input was withheld.")
            chain._split(payload)
        selected=_choose(ops,_available(application,owner,ops))
        if selected is None:return response("No current approved skill combination exactly matches the requested effects. Nothing ran.")
        if retain:
            # Rebuild and test the path on fresh synthetic input, never on a
            # previous user's task. No original results or mechanism stored.
            for sample in ("b, A, b, a","pear; plum; pear","solo","z\na\nZ\na"):
                if _run(application,owner,ops,sample,selected) is None:
                    return response("The proposed pathway failed verification. Nothing retained.")
            if any(chain._resolve(application,owner,s.name)!=s for s in selected):
                return response("The selected skill versions changed. Nothing retained.")
            item=pathways.propose_verified(application.runtime.memory,owner,ops)
            return response("Pathway saved as a review proposal. Say review before approval. Only abstract effects and synthetic test receipt retained." if item else
                            "That exact pathway was already proposed or reviewed. No duplicate saved.","proposed" if item else "unchanged")
        result=_run(application,owner,ops,payload,selected)
        if result is None:return response("The chosen path could not be verified. No result or pathway retained.")
        title="Reviewed pathway rebuilt" if use or any(tuple(i["data"]["goal_effects"])==ops for i in _saved(registry,owner)) else "Temporary pathway"
        return {**result,"text":title+": "+" → ".join(s.name for s in selected)+"\n"+result["text"],
                "selected":len(selected),"goal_effects":list(ops)}
    except (KeyError,ValueError,TypeError,PermissionError,OSError):
        return response("The abstract pathway or current approved skills could not be safely verified.")
