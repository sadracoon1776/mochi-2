"""Fresh real-HTTP language/lineage trials. Controlled grammar, not fluency."""
import argparse
from collections import Counter
import json
from pathlib import Path
import random
import tempfile
from tools import infinity_chess_benchmark as bench
from mochi.application import MochiApplication
from mochi_model import bilingual
from run import build_runtime


def admit(app,statement,url):
    obs=app.knowledge_ledger.ingest(source_url=url,content=statement)["observation"]
    app.review_evidence(obs["observation_id"],"accept_for_reference",reason="Synthetic review fixture",operator_authorized=True)
    prop=app.create_learning_proposal(obs["observation_id"],statement,rationale="Synthetic translation fixture",operator_authorized=True)
    app.decide_learning_proposal(prop["proposal_id"],"approve_for_manual_use",reason="Synthetic approval",operator_authorized=True)
    return app.admit_learning_proposal(prop["proposal_id"],operator_authorized=True)["claim_id"]


def run(sizes,seed):
    rng=random.Random(seed)
    bench.CHILD=bench.CHILD.replace("server.DATA_DIR = data","server.DATA_DIR = data\nserver.REPO_ROOT = data")
    corpus=list(bilingual.authored_pairs())
    out=[]
    for size in sizes:
        stats=Counter();rows=[]
        with tempfile.TemporaryDirectory(prefix="mochi-translation-pressure-") as temp:
            root=Path(temp)
            app=MochiApplication(build_runtime(root))
            cid=admit(app,"Puella librum legit.","https://fixture.example/latin")
            original=app.knowledge_confidence.archive_fingerprint()
            host=bench.Host(root)
            host.start()
            try:
                memory=host.concepts()
                def ask(prompt,kind,check):
                    r=host.ask(prompt,"translation-pressure")
                    ok=bool(r.get("text")) and not r.get("http_error") and bool(check(r))
                    stats["pass" if ok else "fail"]+=1
                    rows.append({"turn":len(rows)+1,"kind":kind,"prompt":prompt,"pass":ok,"response":r})
                    return r
                def valid(r,wanted):
                    m=r.get("translation_provenance",{})
                    return m.get("status")=="meaning_preserved" and m.get("evaluation",{}).get("translation")==wanted and m.get("independent_sources_added")==0
                initial=ask(f"Translate claim {cid} to English","source",lambda r:valid(r,"The girl reads the book."))
                mid=initial["translation_provenance"]["id"]
                def derived(r):
                    return r.get("reasoning",{}).get("source")=="reviewed_translation" and r["text"].startswith("The book.") and len(r["translation_provenance"]["support_paths"][0])==1
                ask(f"Reason from translation {mid}: What does the girl read?","source-reasoning",derived)
                restarted=False
                while len(rows)<size:
                    i=len(rows)
                    if not restarted and i>=size//2:
                        host.restart();restarted=True
                        ask(f"Review translation {mid}","restart-current",lambda r:valid(r,"The girl reads the book."))
                        continue
                    if i%15==0:
                        ask(f"Translate claim {cid} to English","source-repeat",lambda r:valid(r,"The girl reads the book.") and r["translation_provenance"]["id"]==mid)
                    elif i%15==1:
                        ask(f"Reason from translation {mid}: What does the girl read?","source-reasoning",derived)
                    elif i%15==2:
                        ask(f"Flag translation {mid}","flag",lambda r:r["translation_provenance"]["status"]=="flagged")
                    elif i%15==3:
                        ask(f"Review translation {mid}","withheld",lambda r:r["translation_provenance"]["status"]=="flagged")
                    elif i%15==4:
                        ask(f"Clear flag on translation {mid}","recheck",lambda r:valid(r,"The girl reads the book."))
                    elif i%15==5:
                        ask("Translate to Latin: The girl will read tomorrow.","unsupported",lambda r:r["translation_provenance"]["status"]=="unsupported")
                    elif i%15==6:
                        ask("Translate to English: Puella librum legunt.","number-mismatch",lambda r:r["translation_provenance"]["status"]=="unsupported")
                    else:
                        _,en,la=rng.choice(corpus)
                        if i%2:
                            prompt="Translate to Latin: "+en.capitalize()+"."
                            expected=la.capitalize()+"."
                        else:
                            words=la.split()
                            prompt="Translate to English: "+" ".join((words[0],words[2],words[1])).capitalize()+"."
                            expected=en.capitalize()+"."
                        ask(prompt,"bounded-pair",lambda r:valid(r,expected) and r["translation_provenance"]["stored"] is False)
                unchanged=host.concepts()==memory
                data=json.loads((root/"translation_provenance.json").read_text())
                sources_same=MochiApplication(build_runtime(root)).knowledge_confidence.archive_fingerprint()==original
                out.append({"turns":size,"outcomes":dict(stats),"midpoint_restart":restarted,"memory_unchanged":unchanged,
                            "source_archive_unchanged":sources_same,"distinct_transformations":len(data["records"]),"results":rows})
            finally: host.close()
        print(size,dict(stats),"restart",restarted,"memory unchanged",unchanged,"source unchanged",sources_same,flush=True)
    return {"seed":seed,"scope":"Synthetic authored grammar cases and current reviewed fixture. No general translation fluency claim.","rounds":out}


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--rounds",nargs="+",type=int,default=[350,1000])
    p.add_argument("--seed",type=int,default=926172)
    p.add_argument("--output",required=True,type=Path)
    args=p.parse_args()
    if any(x<20 for x in args.rounds):p.error("Round must include at least 20 cases")
    report=run(args.rounds,args.seed)
    args.output.write_text(json.dumps(report,indent=2,ensure_ascii=False),encoding="utf8")
    raise SystemExit(any(r["outcomes"].get("fail") or not r["memory_unchanged"] or
                not r["source_archive_unchanged"] or r["distinct_transformations"]!=1 for r in report["rounds"]))
