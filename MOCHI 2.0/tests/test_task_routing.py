"""Tests for operator-confirmed model selection on persistent plan tasks."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from mochi.model_routing import ModelRoutingPolicy
from mochi.specialists import SpecialistRegistry
from mochi.task_planning import AgentTaskPlanner
from mochi.task_routing import TaskModelCoordinator
from mochi.workspace import AgentWorkspace, AgentWorkspaceStore


MODELS = [
    {"model_id": "local", "provider": "local", "model": "tiny", "tier": "local", "capability": 1},
    {"model_id": "advanced", "provider": "remote", "model": "reasoner", "tier": "advanced", "capability": 3},
]


class TaskModelCoordinatorTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.workspace = AgentWorkspace(
            AgentWorkspaceStore(Path(self.temp.name) / "workspace.json"), "agent-a",
        )
        self.planner = AgentTaskPlanner(self.workspace)
        self.plan = self.planner.create_plan("Release review", ["Review release risks"])
        self.step_id = self.plan["steps"][0]["step_id"]
        self.specialists = SpecialistRegistry(self.workspace)
        self.routing = ModelRoutingPolicy(
            self.workspace, MODELS, specialist_registry=self.specialists,
        )
        self.coordinator = TaskModelCoordinator(self.planner, self.routing)

    def tearDown(self):
        self.temp.cleanup()

    def recommend(self, **kwargs):
        args = {"complexity": "complex", "risk": "high"}
        args.update(kwargs)
        return self.coordinator.recommend(self.plan["plan_id"], self.step_id, **args)

    def test_recommendation_attaches_to_real_task_but_does_not_start_or_execute(self):
        result = self.recommend()
        self.assertEqual(result["routing"]["status"], "awaiting_operator")
        self.assertEqual(result["routing"]["recommended_model"]["model_id"], "advanced")
        self.assertFalse(result["provider_invoked"])
        self.assertFalse(result["tool_authorization_changed"])
        step = self.planner.get_plan(self.plan["plan_id"])["steps"][0]
        self.assertEqual(step["status"], "pending")
        self.assertEqual(step["model_routing"]["decision_id"], result["decision"]["decision_id"])
        self.assertNotIn("model_selection", step)

    def test_confirmation_requires_operator_and_reason(self):
        result = self.recommend()
        decision_id = result["decision"]["decision_id"]
        with self.assertRaises(PermissionError):
            self.coordinator.confirm(
                self.plan["plan_id"], self.step_id, decision_id,
                operator_authorized=False, reason="I reviewed it.",
            )
        with self.assertRaises(ValueError):
            self.coordinator.confirm(
                self.plan["plan_id"], self.step_id, decision_id,
                operator_authorized=True, reason=" ",
            )
        confirmed = self.coordinator.confirm(
            self.plan["plan_id"], self.step_id, decision_id,
            operator_authorized=True, reason="Capability and risk reviewed.",
        )
        self.assertEqual(confirmed["status"], "confirmed")
        self.assertEqual(confirmed["model"]["model_id"], "advanced")
        self.assertFalse(confirmed["provider_invoked"])
        self.assertFalse(confirmed["tool_authorization_changed"])
        step = self.planner.get_plan(self.plan["plan_id"])["steps"][0]
        self.assertEqual(step["status"], "pending")
        self.assertEqual(step["model_selection"]["confirmed_by"], "operator")
        with self.assertRaises(ValueError):
            self.coordinator.confirm(
                self.plan["plan_id"], self.step_id, decision_id,
                operator_authorized=True, reason="Duplicate confirmation.",
            )

    def test_only_current_decision_can_be_confirmed(self):
        first = self.recommend()
        second = self.recommend(complexity="simple", risk="low")
        with self.assertRaises(ValueError):
            self.coordinator.confirm(
                self.plan["plan_id"], self.step_id, first["decision"]["decision_id"],
                operator_authorized=True, reason="Stale recommendation.",
            )
        confirmed = self.coordinator.confirm(
            self.plan["plan_id"], self.step_id, second["decision"]["decision_id"],
            operator_authorized=True, reason="Confirm current recommendation.",
        )
        self.assertEqual(confirmed["model"]["model_id"], "local")

    def test_no_suitable_model_cannot_be_confirmed(self):
        self.routing.models = [dict(MODELS[0], enabled=True)]
        result = self.recommend(complexity="expert", risk="critical")
        self.assertEqual(result["routing"]["recommended_model"], None)
        with self.assertRaises(PermissionError):
            self.coordinator.confirm(
                self.plan["plan_id"], self.step_id, result["decision"]["decision_id"],
                operator_authorized=True, reason="No model available.",
            )

    def test_model_must_still_be_enabled_and_match_configuration(self):
        result = self.recommend()
        self.routing.models[1]["enabled"] = False
        with self.assertRaises(PermissionError):
            self.coordinator.confirm(
                self.plan["plan_id"], self.step_id, result["decision"]["decision_id"],
                operator_authorized=True, reason="Model disabled after recommendation.",
            )

    def test_specialist_must_match_operator_approved_task_assignment(self):
        specialist = self.specialists.create(
            "Researcher", "Release analyst", ["research"],
            operator_authorized=True,
        )
        self.specialists.assign_task(
            self.planner, self.plan["plan_id"], self.step_id,
            specialist["specialist_id"], ["research"], operator_authorized=True,
        )
        with self.assertRaises(PermissionError):
            self.recommend(specialist_id="not-the-assigned-specialist")
        result = self.recommend(required_skills=["research"])
        self.assertEqual(
            result["decision"]["specialist_context"]["specialist_id"],
            specialist["specialist_id"],
        )

    def test_task_must_be_in_a_mutable_plan_state(self):
        self.planner.set_plan_status(self.plan["plan_id"], "paused")
        with self.assertRaises(PermissionError):
            self.recommend()

    def test_confirmed_model_does_not_start_pending_task(self):
        result = self.recommend(complexity="simple", risk="low")
        self.coordinator.confirm(
            self.plan["plan_id"], self.step_id, result["decision"]["decision_id"],
            operator_authorized=True, reason="Use configured local model.",
        )
        self.assertEqual(
            self.planner.get_plan(self.plan["plan_id"])["steps"][0]["status"],
            "pending",
        )

    def test_planner_and_router_must_share_workspace(self):
        other_workspace = AgentWorkspace(
            AgentWorkspaceStore(Path(self.temp.name) / "other.json"), "agent-b",
        )
        with self.assertRaises(ValueError):
            TaskModelCoordinator(
                AgentTaskPlanner(other_workspace), self.routing,
            )


if __name__ == "__main__":
    unittest.main()
