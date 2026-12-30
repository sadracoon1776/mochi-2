"""Disposable end-to-end contrast probe for the bounded reviewed language path.

Run from the application directory. Uses the real panel/chat HTTP handlers
with a deliberately abstaining model adapter; never training or owner data.
Compare identical prompts on two source revisions, not to an open-ended LLM.
"""
from __future__ import annotations
import argparse
from collections import Counter
import json
from pathlib import Path
import sys

ROOT=Path.cwd()
sys.path[:0]=[str(ROOT),str(ROOT/"tests")]
from test_reviewed_chat_reasoning import ReviewedChatTests


def probe():
    harness=ReviewedChatTests("test_actual_chat_rephrasing_and_no_memory_write")
    results=[]
    try:
        harness.setUp()
        refs={}
        for name,statement in (
            ("birch","The Birch door is open."),("willow","The Willow door is closed."),
            ("east","The capital of Eastreach is Riverton."),("west","Harbor City is the capital of Westreach."),
            ("fir","The Fir gate is open."),("fur","The Fur gate is closed.")):
            refs[name]=harness.admit(statement,"https://fixture.example/"+name)
        def check(prompt,expected=None,session=None):
            def retained():
                return [r for r in harness.app.runtime.memory.records_for_agent("mochi-local")
                        if r.get("category") in {"note","lesson","superseded","approved_suggestion"}]
            before=(retained(),harness.app.knowledge_confidence.archive_fingerprint())
            result=harness.ask(prompt,session or f"contrast-session-{len(results):03}")
            unchanged = before==(retained(),harness.app.knowledge_confidence.archive_fingerprint())
            proof=result.get("reasoning",{})
            recognized=proof.get("status")=="supported"
            ids={row.get("claim_id") for row in proof.get("evidence",()) if isinstance(row,dict)}
            text=result.get("text","")
            if expected:
                correct = (recognized and ids=={refs[expected]["claim_id"]}
                           and refs[expected]["statement"] in text)
                outcome=("correct_supported" if correct else "wrong_or_unsupported" if recognized else "answerable_miss")
            else:
                explicit_withholding = (any(marker in text for marker in (
                    "not a new verified conclusion", "I don't know that yet", "I don't have a reviewed reference",
                    "I have no reviewed reference", "none have current reviewed support",
                    "Which door, gate, window or valve")) or result.get("decision",{}).get("action")=="withhold_conclusion")
                outcome=("wrong_or_unsupported" if recognized else "appropriate_withholding"
                         if explicit_withholding else "ungraded_guard")
            if not unchanged:
                outcome="unexpected_knowledge_write"
            results.append({"prompt":prompt,"expected":expected or "withhold","outcome":outcome,
                            "text":text,"decision":result.get("decision",{}),"knowledge_unchanged":unchanged,
                            "reasoning_source":proof.get("source"),"proof_status":proof.get("status")})
        for query,expected in (
            ("What's the Birch door's status?","birch"),
            ("Could you tell me whether the Willow door is closed?","willow"),
            ("Is the Birch door opne?","birch"),
            ("What is the status of the Willow door?","willow"),
            ("What city is the capital of Eastreach?","east"),
            ("Could you tell me what the capital of Eastreach is?","east"),
            ("What's Eastreach's capital?","east"),
            ("What is the captial of Westreach?","west"),
            ("Is the Willow door closed?","willow"),
            ("Is the Birch door not open?","birch"),
            ("Is the Birhc door open?",None),
            ("Is the Far gate open?",None),
            ("Is the Birch door unlocked?",None),
            ("Was the Birch door open yesterday?",None),
            ("Is the Birch or Willow door open?",None),
            ("According to my sources, what is the capital of Southreach?",None),
            ("Is the Birch door open today?",None),
            ("Is it closed?",None),
            ("What about now?",None),
            ("What is the state of the Willow window?",None),
        ):
            check(query,expected)
        check("Is the Birch door open?","birch","contrast-followup")
        check("And the Willow door?","willow","contrast-followup")
        check("Is the Birch door open?","birch","contrast-revision")
        harness.app.knowledge_ledger.ingest(source_url="https://fixture.example/birch",content="Superseded pending report")
        check("What about now?",None,"contrast-revision")
        refs["birch"]=harness.admit("The Birch door is closed.","https://fixture.example/birch")
        check("Is the Birch door open?","birch","contrast-revision-2")
        check("Is it closed?","birch","contrast-revision-2")
        check("Is it closed?",None,"contrast-fresh")
        return {"cases":len(results),"outcomes":dict(Counter(x["outcome"] for x in results)),
                "adapter_calls":harness.adapter.calls,"results":results,
                "scope":"bounded reviewed reference path; abstaining model adapter; no owner data"}
    finally:
        harness.doCleanups()


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--output",required=True,type=Path)
    args=parser.parse_args()
    report=probe()
    args.output.write_text(json.dumps(report,indent=2),encoding="utf-8")
    print(json.dumps({k:v for k,v in report.items() if k!="results"},indent=2))
