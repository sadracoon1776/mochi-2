"""Tests for explainable knowledge confidence and source coverage."""
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from mochi.evidence_review import EvidenceReviewQueue
from mochi.ingestion import KnowledgeLedger
from mochi.learning_proposals import LearningProposalStore
from mochi.knowledge_reconciliation import KnowledgeReconciliation
from mochi.knowledge_confidence import KnowledgeConfidence


class KnowledgeConfidenceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        self.ledger = KnowledgeLedger(root / "knowledge.json")
        self.reviews = EvidenceReviewQueue(self.ledger, root / "reviews.json")
        self.proposals = LearningProposalStore(self.ledger, self.reviews, root / "proposals.json")
        self.reconciliation = KnowledgeReconciliation(self.proposals, root / "curated.json")
        self.now = datetime(2026, 12, 25, tzinfo=timezone.utc)
        self.assessor = KnowledgeConfidence(
            self.reconciliation, self.ledger, self.reviews, clock=lambda: self.now
        )

    def tearDown(self):
        self.temp.cleanup()

    def _admit(self, statement, url, *, fetched_at=None, content=None):
        observation = self.ledger.ingest(
            source_url=url,
            content=content or "A reviewed reference containing supporting material.",
            fetched_at=fetched_at or self.now.isoformat(),
        )["observation"]
        self.reviews.review(
            observation["observation_id"], "accept_for_reference",
            reason="Reviewed as reference material only.",
            operator_authorized=True,
        )
        proposal = self.proposals.create(
            observation["observation_id"], statement,
            rationale="Candidate statement for confidence assessment.",
            operator_authorized=True,
        )
        self.proposals.decide(
            proposal["proposal_id"], "approve_for_manual_use",
            reason="Approved for separate manual admission.",
            operator_authorized=True,
        )
        return self.reconciliation.admit_approved_proposal(
            proposal["proposal_id"], operator_authorized=True
        )

    def test_one_source_is_reported_without_claiming_truth(self):
        claim = self._admit(
            "Mochi stores private continuity in a local encrypted vault.",
            "https://one.example.org/reference",
        )
        result = self.assessor.assess(claim["claim_id"])
        self.assertEqual(result["confidence_status"], "single_source")
        self.assertEqual(result["source_count"], 1)
        self.assertIn("not factual truth", result["reliability_note"])

    def test_matching_claims_from_distinct_hosts_and_content_count_as_distinct(self):
        statement = "Mochi stores private continuity in a local encrypted vault."
        first = self._admit(statement, "https://one.example.org/reference")
        self._admit(statement, "https://two.example.net/reference", content="A different reference reporting this statement.")
        result = self.assessor.assess(first["claim_id"])
        self.assertEqual(result["confidence_status"], "multiple_independent_sources")
        self.assertEqual(result["independent_source_count"], 2)

    def test_exact_copies_on_distinct_hosts_do_not_count_twice(self):
        first = self._admit("The garden valve is open.", "https://one.example.org/a")
        self._admit("The garden valve is open.", "https://two.example.net/b")
        result = self.assessor.assess(first["claim_id"])
        self.assertEqual(result["confidence_status"], "single_source")
        self.assertEqual(result["source_count"], 2)
        self.assertEqual(result["independent_source_count"], 1)

    def test_old_conflict_is_historical_not_current(self):
        old = self._admit("The garden valve is closed.", "https://one.example.org/a",
                          fetched_at=(self.now - timedelta(days=500)).isoformat())
        fresh = self._admit("The garden valve is open.", "https://two.example.net/b")
        result = self.assessor.assess(fresh["claim_id"])
        self.assertEqual(result["confidence_status"], "single_source")
        self.assertEqual(result["conflicts_with"], [])
        historical = self.assessor.assess(old["claim_id"])
        self.assertEqual(historical["confidence_status"], "outdated")
        self.assertEqual(historical["conflicts_with"], [])

    def test_assessment_refuses_changed_archive(self):
        from unittest.mock import patch
        claim = self._admit("The garden valve is open.", "https://one.example.org/a")
        with patch.object(self.assessor, "archive_fingerprint", side_effect=[("before",), ("after",)]):
            with self.assertRaisesRegex(ValueError, "changed"):
                self.assessor.assess(claim["claim_id"])

    def test_conflicting_claims_are_flagged_not_resolved(self):
        first = self._admit(
            "Mochi stores private continuity in a local encrypted vault.",
            "https://one.example.org/reference",
        )
        self._admit(
            "Mochi does not store private continuity in a local encrypted vault.",
            "https://two.example.net/reference",
        )
        result = self.assessor.assess(first["claim_id"])
        self.assertEqual(result["confidence_status"], "conflicting_sources")
        self.assertTrue(result["conflicts_with"])

    def test_old_evidence_is_outdated(self):
        old = (self.now - timedelta(days=500)).isoformat()
        claim = self._admit(
            "Mochi stores private continuity in a local encrypted vault.",
            "https://one.example.org/reference", fetched_at=old,
        )
        result = self.assessor.assess(claim["claim_id"])
        self.assertEqual(result["confidence_status"], "outdated")
        self.assertGreater(result["newest_source_age_days"], result["max_age_days"])

    def test_superseded_evidence_is_never_verified(self):
        claim = self._admit(
            "Mochi stores private continuity in a local encrypted vault.",
            "https://one.example.org/reference",
        )
        self.ledger.ingest(
            source_url="https://one.example.org/reference",
            content="A newer version of the source without the earlier statement.",
            fetched_at=self.now.isoformat(),
        )
        result = self.assessor.assess(claim["claim_id"])
        self.assertEqual(result["confidence_status"], "never_verified")
        self.assertEqual(result["reason"], "source_revision_superseded")

    def test_reviewed_focus_projects_only_explicit_current_claims(self):
        a = self._admit("The garden valve is open.", "https://one.example.org/valve")
        duplicate = self._admit("The garden valve is open.", "https://two.example.org/copy")
        unrelated = self._admit("The pipe is copper.", "https://three.example.org/pipe")
        from mochi.knowledge_confidence import reason_snapshot
        before = {p: p.read_bytes() for p in (self.ledger.path, self.reviews.path,
                 self.proposals.path, self.reconciliation.path)}
        view = self.assessor.reviewed_focus("garden", (a["claim_id"], duplicate["claim_id"]), operator_authorized=True)
        self.assertEqual(len(view.lineage), 2)
        self.assertEqual(len(view.premises), 1)  # identical content digest, exact statement
        self.assertEqual(len(view.focus), 1)
        self.assertNotIn(unrelated["claim_id"], {row.claim_id for row in view.lineage})
        root = view.lineage[0]
        self.assertEqual(root.review_id, a["review_id"])
        self.assertEqual(root.observation_id, a["observation_id"])
        self.assertEqual(root.content_hash, a["content_hash"])
        self.assertEqual(root.statement, a["statement"])
        result = reason_snapshot(view.scope, view.premises, view.current_revisions, (), focus=view.focus)
        self.assertEqual(result.status(root.claim_key), "supported")
        self.assertEqual({p: p.read_bytes() for p in before}, before)
        with self.assertRaises(PermissionError):
            self.assessor.reviewed_focus("garden", (a["claim_id"],), operator_authorized=False)

    def test_reviewed_focus_invalidates_old_or_retired_records(self):
        a = self._admit("The garden valve is open.", "https://one.example.org/valve")
        old = self._admit("The old pipe is copper.", "https://two.example.org/pipe",
                          fetched_at=(self.now - timedelta(days=500)).isoformat())
        self.ledger.ingest(source_url=a["source_url"], content="Revised valve report.", fetched_at=self.now.isoformat())
        view = self.assessor.reviewed_focus("garden", (a["claim_id"], old["claim_id"]), operator_authorized=True)
        self.assertEqual(view.premises, ())
        self.assertEqual(dict(view.withheld)[a["claim_id"]], "source_revision_superseded")
        self.assertEqual(dict(view.withheld)[old["claim_id"]], "source_outdated")
        active = self._admit("The fresh pipe is copper.", "https://three.example.org/fresh")
        self.reconciliation.decide_lifecycle(active["claim_id"], "retire", reason="Correction",
                                             operator_authorized=True, ledger=self.ledger)
        self.assertEqual(dict(self.assessor.reviewed_focus("garden", (active["claim_id"],), operator_authorized=True).withheld)[active["claim_id"]], "claim_not_active")

    def test_reviewed_focus_rejects_corrupted_source_bytes(self):
        import json
        a = self._admit("The valve is open.", "https://one.example.org/valve")
        data = json.loads(self.ledger.path.read_text())
        data["observations"][0]["content"] = "Changed without a new hash"
        self.ledger.path.write_text(json.dumps(data))
        view = self.assessor.reviewed_focus("garden", (a["claim_id"],), operator_authorized=True)
        self.assertEqual(view.premises, ())
        self.assertEqual(dict(view.withheld)[a["claim_id"]], "source_content_hash_invalid")
        assessment = self.assessor.assess(a["claim_id"])
        self.assertEqual(assessment["confidence_status"], "never_verified")
        self.assertEqual(assessment["reason"], "source_content_hash_invalid")
        with self.assertRaises(KeyError):
            self.assessor.reviewed_focus("garden", ("claim-absent",), operator_authorized=True)

    def test_owner_shadow_panel_shows_only_explicit_review_lineage(self):
        from mochi.application import MochiApplication
        from mochi_model import panel
        from run import build_runtime
        a = self._admit("The garden valve is open.", "https://one.example.org/valve")
        other = self._admit("The pipe is copper.", "https://two.example.org/pipe")
        app = MochiApplication(build_runtime(Path(self.temp.name) / "panel-state"))
        app.knowledge_reconciliation = self.reconciliation
        app.knowledge_confidence = self.assessor
        before = app.runtime.memory.records_for_agent("mochi-local")
        reply = panel.handle(app, "mochi-local", "Reason shadow: " + a["claim_id"])
        self.assertIn(a["review_id"], reply)
        self.assertIn(a["content_hash"], reply)
        self.assertIn("not verified factual truth", reply)
        self.assertNotIn(other["claim_id"], reply)
        self.assertEqual(app.runtime.memory.records_for_agent("mochi-local"), before)
        with self.assertRaises(PermissionError):
            panel.handle(app, "visitor-agent", "Reason shadow: " + a["claim_id"])

    def test_feature_reuse_preserves_conflict_rules_without_reusing_evidence(self):
        from unittest.mock import patch
        from mochi import knowledge_confidence as module
        a = self._admit("The bridge valve is open.", "https://sample.example.org/a")
        b = self._admit("The bridge valve is closed.", "https://sample.example.net/b")
        c = self._admit("The bridge valve is locked.", "https://sample.example.com/c")
        # All three claims participate, but each immutable wording signature
        # is computed once within a fresh assessment, not per pair.
        with patch.object(module, "_conflict_features", wraps=module._conflict_features) as signature:
            result = self.assessor.assess_all()
            self.assertEqual(signature.call_count, 3)
            self.assessor.assess_all()
            self.assertEqual(signature.call_count, 6)
        rows = {row["claim_id"]:row for row in result}
        self.assertIn(b["claim_id"],rows[a["claim_id"]]["conflicts_with"])
        self.assertNotIn(c["claim_id"],rows[a["claim_id"]]["conflicts_with"])
        self.ledger.ingest(source_url="https://sample.example.net/b",content="Updated observation.",fetched_at=self.now.isoformat())
        updated = {r["claim_id"]:r for r in self.assessor.assess_all()}
        self.assertEqual(updated[b["claim_id"]]["confidence_status"],"never_verified")
        self.assertNotIn(b["claim_id"],updated[a["claim_id"]]["conflicts_with"])
        self.now += timedelta(days=366)
        expired = self.assessor.assess_all()
        self.assertEqual(expired[0]["confidence_status"],"outdated")

    def test_unknown_claim_is_rejected(self):
        with self.assertRaises(KeyError):
            self.assessor.assess("claim-does-not-exist")


if __name__ == "__main__":
    unittest.main()
