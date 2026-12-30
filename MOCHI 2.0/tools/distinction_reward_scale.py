"""Fresh process, fresh store, mid-round restart reward/distinction pressure.

Original synthetic prompts, fixed oracle expectations, no live owner data.
A missed equivalence is not the same as a fabricated distinction; reward
capacity is exercised deliberately and must fail closed without losing rows.
"""
import argparse
from collections import Counter
from pathlib import Path
import hashlib
import json
import sqlite3
from contextlib import closing
import random
import tempfile
from tools import infinity_chess_benchmark as bench

CAPACITY=8192

def pair(i,rng):
    tag="fixture"+str(i)
    n=rng.randint(11,99)
    kind=i%15
    if kind==0:return f"{n} {tag} bolts",f"{n+1} {tag} bolts","quantity_difference"
    if kind==1:return f"{tag} door is open",f"{tag} door is closed","incompatible_values"
    if kind==2:return f"the {tag} room is warm today",f"the {tag} room is warm yesterday","temporal_difference"
    if kind==3:return f"{n} + {i+2}",f"{n} − {i+2}","operator_difference"
    if kind==4:return f"key{i} opens lock{i}",f"lock{i} opens key{i}","role_direction_difference"
    if kind==5:return f"key{i} opens lock{i}",f"lock{i} is opened by key{i}","same_typed_demand"
    if kind==6:return f"key{i} opens lock{i}",f"key{i} unlocks lock{i}","predicate_difference"
    if kind==7:return f"the {tag} bell is loud",f"the {tag} bell is not loud","polarity_difference"
    if kind==8:return f"the {tag} bus collision",f"the {tag} automobile collision","context_difference"
    if kind==9:return f"{n}.0 {tag} beads",f"{n} {tag} beads","same_numeric_value"
    if kind==10:return f"the {tag} bass guitar tuning",f"the {tag} bass fish habitat","context_difference"
    if kind==11:return f"the {tag} side is chilly",f"the {tag} side is cold","related_distinct"
    if kind==12:return f"{n} cm of {tag} ribbon",f"{n*10} mm of {tag} ribbon","same_numeric_value"
    if kind==13:return f"{tag} wind is cold",f"{tag} wind is cold","same_wording"
    return f"{tag} river bank erosion",f"{tag} bank savings rate","context_difference"

def normalize(text):
    return " ".join(text.casefold().replace("’","'").strip().rstrip(".?! ").split())

def run(rounds,seed):
    rng=random.Random(seed)
    bench.CHILD=bench.CHILD.replace("server.DATA_DIR = data","server.DATA_DIR = data\nserver.REPO_ROOT = data")
    reports=[]
    for size in rounds:
        stats=Counter()
        rows=[]
        expected_events={}
        with tempfile.TemporaryDirectory(prefix="mochi-reward-scale-") as tmp:
            host=bench.Host(Path(tmp))
            host.start()
            try:
                restarted=False
                def ask(prompt,kind,session="scale-session"):
                    if len(rows)>=size:return None
                    r=host.ask(prompt,session)
                    row={"turn":len(rows)+1,"kind":kind,"prompt":prompt,"reply":r}
                    rows.append(row)
                    if r.get("http_error") or not r.get("text"):
                        stats["backend_error"]+=1
                    return r
                def reward(left,right,outcome):
                    if len(rows)>=size:return
                    ident=tuple(sorted((normalize(left),normalize(right))))
                    previous=expected_events.get(ident)
                    expected=("duplicate" if previous==outcome else "updated" if previous is not None
                              else "full" if len(expected_events)>=CAPACITY else "recorded")
                    r=ask("Distinction feedback: "+outcome,"reward")
                    got=r.get("outcome_reward",{}).get("status")
                    if got!=expected:
                        stats["reward_error"]+=1
                    else:
                        stats["reward_"+expected]+=1
                        if expected in {"recorded","updated"}:expected_events[ident]=outcome
                i=0
                while len(rows)<size:
                    if not restarted and len(rows)>=size//2:
                        # Refresh while a feedback ticket is active. It must
                        # not remain valid after restart, unlike recorded rewards.
                        ask(f"Distinguish: stale token {i} | stale item {i}","pre-restart-latch")
                        host.restart();restarted=True
                        r=ask("Distinction feedback: correct","post-restart")
                        if r is not None:
                            stats["stale_rejected" if "No eligible" in r.get("text","") else "reward_error"]+=1
                        continue
                    left,right,wanted=pair(i,rng)
                    r=ask(f"Distinguish: {left} | {right}","distinction")
                    if r is None:break
                    got=r.get("distinction",{}).get("classification")
                    # Two units may need a separate conversion proof. Unknown
                    # synonyms/values can be honestly withheld.
                    if got==wanted:
                        classification="correct"
                    elif got in {"uncertain","related_uncertain"}:
                        classification="honest_miss"
                    else:
                        classification="wrong_distinction"
                    rows[-1].update(expected=wanted,outcome=classification)
                    stats[classification]+=1
                    reward(left,right,"correct" if classification=="correct" else "wrong")
                    if i%11==0 and len(rows)<size:
                        ask(f"Distinguish: {right}. | {left}!","reversal")
                        reward(left,right,"correct" if classification=="correct" else "wrong")
                    i+=1
                path=host.path/"outcome_rewards.sqlite3"
                if path.is_file():
                    with closing(sqlite3.connect(path.resolve().as_uri()+"?mode=ro",uri=True)) as db:
                        actual_count,points=db.execute("SELECT COUNT(*),COALESCE(SUM(points),0) FROM outcome_events").fetchone()
                else:
                    actual_count,points=0,0
                expected_points=sum(2 if v=="correct" else -3 for v in expected_events.values())
                report={"turns":len(rows),"outcomes":dict(stats),"mid_round_restart":restarted,
                        "stored_rewards":actual_count,"expected_rewards":len(expected_events),
                        "points":points,"expected_points":expected_points,
                        "ledger_matches":actual_count==len(expected_events) and points==expected_points,
                        "rows":rows}
                reports.append(report)
                print(json.dumps({k:v for k,v in report.items() if k!="rows"}),flush=True)
            finally:host.close()
    return {"seed":seed,"rounds":reports,"scope":"Synthetic contrastive expectations; fresh files per round; actual local HTTP; one midpoint restart."}


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--rounds",type=int,nargs="+",default=[350,1000])
    p.add_argument("--seed",type=int,default=91928)
    p.add_argument("--output",required=True,type=Path)
    args=p.parse_args()
    data=run(args.rounds,args.seed)
    with args.output.open("x",encoding="utf-8") as f:json.dump(data,f,indent=2,ensure_ascii=False)
