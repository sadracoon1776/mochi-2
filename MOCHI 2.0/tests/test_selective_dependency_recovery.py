"""Fresh reviewed chain recovery tests through the real local HTTP entrypoint."""
import json
import os
import tempfile
import threading
import unittest
from http.server import HTTPServer
from pathlib import Path
from urllib.request import Request, build_opener, ProxyHandler
from unittest.mock import patch

from mochi.application import MochiApplication
from mochi_model import brain, interface, offline_reasoning, talk
from run import build_runtime


QUESTION = "Which region contains the archive storing the jade folios?"
OTHER_QUESTION = "Which province contains the archive storing the violet tapestries?"


class NoModel:
    def generate(self, **kwargs):
        raise AssertionError("Reviewed chain must not call native model")


class SelectiveRecoveryTests(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, {"MOCHI_BRAIN": "off", "MOCHI_OFFLINE_LOCK": "1",
                                     "MOCHI_ALLOW_LOCAL_OLLAMA": "0", "MOCHI_REVIEWED_REASONING": "on"})
        env.start()
        self.addCleanup(env.stop)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        talk.STATES.clear()
        self.app = MochiApplication(build_runtime(Path(self.tmp.name)))
        self.adapter = brain.BrainAdapter(NoModel())
        self.adapter.reference_expression = lambda q, a: brain._reference_expression(self.app, "mochi-local", q, a)
        self.app.review_context_source = lambda owner, q, h, b: brain.select_review_context(self.app, q, h, b)
        self.app.connect_agent(agent_id="mochi-local", identity={"name": "Mochi"},
                               adapter=self.adapter, consent=True, operator_authorized=True,
                               declared_capabilities=["text_generation"])
        self.app.model_info = {"provider": "local", "model": "test"}
        handler = type("RecoveryHandler", (interface.InterfaceHandler,), {"application": self.app})
        http = HTTPServer(("127.0.0.1", 0), handler)
        worker = threading.Thread(target=http.serve_forever, daemon=True)
        worker.start()
        self.addCleanup(http.server_close)
        self.addCleanup(worker.join, 2)
        self.addCleanup(http.shutdown)
        self.url = f"http://127.0.0.1:{http.server_port}/chat"
        self.opener = build_opener(ProxyHandler({}))

    def request(self, prompt):
        body = json.dumps({"prompt": prompt, "session_id": "dependency-recovery-fixture"}).encode()
        with self.opener.open(Request(self.url, body, {"Content-Type": "application/json"}), timeout=20) as response:
            return json.load(response)

    def ask(self, prompt):
        with patch.object(brain, "ask", side_effect=AssertionError("Provider forbidden")):
            return self.request(prompt)["text"]

    def admit(self, statement, slug, content=None):
        url = "https://" + slug + ".fixture.example/report"
        observation = self.app.knowledge_ledger.ingest(source_url=url, content=content or statement)["observation"]
        self.app.review_evidence(observation["observation_id"], "accept_for_reference",
                                 reason="Fresh synthetic fixture", operator_authorized=True)
        proposal = self.app.create_learning_proposal(observation["observation_id"], statement,
                      rationale="Fresh synthetic fixture", operator_authorized=True)
        self.app.decide_learning_proposal(proposal["proposal_id"], "approve_for_manual_use",
                                         reason="Fixture", operator_authorized=True)
        return self.app.admit_learning_proposal(proposal["proposal_id"], operator_authorized=True)

    def supersede(self, slug):
        self.app.knowledge_ledger.ingest(source_url="https://" + slug + ".fixture.example/report",
                                         content="New revision awaiting manual review.")

    def live_chain(self):
        return [
            self.admit("The jade folios are stored at the Ivory Jasper Archive.", "storage-live"),
            self.admit("The Ivory Jasper Archive is located in the Willow Hollow district.", "archive-live"),
            self.admit("The Willow Hollow district lies in the Meadow Bloom region.", "district-live"),
        ]

    def dead_chain(self):
        old = self.admit("The jade folios are stored at the Garnet Rook Archive.", "storage-old")
        self.admit("The Garnet Rook Archive is in the Pomegranate Grove district.", "archive-old")
        self.admit("The Pomegranate Grove district is in the Crimson Vale region.", "district-old")
        self.admit("The Pomegranate Grove district is not in the Crimson Vale region.", "district-negative")
        return old

    def independent_chain(self):
        return [
            self.admit("The violet tapestries are stored at the Quartz Tower Archive.", "other-a"),
            self.admit("The Quartz Tower Archive is located in the Ocean Reef district.", "other-b"),
            self.admit("The Ocean Reef district is in the Opal Shale province.", "other-c"),
        ]

    def snapshot(self):
        c = self.app.knowledge_confidence
        return {p: p.read_bytes() for p in (c.ledger.path, c.reviews.path, c.reconciliation.path,
                  c.reconciliation.proposals.path)}

    def test_stale_first_hop_does_not_activate_conflicting_dead_branch(self):
        old = self.dead_chain()
        live = self.live_chain()
        other = self.independent_chain()
        self.assertIn("competing values", self.ask(QUESTION))
        original_records = self.app.knowledge_confidence.reconciliation.list_claims()
        other_before = self.ask(OTHER_QUESTION)
        self.assertIn("the province is Opal Shale", other_before)
        self.supersede("storage-old")
        before = self.snapshot()
        with patch.object(self.app.knowledge_confidence, "_evidence",
                          wraps=self.app.knowledge_confidence._evidence) as observed:
            answer = self.ask(QUESTION)
        self.assertIn("the region is Meadow Bloom", answer)
        self.assertNotIn("Garnet Rook", answer)
        self.assertNotIn("Crimson Vale", answer)
        checked = {call.args[0]["claim_id"] for call in observed.call_args_list}
        self.assertNotIn(other[0]["claim_id"], checked)
        for row in live:
            self.assertIn(row["claim_id"], checked)
        self.assertIn(old["claim_id"],checked) # invalidated first hop checked
        self.assertEqual(before, self.snapshot())
        self.assertEqual(original_records, self.app.knowledge_confidence.reconciliation.list_claims())
        self.assertEqual(other_before, self.ask(OTHER_QUESTION))

    def test_surviving_independent_root_and_real_conflict(self):
        first, second, third = self.live_chain()
        duplicate = self.admit(first["statement"], "storage-copy", content="Independent synthetic statement text.")
        self.assertIn("the region is Meadow Bloom", self.ask(QUESTION))
        self.supersede("storage-live")
        result = offline_reasoning.reviewed_chain(self.app, "mochi-local", QUESTION)
        self.assertEqual(result.status, "supported")
        ids = {r.claim_id for r in result.source_rows}
        self.assertIn(duplicate["claim_id"], ids)
        self.assertNotIn(first["claim_id"], ids)
        self.admit("The Willow Hollow district is not in the Meadow Bloom region.", "live-negative")
        self.assertIn("competing values", self.ask(QUESTION))
        self.supersede("live-negative")
        self.assertIn("the region is Meadow Bloom", self.ask(QUESTION))
        self.supersede("storage-copy")
        self.assertIn("don't have all", self.ask(QUESTION))

    def test_dead_downstream_does_not_exhaust_current_frontier_budget(self):
        self.admit("The jade folios are stored at the Garnet Rook Archive.", "storage-old")
        self.live_chain()
        for n, letter in enumerate("abcdefghijklmnopqrstuvwxyz"):
            self.admit(f"The Garnet Rook Archive is in the {letter.upper()}a Cedar district.", f"excess-a{n}")
        for n, letter in enumerate("abcdefgh"):
            self.admit(f"The Garnet Rook Archive is in the {letter.upper()}b Fir district.", f"excess-b{n}")
        self.supersede("storage-old")
        self.assertIn("the region is Meadow Bloom", self.ask(QUESTION))
        self.admit("The jade folios are stored at the Garnet Rook Archive.", "storage-old", "Reviewed return.")
        self.assertIn("evidence budget", self.ask(QUESTION))

    def test_preflight_preserves_runtime_dispatch_and_rechecks_archive(self):
        self.live_chain()
        with patch.object(self.app.runtime, "dispatch", wraps=self.app.runtime.dispatch) as dispatch, \
             patch.object(offline_reasoning, "reviewed_chain", wraps=offline_reasoning.reviewed_chain) as proof, \
             patch.object(brain, "ask", side_effect=AssertionError("Provider forbidden")):
            reply = self.request(QUESTION)
        self.assertEqual(reply["status"], "completed")
        self.assertTrue(reply["request_id"])
        self.assertIn("the region is Meadow Bloom", reply["text"])
        dispatch.assert_called_once()
        proof.assert_called_once()
        self.assertIsNone(brain._turn_roster.get())
        original = self.adapter.reference_expression
        def changed(q, a):
            self.supersede("district-live")
            return original(q, a)
        self.adapter.reference_expression = changed
        reply = self.ask(QUESTION)
        self.assertIn("changed", reply)
        self.assertNotIn("Meadow Bloom", reply)
        self.adapter.reference_expression = original
        self.assertIn("don't have all", self.ask(QUESTION))

    def test_preflight_cannot_bypass_consent_or_optional_expression_validation(self):
        self.live_chain()
        original = self.adapter.reference_expression
        def consent_changed(q, a):
            with patch.object(self.app.runtime, "consent_ledger", object()):
                return original(q, a)
        self.adapter.reference_expression = consent_changed
        reply = self.ask(QUESTION)
        self.assertIn("no longer available", reply)
        self.assertNotIn("Meadow Bloom", reply)
        self.adapter.reference_expression = original
        with patch.dict(os.environ, {"MOCHI_OFFLINE_LOCK": "0"}), \
             patch.object(brain, "_choose", return_value=("fixture-local", None)), \
             patch.object(brain, "ask", return_value="The region is Meadow Bloom, on Mars.") as provider:
            reply = self.request(QUESTION)["text"]
        self.assertIn("Meadow Bloom", reply)
        self.assertNotIn("Mars", reply)
        provider.assert_called_once()
        self.assertEqual(provider.call_args.kwargs["max_tokens"], 64)
        self.assertNotIn("jade folios", str(provider.call_args))
        self.assertNotIn("fixture.example", str(provider.call_args))

    def test_targeted_conflict_assessment_matches_full_without_hashing_unrelated(self):
        first, second, third = self.live_chain()
        other = self.independent_chain()
        negative = self.admit("The Willow Hollow district is not in the Meadow Bloom region.", "live-negative")
        c = self.app.knowledge_confidence
        full = c.assess_all()
        expected = [row for row in full if row["claim_id"] == third["claim_id"]]
        with patch.object(c, "_evidence", wraps=c._evidence) as observed:
            scoped = c.assess_all(selected_ids=(third["claim_id"],))
        self.assertEqual(scoped, expected)
        self.assertTrue(scoped[0]["has_conflicts"])
        ids = {call.args[0]["claim_id"] for call in observed.call_args_list}
        self.assertIn(negative["claim_id"], ids)
        self.assertNotIn(other[0]["claim_id"], ids)


if __name__ == "__main__":
    unittest.main()
