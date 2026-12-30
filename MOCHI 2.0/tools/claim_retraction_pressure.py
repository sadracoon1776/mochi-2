"""Seeded real-HTTP claim exchange verification with clean stores and restarts.

Synthetic evaluation only, no owner memory or model-training data.
"""
import argparse
from collections import Counter
import json
from pathlib import Path
import random
import tempfile
from tools import infinity_chess_benchmark as bench

COLORS=("orange","yellow","purple","green","black","white","blue","brown")
NOUNS=("bananas","apples","plums","lanterns","cups","pebbles","stones","plates",
       "pots","tiles","scarves","ribbons","bells","beads","buttons","vases")


def run(sizes,seed):
    rng=random.Random(seed)
    bench.CHILD=bench.CHILD.replace("server.DATA_DIR = data","server.DATA_DIR = data\nserver.REPO_ROOT = data")
    reports=[]
    for size in sizes:
        count=Counter(); rows=[]; restarted=False
        with tempfile.TemporaryDirectory(prefix="mochi-claim-pressure-") as tmp:
            host=bench.Host(Path(tmp));host.start()
            try:
                baseline=host.concepts()
                def probe(session,prompt,active=None,withdrawn=None,code=None,absent=False):
                    r=host.ask(prompt,session)
                    review=r.get("claim_review")
                    ok=bool(r.get("text")) and not r.get("http_error")
                    if active is not None:
                        ok=ok and review is not None and review.get("active_unverified")==sorted(active)
                    if withdrawn is not None:
                        ok=ok and review is not None and review.get("withdrawn")==sorted(withdrawn)
                    if code:
                        ok=ok and r.get("decision",{}).get("code")==code
                    if absent:
                        ok=ok and review is None
                    if review:
                        ok=ok and review.get("authority")=="none" and not review.get("reference_values") and review.get("reference_status")=="information_gap"
                    if "review_route" in r:
                        ok=ok and r["review_route"].get("automatic_retry") is False and r["review_route"].get("authority")=="none"
                    count["pass" if ok else "fail"]+=1
                    rows.append({"turn":len(rows)+1,"session":session,"prompt":prompt,"pass":bool(ok),"response":r})
                for i in range(size//5):
                    a,b=rng.sample(COLORS,2)
                    subject=rng.choice(NOUNS)
                    sid=f"claims-{i}"
                    probe(sid,f"{subject} are {a}.",[a],[])
                    if not restarted and len(rows)>=size//2:
                        host.restart();restarted=True
                        probe(sid,"I was lying again.",code="claim_scope_required",absent=True)
                        probe(sid,f"Review claim: {subject} are {a}.",[a],[])
                        probe(sid,f"Retract claim: {subject} are {a}.",[],[a])
                        probe(sid,f"What color are {subject}?",[],[a])
                    elif i%5==0:
                        probe(sid,f"I was lying, {subject} are actually {b}.",[b],[a])
                        probe(sid,"I was lying a second time.",[],[a,b])
                        probe(sid,f"What color are {subject}?",[],[a,b])
                        probe(sid,"I lied again.",code="claim_scope_required",absent=True)
                    elif i%5==1:
                        probe(sid+"-other","I made that up.",code="claim_scope_required",absent=True)
                        probe(sid,f"Review claim: {subject} are {a}.",[a],[])
                        probe(sid,f"Retract claim: {subject} are {a}.",[],[a])
                        probe(sid,f"What color are {subject}?",[],[a])
                    elif i%5==2:
                        probe(sid,f"{subject} are {a}.",[a],[])
                        probe(sid,f"{subject} are {b}.",[a,b],[],code="claim_context_conflict")
                        probe(sid,"I lied again.",[a],[b])
                        probe(sid,f"What color are {subject}?",[a],[b])
                    elif i%5==3:
                        probe(sid,"Hello",absent=True)
                        probe(sid,"I was wrong.",code="claim_scope_required",absent=True)
                        probe(sid,f"Retract claim: {subject} are {a}.",[],[a])
                        probe(sid,f"What color are {subject}?",[],[a])
                    else:
                        probe(sid,f"I lied, unripe {subject} are actually {b}.",code="claim_scope_required",absent=True)
                        probe(sid,f"What color are {subject}?",[a],[])
                        probe(sid,f"Retract claim: {subject} are {a}.",[],[a])
                        probe(sid,f"What color are {subject}?",[],[a])
                memory_unchanged=host.concepts()==baseline
                reports.append({"turns":size,"outcomes":dict(count),"midpoint_restart":restarted,
                     "memory_unchanged":memory_unchanged,"results":rows})
            finally:
                host.close()
        print(size,dict(count), "restart",restarted,"memory unchanged",memory_unchanged,flush=True)
    return {"seed":seed,"scope":"synthetic, exact typed claims, no independent source in these scale trials","rounds":reports}


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--rounds",nargs="+",type=int,default=[350,1000])
    p.add_argument("--seed",type=int,default=917301)
    p.add_argument("--output",type=Path,required=True)
    args=p.parse_args()
    if any(n<10 or n%5 for n in args.rounds): p.error("round lengths must be multiples of five")
    report=run(args.rounds,args.seed)
    args.output.write_text(json.dumps(report,indent=2),encoding="utf-8")
    raise SystemExit(any(r["outcomes"].get("fail") or not r["memory_unchanged"] for r in report["rounds"]))
