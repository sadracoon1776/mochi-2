"""Inert reviewed pathway records: abstract effects, not executable code."""
import hashlib
import json
from .governance import Registry

TRANSFORMS=frozenset({"unique","alphabetical","alphabetical_desc","reverse"})
OUTPUTS=frozenset({"bullets","numbered","commas"})
SCHEMA="mochi-pathway-list-v1"
CHECKS="list-invariants-v1"
CASE_COUNT=4


def goal_valid(ops):
    return (isinstance(ops,(tuple,list)) and 3<=len(ops)<=7
            and all(isinstance(op,str) and op in TRANSFORMS for op in ops[:-1])
            and isinstance(ops[-1],str) and ops[-1] in OUTPUTS)


def data_for(ops):
    if not goal_valid(ops):
        raise ValueError("Invalid abstract list pathway.")
    return {"schema":SCHEMA,"name":"List route: "+", ".join(ops),
            "goal_effects":list(ops),"verification":CHECKS,"synthetic_cases":CASE_COUNT}


def valid_record(item):
    if not isinstance(item,dict) or item.get("kind")!="pathway":
        return False
    data=item.get("data")
    if not isinstance(data,dict) or not goal_valid(data.get("goal_effects")) or data!=data_for(data["goal_effects"]):
        return False
    fingerprint=hashlib.sha256(json.dumps(["pathway",[SCHEMA,data["goal_effects"]]],sort_keys=True).encode()).hexdigest()
    return item.get("fingerprint")==fingerprint


def propose_verified(store,owner,ops):
    """Host calls only after verification; no input, source skill IDs or code."""
    data=data_for(ops)
    return Registry(store).propose(owner,"pathway",data,by="owner",
        why="Explicit owner request after four passing bounded synthetic checks; strategy only, no permissions.",
        key=[SCHEMA,list(ops)])
