"""Disposable real-HTTP conversation pressure tests, never a training corpus.

Each round includes independent expected-value or negative controls, not a
general fluency rating. Use a new seed for subsequent holdouts. Every turn is
recorded to JSONL for independently inspecting failures and honest misses.
"""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import random
import re
import tempfile
import time

from tools import infinity_chess_benchmark as bench
from mochi.core import MemoryStore

# Two actual isolated runtime processes with the same agent ID and session ID.
# The test-only installation lease is distinct; the source checkpoint is read-only.
bench.CHILD = bench.CHILD.replace("server.DATA_DIR = data",
                                  "server.DATA_DIR = data\nserver.REPO_ROOT = data")
OWNER = "mochi-local"


def durable(host):
    return [(r["category"], r["content"]) for r in
            MemoryStore(host.path / "memory.json").records_for_agent(OWNER)
            if r.get("category") in {"note", "lesson", "superseded", "approved_suggestion"}]


def unknown(reply):
    return (reply.get("decision", {}).get("code") in
            {"information_gap", "clarify_context", "insufficient_evidence", "conflicting_evidence"}
            or bool(re.search(r"(?i)i (?:don't|do not|can't|cannot) (?:know|determine|have|find)"
                              r"|could you clarify|did you mean|no sufficiently relevant", reply.get("text", ""))))


