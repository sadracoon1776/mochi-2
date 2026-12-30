"""Offline developer reward replay and correction pressure; synthetic data only."""
import argparse
import hashlib
import json
import sqlite3
from contextlib import closing
import tempfile
from pathlib import Path
from mochi.core import MemoryStore
from tools import infinity_chess_benchmark as bench

def run():
    bench.CHILD=bench.CHILD.replace("server.DATA_DIR = data","server.DATA_DIR = data\nserver.REPO_ROOT = data")
    count=0
    outcomes={}
    def inc(k):outcomes[k]=outcomes.get(k,0)+1
    with tempfile.TemporaryDirectory() as tmp:
     h=bench.Host(Path(tmp));h.start()
     try:
      checkpoint=bench.ROOT/"mochi_model/build/mochi_tiny_v1.pt"
      before=hashlib.sha256(checkpoint.read_bytes()).hexdigest()
      def q(text,s="reward-pressure"):
       nonlocal count;count+=1;return h.ask(text,s)
      for i in range(60):
       left=f"{i+10} amber tokens"
       right=f"{i+11} amber tokens"
       assert q(f"Distinguish: {left} | {right}")["distinction"]["classification"]=="quantity_difference"
       inc(q("Distinction feedback: correct")["outcome_reward"]["status"])
       assert q(f"Distinguish: {right} | {left}")["distinction"]["classification"]=="quantity_difference"
       inc(q("Distinction feedback: correct")["outcome_reward"]["status"])
       if i%6==0:
        q(f"Distinguish: {left} | {right}")
        inc(q("Distinction feedback: wrong")["outcome_reward"]["status"])
      for i in range(12):
       p=f"The gem{i} is inside the tin. The tin is inside the chest. Where is the gem{i}?"
       r=q(p);assert r["reasoning"]["status"]=="supported"
       inc(q("Reasoning feedback: useful")["outcome_reward"]["status"])
       q(p);inc(q("Reasoning feedback: useful")["outcome_reward"]["status"])
      q("Distinguish: bus | automobile")
      h.restart()
      assert "No eligible" in q("Distinction feedback: correct")["text"]
      grouped={}
      with closing(sqlite3.connect((h.path/"outcome_rewards.sqlite3").resolve().as_uri()+"?mode=ro",uri=True)) as db:
       for route,points,events in db.execute("SELECT route,SUM(points),COUNT(*) FROM outcome_events GROUP BY route"):
        grouped[route]={"points":points,"events":events}
      assert grouped["distinction"]=={"points":70,"events":60}
      assert sum(x["events"] for x in grouped.values())==72
      assert outcomes=={"recorded":72,"duplicate":72,"updated":10}
      rows=MemoryStore(h.path/"memory.json").records_for_agent("mochi-local")
      assert not [x for x in rows if x["category"] in ("note","lesson")]
      assert before==hashlib.sha256(checkpoint.read_bytes()).hexdigest()
      report={"http_chat_turns":count,"reward_outcomes":outcomes,"reward_totals":grouped,"accidental_facts":0,
              "checkpoint_unchanged":True,"stale_reward_rejected_after_restart":True}
     finally:h.close()
    return report

if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output",type=Path,required=True)
    args=parser.parse_args()
    result=run()
    with args.output.open("x",encoding="utf-8") as file:
        json.dump(result,file,indent=2)
    print(json.dumps(result,indent=2))
