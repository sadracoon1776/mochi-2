"""Run 100 seeded, disposable, offline cases through primary chat HTTP handlers.

No owner dataset, downloaded model, live services, or checkpoint writes.
Reports every failure rather than training on evaluation examples.
"""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import random
import subprocess
import sys
import tempfile
import time
from urllib.request import Request, ProxyHandler, build_opener
from urllib.error import HTTPError
import socket

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from mochi.core import MemoryStore
from mochi import consolidation
from mochi.knowledge_confidence import ReviewedPremise, Justification, reason_snapshot

OWNER = "mochi-local"
SEED = 20261229
TOPICS = ("ceramics astronomy gardening woodworking painting hiking origami cooking "
          "weaving photography baking geology calligraphy rowing embroidery journaling "
          "birdwatching sailing knitting cycling pottery chess sculpting botany "
          "music beekeeping maps textiles fossils pottery lanterns stamps clocks").split()
OBJECTS = ("compass brush kettle lantern notebook telescope basket ruler spool key "
           "whistle compass bead carving shovel badge journal vase mirror comb").split()
PLACES = ("cabinet drawer shelf chest trunk cupboard box crate sack pouch desk room "
          "attic studio porch cellar closet bench").split()
NAMES = ("Arlen Bex Cora Dax Eira Fenn Gita Hale Iris Joss Kira Luma Mira Nilo "
         "Orin Pell Quin Rhea Sora Tavi Uma Venn Wren Xara Yori Zane").split()
CHILD = """
from pathlib import Path
import sys
from run import build_runtime
from mochi_model import server, interface
data = Path(sys.argv[1])
server.DATA_DIR = data
server.build_runtime = lambda: build_runtime(data)
def blocked(*args, **kwargs):
    raise AssertionError("Remote provider/network forbidden")
server.brain._call = blocked
server.brain._direct_cloud_call = blocked
raise SystemExit(interface.main())
"""


class Host:
    def __init__(self, path):
        self.path = path
        self.proc = None
        self.opener = build_opener(ProxyHandler({}))
        self.log = open(path / "benchmark-server.log", "ab")

    def request(self, endpoint, payload=None):
        body = None if payload is None else json.dumps(payload).encode()
        req = Request(self.base + endpoint, data=body,
                      headers={"Content-Type": "application/json"})
        try:
            with self.opener.open(req, timeout=60) as response:
                return json.load(response)
        except HTTPError as error:
            body = json.load(error)
            return {"text": body.get("error","HTTP error"), "http_error": error.code}

    def start(self):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        self.base = f"http://127.0.0.1:{port}"
        env = {k: v for k, v in os.environ.items() if not k.startswith("MOCHI_")}
        env.update(MOCHI_OFFLINE_LOCK="1", MOCHI_BRAIN="off", MOCHI_MODEL_PROVIDER="local",
                   MOCHI_NO_BROWSER="1", MOCHI_LOCAL_PORT=str(port), OMP_NUM_THREADS="2",
                   MKL_NUM_THREADS="2", ORT_DISABLE_TELEMETRY="1")
        self.proc = subprocess.Popen([sys.executable, "-u", "-c", CHILD, str(self.path)],
                                     cwd=ROOT, env=env, stdout=self.log, stderr=subprocess.STDOUT)
        for _ in range(160):
            try:
                health = self.request("/health")
                if not health["offline_locked"] or health["provider"] != "local":
                    raise RuntimeError("Offline native provider check failed")
                return
            except OSError:
                if self.proc.poll() is not None:
                    raise RuntimeError("Benchmark server exited; " + (self.path / "benchmark-server.log").read_text()[-1200:])
                time.sleep(.15)
        raise RuntimeError("Benchmark server did not start")

    def stop(self):
        if self.proc is not None:
            self.proc.terminate()
            try: self.proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.proc.kill(); self.proc.wait()
            self.proc = None

    def close(self):
        self.stop()
        self.log.close()

    def restart(self):
        self.stop()
        self.start()

    def ask(self, prompt, session):
        body = {"prompt": prompt, "session_id": "benchmark-" + str(session)}
        result = self.request("/panel", body)
        if not result.get("text"):
            result = self.request("/chat", body)
        return result

    def concepts(self):
        return consolidation.compile_owned(MemoryStore(self.path / "memory.json"), OWNER)


def has(result, text):
    return text.casefold() in result.get("text", "").casefold()


def concept_rows(host, marker):
    return [c for c in host.concepts() if any(marker.casefold() in r["content"].casefold()
                                             for r in c.records)]