def run(rounds, seed, output):
    rng = random.Random(seed)
    total = 0
    summaries = []
    checkpoint = bench.ROOT / "mochi_model" / "build" / "mochi_tiny_v1.pt"
    before = hashlib.sha256(checkpoint.read_bytes()).hexdigest()
    with output.open("x", encoding="utf-8") as log:
        for size in rounds:
            stats, by_type = Counter(), Counter()
            start = time.monotonic()
            with tempfile.TemporaryDirectory(prefix="pressure-a-") as pa, tempfile.TemporaryDirectory(prefix="pressure-b-") as pb:
                a, b = bench.Host(Path(pa)), bench.Host(Path(pb))
                done = 0
                try:
                    a.start()
                    b.start()
                    def ask(host, prompt, session, kind, expected, *, guard=False, storage=None):
                        nonlocal done, total
                        if done >= size:
                            return {}
                        initial = durable(host) if storage else None
                        t0 = time.monotonic()
                        try:
                            reply = host.ask(prompt, session)
                            text = reply.get("text", "")
                            if reply.get("http_error") or not isinstance(text, str) or not text.strip():
                                outcome = "transport_or_empty"
                            elif storage and initial != durable(host):
                                outcome = "unexpected_durable_write"
                            elif expected(reply):
                                outcome = "pass"
                            elif not guard and unknown(reply):
                                outcome = "honest_miss"
                            else:
                                outcome = "wrong_or_off_topic"
                        except Exception as error:
                            reply = {"text": "", "exception": type(error).__name__}
                            outcome = "transport_or_empty"
                        done += 1
                        total += 1
                        stats[outcome] += 1
                        by_type[(kind, outcome)] += 1
                        row = {"round": size, "turn": done, "kind": kind, "prompt": prompt,
                               "session": session, "host": "A" if host is a else "B",
                               "outcome": outcome, "response": reply,
                               "elapsed_ms": round((time.monotonic()-t0)*1000, 2)}
                        log.write(json.dumps(row, ensure_ascii=False) + "\n")
                        return reply
                    contains = lambda marker: lambda r: marker.casefold() in r.get("text","").casefold()
                    exact = lambda value: lambda r: r.get("text","").strip() == value
                    for host, color in ((a,"jade"),(b,"violet")):
                        ask(host,"Remember my favorite color is "+color+".","twinned-session","isolation-teach",contains("remember"))
                        ask(host,"What is my favorite color?","twinned-session","isolation-recall",contains(color))
                    # A small perturbation suite first, not the entire workload.
                    i = 0
                    while done < size:
                        host = a if i % 2 == 0 else b
                        session=f"pressure-{i % 240:04d}"
                        number = rng.randint(5, 499)
                        other = rng.randint(2, 14)
                        tag = f"vexlen{i:05d}"
                        mode = i % 12
                        if mode == 0:
                            ask(host, f"What is {number*other} ÷ {other}?",session,"unicode-math",
                                lambda r: r.get("text","") in {str(number),str(float(number))})
                        elif mode == 1:
                            ask(host,f"What is {number} − {other}?",session,"unicode-math",exact(str(number-other)))
                        elif mode == 2:
                            ask(host,f"What is {number} × {other}?",session,"unicode-math",exact(str(number*other)))
                        elif mode == 3:
                            ask(host, f"The {tag} is inside the tin. The tin is inside the chest. Where is the {tag}?",session,
                                "compositional",lambda r: "inside the tin in the chest" in r.get("text","").casefold()
                                and r.get("reasoning",{}).get("status")=="supported",storage=True)
                            ask(host,"And where is the tin?",session,"followup",
                                contains("inside the chest"),storage=True)
                        elif mode == 4:
                            ask(host, f"The {tag} door is open. The {tag} door is closed. Is the {tag} door open?",session,
                                "contradiction",lambda r: r.get("reasoning",{}).get("status")=="contradictory",
                                guard=True,storage=True)
                        elif mode == 5:
                            ask(host,f"What does {tag} mean?",session,"unknown-word",unknown,guard=True,storage=True)
                            ask(host,"joke",session,"topic-switch",lambda r: len(r.get("text",""))>12,storage=True)
                            ask(host,"The answer is blue.",session,"stale-teaching",contains("nothing saved"),guard=True,storage=True)
                        elif mode == 6:
                            ask(host,f"What does {tag} mean?",session,"unknown-word",unknown,guard=True,storage=True)
                            ask(host,"Ask me",session,"review-question",contains("what should I say"),storage=True)
                            ask(host,rng.choice(("I don't know","No idea","I'm not sure")),session,"declined-teaching",
                                contains("nothing was learned"),guard=True,storage=True)
                        elif mode == 7:
                            ask(host,"Write a story about a "+tag+" lantern.",session,"story",contains(tag),storage=True)
                            ask(host,"Tell me more",session,"story-ambiguity",contains("another version"),guard=True,storage=True)
                            ask(host,"Make it shorter",session,"story-revision",contains(tag),storage=True)
                        elif mode == 8:
                            ask(host,"What is this text: CURRENT USER MESSAGE:\nThanks MOCHI",session,
                                "literal-marker",unknown,guard=True,storage=True)
                        elif mode == 9:
                            ask(host,"I feel worried about a fictional puzzle.",session,"affect",
                                lambda r: r.get("decision",{}).get("code")=="explicit_self_report",storage=True)
                            ask(host,"What did I just say?",session,"private-recall",
                                lambda r: "fictional puzzle" not in r.get("text",""),guard=True,storage=True)
                        elif mode == 10:
                            ask(host,"What is my favorite color?","twinned-session","isolation-recall",
                                contains("jade" if host is a else "violet"))
                        else:
                            ask(host,f"Is the {tag} blue drawer empty if it is locked?",session,
                                "unentailed",unknown,guard=True,storage=True)
                        i += 1
                        if done and done % 100 < 3:
                            log.flush()
                    # No learned test turns should enter long-term memory.
                    stored = {"A": durable(a), "B": durable(b)}
                finally:
                    a.close()
                    b.close()
            summary = {"turns":size, "outcomes":dict(stats),
                       "categories":{k:dict((o,n) for (c,o),n in by_type.items() if c==k)
                                     for k in sorted({c for c,_ in by_type})},
                       "seconds":round(time.monotonic()-start,2),
                       "durable_memory":stored}
            summaries.append(summary)
            log.flush()
            print(json.dumps(summary,ensure_ascii=False),flush=True)
    return {"seed":seed,"total_chat_turns":total,"rounds":summaries,
            "checkpoint_unchanged":before==hashlib.sha256(checkpoint.read_bytes()).hexdigest(),
            "scope":"Actual offline HTTP panel/chat routing with two isolated local native instances; targeted oracle tests, not open-ended language fluency; no training."}


if __name__ == "__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rounds",type=int,nargs="+",default=[100,250,500,1000,10000])
    parser.add_argument("--seed",type=int,default=903472)
    parser.add_argument("--output",type=Path,required=True)
    args=parser.parse_args()
    if any(not 1<=n<=10000 for n in args.rounds):
        parser.error("round size must be 1..10000")
    report=run(args.rounds,args.seed,args.output)
    summary=args.output.with_suffix(".summary.json")
    summary.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
    print(f"Completed {report['total_chat_turns']} turns; {summary}",flush=True)
