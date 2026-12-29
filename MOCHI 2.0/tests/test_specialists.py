"""Tests for evidence-aware specialist recommendations and governed assignment."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from mochi.specialists import SpecialistRegistry
from mochi.evidence_store import EvidenceStore
from mochi.reviewer_registry import ReviewerRegistry
from mochi.task_planning import AgentTaskPlanner
from mochi.workspace import AgentWorkspace, AgentWorkspaceStore


class SpecialistRegistryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = AgentWorkspaceStore(Path(self.temp.name) / "workspace.json")
        self.workspace = AgentWorkspace(self.store, "agent-a")
        self.planner = AgentTaskPlanner(self.workspace)
        self.registry = SpecialistRegistry(self.workspace)
        self.plan = self.planner.create_plan("Prepare report", ["Analyze data"])
        self.task_id = self.plan["steps"][0]["step_id"]

    def tearDown(self):
        self.temp.cleanup()

    def verified_task_id(self, title="Verified specialist work"):
        plan = self.planner.create_plan(title, ["Complete reviewed task"])
        step = plan["steps"][0]
        saved = self.planner._load(plan["plan_id"])
        evidence = EvidenceStore(self.workspace).capture(
            "Independent specialist review fixture.", source_uri="test://specialists",
            source_type="test-fixture", captured_by="test-operator", operator_authorized=True,
        )
        reviewer = ReviewerRegistry(self.workspace).register(
            "independent-reviewer", "human", registered_by="test-operator", operator_authorized=True,
        )
        saved["steps"][0]["result_verification"] = {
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
                "attestation_id": "specialist-fixture-attestation",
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

    def make_specialist(self, name, skills):
        return self.registry.create(
            name, "Research specialist", skills, operator_authorized=True,
        )

    def test_profile_creation_requires_operator(self):
        with self.assertRaises(PermissionError):
            self.registry.create("Researcher", "Analyst", ["research"], operator_authorized=False)

    def test_recommendations_use_verified_competency_and_show_unknown(self):
        researcher = self.make_specialist("Researcher", ["research", "writing"])
        writer = self.make_specialist("Writer", ["writing"])
        for index, success in enumerate([True, True, False], start=1):
            self.registry.record_outcome(
                researcher["specialist_id"], "research", task_id=self.verified_task_id(f"Research outcome {index}"),
                success=success, evidence="Reviewed work sample.", verifier="operator",
                operator_authorized=True,
            )
        results = self.registry.recommend(["research", "writing"])
        self.assertEqual(results[0]["specialist_id"], researcher["specialist_id"])
        self.assertEqual(results[0]["coverage"], 1.0)
        self.assertEqual(results[0]["competency"][0]["attempts"], 3)
        self.assertIn("writing", results[0]["unverified_skills"])
        self.assertEqual(results[1]["specialist_id"], writer["specialist_id"])
        self.assertEqual(results[1]["coverage"], 0.5)

    def test_assignment_requires_operator_and_full_declared_skill_coverage(self):
        researcher = self.make_specialist("Researcher", ["research"])
        with self.assertRaises(PermissionError):
            self.registry.assign_task(
                self.planner, self.plan["plan_id"], self.task_id,
                researcher["specialist_id"], ["research"],
                operator_authorized=False,
            )
        with self.assertRaises(ValueError):
            self.registry.assign_task(
                self.planner, self.plan["plan_id"], self.task_id,
                researcher["specialist_id"], ["research", "writing"],
                operator_authorized=True,
            )
        result = self.registry.assign_task(
            self.planner, self.plan["plan_id"], self.task_id,
            researcher["specialist_id"], ["research"],
            operator_authorized=True,
        )
        self.assertEqual(result["assignment"]["specialist_id"], researcher["specialist_id"])
        saved = self.planner.get_plan(self.plan["plan_id"])
        self.assertEqual(saved["steps"][0]["status"], "pending")
        self.assertEqual(saved["steps"][0]["assignment"]["required_skills"], ["research"])

    def test_disabled_or_started_specialist_assignment_is_rejected(self):
        researcher = self.make_specialist("Researcher", ["research"])
        self.registry.set_enabled(researcher["specialist_id"], False, operator_authorized=True)
        with self.assertRaises(PermissionError):
            self.registry.assign_task(
                self.planner, self.plan["plan_id"], self.task_id,
                researcher["specialist_id"], ["research"], operator_authorized=True,
            )
        self.registry.set_enabled(researcher["specialist_id"], True, operator_authorized=True)
        self.planner.start_task(self.plan["plan_id"], self.task_id)
        with self.assertRaises(PermissionError):
            self.registry.assign_task(
                self.planner, self.plan["plan_id"], self.task_id,
                researcher["specialist_id"], ["research"], operator_authorized=True,
            )

    def test_reassignment_preserves_assignment_history(self):
        first = self.make_specialist("Researcher", ["research"])
        second = self.make_specialist("Writer", ["research"])
        self.registry.assign_task(
            self.planner, self.plan["plan_id"], self.task_id,
            first["specialist_id"], ["research"], operator_authorized=True,
        )
        self.registry.assign_task(
            self.planner, self.plan["plan_id"], self.task_id,
            second["specialist_id"], ["research"], operator_authorized=True,
        )
        saved = self.planner.get_plan(self.plan["plan_id"])["steps"][0]
        self.assertEqual(len(saved["assignment_history"]), 2)
        self.assertEqual(
            [x["specialist_id"] for x in saved["assignment_history"]],
            [first["specialist_id"], second["specialist_id"]],
        )
        self.assertEqual(saved["assignment"]["specialist_id"], second["specialist_id"])

    def test_duplicate_outcome_is_rejected_and_persists(self):
        researcher = self.make_specialist("Researcher", ["research"])
        args = dict(
            task_id=self.verified_task_id(), success=True, evidence="Independent review passed.",
            verifier="reviewer", operator_authorized=True,
        )
        self.registry.record_outcome(researcher["specialist_id"], "research", **args)
        with self.assertRaises(ValueError):
            self.registry.record_outcome(researcher["specialist_id"], "research", **args)
        restarted = SpecialistRegistry(AgentWorkspace(
            AgentWorkspaceStore(Path(self.temp.name) / "workspace.json"), "agent-a",
        ))
        self.assertEqual(restarted.assess(researcher["specialist_id"], "research")["attempts"], 1)


if __name__ == "__main__":
    unittest.main()
