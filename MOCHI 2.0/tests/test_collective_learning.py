"""Tests for provenance-preserving collective knowledge exchange."""
from __future__ import annotations

import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from mochi.collective_learning import CollectiveKnowledgeStore


def evidence(agent, label):
    content = f"independently captured evidence: {label}"
    return {
        "evidence_id": hashlib.sha256(f"{agent}:{label}".encode()).hexdigest()[:32],
        "sha256": hashlib.sha256(content.encode()).hexdigest(),
        "source_uri": f"test://{label}",
        "source_type": "test-fixture",
        "captured_at": "2026-12-29T00:00:00+00:00",
        "content": content,
    }


class CollectiveKnowledgeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / "collective.json"
        self.registered = {
            ("agent-a", evidence("agent-a", "origin")["evidence_id"]): evidence("agent-a", "origin"),
            ("agent-b", evidence("agent-b", "review")["evidence_id"]): evidence("agent-b", "review"),
        }

        def resolve(owner, reference):
            record = self.registered.get((owner, reference["evidence_id"]))
            if record is None:
                raise KeyError("Evidence is not in this agent's private register.")
            return record

        self.store = CollectiveKnowledgeStore(self.path, evidence_resolver=resolve)
        self.origin = evidence("agent-a", "origin")
        self.review = evidence("agent-b", "review")
        self.origin_ref = {key: self.origin[key] for key in (
            "evidence_id", "sha256", "source_uri", "source_type", "captured_at"
        )}
        self.review_ref = {key: self.review[key] for key in (
            "evidence_id", "sha256", "source_uri", "source_type", "captured_at"
        )}

    def tearDown(self):
        self.temp.cleanup()

    def publish(self):
        return self.store.publish(
            "agent-a", "A testable knowledge claim.",
            "A bounded summary with source attribution.",
            [self.origin_ref],
        )

    def test_publish_quarantines_and_preserves_origin(self):
        item = self.publish()
        self.assertEqual(item["status"], "pending_independent_review")
        self.assertEqual(item["author_agent_id"], "agent-a")
        self.assertEqual(item["evidence_refs"], [self.origin_ref])
        self.assertEqual(item["trust"], "untrusted")
        self.assertFalse(item["execution_authorized"])
        self.assertFalse(item["memory_write_authorized"])
        self.assertEqual(len(item["provenance"]), 1)

    def test_author_cannot_review_own_package(self):
        item = self.publish()
        with self.assertRaises(PermissionError):
            self.store.review(
                item["package_id"], "agent-a", [self.origin_ref],
                decision="validate", reason="Self-review is forbidden.",
                operator_authorized=True,
            )

    def test_review_requires_operator_and_independent_registered_evidence(self):
        item = self.publish()
        with self.assertRaises(PermissionError):
            self.store.review(
                item["package_id"], "agent-b", [self.review_ref],
                decision="validate", reason="Evidence checked.",
                operator_authorized=False,
            )
        with self.assertRaises(PermissionError):
            self.store.review(
                item["package_id"], "agent-b", [self.origin_ref],
                decision="validate", reason="Wrong workspace evidence.",
                operator_authorized=True,
            )

    def test_independent_validation_is_reference_only(self):
        item = self.publish()
        result = self.store.review(
            item["package_id"], "agent-b", [self.review_ref],
            decision="validate", reason="Independently corroborated.",
            operator_authorized=True,
        )
        self.assertEqual(result["status"], "validated_for_reference")
        self.assertEqual(result["trust"], "validated_reference")
        self.assertFalse(result["execution_authorized"])
        self.assertFalse(result["memory_write_authorized"])
        self.assertEqual(result["provenance"][-1]["agent_id"], "agent-b")
        self.assertEqual(self.store.get_validated(item["package_id"])["claim"], item["claim"])

    def test_rejected_package_never_appears_as_validated(self):
        item = self.publish()
        result = self.store.review(
            item["package_id"], "agent-b", [self.review_ref],
            decision="reject", reason="Contradicted by independent evidence.",
            operator_authorized=True,
        )
        self.assertEqual(result["status"], "rejected")
        with self.assertRaises(PermissionError):
            self.store.get_validated(item["package_id"])

    def test_package_tampering_blocks_review(self):
        item = self.publish()
        data = json.loads(self.path.read_text())
        data["packages"][0]["claim"] = "Tampered claim."
        self.path.write_text(json.dumps(data))
        with self.assertRaises(PermissionError):
            self.store.review(
                item["package_id"], "agent-b", [self.review_ref],
                decision="validate", reason="Attempted validation.",
                operator_authorized=True,
            )

    def test_status_tampering_cannot_promote_unreviewed_package(self):
        item = self.publish()
        data = json.loads(self.path.read_text())
        data["packages"][0]["status"] = "validated_for_reference"
        data["packages"][0]["trust"] = "validated_reference"
        self.path.write_text(json.dumps(data))
        with self.assertRaises(PermissionError):
            self.store.get_validated(item["package_id"])

    def test_provenance_chain_tampering_is_detected_on_read(self):
        item = self.publish()
        self.store.review(
            item["package_id"], "agent-b", [self.review_ref],
            decision="validate", reason="Independent review.",
            operator_authorized=True,
        )
        data = json.loads(self.path.read_text())
        data["packages"][0]["provenance"][0]["agent_id"] = "forged-agent"
        self.path.write_text(json.dumps(data))
        with self.assertRaises(PermissionError):
            self.store.get_validated(item["package_id"])

    def test_review_is_single_use_and_store_survives_restart(self):
        item = self.publish()
        self.store.review(
            item["package_id"], "agent-b", [self.review_ref],
            decision="validate", reason="Verified.",
            operator_authorized=True,
        )
        restarted = CollectiveKnowledgeStore(
            self.path,
            evidence_resolver=lambda owner, ref: self.registered[(owner, ref["evidence_id"])],
        )
        self.assertEqual(len(restarted.list_packages(status="validated_for_reference")), 1)
        with self.assertRaises(ValueError):
            restarted.review(
                item["package_id"], "agent-b", [self.review_ref],
                decision="validate", reason="Duplicate decision.",
                operator_authorized=True,
            )


if __name__ == "__main__":
    unittest.main()
