"""Tests for task-gated, evidence-based skill competency measurement."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from mochi.competency import SkillCompetencyTracker
from mochi.evidence_store import EvidenceStore
from mochi.reviewer_registry import ReviewerRegistry
from mochi.task_planning import AgentTaskPlanner
from mochi.workspace import AgentWorkspace, AgentWorkspaceStore


class SkillCompetencyTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / "workspace.json"
        self.workspace = AgentWorkspace(AgentWorkspaceStore(self.path), "agent-a")
        self.planner = AgentTaskPlanner(self.workspace)
        self.tracker = SkillCompetencyTracker(self.workspace)

    def tearDown(self):
        self.temp.cleanup()

    def verified_task(self):
        plan = self.planner.create_plan("Verified work", ["Complete reviewed work"])
        step = plan["steps"][0]
        saved = self.planner._load(plan["plan_id"])
        saved_step = saved["steps"][0]
        evidence = EvidenceStore(self.workspace).capture(
            "Independent review fixture evidence.", source_uri="test://competency",
            source_type="test-fixture", captured_by="test-operator", operator_authorized=True,
        )
        reviewer = ReviewerRegistry(self.workspace).register(
            "independent-reviewer", "human", registered_by="test-operator", operator_authorized=True,
        )
        saved_step["result_verification"] = {
            "verification_id": "a" * 32,
            "execution_id": "execution-" + step["step_id"],
            "status": "passed",
            "reviewer_id": "independent-reviewer",
            "reviewer_type": "human",
            "reviewer_registered_at": reviewer["registered_at"],
            "reviewer_registered_by": reviewer["registered_by"],
            "reviewer_authentication": {
                "subject_id": "independent-reviewer",
                "auth_method": "test-host-auth",
                "attestation_id": "competency-fixture-attestation",
            },
            "criteria": [{"criterion": "Fixture criterion", "status": "verified", "evidence": "Checked.",
                          "evidence_refs": [{"evidence_id": evidence["evidence_id"], "sha256": evidence["sha256"], "source_uri": evidence["source_uri"], "source_type": evidence["source_type"], "captured_at": evidence["captured_at"]}]}],
            "claims": [{"claim": "Fixture claim", "classification": "verified", "evidence": "Checked.",
                        "evidence_refs": [{"evidence_id": evidence["evidence_id"], "sha256": evidence["sha256"], "source_uri": evidence["source_uri"], "source_type": evidence["source_type"], "captured_at": evidence["captured_at"]}]}],
            "independent_review": True,
        }
        self.planner._save(saved)
        self.planner.update_step(plan["plan_id"], step["step_id"], "completed", note="Reviewed.")
        return f"{plan['plan_id']}:{step['step_id']}"

    def test_usage_alone_does_not_create_competency(self):
        self.assertEqual(self.tracker.assess("Research")["confidence"], "insufficient")
        self.assertEqual(self.tracker.assess("Research")["attempts"], 0)

    def test_only_completed_independently_reviewed_tasks_update_competency(self):
        plan = self.planner.create_plan("Unverified work", ["Do work"])
        task_id = f"{plan['plan_id']}:{plan['steps'][0]['step_id']}"
        with self.assertRaises(PermissionError):
            self.tracker.record_outcome(
                "Research", task_id=task_id, success=True,
                evidence="Someone said it passed.",
            )
        ids = [self.verified_task() for _ in range(3)]
        self.tracker.record_outcome("Research", task_id=ids[0], success=True, evidence="Sources checked.")
        self.tracker.record_outcome("Research", task_id=ids[1], success=False, evidence="Source was stale.")
        result = self.tracker.record_outcome("Research", task_id=ids[2], success=True, evidence="Finding reproduced.")
        self.assertEqual(result["attempts"], 3)
        self.assertEqual(result["success_rate"], 0.6667)
        self.assertEqual(result["confidence"], "medium")
        restarted = SkillCompetencyTracker(
            AgentWorkspace(AgentWorkspaceStore(self.path), "agent-a"),
        )
        self.assertEqual(restarted.assess("research")["attempts"], 3)

    def test_duplicate_task_evidence_is_rejected(self):
        task_id = self.verified_task()
        self.tracker.record_outcome("Writing", task_id=task_id, success=True, evidence="Review passed.")
        with self.assertRaises(ValueError):
            self.tracker.record_outcome("Writing", task_id=task_id, success=True, evidence="Duplicate.")

    def test_later_evidence_change_excludes_historical_outcome_without_deleting_it(self):
        task_id = self.verified_task()
        result = self.tracker.record_outcome("Research", task_id=task_id, success=True, evidence="Checked.")
        self.assertEqual(result["attempts"], 1)
        self.assertEqual(result["historical_outcomes"], 1)
        plan_id, step_id = task_id.split(":")
        plan = self.planner._load(plan_id)
        plan["steps"][0]["result_verification"]["verification_id"] = "b" * 32
        self.planner._save(plan)
        result = self.tracker.assess("Research")
        self.assertEqual(result["attempts"], 0)
        self.assertEqual(result["excluded_unverified_outcomes"], 1)
        self.assertEqual(result["historical_outcomes"], 1)
        self.assertEqual(result["confidence"], "insufficient")
        self.assertEqual(len(self.tracker._load()["skills"]["research"]["outcomes"]), 1)

    def test_invalid_outcome_is_rejected(self):
        with self.assertRaises(ValueError):
            self.tracker.record_outcome("Writing", task_id="", success=True, evidence="Proof.")
        with self.assertRaises(TypeError):
            self.tracker.record_outcome("Writing", task_id="bad", success="yes", evidence="Proof.")


if __name__ == "__main__":
    unittest.main()
