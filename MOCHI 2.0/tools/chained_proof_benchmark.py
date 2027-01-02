"""Matched solver comparison against a pinned baseline; synthetic tests only."""
import ast
import collections
import importlib.util
import json
import random
import statistics
import subprocess
import sys
import time
import types
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from mochi_model import offline_reasoning as candidate
from mochi_model.model import pathway_routing
from intentional_proof_changes import verify_differences
baseline=types.ModuleType("mochi_model._chained_baseline")
baseline.__package__="mochi_model"
sys.modules[baseline.__name__]=baseline
blob=subprocess.check_output(["git","-C",str(ROOT),"show","b90ef2a:MOCHI 2.0/mochi_model/offline_reasoning.py"])
exec(compile(blob,"<baseline>","exec"),baseline.__dict__)
spec=importlib.util.spec_from_file_location("deck",ROOT/"tests/test_chained_proofs.py")
deck=importlib.util.module_from_spec(spec);spec.loader.exec_module(deck)
rows=[(q,(status,answer)) for q,status,answer in deck.FIXED]
rows+=list(deck.generated_logic(884392,500))+list(deck.generated_relations(381904,500))
def evaluate(mod):
    counts=collections.Counter()
    for q,expected in rows:
        result=mod.solve(q)
        observed=(result.status,result.answer) if result else None
        counts["exact" if observed==expected else "no_result" if observed is None else "incorrect"]+=1
        if observed==expected:counts["matched_"+observed[0]]+=1
        if result and result.status=="supported" and observed!=expected:counts["wrong_supported"]+=1
    return dict(counts)
regression={q for bank in (pathway_routing.EXAMPLES,pathway_routing.HOLDOUT) for qs in bank.values() for q in qs}
for p in (ROOT/"tests").glob("test_*.py"):
    if p.name in {"test_chained_proofs.py","test_propositional_entailment.py"}:continue
    tree=ast.parse(p.read_text(encoding="utf-8"))
    regression.update(n.value for n in ast.walk(tree) if isinstance(n,ast.Constant) and isinstance(n.value,str) and "?" in n.value and 1<=len(n.value)<=2000)
rng=random.Random(938412)
for i in range(500):
    a,b,c=rng.sample(["Gavit","Nira","Felo","Jex","Ulin","Weto","Vax"],3)
    regression.update((f"{a} is taller than {b}. {b} is taller than {c}. Who is shortest?",
                       f"The {a} is inside the {b}. The {b} is in the {c}. Where is the {a}?",
                       f"A list has {a}, {b}, {c}. What is the second item?",
                       f"If {a} then {b}. If {b} then {c}. {a} is true. Is {c} true?",
                       f"There are {i+1} red tokens and {i+2} blue tokens. How many tokens?"))
regression=sorted(regression)
def project(r):
    # Compare every field of the original public deduction projection.
    # The additive unary witness is independently evaluated in the new gate.
    return {name:getattr(r,name) for name in ("operation","status","answer","evidence","pattern_path")} if r else None
diff=[]
for q in regression:
    a,b=project(baseline.solve(q)),project(candidate.solve(q))
    if a!=b:diff.append({"prompt":q,"baseline":a,"candidate":b})
diff,verified_changes=verify_differences(diff)
def timing(questions):
    out={"baseline":[],"candidate":[]}
    for i in range(5):
        order=[("baseline",baseline),("candidate",candidate)]
        if i%2:order.reverse()
        for name,mod in order:
            start=time.process_time_ns()
            for q in questions:mod.solve(q)
            out[name].append((time.process_time_ns()-start)/len(questions)/1000)
    return {k:round(statistics.median(v),3) for k,v in out.items()}
print(json.dumps({"baseline":evaluate(baseline),"candidate":evaluate(candidate),"new_cases":len(rows),
                   "regression_cases":len(regression),"differences":diff,"verified_intentional_changes":verified_changes,
                   "old_cpu_us_per_query":timing(regression),"new_cpu_us_per_query":timing([q for q,_ in rows]),
                   "scope":"synthetic finite proofs, matched solver only; not general language or whole-app intelligence"}, indent=2))
