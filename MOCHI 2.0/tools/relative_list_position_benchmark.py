"""Matched local solver benchmark against the pre-experiment pinned Git blob.

Run from any directory: python "MOCHI 2.0/tools/relative_list_position_benchmark.py"
Optional --prior-trials points to the earlier synthetic mechanics-audit JSONs.
A source-only checkout can supply --baseline-file. No durable owner data is read.
"""
import argparse, ast, collections, dataclasses, hashlib, importlib.util, json
import random, statistics, subprocess, sys, time, types
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from mochi_model import offline_reasoning as cand
parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument("--baseline-file",type=Path)
parser.add_argument("--prior-trials",type=Path)
args=parser.parse_args()
BLOB="c1f129a6eddcbdb34837374054aadc135ebd05cf"
blob=args.baseline_file.read_bytes() if args.baseline_file else subprocess.check_output(["git","-C",str(ROOT),"show",BLOB])
if hashlib.sha1(b"blob "+str(len(blob)).encode()+b"\0"+blob).hexdigest()!=BLOB:
 raise SystemExit("Baseline source does not match pinned Git blob")
base=types.ModuleType("mochi_model._relative_list_baseline")
base.__package__="mochi_model"
sys.modules[base.__name__]=base
exec(compile(blob,"<verified baseline blob>","exec"),base.__dict__)
from mochi_model.model import pathway_routing as model
spec=importlib.util.spec_from_file_location('deck',ROOT/'tests/test_relative_list_position.py')
deck=importlib.util.module_from_spec(spec);spec.loader.exec_module(deck)
def projection(r):
 return dataclasses.asdict(r) if r is not None else None
def evaluate(rows):
 out={}
 for name,mod in (('base',base),('candidate',cand)):
  count=collections.Counter()
  for q,expected,group in rows:
   result=mod.solve(q)
   supported=result is not None and result.status=='supported'
   count['correct_supported' if expected is not None and supported and result.answer==expected else 'wrong_supported' if supported else 'withheld_known' if expected is not None else 'correct_withheld']+=1
  out[name]=dict(count)
 return out
fixed=list(deck.cases())
# New, post-implementation diagnostic; no changes/tuning from its results.
fresh=[]
rng=random.Random(281103)
labels=['Élan','BLUE-7','Café','うめ','Æther','north star','stone gate','tile_3','MINT','orange leaf','quill','X4']
for i in range(64):
 items=rng.sample(labels,rng.randint(3,7))
 j=rng.randrange(1,len(items)-1)
 direction=rng.choice([-1,1])
 word='precedes' if direction==-1 else 'follows'
 prefix=rng.choice(['The ordered list is: ','The list contains ','A list has '])
 q=prefix+', '.join(items)+'. Which entry directly '+word+' '+items[j].swapcase()+'?'
 fresh.append((q,items[j+direction],'relative'))
for i in range(32):
 a,b,c=rng.sample(labels,3)
 for q in [f'The ordered list is: {a}, {b}, {a}, {c}. Which entry immediately follows {a.swapcase()}?',
           f'The ordered list is: {a}, {b}, {c}. Which entry directly follows {c}?',
           f'The ordered list is: {a}, {b}, {c}. The order is uncertain. Which entry directly follows {a}?']:
  fresh.append((q,None,'negative'))
# Compare the exact full deduction fields, not just final correctness.
regression=set(q for bank in (model.EXAMPLES,model.HOLDOUT) for qs in bank.values() for q in qs)
for name in ("test_compositional_reasoning.py","test_everyday_reasoning.py",
             "test_named_property_deduction.py","test_temporal_categorical_reasoning.py",
             "test_reasoning_progress.py","test_reviewed_chat_reasoning.py","test_document_reasoning.py"):
 p=ROOT/"tests"/name
 tree=ast.parse(p.read_text())
 regression.update(n.value for n in ast.walk(tree) if isinstance(n,ast.Constant) and isinstance(n.value,str) and '?' in n.value and 1<=len(n.value)<=2000)
if args.prior_trials:
 for p in args.prior_trials.glob('*trial_results.json'):
  j=json.loads(p.read_text())
  for k,v in j.items():
   if k.endswith('_rows'):
    regression.update(r['prompt'] for r in v)
 p=args.prior_trials/'route_comparison_results.json'
 regression.update(r['prompt'] for r in json.loads(p.read_text())['rows'])
# Additional simple permutations from old grammars with changed names.
for i in range(160):
 a,b,c=rng.sample(['Ivik','Lomu','Jev','Ranya','Pel','Vex','Cerit','Mero'],3)
 regression.add(f'{a} is taller than {b}. {b} is taller than {c}. Who is shortest?')
 regression.add(f'The {a} is in the {b}. The {b} is inside the {c}. Where is the {a}?')
 regression.add(f'A list has {a}, {b}, {c}. What is the second item?')
 regression.add(f'There are {i+1} red coins and {i+2} blue coins. How many coins?')
regression=sorted(regression)
bad=[]
for q in regression:
 a,b=projection(base.solve(q)),projection(cand.solve(q))
 if a!=b:bad.append({'q':q,'base':a,'candidate':b})
def cpu(deck):
 results={'base':[],'candidate':[]}
 for i in range(5):
  for key,mod in ([('base',base),('candidate',cand)] if i%2==0 else [('candidate',cand),('base',base)]):
   t=time.process_time_ns()
   for q in deck:mod.solve(q)
   results[key].append((time.process_time_ns()-t)/len(deck)/1e3)
 return {k:round(statistics.median(v),3) for k,v in results.items()}
result={'fixed_count':len(fixed),'fixed':evaluate(fixed),'fresh_count':len(fresh),'fresh':evaluate(fresh),'regression_count':len(regression),'regression_differences':bad,'regression_cpu_us_per_query':cpu(regression),'new_deck_cpu_us_per_query':cpu([q for q,*_ in fixed+fresh]),'scope':'Exact local solve API, synthetic grammar-conformance and generated regression/negative tests; not full conversation/adapter quality or independent blind holdout.'}
print(json.dumps(result,indent=2,ensure_ascii=False))
