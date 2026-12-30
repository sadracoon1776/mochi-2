"""Independent synthetic semantic-combination probes for the motif bridge.

No training examples or live owner records; this does not establish broad
language comprehension. Optionally compare an explicitly given prior local
source file from a trusted checkout.
"""
from __future__ import annotations
import argparse
import importlib.util
import json
import random
import sys
from pathlib import Path

from mochi_model import offline_reasoning, pattern_interpretation


def cases(seed):
    rng=random.Random(seed)
    cases=[]
    for i in range(20):
        a,b,c,d=(f"{name}{rng.randint(100000,999999)}" for name in ("Amber","Birch","Cedar","Dawn"))
        tag=(f"the brass {a}",f"the oak {b}",f"the tall {c}")
        x,y,z=tag
        locs=[
            f"Given that {x} is kept inside {y}; {z} contains {y}; could you tell me where {x} is?",
            f"{x} is located within {y}; {y} is stored inside {z}; where can {x} be found?",
            f"{y} contians {x}; {z} contains {y}; whre is {x}?",
            f"{x} sits inside {y}, and then {z} contains {y}; where would I find {x}?",
        ]
        cases.append(("location",locs[i%len(locs)],f"Inside {y} in {z}"))
        comparison=[
            f"{a} weighs more than {b}; {b} weighs more than {c}; who weighs the least?",
            f"{a} stands taller than {b}; {b} stands taller than {c}; wich is the tallest?",
            f"{a} runs faster than {b}; {b} runs faster than {c}; who is the slowest?",
            f"{a} weighs less than {b}; {b} weighs less than {c}; who has the most weight?",
        ]
        cases.append(("comparison",comparison[i%len(comparison)],(c,a,c,c)[i%4]))
        relation=["opened","protected","covered","supported"][i%4]
        target=a if i%2==0 else b
        mapped=c if i%2==0 else d
        cases.append(("analogy",f"{b} is {relation} by {a}; {d} is {relation} by {c}; what plays the same role as {target} in the second relationship?",mapped))
        guards=[
            f"{a} is not stored in {b}; {c} contains {b}; where can {a} be found?",
            f"{a} is stored in {b}; {b} is stored in {a}; where can {a} be found?",
            f"{a} is stored in {b}; {d} contains {a}; where can {a} be found?",
            f"{a} weighs more than {b}; {b} weighs more than {a}; who weighs the least?",
            f"{b} is opened by {a}; {d} is protected by {c}; what corresponds to {a} in the second relationship?",
            f"{a} is kept in {b}; {c} contains {b}; where can {d} be found?",
            f"{a} may be stored in {b}; {c} contains {b}; where can {a} be found?",
            f"{a} is kept in {b}; {c} contains {b}; {a} is painted red; where can {a} be found?",
        ]
        cases.append(("guard",guards[i%len(guards)],None))
        cases.append(("guard",guards[(i+3)%len(guards)],None))
    return cases


def load_baseline(path):
    name="mochi_model._reviewed_prior_motif_baseline"
    spec=importlib.util.spec_from_file_location(name,path)
    module=importlib.util.module_from_spec(spec)
    sys.modules[name]=module
    spec.loader.exec_module(module)
    return module.solve


def run(solver,probes):
    results=[]
    for group,q,answer in probes:
        r=solver(q)
        got=r.answer if r is not None and r.status=="supported" else None
        hint=pattern_interpretation.sequence_hint(q)
        labels=(hint or {}).get("labels",[])
        group_tag={"location":"location","comparison":"comparison","analogy":"relationship"}.get(group)
        results.append({"group":group,"prompt":q,"expected":answer,"actual":got,"correct":got==answer,
                        "sequence_labels":labels,"sequence_matches":group_tag is not None and labels==[group_tag,group_tag,"question"]})
    return {"passed":sum(x["correct"] for x in results),"total":len(results),
            "groups":{g:{"passed":sum(x["correct"] for x in results if x["group"]==g),"total":sum(x["group"]==g for x in results)}
                      for g in ("location","comparison","analogy","guard")},
            "sequence_match_positive":sum(x["sequence_matches"] for x in results),"results":results}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--seed",type=int,default=71842)
    p.add_argument("--baseline-file",type=Path)
    p.add_argument("--output",type=Path,required=True)
    a=p.parse_args()
    probes=cases(a.seed)
    out={"seed":a.seed,"scope":"synthetic controlled grammar, not broad comprehension or real-world truth",
         "candidate":run(offline_reasoning.solve,probes)}
    if a.baseline_file:out["baseline"]=run(load_baseline(a.baseline_file),probes)
    a.output.write_text(json.dumps(out,indent=2)+"\n")
    for name in ("baseline","candidate"):
        if name in out:print(name,out[name]["passed"],"/",out[name]["total"],out[name]["groups"])
if __name__=="__main__":
    main()
