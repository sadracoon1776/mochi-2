"""Disposable HTTP memory-write fault injection; never reads real owner data.

Run with the prepared local Python environment. All records are synthetic and
each round reopens the same isolated store with a different runtime.
"""
import argparse, json, random, sys, tempfile, threading
from pathlib import Path
from http.server import HTTPServer
from urllib.request import Request,build_opener,ProxyHandler
from urllib.error import HTTPError
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from mochi import core
from mochi.application import MochiApplication
from mochi_model import interface,server
from run import build_runtime
class Echo:
    def generate(self,**kw): return "fixture"
parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument("--rounds",type=int,nargs="+",default=[350,1000])
parser.add_argument("--seed",type=int,default=20261230)
parser.add_argument("--output",type=Path,required=True)
args=parser.parse_args()
if not 1<=len(args.rounds)<=10 or any(not 1<=count<=10000 for count in args.rounds):
    parser.error("Use 1–10 rounds of 1–10,000 cases.")
if args.output.exists():
    parser.error("Choose a new output path.")
rng=random.Random(args.seed)
summary={"seed":args.seed,"rounds":[],"real_http":True,"external_network":False}
seen=set()
with tempfile.TemporaryDirectory(prefix="mochi-memory-pressure-") as td:
    root=Path(td)
    for count in args.rounds:
        app=MochiApplication(build_runtime(root))
        app.connect_agent(agent_id=server.AGENT_ID,identity={"name":"Mochi"},adapter=Echo(),consent=True,operator_authorized=True,declared_capabilities=["text_generation"])
        store=app.runtime.memory
        if not store.records_for_agent(server.AGENT_ID):
            store.remember("Persistent pressure sentinel",agent_id=server.AGENT_ID)
        assert [r["content"] for r in store.records_for_agent(server.AGENT_ID)]==["Persistent pressure sentinel"]
        handler=type("FixtureHandler",(interface.InterfaceHandler,),{"application":app})
        http=HTTPServer(("127.0.0.1",0),handler)
        thread=threading.Thread(target=http.serve_forever,daemon=True);thread.start()
        base="http://127.0.0.1:"+str(http.server_port)
        opener=build_opener(ProxyHandler({}))
        def request(text):
            body=json.dumps({"content":text,"category":"general"}).encode()
            req=Request(base+"/memory",body,{"Content-Type":"application/json"})
            try:
                with opener.open(req,timeout=5) as reply:return reply.status,json.load(reply)
            except HTTPError as reply:return reply.code,json.load(reply)
        stats={k:0 for k in ("before","after","unknown","normal")}
        try:
            for i in range(count):
                mode=rng.choice(tuple(stats))
                name=f"Fixture {count}-{i} uses a blue marker."
                real_write=core.atomic_json_write;read=store._records
                written=False
                def writer(path,value):
                    global written
                    if Path(path)==store.path and mode=="before":raise OSError("synthetic prewrite failure")
                    real_write(path,value)
                    if Path(path)==store.path:
                        written=True
                        if mode=="after":raise OSError("synthetic post-replace failure")
                def reader(path):
                    if Path(path)==store.path and mode=="unknown" and written:raise OSError("synthetic readback failure")
                    return read(path)
                with patch("mochi.core.atomic_json_write",side_effect=writer),patch.object(store,"_records",side_effect=reader):
                    status,result=request(name)
                if mode in ("before","unknown"):
                    assert status==503,(mode,result)
                    err=result["error"]; assert err["code"]=="MEMORY_WRITE_FAILED"
                    assert err["saved"] is (False if mode=="before" else None)
                    assert err["retryable"] is (mode=="before")
                    assert err["request_id"] not in seen;seen.add(err["request_id"])
                    before=[r for r in store.records_for_agent(server.AGENT_ID) if r["content"]==name]
                    if mode=="before":
                        assert not before
                        status,result=request(name);assert status==200
                    else:
                        assert len(before)==1
                else:
                    assert status==200,(mode,result)
                records=[r for r in store.records_for_agent(server.AGENT_ID) if r["content"]==name]
                assert len(records)==1,(mode,records)
                assert store.forget(records[0]["memory_id"],agent_id=server.AGENT_ID)
                stats[mode]+=1
            assert [r["content"] for r in store.records_for_agent(server.AGENT_ID)]==["Persistent pressure sentinel"]
            summary["rounds"].append({"count":count,"passes":sum(stats.values()),"cases_by_fault":stats,"persistent_sentinel":True,"fresh_runtime":True})
            print(summary["rounds"][-1],flush=True)
        finally:
            http.shutdown();http.server_close();thread.join()
args.output.write_text(json.dumps(summary,indent=2),encoding="utf-8")
