"""Tests for provenance-linked curated knowledge reconciliation."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from mochi.evidence_review import EvidenceReviewQueue
from mochi.ingestion import KnowledgeLedger
from mochi.learning_proposals import LearningProposalStore
from mochi.knowledge_reconciliation import KnowledgeReconciliation
from mochi import knowledge_reconciliation as reconciliation


class KnowledgeReconciliationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        self.ledger = KnowledgeLedger(root / "knowledge.json")
        self.reviews = EvidenceReviewQueue(self.ledger, root / "reviews.json")
        self.proposals = LearningProposalStore(
            self.ledger, self.reviews, root / "proposals.json"
        )
        self.store = KnowledgeReconciliation(self.proposals, root / "curated.json")

    def tearDown(self):
        self.temp.cleanup()

    def _approved_proposal(self, statement, source):
        observation = self.ledger.ingest(
            source_url=source, content="Reference text supporting a candidate claim."
        )["observation"]
        review = self.reviews.review(
            observation["observation_id"], "accept_for_reference",
            reason="Reviewed as reference, not executable instructions.",
            operator_authorized=True,
        )
        proposal = self.proposals.create(
            observation["observation_id"], statement,
            rationale="Candidate statement supported by the reviewed source.",
            operator_authorized=True,
        )
        self.proposals.decide(
            proposal["proposal_id"], "approve_for_manual_use",
            reason="Approved for separate manual admission.",
            operator_authorized=True,
        )
        return proposal

    def test_only_manually_approved_proposals_can_be_admitted(self):
        proposal = self._approved_proposal(
            "Mochi stores private continuity in a local encrypted vault.",
            "https://example.org/one",
        )
        with self.assertRaises(PermissionError):
            self.store.admit_approved_proposal(
                proposal["proposal_id"], operator_authorized=False
            )
        admitted = self.store.admit_approved_proposal(
            proposal["proposal_id"], operator_authorized=True
        )
        self.assertEqual(admitted["status"], "curated_unverified")
        self.assertEqual(len(self.store.list_claims()), 1)
        with self.assertRaises(ValueError):
            self.store.admit_approved_proposal(
                proposal["proposal_id"], operator_authorized=True
            )

    def test_possible_conflict_is_reported_without_choosing_a_winner(self):
        first = self._approved_proposal(
            "Mochi stores private continuity in a local encrypted vault.",
            "https://example.org/one",
        )
        self.store.admit_approved_proposal(
            first["proposal_id"], operator_authorized=True
        )
        second = self._approved_proposal(
            "Mochi does not store private continuity in a local encrypted vault.",
            "https://example.org/two",
        )
        self.store.admit_approved_proposal(
            second["proposal_id"], operator_authorized=True
        )
        result = self.store.reconcile()
        self.assertEqual(result["claims_reviewed"], 2)
        self.assertEqual(len(result["possible_conflicts"]), 1)
        self.assertIsNone(result["possible_conflicts"][0]["resolution"])
        self.assertEqual(result["automatic_resolutions"], 0)
        self.assertEqual(len(self.store.list_claims()), 2)

    def test_reconcile_feature_budget_preserves_exhaustive_order(self):
        statements = [
            "the maple gate is open",
            "the maple gate is closed",
            "the birch gate is not open",
            "the maple gate is open",  # duplicate wording is still a separate claim
            "the birch gate is closed",  # compatible with not open
        ]
        claims = [
            {"claim_id": str(i), "statement": statement}
            for i, statement in enumerate(statements)
        ]
        expected = {
            "claims_reviewed": len(claims),
            "possible_conflicts": [
                {
                    "left_claim_id": claims[i]["claim_id"],
                    "right_claim_id": claims[j]["claim_id"],
                    "left_statement": statements[i],
                    "right_statement": statements[j],
                    "status": "possible_conflict_requires_human_review",
                    "resolution": None,
                }
                for i in range(len(claims))
                for j in range(i + 1, len(claims))
                if reconciliation._possible_conflict(statements[i], statements[j])
            ],
            "automatic_resolutions": 0,
        }
        self.assertEqual(
            [(c["left_claim_id"], c["right_claim_id"]) for c in expected["possible_conflicts"]],
            # Preserve the legacy wording heuristic's conservative review flags too.
            [("0", "1"), ("0", "2"), ("1", "3"), ("2", "3")],
        )
        chars = sum(map(len, statements))
        for count_limit, char_limit, feature_calls in (
            (len(claims), chars, len(claims)),  # exactly both limits
            (len(claims) - 1, chars, 20),  # count cutoff: all pairs
            (len(claims), chars - 1, 20),  # character cutoff: all pairs
        ):
            with self.subTest(count_limit=count_limit, char_limit=char_limit):
                with (
                    patch.object(self.store, "list_claims", return_value=claims),
                    patch.object(reconciliation, "MAX_RECONCILE_FEATURE_CLAIMS", count_limit),
                    patch.object(reconciliation, "MAX_RECONCILE_FEATURE_CHARS", char_limit),
                    patch.object(reconciliation, "_conflict_features",
                                 wraps=reconciliation._conflict_features) as extract,
                ):
                    self.assertEqual(self.store.reconcile(), expected)
                    self.assertEqual(extract.call_count, feature_calls)
        self.assertFalse(self.store.path.exists())

    def test_reconcile_empty_or_single_claim_does_not_extract_features(self):
        for claims in ([], [{"claim_id": "only", "statement": "the maple gate is open"}]):
            with self.subTest(count=len(claims)):
                with (
                    patch.object(self.store, "list_claims", return_value=claims),
                    patch.object(reconciliation, "_conflict_features",
                                 wraps=reconciliation._conflict_features) as extract,
                ):
                    self.assertEqual(self.store.reconcile(), {
                        "claims_reviewed": len(claims),
                        "possible_conflicts": [],
                        "automatic_resolutions": 0,
                    })
                    extract.assert_not_called()
        self.assertFalse(self.store.path.exists())

    def test_changed_source_blocks_admission(self):
        proposal = self._approved_proposal(
            "Mochi stores private continuity in a local encrypted vault.",
            "https://example.org/one",
        )
        self.ledger.ingest(
            source_url="https://example.org/one",
            content="The source has since been revised.",
        )
        with self.assertRaises(ValueError):
            self.store.admit_approved_proposal(
                proposal["proposal_id"], operator_authorized=True
            )

    def test_audit_tampering_blocks_claim_reads(self):
        proposal = self._approved_proposal(
            "Mochi stores private continuity in a local encrypted vault.",
            "https://example.org/one",
        )
        self.store.admit_approved_proposal(
            proposal["proposal_id"], operator_authorized=True
        )
        data = json.loads(self.store.path.read_text(encoding="utf-8"))
        data["events"][0]["statement"] = "tampered"
        self.store.path.write_text(json.dumps(data), encoding="utf-8")
        with self.assertRaises(ValueError):
            self.store.list_claims()


if __name__ == "__main__":
    unittest.main()
