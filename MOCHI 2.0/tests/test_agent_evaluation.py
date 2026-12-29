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

    def test_collaboration_benchmark_measures_verified_coverage_against_solo(self):
        workspaces = {
            "solo-agent": FakeWorkspace("solo-agent"),
            "specialist-a": FakeWorkspace("specialist-a"),
            "specialist-b": FakeWorkspace("specialist-b"),
        }
        solo_id = "a" * 32 + ":" + "b" * 32
        first_id = "c" * 32 + ":" + "d" * 32
        second_id = "e" * 32 + ":" + "f" * 32

        def verified(workspace, task_id):
            criteria = {
                ("solo-agent", solo_id): ["A", "B"],
                ("specialist-a", first_id): ["A", "B"],
                ("specialist-b", second_id): ["C", "D"],
            }[(workspace.agent_id, task_id)]
            return workspace.plan, {
                "result_verification": {
                    "status": "passed",
                    "reviewer_id": "independent-reviewer",
                    "criteria": [
                        {"criterion": item, "status": "verified", "evidence_refs": [{"evidence_id": item}]}
                        for item in criteria
                    ],
                    "claims": [{"evidence_refs": [{"evidence_id": "claim-proof"}]}],
                }
            }

        with patch("mochi.agent_evaluation.load_verified_task", side_effect=verified):
            result = self.engine.evaluate_collaboration_benchmark(
                "coverage-v1",
                ["A", "B", "C", "D"],
                workspaces,
                {"agent_id": "solo-agent", "task_id": solo_id},
                [
                    {"agent_id": "specialist-a", "task_id": first_id},
                    {"agent_id": "specialist-b", "task_id": second_id},
                ],
            )
        self.assertEqual(result["solo_baseline"]["score"], 0.5)
        self.assertEqual(result["collaboration"]["score"], 1.0)
        self.assertEqual(result["improvement_percentage_points"], 50.0)
        self.assertEqual(
            result["assessment"], "collaboration_improved_rubric_coverage",
        )
        self.assertEqual(result["collaboration"]["verified_task_count"], 2)
        self.assertFalse(result["automatic_memory_write"])
        self.assertFalse(result["automatic_execution_authorization"])

    def test_collaboration_benchmark_requires_verified_solo_and_distinct_specialists(self):
        workspaces = {
            "solo-agent": FakeWorkspace("solo-agent"),
            "specialist-a": FakeWorkspace("specialist-a"),
            "specialist-b": FakeWorkspace("specialist-b"),
        }
        solo_id = "a" * 32 + ":" + "b" * 32
        first_id = "c" * 32 + ":" + "d" * 32
        second_id = "e" * 32 + ":" + "f" * 32
        with patch("mochi.agent_evaluation.load_verified_task", side_effect=PermissionError("unverified")):
            result = self.engine.evaluate_collaboration_benchmark(
                "coverage-v1", ["A", "B"], workspaces,
                {"agent_id": "solo-agent", "task_id": solo_id},
                [
                    {"agent_id": "specialist-a", "task_id": first_id},
                    {"agent_id": "specialist-b", "task_id": second_id},
                ],
            )
        self.assertEqual(result["assessment"], "insufficient_evidence")
        self.assertIsNone(result["relative_improvement"])

        def only_one_specialist_verified(workspace, task_id):
            if workspace.agent_id == "specialist-b":
                raise PermissionError("second specialist has no verified result")
            return workspace.plan, {
                "result_verification": {
                    "status": "passed",
                    "reviewer_id": "independent-reviewer",
                    "criteria": [
                        {"criterion": "A", "status": "verified", "evidence_refs": [{"evidence_id": "A"}]},
                    ],
                    "claims": [{"evidence_refs": [{"evidence_id": "claim-proof"}]}],
                }
            }

        with patch("mochi.agent_evaluation.load_verified_task", side_effect=only_one_specialist_verified):
            partial = self.engine.evaluate_collaboration_benchmark(
                "coverage-v1", ["A", "B"], workspaces,
                {"agent_id": "solo-agent", "task_id": solo_id},
                [
                    {"agent_id": "specialist-a", "task_id": first_id},
                    {"agent_id": "specialist-b", "task_id": second_id},
                ],
            )
        self.assertEqual(partial["assessment"], "insufficient_evidence")

        with self.assertRaises(ValueError):
            self.engine.evaluate_collaboration_benchmark(
                "coverage-v1", ["A"], workspaces,
                {"agent_id": "solo-agent", "task_id": solo_id},
                [
                    {"agent_id": "specialist-a", "task_id": first_id},
                    {"agent_id": "specialist-a", "task_id": second_id},
                ],
            )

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

    def test_correlated_provider_failures_are_detected_without_claiming_causation(self):
        common = {
            "status": "failed",
            "provider": "local-provider",
            "model_id": "model-1",
            "error_type": "TimeoutError",
        }
        first = dict(common, failed_at="2026-12-29T10:00:00+00:00")
        second = dict(common, failed_at="2026-12-29T10:02:00+00:00")
        result = self.engine.evaluate_correlated_failures({
            "agent-a": FakeWorkspace("agent-a", executions=[first]),
            "agent-b": FakeWorkspace("agent-b", executions=[second]),
        })
        self.assertEqual(result["cluster_count"], 1)
        cluster = result["failure_clusters"][0]
        self.assertEqual(cluster["affected_agent_ids"], ["agent-a", "agent-b"])
        self.assertEqual(
            cluster["assessment"],
            "possible_shared_provider_or_infrastructure_failure",
        )
        self.assertFalse(result["automatic_disable"])
        self.assertFalse(result["automatic_trust_change"])

    def test_correlated_failures_ignore_unrelated_models_and_out_of_window_events(self):
        result = self.engine.evaluate_correlated_failures({
            "agent-a": FakeWorkspace("agent-a", executions=[{
                "status": "failed", "provider": "provider-a", "model_id": "model-a",
                "error_type": "TimeoutError", "failed_at": "2026-12-29T10:00:00+00:00",
            }]),
            "agent-b": FakeWorkspace("agent-b", executions=[{
                "status": "failed", "provider": "provider-b", "model_id": "model-b",
                "error_type": "TimeoutError", "failed_at": "2026-12-29T10:01:00+00:00",
            }]),
        })
        self.assertEqual(result["cluster_count"], 0)

    def test_correlated_failure_analysis_validates_workspace_owner_and_bounds(self):
        with self.assertRaises(PermissionError):
            self.engine.evaluate_correlated_failures({
                "agent-a": FakeWorkspace("different-agent"),
                "agent-b": FakeWorkspace("agent-b"),
            })
        with self.assertRaises(ValueError):
            self.engine.evaluate_correlated_failures(
                {"agent-a": FakeWorkspace("agent-a"), "agent-b": FakeWorkspace("agent-b")},
                window_seconds=5,
            )

    def test_failure_threshold_is_bounded(self):
        workspace = FakeWorkspace("agent-a")
        for value in (True, 1, 6):
            with self.subTest(value=value), self.assertRaises(ValueError):
                self.engine.circuit_breaker_advice(
                    "agent-a", workspace, failure_threshold=value,
                )


if __name__ == "__main__":
    unittest.main()
