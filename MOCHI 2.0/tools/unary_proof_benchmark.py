"""Independent synthetic unary implication holdout; matched pinned old solver."""
import collections
import importlib.util
import json
import statistics
import subprocess
import sys
import time
import types
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from mochi_model import offline_reasoning as candidate
baseline=types.ModuleType("mochi_model._unary_baseline")
baseline.__package__="mochi_model"
sys.modules[baseline.__name__]=baseline
# Pin the prior validated static-grammar baseline, whose unary solver uses
# the same forward rules as the QoL baseline. Never compare against a moving ref.
ref="5e18d2413ead16169d8b7d29bab5f079f12991e6"
blob=subprocess.check_output(["git","-C",str(ROOT),"show",ref+":MOCHI 2.0/mochi_model/offline_reasoning.py"])
exec(compile(blob,"<baseline>","exec"),baseline.__dict__)
spec=importlib.util.spec_from_file_location("unary_deck",ROOT/"tests/test_propositional_entailment.py")
deck=importlib.util.module_from_spec(spec);spec.loader.exec_module(deck)
# Disjoint deterministic seed, not used by the unit deck or original experiment.
rows=list(deck.oracle_cases(417823,2200))
counts={};times={}
for label,module in (("baseline",baseline),("candidate",candidate)):
    timings=[]
    for _ in range(5):
        start=time.process_time_ns()
        results=[module.solve(prompt) for prompt,_ in rows]
        timings.append((time.process_time_ns()-start)/len(rows)/1000)
    counter=collections.Counter()
    for (prompt,expected),result in zip(rows,results):
        got=(result.status,result.answer) if result else None
        counter["exact" if got==expected else "incorrect"]+=1
        if got!=expected and result and result.status=="supported":counter["wrong_supported"]+=1
        if label=="candidate" and result and result.status in {"supported","contradictory"}:
            if not deck.certificate_valid(prompt,result):counter["missing_witness"]+=1
    counts[label]=dict(counter)
    times[label]=round(statistics.median(timings),3)
print(json.dumps({"baseline_ref":ref,"cases":len(rows),**counts,"cpu_us_per_query":times,
                  "scope":"synthetic unary truth tables; not whole-app or hardware performance"},indent=2))
