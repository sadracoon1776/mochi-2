"""Matched memory ranking benchmark against the pinned pre-optimization blob.

Run from any directory: python "MOCHI 2.0/tools/semantic_rank_benchmark.py"
A source-only checkout can supply --baseline-file pointing to the exact blob.
Uses temporary synthetic records; never accesses owner memory.
"""
import argparse, hashlib, json, random, statistics, subprocess, sys, tempfile, time, types
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from mochi import consolidation as candidate
from mochi.core import MemoryStore, atomic_json_write
BLOB="0c25bef7f641d939267198b5a4e81daebf89de8f"
parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument("--baseline-file",type=Path)
args=parser.parse_args()
source=args.baseline_file.read_bytes() if args.baseline_file else subprocess.check_output(["git","-C",str(ROOT),"show",BLOB])
actual=hashlib.sha1(b"blob "+str(len(source)).encode()+b"\0"+source).hexdigest()
if actual!=BLOB:
 raise SystemExit("Baseline source does not match the pinned Git blob")
baseline=types.ModuleType("mochi._semantic_rank_baseline")
baseline.__package__="mochi"
sys.modules[baseline.__name__]=baseline
exec(compile(source,"<verified baseline blob>","exec"),baseline.__dict__)
rng=random.Random(148330)
def fixture(n):
 phrases=["I like cedar tea.","Cedar tea is something I enjoy.","I dislike mint tea.","I left my keys in the bowl at home.","I work at the library.","The notebook is on the shelf today.","My sister studies chemistry.","I do not like blue shirts.","The copper clock is not broken.","I keep my coins in the drawer.","The capital of testland is amber.","My favorite fruit is plum.","My friend said 'I work in a bakery'.","I will return to the library tomorrow.","The capital of sampleland is birch."]
 rows=[]
 for i in range(n):
  kind="superseded" if i%31==0 else "lesson" if i%9==0 else "note"
  if kind=="lesson": body=rng.choice(["Define cedar = a tree","What color is X? = blue","What color is X? = red","Define blank = "," = missing question","What is a marker?"])
  else: body=rng.choice(phrases) if i<100 else (rng.choice(phrases) if i%13==0 else f"Fixture {i}: "+rng.choice(phrases))
  rows.append({"memory_id":f"m-{i}","agent_id":"other" if i%17==0 else "owner","category":kind,"trust":"untrusted" if i%11==0 else "local","content":body,"source":"fixture","tags":[rng.choice(["home","work","life"])],"created_at":f"2026-12-31T00:{i%60:02}:00Z"})
 return rows
queries=["What do I like?","Where are my keys at home?","Where do I work?","What does my sister study?","Where is my notebook today?","today work","library","copper clock","yellow","zzzz","","What is my favorite fruit?","What colour is X?","Define cedar","What does cedar mean?","What is the capital of testland?","Where do I keep my coins?","Where do I keep my keys?","What is sampleland's capital?","workflow","which city is the capital of Sampleland?","where are my coins usually stored?","What does the word blank mean?","I don't like mint"]
def project(x):
 return [(c.concept_id,c.method,c.records,r) for c,r in x]
def run(store,rows,q,mod):
 return mod.ranked(store,"owner",q,records=rows)
summary=[]
for n in (100,500,2500):
 rows=fixture(n)
 with tempfile.TemporaryDirectory() as td:
  store=MemoryStore(Path(td)/"memory.json");atomic_json_write(store.path,rows)
  before=store.path.read_bytes()
  files_before=sorted(str(p.relative_to(td)) for p in Path(td).rglob("*") if p.is_file())
  variants=[None, [r for r in rows if "notebook" not in r["content"]], [dict(r,content="I like altered tea.") if r["memory_id"]=="m-1" else r for r in rows if r["memory_id"]!="m-2"]]
  checks=0
  for subset in variants:
   for q in queries:
    assert project(run(store,subset,q,baseline))==project(run(store,subset,q,candidate)),(n,q)
    checks+=1
  # Preloaded record list isolates actual ranking work, and measure actual store
  # reads in a second arm; shuffled AB order, 3 rounds, identical inputs.
  timing={}
  for mode,subset in (("preloaded",rows),("store_read",None)):
   values={"baseline":[],"candidate":[]}
   for _ in range(3):
    order=[("baseline",baseline),("candidate",candidate)];rng.shuffle(order)
    for name,mod in order:
     t=time.process_time_ns()
     for q in queries:run(store,subset,q,mod)
     values[name].append((time.process_time_ns()-t)/len(queries)/1e6)
   timing[mode]={k:round(statistics.median(v),4) for k,v in values.items()}
  assert before==store.path.read_bytes()
  assert files_before==sorted(str(p.relative_to(td)) for p in Path(td).rglob("*") if p.is_file())
  with patch.object(baseline,"note_signature",wraps=baseline.note_signature) as b:
   run(store,rows,"What do I like?",baseline);old_count=b.call_count
  with patch.object(candidate,"note_signature",wraps=candidate.note_signature) as c:
   run(store,rows,"What do I like?",candidate);new_count=c.call_count
  summary.append({"record_count":n,"exact_rank_checks":checks,"note_signature_calls":{"baseline":old_count,"candidate":new_count},"cpu_ms_per_query":timing,"source_unchanged":True})
  print(json.dumps(summary[-1]),flush=True)
result={"commit":"7ab4876a9122d98413a5ac022e5c25cb1f7ed8b2","source_blob":"0c25bef7f641d939267198b5a4e81daebf89de8f","queries":queries,"cases":summary,"limitations":"synthetic owner records, same-session suite, single cloud CPU, no Windows/full application or real model test"}
print(json.dumps(result,indent=2),flush=True)
