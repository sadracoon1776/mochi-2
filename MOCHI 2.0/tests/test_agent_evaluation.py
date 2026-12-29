"""Tests for evidence-grounded collective agent evaluation."""
from __future__ import annotations

import json
import unittest
from unittest.mock import patch

from mochi.agent_evaluation import AgentEvaluationEngine


class FakeWorkspace:
    def __init__(self, agent_id, *, completed=True, executions=None):
        self.agent_id = agent_id
        self.plan = {
            "plan_id": "a" * 32,
            "steps": [{
                "step_id": "b" * 32,
                "status": "completed" if completed else "blocked",
            }],
        }
        self.executions = executions or []

    def list_files(self):
        return [{"path": "plans/" + "a" * 32 + ".json"}]

    def read_file(self, path):
        if path == "plans/" + "a" * 32 + ".json":
            return {"content": json.dumps(self.plan)}
        if path == "routing/executions.json":
            return {"content": json.dumps({"executions": self.executions})}
        raise KeyError(path)


def verified_task(workspace, task_id):
    return workspace.plan, {
        "result_verification": {
            "reviewer_id": "reviewer-1",
            "reviewer_type": "human",
            "claims": [{"evidence_refs": [{"evidence_id": "e1"}]}],
            "criteria": [{"evidence_refs": [{"evidence_id": "e2"}]}],
            "execution_id": "execution-1",
        }
    }


class AgentEvaluationTests(unittest.TestCase):
    def setUp(self):
        self.engine = AgentEvaluationEngine()

    def test_only_independently_verified_tasks_count_as_evidence(self):
        workspace = FakeWorkspace("agent-a")
        with patch("mochi.agent_evaluation.load_verified_task", side_effect=verified_task):
            result = self.engine.evaluate_agent("agent-a", workspace)
        self.assertEqual(result["verified_task_count"], 1)
        self.assertEqual(result["verified_claim_count"], 1)
        self.assertEqual(result["registered_evidence_reference_count"], 2)
        self.assertEqual(result["assessment"], "insufficient_evidence")
        self.assertFalse(result["automatic_trust_change"])

    def test_completed_but_unverifiable_tasks_are_not_promoted(self):
        workspace = FakeWorkspace("agent-a")
        with patch("mochi.agent_evaluation.load_verified_task", side_effect=PermissionError("bad evidence")):
            result = self.engine.evaluate_agent("agent-a", workspace)
        self.assertEqual(result["verified_task_count"], 0)
        self.assertEqual(result["completed_unverified_count"], 1)

    def test_workspace_owner_must_match_agent_identity(self):
        with self.assertRaises(PermissionError):
            self.engine.evaluate_agent("agent-b", FakeWorkspace("agent-a"))

    def test_collective_report_keeps_agent_metrics_separate(self):
        workspaces = {
            "agent-a": FakeWorkspace("agent-a"),
            "agent-b": FakeWorkspace("agent-b", completed=False),
        }
        with patch("mochi.agent_evaluation.load_verified_task", side_effect=verified_task):
            result = self.engine.evaluate_collective(workspaces)
        self.assertEqual(result["agent_count"], 2)
        self.assertEqual(result["agents"][0]["agent_id"], "agent-a")
        self.assertEqual(result["agents"][1]["agent_id"], "agent-b")
        self.assertEqual(result["cross_agent_collusion_assessment"], "not_assessed")
        self.assertFalse(result["automatic_disable"])

    def test_circuit_breaker_advice_requires_consecutive_failures(self):
        workspace = FakeWorkspace("agent-a", executions=[
            {"status": "failed"}, {"status": "succeeded"},
            {"status": "failed"}, {"status": "failed"}, {"status": "failed"},
        ])
        advice = self.engine.circuit_breaker_advice("agent-a", workspace)
        self.assertEqual(advice["status"], "operator_review_recommended")
        self.assertTrue(advice["operator_review_required"])
        self.assertFalse(advice["automatic_disable"])

    def test_circuit_breaker_does_not_trigger_for_nonconsecutive_failures(self):
        workspace = FakeWorkspace("agent-a", executions=[
            {"status": "failed"}, {"status": "succeeded"}, {"status": "failed"},
        ])
        advice = self.engine.circuit_breaker_advice("agent-a", workspace)
        self.assertEqual(advice["status"], "no_trigger")
        self.assertFalse(advice["operator_review_required"])

    def test_failure_threshold_is_bounded(self):
        workspace = FakeWorkspace("agent-a")
        for value in (True, 1, 6):
            with self.subTest(value=value), self.assertRaises(ValueError):
                self.engine.circuit_breaker_advice(
                    "agent-a", workspace, failure_threshold=value,
                )


if __name__ == "__main__":
    unittest.main()
