"""Reproducible MOCHI backend release checks on synthetic disposable data.

Run from any directory: python tools/lab_release_gate.py --output lab-results
This gate complements the full unit/Chromium/restricted rehabilitation suites.
No live provider, installation, owner-data access, model training, or promotion.
"""
from __future__ import annotations
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[1]


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output",type=Path,required=True)
    args=parser.parse_args()
    output=args.output.resolve()
    output.mkdir(parents=True,exist_ok=True)
    env={**os.environ,"OMP_NUM_THREADS":"1","MKL_NUM_THREADS":"1",
         "MOCHI_OFFLINE_LOCK":"1","MOCHI_BRAIN":"off","MOCHI_OLLAMA_MODEL":"",
         "PYTHONPATH":str(ROOT)+os.pathsep+os.environ.get("PYTHONPATH","")}
    def run(script,*args,log,timeout=240):
        with (output/log).open("w",encoding="utf-8") as stream:
            subprocess.run([sys.executable,str(ROOT/"tools"/script),*map(str,args)],
                           cwd=ROOT,env=env,stdout=stream,stderr=subprocess.STDOUT,
                           check=True,timeout=timeout)
    def read(name):return json.loads((output/name).read_text(encoding="utf-8"))
    def require(condition,label):
        if not condition:raise RuntimeError("Release gate failed: "+label)
    run("chained_proof_benchmark.py",log="proofs.json")
    proof=read("proofs.json")
    require(not proof["differences"],"existing deduction projections changed")
    require(proof["candidate"].get("exact")==proof["new_cases"] and not proof["candidate"].get("wrong_supported"),
            "new proof or abstention results changed")
    run("unary_proof_benchmark.py",log="unary.json")
    unary=read("unary.json")
    require(unary["candidate"].get("exact")==unary["cases"] and
            not unary["candidate"].get("wrong_supported") and
            not unary["candidate"].get("missing_witness"),
            "unary implication holdout or proof witness regressed")
    run("static_grammar_benchmark.py",log="grammar.json")
    grammar=read("grammar.json")
    require(not grammar["differences"],"fixed grammar optimization changed results")
    # Report timing, but do not use noisy hosted CPU timing as a correctness gate.
    run("fixed_conversation_scorecard.py","--output",output/"scorecard.json","--revision",
        subprocess.check_output(["git","rev-parse","HEAD"],cwd=ROOT,text=True).strip(),
        log="scorecard.log")
    score=read("scorecard.json")
    require(score["maximum"]==96 and score["graded_turns"]==48 and score["score"]>=94,
            "fixed conversation score regressed")
    run("conversation_pressure.py","--rounds","250","1000","--seed","271929",
        "--output",output/"pressure.jsonl",log="pressure.log",timeout=360)
    stress=read("pressure.summary.json")
    require(stress["checkpoint_unchanged"] and stress["total_chat_turns"]==1250 and
            all(row["outcomes"]=={"pass":row["turns"]} for row in stress["rounds"]),
            "local HTTP chat stress regressed")
    summary={"result":"pass","proof_cases":proof["new_cases"],"proof_regression_cases":proof["regression_cases"],
             "unary_proof_cases":unary["cases"],"grammar_cases":grammar["cases"],
             "verified_intentional_proof_changes":len(proof.get("verified_intentional_changes",[])),"solver_cpu_reduction_percent":grammar["reduction_percent"],
             "conversation_score":score["score"],"conversation_max":score["maximum"],"stress_turns":stress["total_chat_turns"],
             "scope":"Synthetic solver and actual offline HTTP chat; separate UI, OS, live model and human translation gates remain."}
    (output/"summary.json").write_text(json.dumps(summary,indent=2),encoding="utf-8")
    print(json.dumps(summary,indent=2))

if __name__=="__main__":main()
