"""Measure fixed-regex hoisting on identical native solver calls."""
import ast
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
baseline=types.ModuleType("mochi_model._static_grammar_baseline")
baseline.__package__="mochi_model"
sys.modules[baseline.__name__]=baseline
blob=subprocess.check_output(["git","-C",str(ROOT),"show","5e18d2413ead16169d8b7d29bab5f079f12991e6:MOCHI 2.0/mochi_model/offline_reasoning.py"])
exec(compile(blob,"<baseline>","exec"),baseline.__dict__)
deck={q for bank in (pathway_routing.EXAMPLES,pathway_routing.HOLDOUT) for qs in bank.values() for q in qs}
for p in (ROOT/"tests").glob("test_*.py"):
    # New unary entailment cases intentionally improve historical results;
    # evaluated independently by unary_proof_benchmark.py in the release gate.
    if p.name=="test_propositional_entailment.py":continue
    tree=ast.parse(p.read_text(encoding="utf-8"))
    deck.update(n.value for n in ast.walk(tree) if isinstance(n,ast.Constant) and isinstance(n.value,str) and "?" in n.value and 1<=len(n.value)<=2000)
rng=random.Random(918622)
for i in range(600):
    a,b,c=rng.sample(["Jelan","Evo","Mora","Ivik","Ruv","Til","Feno"],3)
    deck.update((f"{a} is taller than {b}. {b} is taller than {c}. Who is shortest?",
                 f"{a} is older than {b}. {b} is older than {c}. Is {c} older than {a}?",
                 f"The {a} is inside the {b}. The {b} is in the {c}. Where is the {a}?",
                 f"A list has {a}, {b}, {c}. What is the third item?",
                 f"There are {i+1} blue cups and {i+3} red cups. How many cups?",
                 f"If I have {i+3} coins and remove {i+1}, how many are left?",
                 f"The {a} drawer is locked. Is it empty?",
                 f"Hello MOCHI, can you tell me about {a} and {b}?",
                 f"If {a} and {b} then {c}. {a} is true. {b} is true. Is {c} true?"))
spec=importlib.util.spec_from_file_location("proof_deck",ROOT/"tests/test_chained_proofs.py")
proof_deck=importlib.util.module_from_spec(spec);spec.loader.exec_module(proof_deck)
deck.update(q for q,_ in proof_deck.generated_logic(98721,300))
deck.update(q for q,_ in proof_deck.generated_relations(83721,300))
deck.update(["İs Ax taller than Bx?","The ordered list is: Élan, İris, 星. Which item comes immediately after Élan?",
             "Reply with only the word Café","What is the mean of 1.50 and 2.75?","x"*1999+"?"])
deck=sorted(deck)
def project(r):
    # Compare every field of the original public deduction projection.
    # The additive unary witness is independently evaluated in the new gate.
    return {name:getattr(r,name) for name in ("operation","status","answer","evidence","pattern_path")} if r else None
diff=[]
for q in deck:
    a,b=project(baseline.solve(q)),project(candidate.solve(q))
    if a!=b:diff.append({"prompt":q,"baseline":a,"candidate":b})
diff,verified_changes=verify_differences(diff)
times={"baseline":[],"candidate":[]}
for n in range(9):
    rng.shuffle(deck)
    order=[("baseline",baseline),("candidate",candidate)]
    if n%2:order.reverse()
    for name,mod in order:
        start=time.process_time_ns()
        for q in deck:mod.solve(q)
        times[name].append((time.process_time_ns()-start)/len(deck)/1000)
med={k:statistics.median(v) for k,v in times.items()}
print(json.dumps({"cases":len(deck),"differences":diff,"verified_intentional_changes":verified_changes,"cpu_us_per_query":med,
                  "sample_cpu_us":times,"reduction_percent":100*(med["baseline"]-med["candidate"])/med["baseline"],
                  "scope":"warm solver, not whole application or GPU"},indent=2))
