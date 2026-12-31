"""Bounded three-hop reference paths; no provider, write, or alternate truth."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from mochi.application import MochiApplication
from mochi_model import brain, offline_reasoning, talk
from run import build_runtime


class NoModel:
    def generate(self, **kwargs):
        raise AssertionError("Reviewed reference demand must be answered on host")


class ReviewedLongChainTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.start()
        env = patch.dict(os.environ, {
            "MOCHI_BRAIN": "off", "MOCHI_OFFLINE_LOCK": "1",
            "MOCHI_REVIEWED_REASONING": "on",
        })
        env.start()
        self.addCleanup(env.stop)
        self.add("The silver engravings are stored at the Cedar Archive.", "objects")
        self.add("The Cedar Archive is in the Snowdrop district.", "archive")

    def start(self):
        self.app = MochiApplication(build_runtime(Path(self.tmp.name)))
        self.adapter = brain.BrainAdapter(NoModel())
        self.adapter.reference_expression = lambda q, a: brain._reference_expression(
            self.app, "mochi-local", q, a)
        self.app.connect_agent(agent_id="mochi-local", identity={"name": "Mochi"},
                               adapter=self.adapter, consent=True,
                               operator_authorized=True, declared_capabilities=["text_generation"])
        self.app.review_context_source = lambda owner, q, h, b: brain.select_review_context(
            self.app, q, h, b)
        talk.STATES.clear()

    def ingest(self, statement, slug):
        self.app.knowledge_ledger.ingest(
            source_url=f"https://{slug}.fixture.example/ref", content=statement)
        return len(self.app.knowledge_ledger.list_observations())

    def add(self, statement, slug):
        n = self.ingest(statement, slug)
        self.assertIn("Trusted", self.ask(f"trust source {n}"))
        self.assertIn("Fact saved", self.ask(f"fact from {n} = {statement}"))

    def ask(self, question, session="long-chain"):
        with patch.object(brain, "ask", side_effect=AssertionError("Provider forbidden")):
            return talk.respond(self.app, "mochi-local", question, session_id=session)["text"]

    def test_three_roots_and_restart(self):
        self.add("The Snowdrop district lies in the Hazel region.", "district")
        q = "Which region contains the archive storing the silver engravings?"
        before = self.app.runtime.memory.records_for_agent("mochi-local")
        fingerprint = self.app.knowledge_confidence.archive_fingerprint()
        answer = self.ask(q)
        self.assertIn("the region is Hazel", answer)
        for slug in ("objects", "archive", "district"):
            self.assertIn(f"{slug}.fixture.example", answer)
        proof = offline_reasoning.reviewed_chain(self.app, "mochi-local", q)
        self.assertEqual(proof.basis_size, 3)
        self.assertEqual(proof.status, "supported")
        self.assertEqual(before, self.app.runtime.memory.records_for_agent("mochi-local"))
        self.assertEqual(fingerprint, self.app.knowledge_confidence.archive_fingerprint())
        self.start()
        self.assertEqual(answer, self.ask(q))

    def test_exact_basis_roots_compact_duplicate_sources_without_removing_archive(self):
        self.add("The Snowdrop district lies in the Hazel region.","district")
        sources=[("The silver engravings are stored at the Cedar Archive.","objects"),
                 ("The Cedar Archive is in the Snowdrop district.","archive"),
                 ("The Snowdrop district lies in the Hazel region.","district")]
        for statement,slug in sources:
            for i in range(3):
                self.add(statement,f"{slug}-copy-{i}")
        q="Which region contains the archive storing the silver engravings?"
        before=self.app.knowledge_confidence.archive_fingerprint()
        memory=self.app.runtime.memory.records_for_agent("mochi-local")
        proof=offline_reasoning.reviewed_chain(self.app,"mochi-local",q)
        self.assertEqual(proof.status,"supported")
        self.assertEqual(len(proof.source_rows),3)
        self.assertEqual(set(proof.basis_roots),{("content:"+r.content_hash,r.content_hash,r.claim_key) for r in proof.source_rows})
        self.assertEqual(proof.basis_shape["proof_bases"],1)
        self.assertEqual(proof.basis_shape["shared_origin_count"],3)
        self.assertFalse(proof.basis_shape["has_disjoint_origin_sets"])
        self.assertIn("the region is Hazel",self.ask(q))
        self.assertEqual(before,self.app.knowledge_confidence.archive_fingerprint())
        self.assertEqual(memory,self.app.runtime.memory.records_for_agent("mochi-local"))

    def test_alternative_content_retains_basis_shape_and_exact_selected_root(self):
        statement="The Snowdrop district lies in the Hazel region."
        self.add(statement,"district")
        self.app.knowledge_ledger.ingest(source_url="https://alternate.fixture.example/ref",
                                         content=statement+" Additional context for this fixture.")
        n=len(self.app.knowledge_ledger.list_observations())
        self.assertIn("Trusted",self.ask(f"trust source {n}"))
        self.assertIn("Fact saved",self.ask(f"fact from {n} = {statement}"))
        proof=offline_reasoning.reviewed_chain(self.app,"mochi-local",
                    "Which region contains the archive storing the silver engravings?")
        self.assertEqual(proof.status,"supported")
        self.assertEqual(len(proof.source_rows),3)
        self.assertEqual(proof.basis_shape["proof_bases"],2)
        self.assertEqual(proof.basis_shape["shared_origin_count"],2)
        self.assertFalse(proof.basis_shape["has_disjoint_origin_sets"])
        self.assertEqual(set(proof.basis_roots),{("content:"+r.content_hash,r.content_hash,r.claim_key) for r in proof.source_rows})

    def test_region_and_province_never_interchangeable(self):
        self.add("The Snowdrop district is in the Hazel region.", "region")
        q = "According to my reviewed sources, in which province is the archive that stores the silver engravings?"
        self.assertIn("don't have all", self.ask(q))
        self.add("The Snowdrop district is within the Willow province.", "province")
        self.assertIn("the province is Willow", self.ask(q))
        self.assertIn("the district is Snowdrop", self.ask("Which district contains the archive storing the silver engravings?"))

    def test_missing_or_unreviewed_third_link_withheld(self):
        self.ingest("The Snowdrop district is in the Hazel region.", "unapproved")
        q = "According to my reviewed sources, which region contains the archive storing the silver engravings?"
        self.assertNotIn("Hazel", self.ask(q))
        self.assertIn("don't have all", self.ask(q))

    def test_last_hop_conflict_withheld(self):
        self.add("The Snowdrop district is in the Hazel region.", "one")
        self.add("The Snowdrop district is in the Moss region.", "two")
        q = "Which region contains the archive storing the silver engravings?"
        answer = self.ask(q)
        self.assertIn("competing values", answer)
        self.assertNotIn("Hazel", answer)
        self.assertNotIn("Moss", answer)

    def test_nonpositive_conflict_and_superseded_last_hop(self):
        self.add("The Snowdrop district is in the Hazel region.", "district")
        q = "Which region contains the archive storing the silver engravings?"
        self.ingest("The Snowdrop district is in the Moss region.", "district")
        self.assertIn("don't have all", self.ask(q))
        self.add("The Snowdrop district is in the Moss region.", "district")
        self.assertIn("the region is Moss", self.ask(q))
        self.add("The Snowdrop district is not in the Moss region.", "negative")
        self.assertIn("competing values", self.ask(q))

    def test_intermediate_disagreement_with_incomplete_branch(self):
        self.add("The Cedar Archive is in the Tulip district.", "competing")
        self.add("The Snowdrop district is in the Hazel region.", "district")
        q = "Which region contains the archive storing the silver engravings?"
        self.assertIn("competing values", self.ask(q))

    def test_targeted_assessment_preserves_unselected_conflict_and_freshness(self):
        self.add("The Snowdrop district is in the Hazel region.", "district")
        self.add("The Snowdrop district is not in the Hazel region.", "negative")
        confidence = self.app.knowledge_confidence
        wanted = next(row["claim_id"] for row in confidence.reconciliation.list_claims()
                     if row["statement"] == "The Snowdrop district is in the Hazel region.")
        def compare():
            full = confidence.assess_all()
            scoped = confidence.assess_all(selected_ids=(wanted,))
            self.assertEqual(scoped, [r for r in full if r["claim_id"] == wanted])
            return scoped[0]
        self.assertTrue(compare()["has_conflicts"])
        self.ingest("Updated independent statement.", "negative")
        self.assertFalse(compare()["has_conflicts"])
        with self.assertRaises(KeyError):
            confidence.assess_all(selected_ids=("no-such-claim",))
        with self.assertRaises(ValueError):
            confidence.assess_all(selected_ids=(wanted, wanted))

    def test_typo_hypothetical_or_unrelated_demand_unrecognized(self):
        for question in (
            "Which region used to contain the archive storing the silver engravings?",
            "Which region contains the archive storing the silver engravings if it moved?",
            "What is the average temperature?",
        ):
            # Refusal is handled by an ordinary path, not this scoped proof.
            self.assertIsNone(offline_reasoning.reviewed_chain(self.app, "mochi-local", question))


if __name__ == "__main__":
    unittest.main()
