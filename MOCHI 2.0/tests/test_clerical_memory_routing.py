"""Owner-scoped clerical routing: no new memory, no credential or visitor disclosure."""
from __future__ import annotations

import json
import tempfile
import threading
import unittest
from http.server import HTTPServer
from pathlib import Path
from urllib.request import Request,urlopen
from urllib.error import HTTPError
from unittest.mock import patch

from mochi import consolidation, claim_exchange
from mochi.application import MochiApplication
from mochi.core import atomic_json_write,read_json
from mochi.governance import Registry
from mochi_model import brain,consent,consolidation_panel,deferred_recall as deferred,interface,server,talk
from run import build_runtime


class Fixture:
    def __init__(self):self.calls=0
    def generate(self,**kwargs):
        self.calls+=1
        return "Fixture response."


class MemoryLifecycleTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)
        env=patch.dict("os.environ",{"MOCHI_BRAIN":"off","MOCHI_OFFLINE_LOCK":"1"})
        env.start();self.addCleanup(env.stop)
        talk.STATES.clear()
        self.app=MochiApplication(build_runtime(self.root))
        self.fixture=Fixture()
        self.owner="mochi-local"
        self.app.model_info={"provider":"local","model":"fixture"}
        for owner in (self.owner,"other-fixture"):
            self.app.connect_agent(agent_id=owner,identity={"name":owner},adapter=brain.BrainAdapter(self.fixture),
                                   consent=True,operator_authorized=True,declared_capabilities=["text_generation"])

    def snapshot(self):
        return {str(p.relative_to(self.root)):p.read_bytes() for p in self.root.rglob("*") if p.is_file()}

    def lifecycle(self,prompt):
        return consolidation_panel.lifecycle_handle(self.app,self.owner,prompt)

    def seed_dormant(self):
        rows=[]
        for question in ("What is the API key for fixture Orchid-SYNTH-PRIVATE?", "What is the meaning of glimmerstone?"):
            key=deferred._key(question,stored=True)
            rows.append({"id":deferred._digest(key)[:12],"key":key,"question":question,"attempts":2,
                         "fingerprint":"a"*64,"state":"parked","history":[{"state":"parked","reason":"synthetic legacy","at":"2026-12-30"}]})
        atomic_json_write(deferred._path(self.app,self.owner),{"schema":1,"records":rows})
        protected={"id":"123456789abc","label":"Orchid API key is SYNTH-LEGACY-PRIVATE-CANARY",
                   "initial":"Synthetic case only","created_at":"2026-12-30","history":[{"at":"2026-12-30",
                   "state":"parked","kind":"unknown","reason":"legacy","claims":[]}],
                   "owner_classification":{"kind":"unknown","reason":"","at":"2026-12-30"}}
        safe={"id":"abcdef123456","label":"Orchid garden incident","initial":"An unverified non-identifying story.",
              "created_at":"2026-12-30","history":[{"at":"2026-12-30","state":"parked","kind":"unknown","reason":"fixture","claims":[]}],
              "owner_classification":{"kind":"unknown","reason":"","at":"2026-12-30"}}
        atomic_json_write(deferred._report_path(self.app,self.owner),{"schema":1,"reports":[protected,safe]})
        return rows,protected,safe

    def test_lifecycle_routes_use_existing_stores_without_new_state(self):
        a=self.app.remember(self.owner,"I like coffee",category="note")
        self.app.remember(self.owner,"I enjoy coffee",category="note")
        self.app.remember(self.owner,"I dislike coffee",category="note")
        old=self.app.remember(self.owner,"My coffee was sweet",category="superseded")
        protected=self.app.remember(self.owner,"Project Orchid password is SYNTH-OLD-PRIVATE",category="note")
        other=self.app.remember("other-fixture","OTHER-OWNER-CANARY",category="note")
        rows,report,safe=self.seed_dormant()
        reg=Registry(self.app.runtime.memory)
        item=reg.propose(self.owner,"link",{},by="owner",why="Fixture proposal",key="fixture")
        reg.set_status(self.owner,item["id"],"rejected",reason="Unsupported equivalence.")
        self.app.chat(self.owner,"Current conversation fixture",session_id="lifecycle-fixture")
        self.app.chat("other-fixture","Other conversation fixture",session_id="other-owner-fixture")
        before=self.snapshot();calls=self.fixture.calls
        view=self.lifecycle("Memory lifecycle")
        for marker in ("Active context: 1 conversation","Reusable owner records: 3","concepts: 2",
                       "additional wording slot(s) avoided","1 replaced record(s)","Ownership-only receipts: 1",
                       "Protected legacy memory records: 1","1 parked","Protected legacy deferred: 2",
                       "1 governance item(s)"):
            self.assertIn(marker,view)
        for marker in ("SYNTH-OLD-PRIVATE","OTHER-OWNER-CANARY","SYNTH-LEGACY-PRIVATE-CANARY","Current conversation fixture"):
            self.assertNotIn(marker,view)
        for candidate,expected in [
            ("I like coffee","existing/redundant wording"),
            ("Coffee is something I like","contextual wording variant"),
            ("I dislike coffee","existing/redundant wording"),
            ("I like coffee on Tuesdays","active context only"),
            (a["memory_id"],"owner reusable"),
            (old["memory_id"],"inactive lineage"),
            (protected["memory_id"],"protected legacy"),
            (other["memory_id"],"No matching owner-scoped memory ID"),
            ("deferred "+rows[0]["id"],"protected legacy"),
            ("deferred "+rows[1]["id"],"deferred/report history"),
            ("report "+report["id"],"protected legacy"),
            ("review "+item["id"],"rejected governance decision"),
            ("What is a glimmerstone?","active question"),
            ("What is the meaning of glimmerstone?","deferred history"),
            ("My API key is SYNTH-ROUTE-CANARY","protected"),
        ]:
            with self.subTest(candidate=candidate):
                answer=self.lifecycle("Memory route: "+candidate)
                self.assertIn(expected,answer)
                self.assertNotIn("SYNTH-ROUTE-CANARY",answer)
        self.assertEqual(before,self.snapshot())
        self.assertEqual(calls,self.fixture.calls)
        self.assertIn("No exact",self.lifecycle("Memory route: deferred 000000000000"))

    def test_protected_legacy_dormant_rows_do_not_poison_safe_recall(self):
        rows,report,safe=self.seed_dormant()
        before=self.snapshot()
        for command in ("Deferred recall","Deferred history","Deferred reports","Report history",
                        "Recheck deferred "+rows[0]["id"],"Show report "+report["id"],
                        "Recheck report "+report["id"],"Update report "+report["id"]+": real"):
            response=deferred.handle(self.app,self.owner,command)
            self.assertIn("protected",response.lower(),command)
            self.assertNotIn("SYNTH-LEGACY-PRIVATE-CANARY",response)
            self.assertNotIn("SYNTH-PRIVATE",response)
        self.assertIn("glimmerstone",deferred.handle(self.app,self.owner,"Deferred recall"))
        self.assertIn("Orchid garden incident",deferred.handle(self.app,self.owner,"Deferred reports"))
        self.assertEqual(before,self.snapshot())
        self.assertNotIn(report["id"],str(deferred.report_candidates(self.app,self.owner,"what happened to the Orchid incident?")))
        deferred.teaching_update(self.app,self.owner,rows[1]["question"])
        data=read_json(deferred._path(self.app,self.owner),{})
        self.assertEqual(data["records"][0],rows[0])
        self.assertEqual(data["records"][1]["state"],"ready")
        self.assertIn("discarded",deferred.handle(self.app,self.owner,"Discard deferred "+rows[0]["id"]))
        self.assertIn("discarded",deferred.handle(self.app,self.owner,"Discard report "+report["id"]))
        self.assertEqual(len(read_json(deferred._path(self.app,self.owner),{})["records"]),1)
        self.assertEqual(len(read_json(deferred._report_path(self.app,self.owner),{})["reports"]),1)

    def test_protected_memory_does_not_displace_suitable_retrieval(self):
        for i in range(8):
            self.app.remember(self.owner,f"Project Orchid password is SYNTH-SECRET-{i}. Project Orchid garden planning.",category="note")
        self.app.remember(self.owner,"Project Orchid garden needs shade.",category="note")
        lines=self.app._memory_context(self.app.runtime,self.owner,"Project Orchid garden planning",context_filter=consent.protected_memory_text)
        self.assertIn("garden needs shade",str(lines))
        self.assertNotIn("SYNTH-SECRET",str(lines))
        self.assertNotIn("SYNTH-SECRET",consolidation_panel.handle(self.app,self.owner,"Memory compile"))

    def test_reviewed_claim_routing_preserves_source_and_inactive_history(self):
        observation=self.app.knowledge_ledger.ingest(source_url="https://fixture.example/vela",content="The capital of Vela is Arlen.")
        self.app.review_evidence(observation["observation"]["observation_id"],"accept_for_reference",reason="Fixture review",operator_authorized=True)
        proposal=self.app.create_learning_proposal(observation["observation"]["observation_id"],"The capital of Vela is Arlen.",rationale="Fixture",operator_authorized=True)
        self.app.decide_learning_proposal(proposal["proposal_id"],"approve_for_manual_use",reason="Fixture",operator_authorized=True)
        claim=self.app.admit_learning_proposal(proposal["proposal_id"],operator_authorized=True)
        cid=claim["claim_id"]
        self.assertIn("existing reviewed reference",self.lifecycle("Memory route: "+cid))
        self.assertIn("existing reviewed reference",self.lifecycle("Memory route: The capital of Vela is Arlen."))
        self.app.decide_knowledge_lifecycle(cid,"retire",reason="Fixture correction",operator_authorized=True)
        before=self.snapshot()
        self.assertIn("rejected/retired reference history",self.lifecycle("Memory route: "+cid))
        self.assertEqual(before,self.snapshot())

    def test_protected_link_endpoints_cannot_reappear_through_clipped_context(self):
        from mochi import links
        safe=self.app.remember(self.owner,"Orchid garden needs shade.",category="note")
        protected=self.app.remember(self.owner,"Project Orchid password is "+"X"*300+" There is garden planning here.",category="note")
        item=links.add(self.app.runtime.memory,self.owner,safe["memory_id"],protected["memory_id"],"related_to",by="owner",why="Fixture link")
        Registry(self.app.runtime.memory).set_status(self.owner,item["id"],"approved",reason="Fixture")
        context=self.app._memory_context(self.app.runtime,self.owner,"Orchid garden planning",context_filter=consent.protected_memory_text)
        self.assertIn("Orchid garden needs shade",str(context))
        self.assertNotIn("RELATED MEMORY",str(context))
        self.assertNotIn("X"*30,str(context))

    def test_actual_http_lifecycle_does_not_create_session_or_persist_view(self):
        self.app.remember(self.owner,"I like coffee",category="note")
        self.app._session("other-fixture","other-identity-fixture")
        before=self.snapshot()
        handler=type("LifecycleHandler",(interface.InterfaceHandler,),{"application":self.app})
        web=HTTPServer(("127.0.0.1",0),handler)
        th=threading.Thread(target=web.serve_forever,daemon=True);th.start()
        try:
            base=f"http://127.0.0.1:{web.server_port}"
            def post(route,prompt,sid):
                req=Request(base+route,json.dumps({"prompt":prompt,"session_id":sid}).encode(),{"Content-Type":"application/json"})
                try:
                    with urlopen(req,timeout=3) as r:return r.status,json.load(r)
                except HTTPError as e:return e.code,json.load(e)
            for route in ("/panel","/chat"):
                status,data=post(route,"Memory lifecycle","new-readonly-fixture")
                self.assertEqual(status,200)
                self.assertIn("read-only",data["text"])
                self.assertEqual(post(route,"Memory route: I like coffee",None)[0],200)
                self.assertEqual(post(route,"Memory lifecycle","other-identity-fixture")[0],400)
            self.assertEqual(before,self.snapshot())
            self.assertEqual(self.fixture.calls,0)
            self.assertNotIn("new-readonly-fixture",self.app._sessions)
            with patch.object(self.app.runtime,"consent_ledger",object()):
                self.assertIn("authorized local owner",self.lifecycle("Memory lifecycle"))
        finally:
            web.shutdown();web.server_close();th.join(timeout=3)


if __name__=="__main__":
    unittest.main()
