"""Read-only Infinity Chess execution of explicitly named, approved skills.

Use the existing DAG scheduler on an ephemeral plan and the existing skill
approval/support checks. Only pure list transformations can reroute to a
second implementation, with independent invariant checks. No persistent
plan, autonomous approvals, provider, file, network or external action.
"""
from collections import Counter
from dataclasses import dataclass
import re

from mochi.orchestration import DAGTaskOrchestrator
from . import collective, consent, text_tasks

_PREFIX=re.compile(r"(?i)^chain skills[ \t]+[^:\r\n]+:")
_REQUEST=re.compile(r"(?is)^chain skills[ \t]+([^:\r\n]{1,324}):([\s\S]*)$")
_MAX_SKILLS=4
_MAX_STEPS=16
# One alternate only for a pure operation; no retry of permissions or I/O.
_RECOVERABLE=(ValueError, TypeError, RuntimeError)


@dataclass(frozen=True)
class Skill:
    name: str
    ident: str
    version: int
    ops: tuple[str, ...]


def invocation(prompt):
    return isinstance(prompt,str) and (prompt.strip().casefold()=="chain skills" or bool(_PREFIX.match(prompt.strip())))


def _resolve(application, owner, name):
    item, ops, failure=text_tasks.resolve_approved_list_skill(application,owner,name)
    if failure:
        raise PermissionError(failure)
    return Skill(name,item["id"],item["data"]["version"],ops)


def _split(payload):
    payload=payload.strip().replace("\r\n","\n")
    if not 1<=len(payload)<=text_tasks.MAX_PAYLOAD:
        raise ValueError("Provide 1–1600 characters of literal list data.")
    delimiters=[d for d in (",",";","\n") if d in payload]
    if len(delimiters)>1:
        raise ValueError("Use only one list delimiter.")
    items=tuple(s.strip() for s in (payload.split(delimiters[0]) if delimiters else [payload]))
    if not 1<=len(items)<=text_tasks.MAX_ITEMS or any(not i or len(i)>text_tasks.MAX_ITEM for i in items):
        raise ValueError("List does not meet the existing item bounds.")
    return items


def _primary(op, items):
    # Comma join avoids reforming intermediate rendered bullets as data.
    # Initial validation guarantees literal items contain no separators.
    result=text_tasks.transform(text_tasks._COMPOSE_OPS[op]+": "+",".join(items))
    if result is None or result[0]!=op or result[2]!="completed":
        return None
    return result[1] if op in text_tasks._COMPOSE_OUTPUT else tuple(x.strip() for x in result[1].split(","))


def _alternate(op, items):
    # Alternative operates on already bounded typed items; no reparse,
    # no authority changes, no side effects.
    if op=="unique":
        return tuple(dict.fromkeys(items))
    if op=="reverse":
        return items[::-1]
    if op in {"alphabetical","alphabetical_desc"}:
        return tuple(sorted(items,key=str.casefold,reverse=op=="alphabetical_desc"))
    if op=="bullets":
        return "\n".join("- "+x for x in items)
    if op=="numbered":
        return "\n".join(str(i)+". "+x for i,x in enumerate(items,1))
    if op=="commas":
        return ", ".join(items)
    raise ValueError("Unknown allowed operation.")


def _verified(op, items, candidate):
    """Check the output against operation-specific, independent invariants."""
    if op in text_tasks._COMPOSE_OUTPUT:
        if not isinstance(candidate,str) or len(candidate)>text_tasks.MAX_PAYLOAD+text_tasks.MAX_ITEMS*5:
            return False
        if op=="commas":
            return tuple(candidate.split(", "))==items
        lines=candidate.split("\n")
        if len(lines)!=len(items):
            return False
        return all(line==("- " if op=="bullets" else f"{i}. ")+item
                   for i,(line,item) in enumerate(zip(lines,items),1))
    if (not isinstance(candidate,tuple) or not 1<=len(candidate)<=text_tasks.MAX_ITEMS
            or any(not isinstance(x,str) or len(x)>text_tasks.MAX_ITEM for x in candidate)):
        return False
    if op=="unique":
        return (len(candidate)==len(set(items)) and set(candidate)==set(items)
                and all(items.index(a)<items.index(b) for a,b in zip(candidate,candidate[1:])))
    if Counter(candidate)!=Counter(items):
        return False
    if op=="reverse":
        return all(x==y for x,y in zip(candidate,reversed(items)))
    if op not in {"alphabetical","alphabetical_desc"}:
        return False
    keys=[x.casefold() for x in candidate]
    ordered=all((a>=b if op=="alphabetical_desc" else a<=b) for a,b in zip(keys,keys[1:]))
    # Case-insensitive ties must preserve their original relative spelling.
    return ordered and all([x for x in candidate if x.casefold()==key]==
                           [x for x in items if x.casefold()==key] for key in set(keys))


