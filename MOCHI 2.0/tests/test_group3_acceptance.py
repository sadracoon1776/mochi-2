"""Group 3 acceptance test: governed objective execution across a restart."""
from __future__ import annotations

import base64
import tempfile
import unittest
from pathlib import Path
from datetime import datetime, timezone
from uuid import uuid4

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from mochi.evidence_store import EvidenceStore
from mochi.action_executor import BoundedActionExecutor, ExecutionApprovalStore
from mochi.action_proposals import ActionProposalStore
from mochi.plan_actions import PlanActionCoordinator
from mochi.evidence_acquisition import EvidenceAcquirer
from mochi.model_routing import ModelRoutingPolicy
from mochi.objectives import AgentObjectiveAccess, ObjectiveStore
from mochi.operator_key_registry import OperatorKeyRegistry, canonical_registry_payload
from mochi.signed_reviewer_auth import SignedReviewerAuthenticator, PURPOSE, canonical_reviewer_attestation
from mochi.reviewer_registry import ReviewerRegistry
from mochi.specialists import SpecialistRegistry
from mochi.task_execution import TaskModelExecutor
from mochi.task_planning import AgentTaskPlanner
from mochi.objective_planning import ObjectivePlanCoordinator
from mochi.task_routing import TaskModelCoordinator
from mochi.task_verification import TaskResultVerifier
from mochi.task_reporting import ObjectiveCompletionReporter
from mochi.workspace import AgentWorkspace, AgentWorkspaceStore


def public_key_b64(private_key):
    raw = private_key.public_key().public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )
    return base64.b64encode(raw).decode("ascii")


MODELS = [
    {"model_id": "local", "provider": "local-provider", "model": "tiny",
     "tier": "local", "capability": 1},
]


class FakeAdapter:
    model = "tiny"

    def generate(self, *, system_prompt, message):
        return "The reviewed deliverable satisfies the stated research requirement."


class InterruptedAdapter:
    model = "tiny"

    def generate(self, *, system_prompt, message):
        raise KeyboardInterrupt("Simulated process interruption.")


