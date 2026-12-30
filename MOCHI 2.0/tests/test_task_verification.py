"""Tests for independent review, task completion and competency gates."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from mochi.competency import SkillCompetencyTracker
from mochi.evidence_store import EvidenceStore
from mochi.reviewer_registry import ReviewerRegistry
from mochi.model_routing import ModelRoutingPolicy
from mochi.task_execution import TaskModelExecutor
from mochi.task_planning import AgentTaskPlanner
from mochi.task_routing import TaskModelCoordinator
from mochi.task_verification import TaskResultVerifier
from mochi.workspace import AgentWorkspace, AgentWorkspaceStore


MODELS = [
    {"model_id": "local", "provider": "local-provider", "model": "tiny", "tier": "local", "capability": 1},
]


class FakeAdapter:
    model = "tiny"

    def generate(self, *, system_prompt, message):
        return (
            "The report contains three findings. The test suite passed. "
            "All external references were checked."
        )


class TaskResultVerificationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.workspace = AgentWorkspace(
            AgentWorkspaceStore(Path(self.temp.name) / "workspace.json"), "agent-a",
        )
        self.planner = AgentTaskPlanner(self.workspace)
        self.plan = self.planner.create_plan(
            "Review a report", ["Check findings against source evidence"],
        )
        self.plan_id = self.plan["plan_id"]
        self.step_id = self.plan["steps"][0]["step_id"]
        self.routing = ModelRoutingPolicy(self.workspace, MODELS)
        self.coordinator = TaskModelCoordinator(self.planner, self.routing)
        recommendation = self.coordinator.recommend(
            self.plan_id, self.step_id, complexity="simple", risk="low",
        )
        self.coordinator.confirm(
            self.plan_id, self.step_id, recommendation["decision"]["decision_id"],
            operator_authorized=True, reason="Reviewed configured local model.",
        )
        self.planner.start_task(self.plan_id, self.step_id)
        self.planner.set_plan_status(self.plan_id, "active")
        self.executor = TaskModelExecutor(
            self.planner, self.routing, {"local": FakeAdapter()},
        )
        result = self.executor.execute(
            self.plan_id, self.step_id,
            system_prompt="Analyze the supplied report.",
            task_input="Check every claim against independent evidence.",
            operator_authorized=True,
        )
        self.execution_id = result["execution"]["execution_id"]
        self.verifier = TaskResultVerifier(
            self.planner,
            reviewer_authenticator=lambda reviewer_id, reviewer_type: {
                "authenticated": True, "subject_id": reviewer_id,
                "auth_method": "test-host-auth", "attestation_id": "test-attestation-" + reviewer_id,
            },
        )
        ReviewerRegistry(self.workspace).register(
            "reviewer-1", "human", registered_by="test-operator", operator_authorized=True,
        )

    def tearDown(self):
        self.temp.cleanup()

    def review(self, *, reviewer_id="reviewer-1", criteria=None, claims=None, authorized=True):
        criteria = criteria if criteria is not None else [
            {"criterion": "Three findings are supported", "status": "verified",
             "evidence": "Source A and source B independently corroborate all three."},
            {"criterion": "Test status is accurate", "status": "verified",
             "evidence": "CI run 123 completed successfully."},
        ]
        claims = claims if claims is not None else [
            {"claim": "The report contains three findings", "classification": "verified",
             "evidence": "Compared the report with the source index."},
        ]
        ReviewerRegistry(self.workspace).register(
            reviewer_id, "human", registered_by="test-operator", operator_authorized=True,
        )
        store = EvidenceStore(self.workspace)
        for item in criteria + claims:
            if "evidence_refs" not in item:
                captured = store.capture(
                    item["evidence"], source_uri="test://independent-review",
                    source_type="test-fixture", captured_by="test-operator",
                    operator_authorized=True,
                )
                item["evidence_refs"] = [captured["evidence_id"]]
        return self.verifier.review(
            self.plan_id, self.step_id, self.execution_id,
            reviewer_id=reviewer_id,
            reviewer_type="human",
            criteria=criteria,
            claims=claims,
            operator_authorized=authorized,
        )

    def test_provider_output_cannot_complete_task_without_independent_review(self):
        with self.assertRaises(PermissionError):
            self.planner.complete_task(
                self.plan_id, self.step_id, evidence="The model said it was done.",
            )
        with self.assertRaises(PermissionError):
            self.planner.update_step(self.plan_id, self.step_id, "completed", note="Model output.")
        self.assertEqual(
            self.planner.get_plan(self.plan_id)["steps"][0]["status"], "in_progress",
        )

    def test_passed_review_gates_completion_and_skill_competency(self):
        review = self.review()
        self.assertEqual(review["status"], "passed")
        self.assertTrue(review["independent_review"])
        completed = self.verifier.complete_task(self.plan_id, self.step_id)
        self.assertEqual(completed["steps"][0]["status"], "completed")
        self.assertEqual(
            completed["steps"][0]["result_verification"]["execution_id"], self.execution_id,
        )
        competency = self.verifier.record_skill_outcome(
            "source verification", self.plan_id, self.step_id,
            success=True, evidence="Independent sources support the findings.",
        )
        self.assertEqual(competency["attempts"], 1)
        self.assertEqual(competency["success_rate"], 1.0)

    def test_revised_scope_cannot_reuse_execution_or_review(self):
        from mochi.task_evidence import task_scope_sha256
        before = self.planner.get_plan(self.plan_id)
        self.assertEqual(self.executor.list_executions()[-1]["task_scope_sha256"],
                         task_scope_sha256(before, before["steps"][0]))
        review = self.review()
        self.assertEqual(review["task_scope_sha256"], self.executor.list_executions()[-1]["task_scope_sha256"])
        # Simulate an edited record from an older workspace client.
        plan = self.planner._load(self.plan_id)
        plan["steps"][0]["details"] = "Different work and acceptance conditions."
        self.planner._save(plan)
        with self.assertRaisesRegex(PermissionError, "scope changed"):
            self.review()
        with self.assertRaises(PermissionError):
            self.verifier.complete_task(self.plan_id, self.step_id)
        with self.assertRaises(PermissionError):
            self.planner.update_step(self.plan_id, self.step_id, "completed", note="Old result.")

    def test_revised_completed_task_cannot_receive_stale_competency_credit(self):
        self.review()
        self.verifier.complete_task(self.plan_id, self.step_id)
        plan = self.planner._load(self.plan_id)
        plan["steps"][0]["title"] = "A different claim"
        self.planner._save(plan)
        with self.assertRaisesRegex(PermissionError, "scope changed"):
            self.verifier.record_skill_outcome("verification", self.plan_id, self.step_id,
                                               success=True, evidence="Prior result.")

    def test_reference_counts_do_not_claim_independent_corroboration(self):
        store = EvidenceStore(self.workspace)
        a = store.capture("Same content", source_uri="test://a", source_type="fixture",
                          captured_by="test-operator", operator_authorized=True)
        b = store.capture("Same content", source_uri="test://b", source_type="fixture",
                          captured_by="test-operator", operator_authorized=True)
        review = self.review(criteria=[{"criterion":"Example", "status":"verified", "evidence":"Same content.",
                                        "evidence_refs":[a["evidence_id"],b["evidence_id"]]}],
                             claims=[{"claim":"Example", "classification":"verified", "evidence":"Same content.",
                                      "evidence_refs":[a["evidence_id"]]}])
        summary = review["evidence_summary"]
        self.assertEqual(summary["unique_snapshot_ids"], 2)
        self.assertEqual(summary["unique_content_digests"], 1)
        self.assertIn("not independent", summary["note"])
        self.assertEqual(review["criteria"][0]["evidence_refs"][0]["captured_by"], "test-operator")
        data = store._load()
        data["records"][0]["captured_by"] = "different identity"
        store._save(data)
        with self.assertRaises(PermissionError):
            self.verifier.complete_task(self.plan_id,self.step_id)

    def test_new_review_cannot_drop_capture_identity(self):
        self.review()
        plan = self.planner._load(self.plan_id)
        del plan["steps"][0]["result_verification"]["criteria"][0]["evidence_refs"][0]["captured_by"]
        self.planner._save(plan)
        with self.assertRaises(PermissionError):
            self.verifier.complete_task(self.plan_id, self.step_id)

    def test_unverified_claim_prevents_pass_and_competency(self):
        review = self.review(claims=[
            {"claim": "All external references were checked", "classification": "unverified",
             "evidence": "No independent check was available."},
        ])
        self.assertEqual(review["status"], "not_passed")
        with self.assertRaises(PermissionError):
            self.verifier.complete_task(self.plan_id, self.step_id)
        with self.assertRaises(PermissionError):
            SkillCompetencyTracker(self.workspace).record_outcome(
                "source verification", task_id=f"{self.plan_id}:{self.step_id}",
                success=True, evidence="The model claimed success.",
            )

    def test_claims_are_separated_into_verified_unverified_and_contradicted(self):
        review = self.review(claims=[
            {"claim": "Three findings exist", "classification": "verified",
             "evidence": "Compared source material."},
            {"claim": "A fourth finding exists", "classification": "contradicted",
             "evidence": "Source register contains only three."},
        ])
        self.assertEqual(review["status"], "not_passed")
        self.assertEqual(len(review["verified_findings"]), 1)
        self.assertEqual(len(review["contradicted_claims"]), 1)
        self.assertEqual(review["unverified_claims"], [])
        with self.assertRaises(PermissionError):
            self.verifier.complete_task(self.plan_id, self.step_id)

    def test_tampered_reviewer_cannot_become_the_producing_model(self):
        self.review()
        registered = ReviewerRegistry(self.workspace).register(
            "local", "human", registered_by="test-operator", operator_authorized=True,
        )
        plan = self.planner._load(self.plan_id)
        review = plan["steps"][0]["result_verification"]
        review["reviewer_id"] = "local"
        review["reviewer_registered_at"] = registered["registered_at"]
        review["reviewer_registered_by"] = registered["registered_by"]
        review["reviewer_authentication"]["subject_id"] = "local"
        self.planner._save(plan)
        with self.assertRaises(PermissionError):
            self.verifier.complete_task(self.plan_id, self.step_id)

    def test_tampered_review_cannot_promote_unverified_claim(self):
        self.review(claims=[{
            "claim": "An external reference was verified",
            "classification": "unverified",
            "evidence": "No independent source check was available.",
        }])
        plan = self.planner._load(self.plan_id)
        step = plan["steps"][0]
        step["result_verification"]["status"] = "passed"
        self.planner._save(plan)
        with self.assertRaises(PermissionError):
            self.verifier.complete_task(self.plan_id, self.step_id)

    def test_tampered_review_cannot_hide_unmet_criterion(self):
        self.review()
        plan = self.planner._load(self.plan_id)
        plan["steps"][0]["result_verification"]["criteria"][0]["status"] = "not_verified"
        self.planner._save(plan)
        with self.assertRaises(PermissionError):
            self.verifier.complete_task(self.plan_id, self.step_id)

    def test_changed_model_output_blocks_task_completion(self):
        self.review()
        ledger = json.loads(self.workspace.read_file("routing/executions.json")["content"])
        ledger["executions"][-1]["response"] += " altered"
        self.workspace.write_file(
            "routing/executions.json", json.dumps(ledger), overwrite=True,
        )
        with self.assertRaises(PermissionError):
            self.verifier.complete_task(self.plan_id, self.step_id)

    def test_revoked_reviewer_cannot_complete_a_task(self):
        self.review()
        ReviewerRegistry(self.workspace).set_enabled(
            "reviewer-1", False, changed_by="test-operator",
            operator_authorized=True,
        )
        with self.assertRaises(PermissionError):
            self.verifier.complete_task(self.plan_id, self.step_id)

    def test_reviewer_requires_host_authenticated_identity(self):
        for verifier in (
            TaskResultVerifier(self.planner),
            TaskResultVerifier(
                self.planner,
                reviewer_authenticator=lambda reviewer_id, reviewer_type: {
                    "authenticated": True, "subject_id": "different-person",
                    "auth_method": "test-host-auth", "attestation_id": "wrong-subject",
                },
            ),
        ):
            with self.assertRaises(PermissionError):
                verifier.review(
                    self.plan_id, self.step_id, self.execution_id,
                    reviewer_id="reviewer-1", reviewer_type="human",
                    criteria=[], claims=[], operator_authorized=True,
                )

    def test_reviewer_must_be_distinct_and_operator_authorized(self):
        with self.assertRaises(PermissionError):
            self.review(authorized=False)
        with self.assertRaises(PermissionError):
            self.review(reviewer_id="local")

    def test_not_verified_criterion_prevents_completion(self):
        review = self.review(criteria=[
            {"criterion": "Findings supported", "status": "verified",
             "evidence": "Two independent sources checked."},
            {"criterion": "References current", "status": "not_verified",
             "evidence": "Publication dates could not be confirmed."},
        ])
        self.assertEqual(review["status"], "not_passed")
        with self.assertRaises(PermissionError):
            self.verifier.complete_task(self.plan_id, self.step_id)

    def test_review_must_reference_successful_execution_for_same_task(self):
        with self.assertRaises(PermissionError):
            self.verifier.review(
                self.plan_id, self.step_id, "not-this-execution",
                reviewer_id="reviewer-1", reviewer_type="human",
                criteria=[{"criterion": "Criterion", "status": "verified", "evidence": "Evidence."}],
                claims=[{
                    "claim": "A reported finding is supported",
                    "classification": "verified",
                    "evidence": "Independent source check.",
                }],
                operator_authorized=True,
            )

    def test_competency_requires_completed_verified_task(self):
        with self.assertRaises(PermissionError):
            SkillCompetencyTracker(self.workspace).record_outcome(
                "research", task_id=f"{self.plan_id}:{self.step_id}",
                success=True, evidence="Still in progress.",
            )

    def test_review_requires_registered_evidence_references(self):
        with self.assertRaises(ValueError):
            self.verifier.review(
                self.plan_id, self.step_id, self.execution_id,
                reviewer_id="reviewer-1", reviewer_type="human",
                criteria=[{"criterion": "A result is supported", "status": "verified",
                           "evidence": "A free-text note is not a source reference."}],
                claims=[{"claim": "A finding is correct", "classification": "verified",
                         "evidence": "No registered evidence reference supplied."}],
                operator_authorized=True,
            )

    def test_tampered_evidence_source_metadata_blocks_completion(self):
        self.review()
        plan = self.planner._load(self.plan_id)
        reference = plan["steps"][0]["result_verification"]["criteria"][0]["evidence_refs"][0]
        reference["source_uri"] = "https://attacker.example/forged"
        self.planner._save(plan)
        with self.assertRaises(PermissionError):
            self.verifier.complete_task(self.plan_id, self.step_id)

    def test_tampered_evidence_snapshot_blocks_completion(self):
        self.review()
        register = json.loads(self.workspace.read_file("evidence/records.json")["content"])
        register["records"][0]["content"] = "altered after review"
        self.workspace.write_file(
            "evidence/records.json", json.dumps(register), overwrite=True,
        )
        with self.assertRaises(PermissionError):
            self.verifier.complete_task(self.plan_id, self.step_id)
        with self.assertRaises(PermissionError):
            self.planner.update_step(self.plan_id, self.step_id, "completed", note="Tampered evidence.")

    def test_unregistered_reviewer_identity_is_rejected(self):
        with self.assertRaises(PermissionError):
            self.verifier.review(
                self.plan_id, self.step_id, self.execution_id,
                reviewer_id="not-registered", reviewer_type="human",
                criteria=[{"criterion": "Criterion", "status": "verified",
                           "evidence": "Evidence.", "evidence_refs": ["0" * 32]}],
                claims=[{"claim": "Claim", "classification": "verified",
                         "evidence": "Evidence.", "evidence_refs": ["0" * 32]}],
                operator_authorized=True,
            )

    def test_verification_history_is_persistent(self):
        first = self.review(claims=[
            {"claim": "An extra claim", "classification": "unverified", "evidence": "Not checked."},
        ])
        second = self.review()
        saved = self.planner.get_plan(self.plan_id)["steps"][0]
        self.assertEqual(len(saved["verification_history"]), 2)
        self.assertEqual(saved["verification_history"][0]["verification_id"], first["verification_id"])
        self.assertEqual(saved["result_verification"]["verification_id"], second["verification_id"])


if __name__ == "__main__":
    unittest.main()