def benchmark(seed=SEED):
    rng = random.Random(seed)
    results = []
    def report(group, i, checks, detail):
        row = {"group":group, "example":i+1, "passed":all(checks.values()),
               "checks":checks, "detail":detail}
        results.append(row)
        print(json.dumps(row, ensure_ascii=False), flush=True)

    def with_host(fn):
        with tempfile.TemporaryDirectory(prefix="mochi-infinity-bench-") as tmp:
            host = Host(Path(tmp))
            try:
                host.start()
                fn(host)
            finally:
                host.close()

    def reasoning(host):
        cases = []
        for i in range(20):
            a,b,c = rng.sample(NAMES,3)
            kind = i % 5
            if kind == 0:
                parts=[f"{a} is taller than {b}", f"{b} is taller than {c}"]
                q1,q2,expect,status="Who is tallest?","Who is tallest?",a,"supported"
            elif kind == 1:
                item=rng.choice(OBJECTS)
                inner,outer=rng.sample(PLACES,2)
                parts=[f"{item} is inside {inner}",f"{inner} is inside {outer}"]
                q1=q2=f"Where is {item}?";expect=f"Inside the {inner} in the {outer}";status="supported"
            elif kind == 2:
                n,m=rng.sample(range(2,90),2)
                noun=rng.choice(["buttons","apples","coins","books","cards"])
                parts=[f"There are {n} red {noun} and {m} blue {noun}"]
                q1=q2=f"How many {noun}?";expect=str(n+m);status="supported"
            elif kind == 3:
                parts=[f"{a} needs clean water and shade", f"{b} has clean water and shade", f"{c} has shade"]
                q1=f"Which location meets {a}'s requirements?";q2=f"Which option satisfies {a}'s requirements?"
                expect=b;status="supported"
            else:
                parts=[f"If {a} then {b}",f"If {b} then {c}",f"{a} is true"]
                if i % 2:
                    parts.append(f"{c} is false")
                status="contradictory" if i%2 else "supported"
                q1=q2=f"Is {c} true?";expect="premises conflict" if i%2 else "Yes."
            prompt=lambda p,q:"Analyze text: "+". ".join(p)+". || Question: "+q
            p1,p2=prompt(parts,q1),prompt(list(reversed(parts)),q2)
            first=host.ask(p1,f"reason-{i}")
            repeat=host.ask(p2,f"reason-rephrase-{i}")
            cases.append((i,p1,expect,status,first,repeat))
        host.restart()
        for i,prompt,expect,status,first,repeat in cases:
            after=host.ask(prompt,f"reason-fresh-{i}")
            def ok(r): return has(r,expect) and r.get("reasoning",{}).get("status")==status
            report("reasoning",i,{"first":ok(first),"reordered_or_rephrased":ok(repeat),
                                  "restart":ok(after)}, {"prompt":prompt,"expected":expect,
                                  "answers":[x.get("text","") for x in (first,repeat,after)]})

    def corrections(host):
        cases=[]
        for i in range(20):
            topic=f"{rng.choice(TOPICS)} project {i+101}"
            first=f"I like {topic}."
            new=f"I dislike {topic}."
            host.ask(first,f"correct-{i}")
            conflict=host.ask(new,f"correct-{i}")
            code=conflict.get("memory_conflict",{}).get("code")
            if code:
                confirmed=host.ask(f"Memory conflict {code} no",f"correct-{i}")
            else:
                confirmed={"text":"No conflict confirmation returned"}
            # Same structured correction shape in the shadow; no live-memory adapter.
            scope=f"case-{i}"
            root=lambda claim,origin,rev: ReviewedPremise(scope,claim,origin,rev,True)
            prem=(root("old","notice","1"),root("new","notice","2"),root("stable","other","1"))
            rules=(Justification(scope,"old-result",("old",)),)
            initial=reason_snapshot(scope,prem,{"notice":"1","other":"1"},rules)
            updated=reason_snapshot(scope,prem,{"notice":"2","other":"1"},rules,focus=("stable","old-result","new"))
            checks={"confirmation":bool(code) and has(confirmed,"updated"),
                    "shadow_revises":initial.status("old-result")=="supported" and
                     updated.status("old-result")=="unknown" and updated.status("stable")=="supported" and
                     updated.status("new")=="supported"}
            cases.append((i,topic,checks,conflict.get("text",""),confirmed.get("text","")))
        host.restart()
        rows=MemoryStore(host.path/"memory.json").records_for_agent(OWNER)
        for i,topic,checks,conflict,confirmed in cases:
            current=[r for r in rows if r.get("category")=="note" and topic in r.get("content","")]
            history=[r for r in rows if r.get("category")=="superseded" and topic in r.get("content","")]
            reply=host.ask(f"Recall: {topic}",f"correct-fresh-{i}")
            checks["corrected_current_after_restart"]=len(current)==1 and "dislike" in current[0]["content"]
            checks["old_preserved_as_history"]=len(history)==1 and "I like" in history[0]["content"]
            checks["recall_new_not_old"]=has(reply,f"I dislike {topic}") and not has(reply,f"I like {topic}")
            report("correction",i,checks,{"topic":topic,"conflict":conflict,"confirmation":confirmed,"recall":reply.get("text","")})

    def retention(host):
        cases=[]
        for i in range(20):
            label=f"{rng.choice(TOPICS)}sig{i+201}"
            value=f"{rng.choice(OBJECTS)} in the {rng.choice(PLACES)}"
            if i%2:
                q=f"Where do I keep my {label}?"
                paraphrase=f"Where is my {label} usually stored?"
            else:
                q=f"Define {label}"
                paraphrase=f"What does {label} mean?"
            learned=host.ask(f"Teach: {q} = {value}",f"teach-{i}")
            first=host.ask(q,f"read-{i}")
            variant=host.ask(paraphrase,f"variant-{i}")
            cases.append((i,label,q,paraphrase,value,learned,first,variant))
        host.restart()
        for i,label,q,p,value,learned,first,var in cases:
            after=host.ask(p,f"retention-fresh-{i}")
            report("retention",i,{"learned":has(learned,"learned"),"exact":has(first,value),
                "paraphrase":has(var,value),"restart":has(after,value)},
                {"question":q,"paraphrase":p,"expected":value,"answers":[x.get("text","") for x in (learned,first,var,after)]})

    def duplicates(host):
        cases=[]
        for i in range(20):
            label=f"{rng.choice(TOPICS)}-{i+301}"
            if i%2:
                prompts=[f"Teach: Define {label} = A {rng.choice(OBJECTS)}."]
                value=prompts[0].split(" = ")[1]
                prompts+=[prompts[0].upper(),f"Teach: What does {label} mean? = {value}",
                          f"Teach: What is the definition of {label}? = {value}"]
            else:
                prompts=[f"Remember I like {label}.",f"Remember I LIKE {label.upper()}.",
                         f"Remember I enjoy {label}.",f"Remember {label} is something I like."]
            replies=[host.ask(p,f"duplicate-{i}").get("text","") for p in prompts]
            cases.append((i,label,prompts,replies))
        pre=host.ask("Memory compile","compiler-before").get("text","")
        host.restart()
        post=host.ask("Memory compile","compiler-after").get("text","")
        for i,label,prompts,replies in cases:
            concepts=concept_rows(host,label)
            count=sum(c.variant_count for c in concepts)
            report("consolidation",i,{"one_retrieval_concept":len(concepts)==1,
                                     "exact_duplicate_not_saved":count==3,
                                     "original_variants_retained":count==3,
                                     "compiler_stable":pre==post},
                   {"prompts":prompts,"replies":replies,"concept_count":len(concepts),"record_count":count})

    def distinctions(host):
        cases=[]
        for i in range(20):
            label=f"{rng.choice(TOPICS)}-{i+401}"
            if i%2:
                first=f"Remember I like {label} in the morning."
                second=f"Remember I like {label} in the evening."
            else:
                first=f"Remember I keep my {label} in the cabinet at work."
                second=f"Remember I keep my {label} on the shelf at home."
            replies=[host.ask(p,f"distinct-{i}").get("text","") for p in (first,second)]
            cases.append((i,label,first,second,replies))
        host.ask("Memory compile","distinct-before")
        host.restart()
        for i,label,first,second,replies in cases:
            concepts=concept_rows(host,label)
            texts=[r["content"] for c in concepts for r in c.records]
            answer=host.ask(f"Recall: {label}",f"distinct-fresh-{i}")
            expected1=first.removeprefix("Remember ").rstrip(".")
            expected2=second.removeprefix("Remember ").rstrip(".")
            report("context",i,{"separate_concepts":len(concepts)==2,
                                "both_originals_retained":len(texts)==2 and {t.rstrip(".") for t in texts}=={expected1,expected2},
                                "both_contexts_recalled":has(answer,expected1) and has(answer,expected2)},
                   {"prompts":[first,second],"replies":replies,"recall":answer.get("text",""),"records":texts})

    for fn in (reasoning, corrections, retention, duplicates, distinctions):
        with_host(fn)
    return results


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--seed",type=int,default=SEED)
    parser.add_argument("--output",type=Path,required=True)
    args=parser.parse_args()
    checkpoint=ROOT/"mochi_model/build/mochi_tiny_v1.pt"
    digest=lambda:hashlib.sha256(checkpoint.read_bytes()).hexdigest()
    before=digest()
    rows=benchmark(args.seed)
    after=digest()
    summary={g:{"passed":sum(r["passed"] for r in rows if r["group"]==g),
                "total":sum(r["group"]==g for r in rows)}
             for g in sorted({r["group"] for r in rows})}
    out={"seed":args.seed,"examples":len(rows),"passed":sum(r["passed"] for r in rows),
         "checkpoint_unchanged":before==after,"groups":summary,"results":rows}
    args.output.write_text(json.dumps(out,indent=2,ensure_ascii=False),encoding="utf8")
    print(json.dumps({k:v for k,v in out.items() if k!="results"},indent=2),flush=True)


if __name__=="__main__":
    main()