class Group3AcceptanceTests(unittest.TestCase):
    def test_objective_runs_through_dag_routing_review_competency_and_restart(self):
        with tempfile.TemporaryDirectory() as directory:
            store = AgentWorkspaceStore(Path(directory) / "workspace.json")
            workspace = AgentWorkspace(store, "group3-acceptance")
            planner = AgentTaskPlanner(workspace)
            root_key = Ed25519PrivateKey.generate()
            reviewer_key = Ed25519PrivateKey.generate()
            registry_payload = {
                "version": 1,
                "revision": 1,
                "operators": [{
                    "reviewer_id": "acceptance-human-reviewer",
                    "public_key": public_key_b64(reviewer_key),
                    "permissions": ["task.result.review"],
                    "status": "active",
                }],
            }
            registry_signature = base64.b64encode(
                root_key.sign(canonical_registry_payload(registry_payload))
            ).decode("ascii")
            verified_operator_registry = OperatorKeyRegistry(
                root_public_key=public_key_b64(root_key),
            ).verify(registry_payload, registry_signature)

            def reviewer_authenticator():
                nonce = uuid4().hex
                issued_at = datetime.now(timezone.utc).isoformat()
                attestation_payload = {
                    "reviewer_id": "acceptance-human-reviewer",
                    "purpose": PURPOSE,
                    "nonce": nonce,
                    "issued_at": issued_at,
                }
                signature = base64.b64encode(
                    reviewer_key.sign(canonical_reviewer_attestation(attestation_payload))
                ).decode("ascii")
                authenticator = SignedReviewerAuthenticator(
                    workspace,
                    registry=verified_operator_registry,
                    attestations={"acceptance-human-reviewer": {
                        "nonce": nonce, "issued_at": issued_at, "signature": signature,
                    }},
                )
                return authenticator.authenticate_reviewer

            objective_access = AgentObjectiveAccess(
                ObjectiveStore(Path(directory) / "objectives.json"), "group3-acceptance",
            )
            proposal = objective_access.propose(
                "Prepare a sourced release assessment",
                rationale="Produce a verifiable release assessment from source material.",
            )
            accepted_objective = objective_access.decide(
                proposal["proposal_id"], accept=True,
                note="The subject agent accepts the measurable objective.",
            )
            plan = ObjectivePlanCoordinator(objective_access, planner).create_plan(
                ["Assess the source material", "Prepare the final assessment"],
                rationale="Demonstrate governed execution and safe recovery.",
            )
            self.assertEqual(plan["title"], accepted_objective["objective"])
            self.assertEqual(
                plan["objective_provenance"]["accepted_proposal_id"],
                accepted_objective["proposal_id"],
            )
            plan_id = plan["plan_id"]
            first, second = [step["step_id"] for step in plan["steps"]]
            planner.set_dependencies(plan_id, {second: [first]})

            specialists = SpecialistRegistry(workspace)
            specialist = specialists.create(
                "Research reviewer", "Source assessment",
                ["source verification"], operator_authorized=True,
            )
            specialists.assign_task(
                planner, plan_id, first, specialist["specialist_id"],
                ["source verification"], operator_authorized=True,
            )

            routing = ModelRoutingPolicy(
                workspace, MODELS, specialist_registry=specialists,
            )
            task_models = TaskModelCoordinator(planner, routing)
            recommendation = task_models.recommend(
                plan_id, first, complexity="simple", risk="low",
                required_skills=["source verification"],
                specialist_id=specialist["specialist_id"],
            )
            selection = task_models.confirm(
                plan_id, first, recommendation["decision"]["decision_id"],
                operator_authorized=True,
                reason="Operator reviewed the task and configured model.",
            )

            workspace.write_file(
                "sources/release.txt",
                "Primary release source: the assessment must cite current release requirements.",
            )
            started = planner.start_task(plan_id, first)
            self.assertEqual(started["task"]["status"], "in_progress")
            proposals = ActionProposalStore(Path(directory) / "action-proposals.json")
            approvals = ExecutionApprovalStore(Path(directory) / "action-approvals.json")
            bounded_executor = BoundedActionExecutor(
                proposals, store, approvals,
                audit_path=Path(directory) / "action-executions.json",
            )
            action_bridge = PlanActionCoordinator(
                planner, proposals, approvals, bounded_executor,
            )
            proposal = action_bridge.propose(
                plan_id, first,
                "read_workspace_document", "Read the release source",
                "The task requires the current source material.",
                ["workspace.read"], {"path": "sources/release.txt"},
            )["proposal"]
            action_bridge.approve(
                plan_id, first, proposal["proposal_id"],
                approved_scopes=["workspace.read"],
                reason="Operator approved this exact bounded source read.",
                operator_authorized=True,
            )
            action_result = action_bridge.execute(plan_id, first, proposal["proposal_id"])
            self.assertEqual(action_result["status"], "executed")
            self.assertIn("current release requirements", action_result["result"]["content"])
            self.assertFalse(action_result["task_completed"])
            execution = TaskModelExecutor(
                planner, routing, {"local": FakeAdapter()},
            ).execute(
                plan_id, first,
                system_prompt="Analyze the task and state uncertainty.",
                task_input="Assess the supplied source material.",
                operator_authorized=True,
            )
            self.assertEqual(execution["execution"]["status"], "succeeded")
            self.assertEqual(execution["execution"]["decision_id"], recommendation["decision"]["decision_id"])

            acquirer = EvidenceAcquirer(
                workspace,
                {"acceptance-source-resolver": lambda uri: {
                    "content": "Primary source confirms the release assessment requirement.",
                    "canonical_uri": uri,
                    "source_type": "test-fixture",
                    "title": "Primary release source",
                }},
            )
            snapshot = acquirer.acquire(
                "acceptance-source-resolver", "test://primary-release-source",
                operator_authorized=True,
            )
            ReviewerRegistry(workspace).register(
                "acceptance-human-reviewer", "human",
                registered_by="acceptance-operator", operator_authorized=True,
            )
            verifier = TaskResultVerifier(
                planner,
                reviewer_authenticator=reviewer_authenticator(),
            )
            review = verifier.review(
                plan_id, first, execution["execution"]["execution_id"],
                reviewer_id="acceptance-human-reviewer",
                reviewer_type="human",
                criteria=[{
                    "criterion": "Assessment is supported by the captured source",
                    "status": "verified",
                    "evidence": "Compared the deliverable with the captured source snapshot.",
                    "evidence_refs": [snapshot["evidence_id"]],
                }],
                claims=[{
                    "claim": "The source supports the stated requirement",
                    "classification": "verified",
                    "evidence": "The captured source directly states the requirement.",
                    "evidence_refs": [snapshot["evidence_id"]],
                }],
                operator_authorized=True,
            )
            self.assertEqual(review["status"], "passed")
            completed = verifier.complete_task(plan_id, first)
            self.assertEqual(completed["steps"][0]["status"], "completed")

            competency = verifier.record_skill_outcome(
                "source verification", plan_id, first,
                success=True, evidence="Independent source review passed.",
            )
            self.assertEqual(competency["attempts"], 1)
            specialist_competency = specialists.record_outcome(
                specialist["specialist_id"], "source verification",
                task_id=f"{plan_id}:{first}", success=True,
                evidence="The assigned task passed independent review.",
                verifier="acceptance-human-reviewer", operator_authorized=True,
            )
            self.assertEqual(specialist_competency["attempts"], 1)

            orchestrator = planner
            self.assertEqual([item["step_id"] for item in orchestrator.ready_steps(plan_id)], [second])
            orchestrator.start_task(plan_id, second)
            checkpoint = orchestrator.checkpoint(plan_id)
            self.assertIn(second, checkpoint["task_statuses"])

            planner.set_plan_status(plan_id, "paused")
            restarted_workspace = AgentWorkspace(
                AgentWorkspaceStore(Path(directory) / "workspace.json"), "group3-acceptance",
            )
            restarted_planner = AgentTaskPlanner(restarted_workspace)
            resumed = restarted_planner.resume(plan_id)
            self.assertTrue(resumed["preserved"])
            self.assertEqual(resumed["status"], "active")
            self.assertEqual(
                [item["step_id"] for item in resumed["in_progress"]], [second],
            )
            self.assertEqual(
                restarted_planner.get_plan(plan_id)["steps"][0]["status"], "completed",
            )
            self.assertEqual(
                restarted_planner.get_plan(plan_id)["steps"][1]["status"], "in_progress",
            )

            restarted_routing = ModelRoutingPolicy(
                restarted_workspace, MODELS,
                specialist_registry=SpecialistRegistry(restarted_workspace),
            )
            restarted_task_models = TaskModelCoordinator(restarted_planner, restarted_routing)
            second_recommendation = restarted_task_models.recommend(
                plan_id, second, complexity="simple", risk="low",
                required_skills=["source verification"],
            )
            restarted_task_models.confirm(
                plan_id, second, second_recommendation["decision"]["decision_id"],
                operator_authorized=True, reason="Confirm recovery test model.",
            )
            crashing_executor = TaskModelExecutor(
                restarted_planner, restarted_routing, {"local": InterruptedAdapter()},
            )
            with self.assertRaises(KeyboardInterrupt):
                crashing_executor.execute(
                    plan_id, second,
                    system_prompt="Complete the dependent task.",
                    task_input="Prepare the final assessment.",
                    operator_authorized=True,
                )
            running = crashing_executor.list_executions(plan_id=plan_id, step_id=second)
            self.assertEqual(len(running), 1)
            self.assertEqual(running[0]["status"], "running")
            recovered = crashing_executor.recover_interrupted(
                plan_id, second, running[0]["execution_id"],
                operator_authorized=True,
                reason="Operator confirmed the process stopped before a terminal result.",
            )
            self.assertEqual(recovered["status"], "interrupted")
            self.assertEqual(
                restarted_planner.get_plan(plan_id)["steps"][1]["status"], "blocked",
            )
            self.assertEqual(
                len(crashing_executor.list_executions(plan_id=plan_id, step_id=second)), 1,
                "Recovery must not silently duplicate provider execution.",
            )

            restarted_planner.review_failure(
                plan_id, second,
                review="Operator inspected the interrupted execution record and approved a single retry.",
                retry=True, operator_authorized=True,
            )
            restarted_planner.start_task(plan_id, second)
            crashing_executor.providers["local"] = FakeAdapter()
            retry_result = crashing_executor.execute(
                plan_id, second,
                system_prompt="Complete the dependent task after reviewed recovery.",
                task_input="Prepare the final release assessment.",
                operator_authorized=True,
                retry_interrupted=True,
            )
            self.assertEqual(retry_result["status"], "succeeded")
            self.assertEqual(
                retry_result["execution"]["retry_of"], running[0]["execution_id"],
            )
            second_evidence = acquirer.acquire(
                "acceptance-source-resolver", "test://final-release-source",
                operator_authorized=True,
            )
            restarted_verifier = TaskResultVerifier(
                restarted_planner,
                reviewer_authenticator=reviewer_authenticator(),
            )
            second_review = restarted_verifier.review(
                plan_id, second, retry_result["execution"]["execution_id"],
                reviewer_id="acceptance-human-reviewer",
                reviewer_type="human",
                criteria=[{
                    "criterion": "Final assessment is supported by the acquired source",
                    "status": "verified",
                    "evidence": "Compared the final assessment with the acquired source snapshot.",
                    "evidence_refs": [second_evidence["evidence_id"]],
                }],
                claims=[{
                    "claim": "The final assessment meets the stated requirement",
                    "classification": "verified",
                    "evidence": "The acquired source supports the final assessment.",
                    "evidence_refs": [second_evidence["evidence_id"]],
                }],
                operator_authorized=True,
            )
            self.assertEqual(second_review["status"], "passed")
            finished = restarted_verifier.complete_task(plan_id, second)
            self.assertTrue(all(step["status"] == "completed" for step in finished["steps"]))
            restarted_planner.set_plan_status(plan_id, "completed")
            final_report = ObjectiveCompletionReporter(restarted_workspace).generate(
                plan_id, operator_authorized=True,
            )
            self.assertEqual(final_report["status"], "completed")
            self.assertEqual(final_report["completed_task_count"], 2)
            self.assertEqual(final_report["task_count"], 2)
            self.assertTrue(
                ObjectiveCompletionReporter(restarted_workspace).verify(plan_id)["valid"],
            )


if __name__ == "__main__":
    unittest.main()
