"""Thin live path through the real HTTP interface, with disposable reviewed data."""
import json
import tempfile
import threading
import unittest
import urllib.request
from pathlib import Path
from http.server import HTTPServer
from unittest.mock import patch

from mochi.application import MochiApplication
from mochi_model import interface, offline_reasoning, talk
from run import build_runtime


class UnknownModel:
    def __init__(self):
        self.calls = 0

    def generate(self, **kwargs):
        self.calls += 1
        return talk.UNKNOWN


class ReviewedChatTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.adapter = UnknownModel()
        talk.STATES.clear()
        env = patch.dict("os.environ", {"MOCHI_BRAIN": "off", "MOCHI_OFFLINE_LOCK": "1", "MOCHI_REVIEWED_REASONING": "on"})
        env.start()
        self.addCleanup(env.stop)
        self.start_app()

    def start_app(self):
        self.app = MochiApplication(build_runtime(self.root))
        self.app.connect_agent(agent_id="mochi-local", identity={"name": "Mochi"}, adapter=self.adapter,
            consent=True, operator_authorized=True, declared_capabilities=["text_generation"])
        self.app.model_info = {"provider": "local", "model": "test"}
        handler = type("ReasonHandler", (interface.InterfaceHandler,), {"application": self.app})
        server = HTTPServer(("127.0.0.1", 0), handler)
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        self.addCleanup(server.server_close)
        self.addCleanup(worker.join, 2)
        self.addCleanup(server.shutdown)
        self.url = f"http://127.0.0.1:{server.server_port}/chat"
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def ask(self, prompt, session="reviewed-route-a"):
        body = json.dumps({"prompt": prompt, "session_id": session}).encode()
        # Match the canonical HTML interface's panel-first dispatch.
        for path in (self.url.removesuffix("/chat") + "/panel", self.url):
            request = urllib.request.Request(path, body, {"Content-Type": "application/json"})
            with self.opener.open(request, timeout=10) as result:
                response = json.load(result)
            if response.get("text") is not None:
                return response
        self.fail("No reply from the chat pipeline")

    def admit(self, statement, url, content=None):
        row = self.app.knowledge_ledger.ingest(source_url=url, content=content or statement)["observation"]
        self.app.review_evidence(row["observation_id"], "accept_for_reference", reason="Fixture review", operator_authorized=True)
        proposal = self.app.create_learning_proposal(row["observation_id"], statement, rationale="Fixture claim", operator_authorized=True)
        self.app.decide_learning_proposal(proposal["proposal_id"], "approve_for_manual_use", reason="Fixture approval", operator_authorized=True)
        return self.app.admit_learning_proposal(proposal["proposal_id"], operator_authorized=True)

    def test_separate_lock_axis_and_missing_premises(self):
        self.admit("The Juniper gate is open.","https://fixture.example/open")
        result=self.ask("Is the Juniper gate unlocked?")
        self.assertEqual(result["reasoning"]["status"],"information_gap")
        self.assertIn("distinct properties",result["text"])
        self.admit("The Juniper gate is locked.","https://fixture.example/lock")
        result=self.ask("Is the Juniper gate locked?")
        self.assertEqual(result["reasoning"]["status"],"supported")
        self.assertEqual(result["reasoning"]["relation_values"],["locked"])
        self.assertEqual(self.ask("Is the Juniper gate open?")["reasoning"]["relation_values"],["open"])
        self.admit("The Juniper gate is unlocked.","https://fixture.example/other")
        self.assertEqual(self.ask("Is the Juniper gate unlocked?")["reasoning"]["status"],"conflicting_evidence")
        self.assertEqual(self.ask("The tool cabinet is locked. Can we conclude it contains nothing?")["reasoning"]["status"],"insufficient")
        self.assertEqual(self.ask("Two witnesses disagree about whether a light was off. Do we know it was off?")["reasoning"]["status"],"contradictory")
        self.assertEqual(self.adapter.calls,0)

    def test_actual_chat_rephrasing_and_no_memory_write(self):
        claim = self.admit("The orchard valve is open.", "https://fixture.example/orchard")
        self.admit("The garage door is closed.", "https://fixture.example/garage")
        before = self.app.knowledge_confidence.archive_fingerprint()
        memory = self.app.runtime.memory.records_for_agent("mochi-local")
        for question in ("Is the orchard valve open?", "What state is the orchard valve in",
                         "According to my reviewed sources, what is the state of the orchard valve?",
                         "Is the orchard valve open or closed?"):
            reply = self.ask(question)
            self.assertIn("orchard valve is open", reply["text"])
            self.assertIn("not independent proof", reply["text"])
            self.assertEqual(reply["reasoning"]["evidence"][0]["claim_id"], claim["claim_id"])
            self.assertNotIn("garage", reply["text"])
        self.assertEqual(self.app.knowledge_confidence.archive_fingerprint(), before)
        self.assertEqual(self.app.runtime.memory.records_for_agent("mochi-local"), memory)
        self.assertEqual(self.adapter.calls, 0)

    def test_contrastive_everyday_wording_and_subject_clarification(self):
        cedar=self.admit("The Cedar gate is open.","https://fixture.example/cedar")
        maple=self.admit("The Maple gate is closed.","https://fixture.example/maple")
        before=self.app.knowledge_confidence.archive_fingerprint()
        saved=self.app.runtime.memory.records_for_agent("mochi-local")
        for question,claim in (
                ("What's the Cedar gate's status?",cedar),
                ("Could you tell me whether the Maple gate is closed?",maple),
                ("Is the Maple gate clsoed?",maple),
                ("Is the Cedar gate not open?",cedar),
                ("What is the status of the Maple gate?",maple)):
            with self.subTest(question=question):
                result=self.ask(question)
                self.assertEqual(result["reasoning"]["status"],"supported")
                self.assertEqual(result["reasoning"]["evidence"][0]["claim_id"],claim["claim_id"])
        typo=self.ask("Is the Cdear gate open?")
        self.assertEqual(typo["decision"]["code"],"clarify_subject")
        self.assertEqual(typo["reasoning"]["evidence"],[])
        self.assertIn("cedar gate",typo["text"])
        for q in ("Is the Cedar gate unlocked?", "Is the Cedar gate open yesterday?",
                  "Is the Cedar or Maple gate open?", "Is the Birch gate open?"):
            if "unlocked" in q:
                self.assertEqual(offline_reasoning.reviewed_demand(q)[0][0],"lock-state")
            elif "Birch" not in q:
                self.assertIsNone(offline_reasoning.reviewed_demand(q))
            result=self.ask(q)
            self.assertNotEqual(result.get("reasoning",{}).get("status"),"supported")
        self.assertEqual(self.app.knowledge_confidence.archive_fingerprint(),before)
        self.assertEqual(self.app.runtime.memory.records_for_agent("mochi-local"),saved)

    def test_followup_rechecks_source_and_never_crosses_session(self):
        url="https://fixture.example/cedar"
        self.admit("The Cedar gate is open.",url)
        maple=self.admit("The Maple gate is closed.","https://fixture.example/maple")
        self.ask("What's the Cedar gate's status?")
        result=self.ask("And the Maple gate?")
        self.assertEqual(result["reasoning"]["evidence"][0]["claim_id"],maple["claim_id"])
        self.ask("Is the Cedar gate open?")
        self.app.knowledge_ledger.ingest(source_url=url,content="Changed unreviewed report")
        self.assertEqual(self.ask("What about now?")["decision"]["code"],"information_gap")
        new=self.admit("The Cedar gate is closed.",url)
        self.ask("Is the Cedar gate open?")
        other=self.ask("Is it closed?","new-session-ref")
        self.assertEqual(other["decision"]["code"],"clarify_context")
        self.assertNotEqual(other.get("reasoning",{}).get("source"),"reviewed_reference")
        result=self.ask("Is it closed?")
        self.assertEqual(result["reasoning"]["evidence"][0]["claim_id"],new["claim_id"])
        newer=self.admit("The Cedar gate is open.",url,"A new independently reviewed revision.")
        refreshed=self.ask("What about now?")
        self.assertEqual(refreshed["reasoning"]["evidence"][0]["claim_id"],newer["claim_id"])
        self.assertIn("Cedar gate is open",refreshed["text"])
        self.ask("Is the Cedar or Maple gate open?")
        self.assertNotEqual(self.ask("Is it closed?").get("reasoning",{}).get("source"),"reviewed_reference")

    def test_explicit_path_feedback_survives_restart_without_changing_proof(self):
        from mochi_model.model import pathway_routing
        prompt="Mira is taller than Jo. Jo is taller than Sol. Who is shortest?"
        initial=self.ask(prompt)
        self.assertEqual(initial["reasoning"]["status"],"supported")
        self.assertIn("No eligible", self.ask("Reasoning feedback: useful","other-session")["text"])
        self.assertIn("Feedback saved",self.ask("Reasoning feedback: useful")["text"])
        self.assertIn("No eligible",self.ask("Reasoning feedback: useful")["text"])
        self.assertEqual(pathway_routing.preferred_routes(self.app,"mochi-local"),("_ordering",))
        rows=json.loads((self.root/"pathway_feedback.json").read_text())
        self.assertEqual(rows,{"schema":1,"routes":{"transitive_order":{"useful":1,"wrong":0}}})
        self.start_app()
        self.assertIn("1 useful", self.ask("Reasoning feedback status")["text"])
        result=self.ask(prompt)
        self.assertEqual(result["text"],initial["text"])
        self.assertIn("Feedback saved",self.ask("Reasoning feedback: wrong")["text"])
        self.assertEqual(pathway_routing.preferred_routes(self.app,"mochi-local"),())
        self.assertIsNotNone(offline_reasoning.solve(prompt,("_ordering",)))
        with patch.object(self.app.runtime,"consent_ledger",object()):
            self.assertEqual(pathway_routing.preferred_routes(self.app,"mochi-local"),())
        self.assertEqual(pathway_routing.preferred_routes(self.app,"visitor"),())
        relation="The roof covers the cabin. The lid covers the jar. In the second relationship, what corresponds to the roof?"
        proof=self.ask(relation)
        self.assertEqual(proof["reasoning"]["operation"],"relation_transfer")
        self.assertIn("Feedback saved", self.ask("Reasoning feedback: useful")["text"])
        self.assertEqual(pathway_routing.preferred_routes(self.app,"mochi-local"),("_context_transfer",))
        self.assertEqual(self.ask(relation)["text"],proof["text"])
        (self.root/"pathway_feedback.json").write_text("{invalid")
        self.assertEqual(pathway_routing.preferred_routes(self.app,"mochi-local"),())
        self.assertEqual(self.ask(prompt)["text"],initial["text"])

    def test_correction_invalidates_answer_and_followup_across_restart(self):
        url = "https://fixture.example/report"
        self.admit("The attic window is open.", url)
        self.assertIn("window is open", self.ask("Is the attic window open?")["text"])
        self.app.knowledge_ledger.ingest(source_url=url, content="A new unread revision")
        self.assertEqual(self.ask("Why?")["decision"]["code"], "information_gap")
        self.assertEqual(self.ask("Is the attic window open?")["decision"]["code"], "information_gap")
        self.admit("The attic window is closed.", url)
        self.start_app()
        result = self.ask("What state is the attic window in?")
        self.assertIn("window is closed", result["text"])
        self.assertNotIn("window is open", result["text"])
        self.assertEqual(self.adapter.calls, 0)

    def test_chat_can_readmit_same_statement_after_source_revision(self):
        url = "https://fixture.example/renewed"
        statement = "The orchard valve is open."
        first = self.admit(statement, url)
        self.assertIn("already have that fact", self.ask("fact from 1 = " + statement)["text"])
        self.app.knowledge_ledger.ingest(source_url=url, content="New report confirms the valve state.")
        self.assertEqual(self.ask("Is the orchard valve open?")["decision"]["code"], "information_gap")
        self.assertIn("Trusted", self.ask("trust source 2")["text"])
        self.assertIn("Fact saved", self.ask("fact from 2 = " + statement)["text"])
        result = self.ask("Is the orchard valve open?")
        self.assertEqual(result["reasoning"]["status"], "supported")
        self.assertEqual(result["reasoning"]["evidence"][0]["source_revision"], 2)
        self.assertNotEqual(result["reasoning"]["evidence"][0]["claim_id"], first["claim_id"])
        self.assertIn("already have that fact", self.ask("fact from 2 = " + statement)["text"])

    def test_exact_direct_roots_over_alternative_limit_and_hard_record_cap(self):
        statement="The synthetic laboratory valve is open."
        q="According to my reviewed sources, is the synthetic laboratory valve open?"
        ids=[]
        for i in range(33):
            claim=self.admit(statement,f"https://match{i}.example/report",f"Independent fixture text {i}; no independent origin inferred.")
            ids.append(claim["claim_id"])
            if i not in (15,16,31,32):
                continue
            before=self.app.knowledge_confidence.archive_fingerprint()
            memory=self.app.runtime.memory.records_for_agent("mochi-local")
            result=self.ask(q,session=f"direct-roots-bound-{i+1}")
            proof=result["reasoning"]
            if i==32:
                self.assertEqual(result["decision"]["code"],"evidence_budget")
                self.assertEqual(proof["evidence"],[])
            else:
                self.assertEqual(proof["status"],"supported")
                self.assertEqual({r["claim_id"] for r in proof["evidence"]},set(ids))
                self.assertEqual(proof["support_paths"],i+1)
                self.assertEqual(proof["distinct_content_digests"],i+1)
                self.assertIn("not independent proof",result["text"])
                if i==15:
                    self.assertNotIn("verification_method",proof)
                    self.assertGreater(proof["graph_steps"],0)
                else:
                    self.assertEqual(proof["verification_method"],"exact_direct_reviewed_or")
                    self.assertEqual(proof["direct_root_checks"],i+1)
                    self.assertEqual(proof["graph_steps"],0)
            self.assertEqual(self.app.knowledge_confidence.archive_fingerprint(),before)
            self.assertEqual(self.app.runtime.memory.records_for_agent("mochi-local"),memory)
        self.assertEqual(self.adapter.calls,0)

    def test_overflow_root_aggregation_retains_competing_values_and_excludes_invalid(self):
        from datetime import datetime,timedelta,timezone
        statement="The synthetic laboratory valve is open."
        opposite="The synthetic laboratory valve is closed."
        q="According to my reviewed sources, is the synthetic laboratory valve open?"
        active=[self.admit(statement,f"https://active{i}.example/report",f"Distinct source material {i}") for i in range(17)]
        old=self.app.knowledge_ledger.ingest(source_url="https://stale.example/report",content="Old fixture opposition",fetched_at=(datetime.now(timezone.utc)-timedelta(days=500)).isoformat())["observation"]
        review=self.app.review_evidence(old["observation_id"],"accept_for_reference",reason="Old fixture",operator_authorized=True)
        proposal=self.app.create_learning_proposal(old["observation_id"],opposite,rationale="Old claim",operator_authorized=True)
        self.app.decide_learning_proposal(proposal["proposal_id"],"approve_for_manual_use",reason="Old fixture",operator_authorized=True)
        self.app.admit_learning_proposal(proposal["proposal_id"],operator_authorized=True)
        retired=self.admit(opposite,"https://retired.example/report","Retired fixture")
        self.app.knowledge_confidence.reconciliation.decide_lifecycle(retired["claim_id"],"retire",reason="Synthetic withdrawal",operator_authorized=True,ledger=self.app.knowledge_ledger)
        self.admit(opposite,"https://superseded.example/report","Old competing fixture")
        self.app.knowledge_ledger.ingest(source_url="https://superseded.example/report",content="Unreviewed later revision")
        corrupt=self.admit(opposite,"https://corrupt.example/report","Fixture before mutation")
        ledger=self.app.knowledge_ledger.path
        contents=json.loads(ledger.read_text())
        for row in contents["observations"]:
            if row["observation_id"]==corrupt["observation_id"]:
                row["content"]="Fixture modified without updating hash"
        ledger.write_text(json.dumps(contents))
        before=self.app.knowledge_confidence.archive_fingerprint()
        result=self.ask(q,session="projection-invalid-controls")
        self.assertEqual(result["reasoning"]["status"],"supported")
        self.assertEqual({r["claim_id"] for r in result["reasoning"]["evidence"]},{r["claim_id"] for r in active})
        self.assertEqual(self.app.knowledge_confidence.archive_fingerprint(),before)
        competing=self.admit(opposite,"https://competing.example/report","Current different value")
        compatible=self.admit("The synthetic laboratory valve is not locked.","https://other-axis.example/report","Other property")
        before=self.app.knowledge_confidence.archive_fingerprint()
        result=self.ask(q,session="projection-late-conflict")
        proof=result["reasoning"]
        self.assertEqual(result["decision"]["code"],"conflicting_evidence")
        self.assertEqual(proof["verification_method"],"exact_direct_reviewed_or")
        self.assertEqual({r["claim_id"] for r in proof["evidence"]},{r["claim_id"] for r in active+[competing]})
        self.assertEqual(set(proof["disputed_values"]),{"open","closed"})
        self.assertNotIn(compatible["claim_id"],{r["claim_id"] for r in proof["evidence"]})
        self.assertEqual(self.app.knowledge_confidence.archive_fingerprint(),before)
        self.assertEqual(self.adapter.calls,0)

    def test_exact_32_root_conflict_keeps_compatible_value_in_receipt(self):
        ids=[]
        for i in range(32):
            value="open" if i<17 else "not open" if i<31 else "not closed"
            claim=self.admit(f"The synthetic laboratory valve is {value}.",f"https://case{i}.example/report",f"Fixture source text {i}")
            ids.append(claim["claim_id"])
        before=self.app.knowledge_confidence.archive_fingerprint()
        memory=self.app.runtime.memory.records_for_agent("mochi-local")
        reply=self.ask("According to my reviewed sources, is the synthetic laboratory valve open?",session="projection-full-conflict")
        proof=reply["reasoning"]
        self.assertEqual(reply["decision"]["code"],"conflicting_evidence")
        self.assertEqual(set(proof["disputed_values"]),{"open","not open"})
        self.assertEqual(set(proof["reference_values"]),{"open","not open","not closed"})
        self.assertEqual({r["claim_id"] for r in proof["evidence"]},set(ids))
        self.assertEqual(proof["source_record_count"],32)
        self.assertNotIn("relation_values",proof)
        self.assertEqual(self.app.knowledge_confidence.archive_fingerprint(),before)
        self.assertEqual(self.app.runtime.memory.records_for_agent("mochi-local"),memory)
        self.assertEqual(self.adapter.calls,0)

    def test_overflow_receipt_bound_refuses_without_partial_source_list(self):
        q="According to my reviewed sources, is the synthetic laboratory valve open?"
        for i in range(17):
            self.admit("The synthetic laboratory valve is open.",f"https://source{i}.example/"+("x"*1500),f"Fixture large URL {i}")
        before=self.app.knowledge_confidence.archive_fingerprint()
        r=self.ask(q,session="projection-large-receipt")
        self.assertEqual(r["decision"]["code"],"evidence_budget")
        self.assertIn("receipt exceeds",r["text"])
        self.assertEqual(r["reasoning"]["evidence"],[])
        self.assertEqual(self.app.knowledge_confidence.archive_fingerprint(),before)
        self.assertEqual(self.adapter.calls,0)

    def test_conflict_and_unrelated_survivor(self):
        self.admit("The side gate is open.", "https://fixture.example/a")
        self.admit("The side gate is closed.", "https://fixture.example/b")
        self.admit("The front door is closed.", "https://fixture.example/c")
        result = self.ask("Is the side gate closed?")
        self.assertEqual(result["decision"]["code"], "conflicting_evidence")
        self.assertEqual(len(result["reasoning"]["evidence"]), 2)
        self.assertIn("front door is closed", self.ask("Is the front door closed?")["text"])
        self.assertEqual(self.adapter.calls, 0)

    def test_same_content_is_not_independent_proof(self):
        self.admit("The greenhouse valve is open.", "https://fixture.example/a", "identical report")
        self.admit("The greenhouse valve is open.", "https://copy.example/b", "identical report")
        result = self.ask("Is the greenhouse valve open?")
        self.assertEqual(result["reasoning"]["distinct_content_digests"], 1)
        self.assertEqual(len(result["reasoning"]["evidence"]), 2)
        self.assertEqual(result["reasoning"]["support_paths"], 1)
        self.assertIn("not independent proof", result["text"])

    def test_geography_reuses_relation_compiler_and_checks_disagreement(self):
        self.admit("Riverton is the capital of Northland.", "https://fixture.example/a")
        for text in ("What is Northland's capital?", "Which city is the capital of Northland?"):
            self.assertIn("Riverton", self.ask(text)["text"])
        self.admit("The capital of Northland is Harbor City.", "https://fixture.example/b")
        self.assertEqual(self.ask("What is the capital of Northland?")["decision"]["code"], "conflicting_evidence")

    def test_unknown_negation_and_no_consequence_inference(self):
        self.admit("The greenhouse valve is not open.", "https://fixture.example/a")
        result = self.ask("Is the greenhouse valve closed?")
        self.assertIn("not open", result["text"])
        self.assertNotIn("valve is closed", result["text"])
        self.assertIsNone(offline_reasoning.reviewed_answer(self.app, "mochi-local", "Is water flowing through the greenhouse valve?"))
        self.assertEqual(self.ask("According to my sources, is the kitchen door open?")["decision"]["code"], "information_gap")
        self.admit("The greenhouse valve is open.", "https://fixture.example/b")
        self.assertEqual(self.ask("Is the greenhouse valve open?")["decision"]["code"], "conflicting_evidence")

    def test_explicit_disable_and_no_guest_or_consent_bypass(self):
        self.admit("The courtyard gate is closed.", "https://fixture.example/a")
        question = "What state is the courtyard gate in?"
        with patch.dict("os.environ", {"MOCHI_REVIEWED_REASONING": "off"}):
            self.assertIsNone(offline_reasoning.reviewed_answer(self.app, "mochi-local", question))
            old = self.ask(question, "reviewed-off")
            self.assertNotEqual(old.get("reasoning", {}).get("source"), "reviewed_reference")
        self.assertIsNone(offline_reasoning.reviewed_answer(self.app, "visitor", question))
        with patch.object(self.app.runtime, "consent_ledger", object()):
            self.assertIsNone(offline_reasoning.reviewed_answer(self.app, "mochi-local", question))
        self.assertEqual(self.ask(question)["reasoning"]["status"], "supported")

    def test_same_session_why_and_operator_gate(self):
        self.admit("The study door is open.", "https://fixture.example/a")
        question = "Is the study door open?"
        self.ask(question)
        self.assertNotEqual(self.ask("Why?", "reviewed-route-b").get("reasoning", {}).get("source"), "reviewed_reference")
        self.assertEqual(self.ask("Why?")["reasoning"]["source"], "reviewed_reference")
        with patch.object(self.app.runtime, "_require_operator_session", side_effect=PermissionError):
            self.assertEqual(self.ask(question)["decision"]["code"], "reference_check_failed")

    def test_selector_refuses_qualified_and_ambiguous_grammar(self):
        self.assertIsNone(offline_reasoning.reviewed_demand("Is the valve near the gate open?"))
        self.assertIsNone(offline_reasoning.reviewed_demand("Is the north or south valve open?"))
        self.assertIsNone(offline_reasoning._reviewed_relation("The orchard valve might be open."))
        self.assertIsNone(offline_reasoning._reviewed_relation("The orchard valve is open?"))
        self.assertIsNone(offline_reasoning._reviewed_relation("Yesterday the orchard valve was open."))

    def test_corrupt_and_budget_limited_checks_never_return_partial_answer(self):
        self.admit("The patio door is open.", "https://fixture.example/a")
        data = json.loads(self.app.knowledge_ledger.path.read_text())
        data["observations"][0]["content"] = "Changed without a new hash"
        self.app.knowledge_ledger.path.write_text(json.dumps(data))
        reply = self.ask("Is the patio door open?")
        self.assertEqual(reply["decision"]["code"], "information_gap")
        self.assertNotIn("patio door is open", reply["text"])
        with patch.object(self.app.knowledge_confidence, "archive_fingerprint", side_effect=ValueError):
            self.assertEqual(self.ask("Is the patio door open?")["decision"]["code"], "reference_check_failed")

    def test_paraphrased_capital_from_same_content_uses_one_path(self):
        self.admit("Riverton is the capital of Northland.", "https://fixture.example/a", "same report")
        self.admit("The capital of Northland is Riverton.", "https://fixture.example/b", "same report")
        result = self.ask("What is the capital of Northland?")
        self.assertEqual(result["reasoning"]["support_paths"], 1)
        self.assertEqual(result["reasoning"]["distinct_content_digests"], 1)
        self.assertEqual(len(result["reasoning"]["evidence"]), 2)

    def test_exact_reference_precedes_optional_provider_even_when_enabled(self):
        self.admit("The vestibule door is open.", "https://fixture.example/a")
        from mochi_model import brain
        with patch.dict("os.environ", {"MOCHI_OFFLINE_LOCK": "", "MOCHI_BRAIN": "ollama"}), patch.object(brain, "_call", side_effect=AssertionError("Provider must not be contacted")):
            result = self.ask("What state is the vestibule door in?")
        self.assertEqual(result["reasoning"]["status"], "supported")
        self.assertIn("vestibule door is open", result["text"])

    def test_teaching_crosscheck_separates_owner_and_reviewed_sources(self):
        source = self.admit("The capital of Northland is Riverton.", "https://fixture.example/a")
        before = self.app.knowledge_confidence.archive_fingerprint()
        taught = self.ask("Teach: What is the capital of Northland? = Harbor City")
        self.assertIn("conflicts with a current reviewed reference", taught["text"])
        self.assertIn("Riverton", taught["text"])
        self.assertIn("Saved as your teaching, not verified fact", taught["text"])
        current = self.ask("Which city is the capital of Northland?")
        self.assertIn("You taught me: Harbor City", current["text"])
        self.assertIn("won't choose a winner", current["text"])
        # Explicit source query still describes the reviewed claim only.
        reviewed = self.ask("According to my sources, what is the capital of Northland?")
        self.assertIn("Riverton", reviewed["text"])
        self.assertNotIn("Harbor City", reviewed["text"])
        self.assertEqual(reviewed["reasoning"]["evidence"][0]["claim_id"], source["claim_id"])
        memory = self.app.runtime.memory.records_for_agent("mochi-local")
        check = self.ask("Check lesson: What is the capital of Northland? = Harbor City")
        self.assertIn("conflicts with a current reviewed reference", check["text"])
        self.assertEqual(self.app.runtime.memory.records_for_agent("mochi-local"), memory)
        self.assertEqual(self.app.knowledge_confidence.archive_fingerprint(), before)
        self.assertEqual(self.adapter.calls, 0)

    def test_owner_reteaching_and_source_correction_remain_independent(self):
        url = "https://fixture.example/a"
        self.admit("The capital of Northland is Riverton.", url)
        self.ask("Teach: What is the capital of Northland? = Harbor City")
        corrected = self.ask("Teach: What is Northland's capital? = Riverton")
        self.assertIn("matches a current reviewed relation", corrected["text"])
        self.assertIn("not independent proof", corrected["text"])
        self.app.knowledge_ledger.ingest(source_url=url, content="unreviewed correction")
        self.start_app()
        old = self.ask("Which city is the capital of Northland?")
        self.assertIn("You taught me: Riverton", old["text"])
        self.assertIn("none have current reviewed support", old["text"])
        self.admit("The capital of Northland is Harbor City.", url)
        now = self.ask("What is the capital of Northland?")
        self.assertIn("You taught me: Riverton", now["text"])
        self.assertIn("conflicts with a current reviewed reference", now["text"])
        self.assertEqual(self.adapter.calls, 0)

    def test_binary_teaching_negation_and_unknown_are_not_overinterpreted(self):
        self.admit("The porch gate is not open.", "https://fixture.example/a")
        self.assertIn("matches a current reviewed relation", self.ask("Check lesson: Is the porch gate open? = No")["text"])
        self.assertIn("does not establish a contradiction", self.ask("Check lesson: Is the porch gate closed? = Closed")["text"])
        self.assertIn("couldn't compare the exact meaning", self.ask("Check lesson: Is the porch gate open or closed? = Yes")["text"])
        self.assertNotIn("conflicts with a current reviewed reference", self.ask("Check lesson: Is the porch gate open? = Maybe")["text"])

    def propose_bound_skill(self, claims, name="orchard inspection"):
        from mochi.governance import Registry
        ids = ", ".join(c["claim_id"] for c in claims)
        reply = self.ask(f"Skill with references: {name}: {ids}: read marker; record result")
        self.assertIn("reference-bound proposal", reply["text"])
        item = Registry(self.app.runtime.memory).items("mochi-local", "skill", "proposed")[-1]
        self.assertIn(item["id"], self.ask("review")["text"])
        return item

    def test_skill_reference_approval_reuse_and_stale_draft(self):
        from mochi import skills
        claim = self.admit("The orchard valve is open.", "https://fixture.example/a")
        item = self.propose_bound_skill([claim])
        self.assertEqual(skills.context(self.app.runtime.memory,"mochi-local","orchard inspection",application=self.app),[])
        review = self.ask("review")["text"]
        self.assertIn(claim["claim_id"],review)
        self.assertIn("orchard valve is open",review)
        self.assertIn("Approved", self.ask("approve review " + item["id"])["text"])
        result = self.ask("Help me plan orchard inspection")
        self.assertIn("Reusing approved local skill",result["text"])
        self.assertIn("read marker",result["text"])
        self.assertIn("source support only",result["text"])
        self.assertIn("read marker", " ".join(self.app._memory_context(self.app.runtime,"mochi-local","orchard inspection")))
        self.assertEqual(skills.context(self.app.runtime.memory,"mochi-local","orchard inspection"),[])
        self.app.knowledge_ledger.ingest(source_url=claim["source_url"],content="new unreviewed version")
        self.assertIn("Nothing saved", self.ask("save plan")["text"])
        self.assertEqual(self.app.list_plans("mochi-local"),[])
        withheld = self.ask("Help me plan orchard inspection")["text"]
        self.assertIn("withheld reuse",withheld)
        self.assertNotIn("read marker",withheld)
        self.assertEqual(skills.context(self.app.runtime.memory,"mochi-local","orchard inspection",application=self.app),[])
        self.assertNotIn("read marker", " ".join(self.app._memory_context(self.app.runtime,"mochi-local","orchard inspection")))
        self.start_app()
        self.assertIn("withheld reuse",self.ask("Help me plan orchard inspection")["text"])
        self.assertEqual(self.adapter.calls,0)

    def test_owner_teaching_rechecks_only_dependent_skills(self):
        from mochi import skills
        gate=self.admit("The orchard valve is open.","https://fixture.example/a")
        unrelated=self.admit("The garage door is closed.","https://fixture.example/b")
        a=self.propose_bound_skill([gate],"orchard inspection")
        self.assertIn("Approved",self.ask("approve review "+a["id"])["text"])
        b=self.propose_bound_skill([unrelated],"garage inspection")
        self.assertIn("Approved",self.ask("approve review "+b["id"])["text"])
        before=self.app.knowledge_confidence.archive_fingerprint()
        self.assertIn("Reusing approved local skill",self.ask("Help me plan orchard inspection")["text"])
        teaching=self.ask("Teach: Is the orchard valve open? = No")["text"]
        self.assertIn("Dependent approved skills need rechecking: orchard inspection",teaching)
        self.assertNotIn("garage inspection",teaching)
        self.assertIn("Nothing saved",self.ask("save plan")["text"])
        blocked=self.ask("Help me plan orchard inspection")["text"]
        self.assertIn("conflicts with a current owner teaching",blocked)
        self.assertNotIn("read marker",blocked)
        self.assertIn("Reusing approved local skill",self.ask("Help me plan garage inspection")["text"])
        self.assertEqual(self.app.knowledge_confidence.archive_fingerprint(),before)
        self.start_app()
        self.assertIn("withheld reuse",self.ask("Help me plan orchard inspection")["text"])
        self.assertIn("updated",self.ask("Teach: Is the orchard valve open? = Yes")["text"])
        self.assertIn("Reusing approved local skill",self.ask("Help me plan orchard inspection")["text"])
        self.assertEqual(self.app.knowledge_confidence.archive_fingerprint(),before)

    def test_skill_conflicting_reference_and_no_duplicate_credit(self):
        from mochi import skills
        a = self.admit("The garden gate is open.", "https://fixture.example/a", "identical report")
        b = self.admit("The garden gate is open.", "https://copy.example/b", "identical report")
        item = self.propose_bound_skill([a,b], "garden inspection")
        self.assertEqual(len(item["data"]["reference_bindings"]),2)
        self.assertIn("1 distinct current content",self.ask("review")["text"])
        self.assertIn("Approved",self.ask("approve review " + item["id"])["text"])
        self.admit("The garden gate is closed.", "https://fixture.example/c")
        reply = self.ask("Help me plan garden inspection")["text"]
        self.assertIn("conflicting current evidence",reply)
        self.assertNotIn("read marker",reply)
        self.assertEqual(skills.context(self.app.runtime.memory,"mochi-local","garden inspection",application=self.app),[])
        denied = self.ask(f"Skill with references: garden check: {a['claim_id']}: read marker; record result")
        self.assertIn("not proposed",denied["text"])

    def test_bound_skill_stale_before_approval_and_scope_guards(self):
        from mochi import skills
        from mochi.governance import Registry
        a = self.admit("The garage door is open.", "https://fixture.example/a")
        item = self.propose_bound_skill([a], "garage inspection")
        with self.assertRaises(PermissionError):
            skills.reference_bindings(self.app,"visitor",(a["claim_id"],))
        with patch.object(self.app.runtime,"consent_ledger",object()):
            with self.assertRaises(PermissionError):
                skills.reference_bindings(self.app,"mochi-local",(a["claim_id"],))
        self.app.knowledge_ledger.ingest(source_url=a["source_url"],content="new unreviewed version")
        reply = self.ask("approve review " + item["id"])["text"]
        self.assertIn("withheld reuse",reply)
        self.assertEqual(Registry(self.app.runtime.memory).items("mochi-local","skill","approved"),[])
        with self.assertRaises(PermissionError):
            self.app.decide_review_item("mochi-local","registry/"+item["id"],"approve",reason="test",operator_authorized=True)
        self.assertEqual(self.adapter.calls,0)

    def test_recall_analogy_uses_compiled_owner_note_and_reviewed_source(self):
        self.ask("Remember that the roof covers the cabin.")
        self.ask("Remember that THE ROOF covers the cabin.")
        claim = self.admit("The lid covers the jar.", "https://fixture.example/lid")
        memory = self.app.runtime.memory.records_for_agent("mochi-local")
        before = self.app.knowledge_confidence.archive_fingerprint()
        for prompt in ("Recall analogy: the roof -> the cabin; the lid -> the jar; the roof",
                       "Compare the relationship between the roof and the cabin with the relationship between the lid and the jar. What corresponds to the roof?"):
            reply = self.ask(prompt)
            reasoning = reply["reasoning"]
            self.assertEqual(reasoning["status"],"supported")
            self.assertEqual(reasoning["role"],"lid")
            self.assertEqual(reasoning["predicate"],"covers")
            self.assertEqual(len(reasoning["evidence"]),2)
            self.assertIn("owner note",reply["text"])
            self.assertIn(claim["claim_id"], [r.get("claim_id") for r in reasoning["evidence"]])
            self.assertIn("not proof",reply["text"])
        self.assertEqual(memory,self.app.runtime.memory.records_for_agent("mochi-local"))
        self.assertEqual(before,self.app.knowledge_confidence.archive_fingerprint())
        self.assertEqual(self.adapter.calls,0)

    def test_analogy_conflicts_different_predicate_and_direction_abstain(self):
        self.ask("Remember that the roof covers the cabin.")
        self.admit("The lid protects the jar.", "https://fixture.example/lid")
        q = "Recall analogy: roof -> cabin; lid -> jar; roof"
        self.assertEqual(self.ask(q)["decision"]["code"],"insufficient_evidence")
        self.assertEqual(self.ask("Recall analogy: cabin -> roof; lid -> jar; roof")["decision"]["code"],"information_gap")
        self.admit("The lid covers the jar.", "https://fixture.example/other")
        self.assertEqual(self.ask(q)["decision"]["code"],"conflicting_evidence")
        self.ask("Remember that the roof does not cover the cabin.")
        self.assertEqual(self.ask(q)["decision"]["code"],"conflicting_evidence")
        self.assertEqual(self.adapter.calls,0)

    def test_analogy_new_information_invalidates_why_and_plan_before_save(self):
        self.ask("Remember that the roof covers the cabin.")
        url="https://fixture.example/lid"
        self.admit("The lid covers the jar.",url)
        q="Recall analogy: roof -> cabin; lid -> jar; roof"
        self.assertEqual(self.ask(q)["reasoning"]["role"],"lid")
        self.assertIn("need a current recalled analogy",self.ask("Help me plan a cover using that analogy", "unrelated-session")["text"])
        self.assertIn("analogous role 'lid'",self.ask("Help me plan a cover using that analogy")["text"])
        self.app.knowledge_ledger.ingest(source_url=url,content="new unreviewed reference")
        self.assertIn("Nothing saved",self.ask("save plan")["text"])
        self.assertEqual(self.app.list_plans("mochi-local"),[])
        self.admit("The lid covers the jar.",url,content="new reviewed reference")
        self.assertEqual(self.ask(q)["reasoning"]["role"],"lid")
        self.app.knowledge_ledger.ingest(source_url=url,content="third version not reviewed")
        self.assertEqual(self.ask("Why?")["decision"]["code"],"information_gap")
        self.admit("The lid covers the jar.",url,content="third reviewed reference")
        self.ask(q)
        self.assertIn("analogous role 'lid'",self.ask("Help me plan a cover using that analogy")["text"])
        self.assertIn("Saved",self.ask("save plan")["text"])
        self.assertEqual(len(self.app.list_plans("mochi-local")),1)
        self.assertEqual(self.adapter.calls,0)

    def test_analogy_excludes_guest_notes_and_requires_owner_scope(self):
        q="Recall analogy: roof -> cabin; lid -> jar; roof"
        self.app.runtime.memory.remember("The roof covers the cabin.",agent_id="visitor",category="note")
        self.admit("The lid covers the jar.","https://fixture.example/lid")
        self.assertEqual(self.ask(q)["decision"]["code"],"information_gap")
        self.assertEqual(offline_reasoning.recalled_analogy(self.app,"visitor",q)["decision"]["code"],"reference_check_failed")
        with patch.object(self.app.runtime,"consent_ledger",object()):
            self.assertEqual(offline_reasoning.recalled_analogy(self.app,"mochi-local",q)["decision"]["code"],"reference_check_failed")
