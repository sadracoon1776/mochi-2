"""End-to-end Group 1 acceptance: restart, provider switch, task resume and identity pinning."""
from __future__ import annotations

import base64
import json
import secrets
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from mochi.identity_substrate import CORE_PRINCIPLES
from mochi.objectives import AgentObjectiveAccess, ObjectiveStore
from mochi.operator_key_registry import canonical_registry_payload
from mochi.operator_sessions import canonical_operator_attestation
from mochi.model_routing import ModelRoutingPolicy
from mochi.task_execution import TaskModelExecutor
from mochi.task_planning import AgentTaskPlanner
from mochi.task_routing import TaskModelCoordinator
from mochi.workspace import AgentWorkspace, AgentWorkspaceStore
from run import build_runtime


def _public_b64(key: Ed25519PrivateKey) -> str:
    return base64.b64encode(key.public_key().public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )).decode("ascii")


class RuntimeAdapter:
    def __init__(self, response: str):
        self.model = "mochi-provider"
        self.response = response

    def generate(self, *, system_prompt: str, message: str) -> str:
        return self.response


class InterruptedAdapter:
    model = "task-model"

    def generate(self, *, system_prompt: str, message: str) -> str:
        raise KeyboardInterrupt("Simulated process interruption.")


class TaskAdapter:
    model = "task-model"

    def generate(self, *, system_prompt: str, message: str) -> str:
        return "Recovered analysis draft."


