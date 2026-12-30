"""Check advisory report ranking across order, sessions, restarts and installations."""
import argparse
from pathlib import Path
import hashlib
import json
import re
import tempfile
from tools import infinity_chess_benchmark as bench

def run():
    bench.CHILD=bench.CHILD.replace("server.DATA_DIR = data","server.DATA_DIR = data\nserver.REPO_ROOT = data")
    labels=["cedar bus collision","quartz bus collision","olive car collision","marble truck collision","amber vehicle collision","indigo truck collision"]
    prompts=["What happened with the vehicle collision?","What happened to the bus after the collision?","Was the truck crash confirmed?","Did the automobile collision happen?","What happened to the cedar bus?","What about the indigo lorry crash?","Actually the child wrote a fictional poem.","Can you explain a bank savings account?"]
    results={}
    with tempfile.TemporaryDirectory() as pa,tempfile.TemporaryDirectory() as pb:
     a,b=bench.Host(Path(pa)),bench.Host(Path(pb))
     try:
      a.start();b.start()
      for tag,h in (("A",a),("B",b)):
       idmap={}
       for label in reversed(labels) if h is b else labels:
        reply=h.ask(f"Park report: {label} = A {label} was reported.","repeat-same")
        ident=re.search(r"Parked report ([a-f0-9]{12})",reply["text"])[1]
        idmap[ident]=label
       def sample(sequence,session):
        out={}
        for q in sequence:
         r=h.ask(q,session)
         out[q]=[idmap.get(x["id"],"unknown") for x in r.get("deferred_report_candidates",[])]
        return out
       path=next((h.path/"deferred_by_owner").glob("reports-*.json"));before=hashlib.sha256(path.read_bytes()).hexdigest()
       passes=[sample(prompts,"repeat-same"),sample(list(reversed(prompts)),"repeat-same"),sample(prompts,"repeat-other")]
       h.restart()
       passes.append(sample(prompts,"repeat-same"))
       results[tag]={"passes":passes,"archive_unchanged":before==hashlib.sha256(path.read_bytes()).hexdigest()}
      stable={p:all(r["passes"][0][p]==x[p] for r in results.values() for x in r["passes"]) and results["A"]["passes"][0][p]==results["B"]["passes"][0][p] for p in prompts}
     finally:a.close();b.close()
    report={"semantic_repeatability":stable,"stable":sum(stable.values()),"total":len(stable),"results":results}
    return report

if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output",type=Path,required=True)
    args=parser.parse_args()
    result=run()
    with args.output.open("x",encoding="utf-8") as out:
        json.dump(result,out,indent=2)
    print(json.dumps({k:v for k,v in result.items() if k!="results"},indent=2))
    if not all(result["semantic_repeatability"].values()):
        raise SystemExit(1)
