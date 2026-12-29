"""Tests for advisory model routing and operator-controlled overrides."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from mochi.model_routing import ModelRoutingPolicy
from mochi.specialists import SpecialistRegistry
from mochi.workspace import AgentWorkspace, AgentWorkspaceStore


MODELS = [
    {"model_id": "local-a", "provider": "local", "model": "tiny", "tier": "local", "capability": 1},
    {"model_id": "standard-a", "provider": "ollama", "model": "qwen-small", "tier": "standard", "capability": 2},
    {"model_id": "advanced-a", "provider": "remote", "model": "model-advanced", "tier": "advanced", "capability": 3},
    {"model_id": "reasoning-a", "provider": "remote", "model": "model-reasoning", "tier": "reasoning", "capability": 4},
]


class ModelRoutingPolicyTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.workspace = AgentWorkspace(
            AgentWorkspaceStore(Path(self.temp.name) / "workspace.json"), "agent-a",
        )
        self.registry = SpecialistRegistry(self.workspace)
        self.policy = ModelRoutingPolicy(
            self.workspace, MODELS, specialist_registry=self.registry,
        )

    def tearDown(self):
        self.temp.cleanup()

    def route(self, **overrides):
        args = {
            "task_id": "task-1",
            "task_summary": "Review and summarize the project changes.",
            "complexity": "simple",
            "risk": "low",
        }
        args.update(overrides)
        return self.policy.route(**args)

    def test_selects_least_capable_enabled_model_meeting_floor(self):
        self.assertEqual(self.route()["selected_model"]["model_id"], "local-a")
        self.assertEqual(
            self.route(complexity="complex")["selected_model"]["model_id"],
            "advanced-a",
        )
        self.assertEqual(
            self.route(risk="critical")["selected_model"]["model_id"],
            "reasoning-a",
        )

    def test_risk_floor_can_raise_model_above_complexity_floor(self):
        result = self.route(complexity="simple", risk="high")
        self.assertEqual(result["required_capability"], 3)
        self.assertEqual(result["selected_model"]["model_id"], "advanced-a")

    def test_no_model_is_invented_when_none_is_configured_or_suitable(self):
        empty = ModelRoutingPolicy(self.workspace, [])
        self.assertEqual(empty.route(
            task_id="empty", task_summary="No provider", complexity="simple", risk="low",
        )["status"], "no_model_configured")
        only_local = ModelRoutingPolicy(self.workspace, [MODELS[0]])
        result = only_local.route(
            task_id="hard", task_summary="High risk", complexity="expert", risk="critical",
        )
        self.assertEqual(result["status"], "no_suitable_model")
        self.assertIsNone(result["selected_model"])

    def test_disabled_profiles_are_not_selected(self):
        records = [dict(item) for item in MODELS]
        records[0]["enabled"] = False
        result = ModelRoutingPolicy(self.workspace, records).route(
            task_id="t", task_summary="A task", complexity="simple", risk="low",
        )
        self.assertEqual(result["selected_model"]["model_id"], "standard-a")

    def test_specialist_context_is_validated_and_snapshotted(self):
        specialist = self.registry.create(
            "Researcher", "Evidence reviewer", ["research", "writing"],
            operator_authorized=True,
        )
        result = self.route(
            required_skills=["research"],
            specialist_id=specialist["specialist_id"],
        )
        self.assertEqual(result["specialist_context"]["name"], "Researcher")
        self.assertEqual(result["specialist_context"]["declared_skills"], ["research", "writing"])
        with self.assertRaises(ValueError):
            self.route(
                required_skills=["engineering"],
                specialist_id=specialist["specialist_id"],
            )
        self.registry.set_enabled(
            specialist["specialist_id"], False, operator_authorized=True,
        )
        with self.assertRaises(PermissionError):
            self.route(specialist_id=specialist["specialist_id"])

    def test_operator_override_is_explicit_and_limited_to_enabled_config(self):
        result = self.route(complexity="complex")
        with self.assertRaises(PermissionError):
            self.policy.override(
                result["decision_id"], "local-a", reason="Cheaper",
                operator_authorized=False,
            )
        with self.assertRaises(ValueError):
            self.policy.override(
                result["decision_id"], "unknown", reason="Unconfigured",
                operator_authorized=True,
            )
        changed = self.policy.override(
            result["decision_id"], "local-a", reason="Operator accepted lower capability.",
            operator_authorized=True,
        )
        self.assertEqual(changed["status"], "operator_override")
        self.assertEqual(changed["selected_model"]["model_id"], "local-a")
        self.assertFalse(changed["tool_authorization_changed"])
        self.assertFalse(changed["approval_state_changed"])
        self.assertEqual(len(changed["override_history"]), 1)

    def test_decisions_persist_and_are_filterable_by_task(self):
        first = self.route(task_id="task-a")
        self.route(task_id="task-b")
        restarted = ModelRoutingPolicy(
            AgentWorkspace(AgentWorkspaceStore(Path(self.temp.name) / "workspace.json"), "agent-a"),
            MODELS,
        )
        self.assertEqual(
            [item["decision_id"] for item in restarted.list_decisions(task_id="task-a")],
            [first["decision_id"]],
        )

    def test_invalid_configuration_and_request_are_rejected(self):
        with self.assertRaises(ValueError):
            ModelRoutingPolicy(self.workspace, [MODELS[0], MODELS[0]])
        invalid = dict(MODELS[0], capability=True)
        with self.assertRaises(ValueError):
            ModelRoutingPolicy(self.workspace, [invalid])
        with self.assertRaises(ValueError):
            self.route(complexity="unknown")
        with self.assertRaises(ValueError):
            self.route(risk="unknown")
        with self.assertRaises(ValueError):
            self.route(task_summary=" ")

    def test_routing_does_not_change_plan_or_execute_tools(self):
        result = self.route()
        self.assertFalse(result["tool_authorization_changed"])
        self.assertFalse(result["approval_state_changed"])
        self.assertNotIn("execute", result)
        self.assertNotIn("tool", result)


if __name__ == "__main__":
    unittest.main()