class Group1AcceptanceTests(unittest.TestCase):
    def test_restart_provider_switch_objective_and_task_checkpoint_preserve_identity(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            operator_root = Ed25519PrivateKey.generate()
            operator = Ed25519PrivateKey.generate()
            registry_payload = {
                "version": 1,
                "revision": 1,
                "operators": [{
                    "reviewer_id": "group1-operator",
                    "public_key": _public_b64(operator),
                    "permissions": ["agent.manage"],
                    "status": "active",
                }],
            }
            registry_signature = base64.b64encode(
                operator_root.sign(canonical_registry_payload(registry_payload))
            ).decode("ascii")
            base_environment = {
                "MOCHI_IDENTITY_STATE_KEY": Fernet.generate_key().decode("ascii"),
                "MOCHI_IDENTITY_RECOVERY_KEY": Fernet.generate_key().decode("ascii"),
                "MOCHI_CONSENT_STATE_KEY": Fernet.generate_key().decode("ascii"),
                "MOCHI_CONSENT_RECOVERY_KEY": Fernet.generate_key().decode("ascii"),
                "MOCHI_RUNTIME_STATE_KEY": Fernet.generate_key().decode("ascii"),
                "MOCHI_RUNTIME_RECOVERY_KEY": Fernet.generate_key().decode("ascii"),
                "MOCHI_OPERATOR_ROOT_PUBLIC_KEY": _public_b64(operator_root),
                "MOCHI_OPERATOR_REGISTRY_JSON": json.dumps(registry_payload),
                "MOCHI_OPERATOR_REGISTRY_SIGNATURE": registry_signature,
            }

            def environment_with_fresh_session():
                payload = {
                    "operator_id": "group1-operator",
                    "permission": "agent.manage",
                    "nonce": secrets.token_urlsafe(24),
                    "issued_at": datetime.now(timezone.utc).isoformat(),
                }
                signature = base64.b64encode(
                    operator.sign(canonical_operator_attestation(payload))
                ).decode("ascii")
                return {
                    **base_environment,
                    "MOCHI_OPERATOR_ATTESTATION_JSON": json.dumps(
                        {**payload, "signature": signature},
                    ),
                }

            with patch.dict("os.environ", environment_with_fresh_session(), clear=True):
                first_runtime = build_runtime(root)
                first_runtime.enable_strict_operator_sessions()
                identity_before = first_runtime.identity_substrate.snapshot()
                identity = identity_before["identity"]
                first_runtime.introduce_agent(
                    agent_id="mochi", identity=identity,
                    declared_capabilities=["text_generation"],
                    operator_session=first_runtime.operator_session,
                )
                first_runtime.evaluate_agent("mochi")
                first_runtime.register_agent(
                    agent_id="mochi", identity=identity,
                    adapter=RuntimeAdapter("First provider response."),
                    consent=True, operator_authorized=True,
                    operator_session=first_runtime.operator_session,
                )
                first_response = first_runtime.dispatch("mochi", "Initial provider check.")
                self.assertEqual(first_response["response"], "First provider response.")

                objective_access = AgentObjectiveAccess(
                    ObjectiveStore(root / "objectives.json"), "mochi",
                )
                proposal = objective_access.propose(
                    "Complete the evidence-backed task",
                    rationale="Resume the accepted task after the host restarts.",
                )
                objective_access.decide(
                    proposal["proposal_id"], accept=True,
                    note="The subject agent accepts the objective.",
                )

                workspace_store = AgentWorkspaceStore(root / "workspaces.json")
                shared_workspace = AgentWorkspace(workspace_store, "mochi")
                planner = AgentTaskPlanner(shared_workspace)
                plan = planner.create_plan(
                    "Evidence review",
                    ["Inspect the supplied evidence", "Verify the resulting report"],
                )
                first_step = plan["steps"][0]
                routing = ModelRoutingPolicy(
                    shared_workspace,
                    [{"model_id": "task", "provider": "local", "model": "task-model",
                      "tier": "local", "capability": 1}],
                )
                coordinator = TaskModelCoordinator(planner, routing)
                recommendation = coordinator.recommend(
                    plan["plan_id"], first_step["step_id"],
                    complexity="simple", risk="low",
                )
                coordinator.confirm(
                    plan["plan_id"], first_step["step_id"],
                    recommendation["decision"]["decision_id"],
                    operator_authorized=True, reason="Reviewed model suitability.",
                )
                planner.start_task(plan["plan_id"], first_step["step_id"])
                planner.set_plan_status(plan["plan_id"], "active")
                executor = TaskModelExecutor(planner, routing, {"task": InterruptedAdapter()})
                with self.assertRaises(KeyboardInterrupt):
                    executor.execute(
                        plan["plan_id"], first_step["step_id"],
                        system_prompt="Analyze carefully.",
                        task_input="Review the saved evidence.",
                        operator_authorized=True,
                    )
                interrupted = executor.list_executions()[-1]
                self.assertEqual(interrupted["status"], "running")

            # A fresh process receives a fresh, one-use agent.manage attestation.
            with patch.dict("os.environ", environment_with_fresh_session(), clear=True):
                second_runtime = build_runtime(root)
                second_runtime.enable_strict_operator_sessions()
                identity_after = second_runtime.identity_substrate.snapshot()
                self.assertEqual(identity_after["identity"], identity_before["identity"])
                self.assertEqual(identity_after["version"], identity_before["version"])
                self.assertEqual(identity_after["core_principles"], list(CORE_PRINCIPLES))
                self.assertEqual(
                    identity_after["core_principles_sha256"],
                    identity_before["core_principles_sha256"],
                )
                second_runtime.evaluate_agent("mochi")
                second_runtime.register_agent(
                    agent_id="mochi", identity=identity_after["identity"],
                    adapter=RuntimeAdapter("Replacement provider response."),
                    consent=True, operator_authorized=True,
                    operator_session=second_runtime.operator_session,
                )
                switched = second_runtime.dispatch("mochi", "Check replacement provider.")
                self.assertEqual(switched["response"], "Replacement provider response.")

                restored_objective = ObjectiveStore(root / "objectives.json").current("mochi")
                self.assertEqual(
                    restored_objective["objective"],
                    "Complete the evidence-backed task",
                )
                resumed_store = AgentWorkspaceStore(root / "workspaces.json")
                resumed_workspace = AgentWorkspace(resumed_store, "mochi")
                resumed_planner = AgentTaskPlanner(resumed_workspace)
                resumed_plan = resumed_planner.get_plan(plan["plan_id"])
                self.assertEqual(resumed_plan["steps"][0]["status"], "in_progress")
                resumed_routing = ModelRoutingPolicy(
                    resumed_workspace,
                    [{"model_id": "task", "provider": "local", "model": "task-model",
                      "tier": "local", "capability": 1}],
                )
                resumed_executor = TaskModelExecutor(
                    resumed_planner, resumed_routing, {"task": TaskAdapter()},
                )
                recovered = resumed_executor.recover_interrupted(
                    plan["plan_id"], first_step["step_id"], interrupted["execution_id"],
                    operator_authorized=True,
                    reason="Restart verified the task had no terminal result.",
                )
                self.assertEqual(recovered["status"], "interrupted")
                resumed_planner.review_failure(
                    plan["plan_id"], first_step["step_id"],
                    review="The interruption was reviewed; one retry is approved.",
                    retry=True, operator_authorized=True,
                )
                resumed_planner.start_task(plan["plan_id"], first_step["step_id"])
                resumed_planner.set_plan_status(plan["plan_id"], "active")
                result = resumed_executor.execute(
                    plan["plan_id"], first_step["step_id"],
                    system_prompt="Analyze carefully.",
                    task_input="Resume the saved evidence review.",
                    operator_authorized=True, retry_interrupted=True,
                )
                self.assertEqual(result["status"], "succeeded")
                self.assertFalse(result["task_completed"])
                self.assertEqual(
                    second_runtime.identity_substrate.snapshot()["identity"],
                    identity_before["identity"],
                )


if __name__ == "__main__":
    unittest.main()