def _step(op, items):
    attempts=[]
    for route,handler in (("existing transform",_primary),("typed alternate",_alternate)):
        try:
            result=handler(op,items)
            if _verified(op,items,result):
                attempts.append({"route":route,"status":"verified"})
                return result,route,attempts
            attempts.append({"route":route,"status":"verification_rejected"})
        except _RECOVERABLE:
            attempts.append({"route":route,"status":"execution_failed"})
    return None,None,attempts


def _plan(procedures):
    rows=[]
    for skill_index,skill in enumerate(procedures):
        for op in skill.ops:
            ident=f"step-{len(rows)+1}"
            rows.append({"step_id":ident,"status":"pending","depends_on":[rows[-1]["step_id"]] if rows else [],
                         "operation":op,"skill":skill_index})
    if not 1<=len(rows)<=_MAX_STEPS:
        raise ValueError("Step budget exceeded.")
    return {"status":"active","dependency_controlled":True,"steps":rows}


def execute(application, owner, prompt, *, expected_procedures=None):
    """Return a private current-turn execution receipt; never persist it."""
    if not invocation(prompt):
        return None
    receipt=[]
    def reject(reason, blocked=None):
        result={"text":reason+f" {len(receipt)} completed steps preserved for this turn; no final result published.",
                "status":"blocked","steps":len(receipt),"trace":receipt.copy()}
        if blocked is not None:
            result["blocked"]=blocked
        return result
    if not collective.local_owner(application,owner):
        return reject("Approved local skill chains require owner access.")
    found=_REQUEST.fullmatch(prompt.strip())
    if not found:
        return reject("Use Chain skills FIRST > SECOND: comma-separated items.")
    names,payload=found.groups()
    names=tuple(n.strip() for n in names.split(">"))
    if not 2<=len(names)<=_MAX_SKILLS or any(not 1<=len(n)<=80 for n in names):
        return reject("Choose two to four exact approved skill names.")
    if any(consent.sensitive(v) or consent.protected_memory_text(v) for v in (*names,payload)):
        return reject("Protected or sensitive input was withheld.")
    # Resolve all authorized skills before executing any operation. A skill
    # can be reused only if its exact version and support still hold.
    try:
        items=_split(payload)
        procedures=tuple(_resolve(application,owner,name) for name in names)
        if expected_procedures is not None and procedures!=expected_procedures:
            return reject("The selected approved skill versions changed before execution.")
        plan=_plan(procedures)
        rendered=None
        for _ in range(len(plan["steps"])):
            ready=DAGTaskOrchestrator.schedule(plan)["ready"]
            if len(ready)!=1:
                return reject("Dependency state is not uniquely runnable.")
            row=next(s for s in plan["steps"] if s["step_id"]==ready[0])
            skill=procedures[row["skill"]]
            if _resolve(application,owner,skill.name)!=skill:
                return reject("An approved skill changed during the task.")
            row["status"]="in_progress"
            op=row["operation"]
            result,route,attempts=_step(op,items)
            if route is None:
                row["status"]="blocked"
                return reject("The "+op+" operation could not be verified after two routes.",
                              {"step":row["step_id"],"operation":op,"attempts":attempts})
            row["status"]="completed"
            if op in text_tasks._COMPOSE_OUTPUT:
                rendered=result
            else:
                items=result
            receipt.append({"step":row["step_id"],"operation":op,"route":route,
                            "verified":True,"skill_version":skill.version,"attempts":attempts})
        if any(_resolve(application,owner,s.name)!=s for s in procedures):
            return reject("An approved skill changed before publication.")
        if not all(s["status"]=="completed" for s in plan["steps"]) or rendered is None:
            return reject("The plan is incomplete.")
        recovered=sum(r["route"]=="typed alternate" for r in receipt)
        return {"text":f"Infinity Chess: {len(receipt)} verified steps, {recovered} recovered.\n\n{rendered}",
                "status":"completed","steps":len(receipt),"recovered":recovered,"trace":receipt}
    except PermissionError:
        return reject("A required skill is unavailable, unapproved or has lost verified support.")
    except (KeyError,ValueError,TypeError,OSError):
        return reject("The approved chain or its literal list could not be safely verified.")
