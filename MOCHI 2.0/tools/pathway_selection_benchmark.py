"""Matched synthetic pathway selection benchmark, CPU and registry work only.
Run this same script against either candidate checkout with its MOCHI 2.0
directory as the working directory, and its app/tests on PYTHONPATH.
No production data, model, durable user record, or GPU measurement.
"""
import sys
from pathlib import Path
sys.path[:0]=[str(Path.cwd()),str(Path.cwd()/"tests")]
from test_infinity_pathways import PathwayTests
from mochi_model import infinity_pathways as p, infinity_skill_chain as c
from mochi.governance import Registry
from mochi import skills
from unittest.mock import patch
from time import process_time_ns,perf_counter_ns
import statistics,json
h=PathwayTests("test_auto_remix_and_no_write");h.setUp()
try:
 app=h.h.app
 for i in range(37):
  h.h.approve("irrelevant reverse fixture "+str(i),["reverse the order","format this list as bullet points"])
 named="Chain skills clean entries > ordered entries: Zebra, Apple, Zebra, apple"
 remix=h.prompt
 record=h.retain();h.h.command("approve review "+record["id"])
 saved="Use pathway "+record["id"]+": Zebra, Apple, Zebra, apple"
 old=Registry._read;old_support=skills.support_status; reads=[0];checks=[0]
 def read(self):reads[0]+=1;return old(self)
 def support(*a,**k):checks[0]+=1;return old_support(*a,**k)
 results=[]
 for name,fn,q in (("explicit_chain",c.execute,named),("temporary_remix",p.handle,remix),("reviewed_pathway",p.handle,saved)):
  samples=[];seconds=[];counts=[];valid=[];outs=[]
  with patch.object(Registry,"_read",read),patch.object(skills,"support_status",support):
   for _ in range(101):
    reads[0]=checks[0]=0;t=process_time_ns();w=perf_counter_ns()
    r=fn(app,"mochi-local",q)
    samples.append((process_time_ns()-t)/1e6);seconds.append((perf_counter_ns()-w)/1e6);counts.append(reads[0]);valid.append(checks[0])
    assert r["status"]=="completed",r
    outs.append(r["text"].split("\n\n")[-1])
  assert len(set(outs))==1
  results.append({"route":name,"output":outs[0],"median_cpu_ms":statistics.median(samples[1:]),"median_wall_ms":statistics.median(seconds[1:]),"registry_reads_per_call":statistics.median(counts[1:]),"support_checks_per_call":statistics.median(valid[1:])})
 assert len({x["output"] for x in results})==1
 print(json.dumps(results,indent=2))
finally:h.doCleanups()
