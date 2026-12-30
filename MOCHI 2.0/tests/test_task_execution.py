"""Tests for governed single-provider execution of confirmed task models."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from mochi.model_routing import ModelRoutingPolicy
from mochi.task_execution import TaskModelExecutor
from mochi.task_planning import AgentTaskPlanner
from mochi.task_routing import TaskModelCoordinator
from mochi.workspace import AgentWorkspace, AgentWorkspaceStore


MODELS = [
    {"model_id": "local", "provider": "local", "model": "tiny", "tier": "local", "capability": 1},
]


class FakeAdapter:
    model = "tiny"

    def __init__(self, response="Draft analysis.", error=None):
        self.response = response
        self.error = error
        self.calls = []

    def generate(self, *, system_prompt, message):
        self.calls.append({"system_prompt": system_prompt, "message": message})
        if self.error:
            raise self.error
        return self.response


class InterruptedAdapter:
    model = "tiny"

    def generate(self, *, system_prompt, message):
        raise KeyboardInterrupt("Simulated process interruption.")


class TaskModelExecutionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.workspace = AgentWorkspace(
            AgentWorkspaceStore(Path(self.temp.name) / "workspace.json"), "agent-a",
        )
        self.planner = AgentTaskPlanner(self.workspace)
        self.plan = self.planner.create_plan("Analysis plan", ["Analyze the supplied material"])
        self.plan_id = self.plan["plan_id"]
        self.step_id = self.plan["steps"][0]["step_id"]
        self.routing = ModelRoutingPolicy(self.workspace, MODELS)
        self.coordinator = TaskModelCoordinator(self.planner, self.routing)
        recommendation = self.coordinator.recommend(
            self.plan_id, self.step_id, complexity="simple", risk="low",
        )
        self.decision_id = recommendation["decision"]["decision_id"]
        self.coordinator.confirm(
            self.plan_id, self.step_id, self.decision_id,
            operator_authorized=True, reason="Reviewed model suitability.",
        )
        self.planner.start_task(self.plan_id, self.step_id)
        self.planner.set_plan_status(self.plan_id, "active")
        self.adapter = FakeAdapter()
        self.executor = TaskModelExecutor(
            self.planner, self.routing, {"local": self.adapter},
        )

    def tearDown(self):
        self.temp.cleanup()

    def execute(self, **overrides):
        args = {
            "system_prompt": "You are MOCHI. Produce a careful analysis.",
            "task_input": "Review the evidence supplied for this task.",
            "operator_authorized": True,
        }
        args.update(overrides)
        return self.executor.execute(self.plan_id, self.step_id, **args)

    def test_invokes_only_confirmed_adapter_and_keeps_output_unverified(self):
        result = self.execute()
        self.assertEqual(result["status"], "succeeded")
        self.assertEqual(self.adapter.calls.__len__(), 1)
        self.assertEqual(result["execution"]["model_id"], "local")
        self.assertEqual(result["execution"]["response"], "Draft analysis.")
        self.assertEqual(result["execution"]["response_trust"], "unverified_model_output")
        self.assertFalse(result["fallback_attempted"])
        self.assertFalse(result["task_completed"])
        self.assertFalse(result["tool_authorization_changed"])
        step = self.planner.get_plan(self.plan_id)["steps"][0]
        self.assertEqual(step["status"], "in_progress")

    def test_inconsistent_legacy_graph_cannot_reach_provider(self):
        plan = self.planner._load(self.plan_id)
        plan["steps"].append({"step_id": "a"*32, "title": "Unmet prerequisite", "status": "pending"})
        plan["steps"][0]["depends_on"] = ["a"*32]
        self.planner._save(plan)
        with self.assertRaisesRegex(PermissionError, "prerequisites"):
            self.execute()
        self.assertEqual(self.adapter.calls, [])

    def test_requires_operator_authorization(self):
        with self.assertRaises(PermissionError):
            self.execute(operator_authorized=False)
        self.assertEqual(self.adapter.calls, [])

    def test_requires_started_task_and_confirmed_selection(self):
        self.planner.update_step(self.plan_id, self.step_id, "pending")
        with self.assertRaises(PermissionError):
            self.execute()
        self.assertEqual(self.adapter.calls, [])

    def test_requires_explicit_registered_adapter_and_matching_model(self):
        missing = TaskModelExecutor(self.planner, self.routing, {})
        with self.assertRaises(PermissionError):
            missing.execute(
                self.plan_id, self.step_id, system_prompt="system",
                task_input="input", operator_authorized=True,
            )
        mismatched = FakeAdapter()
        mismatched.model = "different"
        bad = TaskModelExecutor(self.planner, self.routing, {"local": mismatched})
        with self.assertRaises(PermissionError):
            bad.execute(
                self.plan_id, self.step_id, system_prompt="system",
                task_input="input", operator_authorized=True,
            )

    def test_failure_is_sanitized_and_blocks_task_without_fallback(self):
        self.adapter.error = RuntimeError("secret token should not be persisted")
        result = self.execute()
        self.assertEqual(result["status"], "failed")
        self.assertFalse(result["fallback_attempted"])
        self.assertTrue(result["task_blocked_for_review"])
        self.assertEqual(self.planner.get_plan(self.plan_id)["steps"][0]["status"], "blocked")
        records = self.executor.list_executions()
        self.assertEqual(records[0]["status"], "failed")
        self.assertNotIn("secret token", str(records))
        self.assertNotIn("secret token", str(result))

    def test_retry_requires_review_and_explicit_retry_flag(self):
        self.adapter.error = RuntimeError("provider unavailable")
        self.execute()
        with self.assertRaises(PermissionError):
            self.execute(retry_failed=True)
        self.planner.review_failure(
            self.plan_id, self.step_id,
            review="Transient provider outage reviewed; retry approved.",
            retry=True, operator_authorized=True,
        )
        self.planner.start_task(self.plan_id, self.step_id)
        self.planner.set_plan_status(self.plan_id, "active")
        self.adapter.error = None
        result = self.execute(retry_failed=True)
        self.assertEqual(result["status"], "succeeded")
        self.assertEqual(result["execution"]["retry_of"], self.executor.list_executions()[0]["execution_id"])

    def test_success_does_not_complete_task_and_output_requires_evidence(self):
        self.execute()
        step = self.planner.get_plan(self.plan_id)["steps"][0]
        self.assertEqual(step["status"], "in_progress")
        self.assertEqual(step["model_selection"]["decision_id"], self.decision_id)

    def test_model_disabled_after_confirmation_is_rejected(self):
        self.routing.models[0]["enabled"] = False
        with self.assertRaises(PermissionError):
            self.execute()
        self.assertEqual(self.adapter.calls, [])

    def test_interrupted_execution_requires_operator_recovery_before_retry(self):
        self.executor._save({"executions": [{
            "execution_id": "interrupted-1",
            "plan_id": self.plan_id,
            "step_id": self.step_id,
            "status": "running",
        }]})
        with self.assertRaises(PermissionError):
            self.executor.recover_interrupted(
                self.plan_id, self.step_id, "interrupted-1",
                operator_authorized=False, reason="Process stopped.",
            )
        recovered = self.executor.recover_interrupted(
            self.plan_id, self.step_id, "interrupted-1",
            operator_authorized=True, reason="Host process restarted without a terminal result.",
        )
        self.assertEqual(recovered["status"], "interrupted")
        self.assertEqual(self.planner.get_plan(self.plan_id)["steps"][0]["status"], "blocked")
        with self.assertRaises(ValueError):
            self.executor.recover_interrupted(
                self.plan_id, self.step_id, "interrupted-1",
                operator_authorized=True, reason="Duplicate recovery.",
            )

    def test_interrupted_execution_retries_only_after_operator_review(self):
        self.executor.providers["local"] = InterruptedAdapter()
        with self.assertRaises(KeyboardInterrupt):
            self.execute()
        interrupted = self.executor.list_executions()[-1]
        self.assertEqual(interrupted["status"], "running")
        recovered = self.executor.recover_interrupted(
            self.plan_id, self.step_id, interrupted["execution_id"],
            operator_authorized=True, reason="Host restart confirmed execution interruption.",
        )
        self.assertEqual(recovered["status"], "interrupted")
        self.planner.review_failure(
            self.plan_id, self.step_id,
            review="Operator reviewed the interruption and approved one retry.",
            retry=True, operator_authorized=True,
        )
        self.planner.start_task(self.plan_id, self.step_id)
        self.planner.set_plan_status(self.plan_id, "active")
        self.executor.providers["local"] = FakeAdapter(response="Recovered task result.")
        with self.assertRaises(PermissionError):
            self.execute()
        result = self.execute(retry_interrupted=True)
        self.assertEqual(result["status"], "succeeded")
        self.assertEqual(result["execution"]["retry_of"], interrupted["execution_id"])
        self.assertEqual(result["execution"]["retry_mode"], "interrupted_after_operator_review")
        self.assertEqual(len(self.executor.list_executions()), 2)

    def test_circuit_breaker_gates_provider_after_consecutive_failures_until_operator_reset(self):
        self.executor = TaskModelExecutor(
            self.planner, self.routing, {"local": self.adapter},
            circuit_breaker_threshold=2,
        )
        self.adapter.error = RuntimeError("provider unavailable")
        first = self.execute()
        self.assertEqual(first["status"], "failed")
        self.planner.review_failure(
            self.plan_id, self.step_id, review="First failure reviewed.",
            retry=True, operator_authorized=True,
        )
        self.planner.start_task(self.plan_id, self.step_id)
        self.planner.set_plan_status(self.plan_id, "active")
        second = self.execute(retry_failed=True)
        self.assertEqual(second["status"], "failed")
        self.assertEqual(self.executor.circuit_breaker_status()["status"], "open")
        self.assertFalse(self.executor.circuit_breaker_status()["agent_disabled"])
        self.planner.review_failure(
            self.plan_id, self.step_id, review="Task retry reviewed.",
            retry=True, operator_authorized=True,
        )
        self.planner.start_task(self.plan_id, self.step_id)
        self.planner.set_plan_status(self.plan_id, "active")
        calls_before = len(self.adapter.calls)
        with self.assertRaises(PermissionError):
            self.execute(retry_failed=True)
        self.assertEqual(len(self.adapter.calls), calls_before)
        with self.assertRaises(PermissionError):
            self.executor.review_circuit_breaker(
                reason="Unapproved reset.", reset=True, operator_authorized=False,
            )
        reset = self.executor.review_circuit_breaker(
            reason="Operator inspected provider outage and authorized recovery.",
            reset=True, operator_authorized=True,
        )
        self.assertEqual(reset["status"], "reset")
        self.assertEqual(self.executor.circuit_breaker_status()["status"], "closed")
        self.adapter.error = None
        result = self.execute(retry_failed=True)
        self.assertEqual(result["status"], "succeeded")

    def test_system_prompt_and_input_are_bounded(self):
        with self.assertRaises(ValueError):
            self.execute(system_prompt="x" * 8001)
        with self.assertRaises(ValueError):
            self.execute(task_input="x" * 12001)
        self.assertEqual(self.adapter.calls, [])


if __name__ == "__main__":
    unittest.main()
