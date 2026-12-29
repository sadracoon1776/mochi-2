"""Tests for dependency-aware task orchestration and recovery."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from mochi.task_planning import AgentTaskPlanner
from mochi.workspace import AgentWorkspace, AgentWorkspaceStore
from mochi.orchestration import DAGTaskOrchestrator


class DAGOrchestrationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / "workspace.json"
        self.store = AgentWorkspaceStore(self.path)
        self.planner = AgentTaskPlanner(AgentWorkspace(self.store, "agent-a"))
        self.engine = DAGTaskOrchestrator(self.planner)
        self.plan = self.planner.create_plan("Ship feature", ["Inspect", "Implement", "Verify"])
        self.a, self.b, self.c = [s["step_id"] for s in self.plan["steps"]]
        self.engine.set_dependencies(self.plan["plan_id"], {self.b: [self.a], self.c: [self.b]})

    def tearDown(self):
        self.temp.cleanup()

    def test_ready_tasks_follow_dag(self):
        self.assertEqual([s["step_id"] for s in self.engine.ready_steps(self.plan["plan_id"])], [self.a])
        with self.assertRaises(PermissionError):
            self.engine.start_task(self.plan["plan_id"], self.b)
        self.engine.start_task(self.plan["plan_id"], self.a)
        self.engine.complete_task(self.plan["plan_id"], self.a, evidence="Inspection passed.")
        self.assertEqual([s["step_id"] for s in self.engine.ready_steps(self.plan["plan_id"])], [self.b])

    def test_cycle_rejected_without_saving_invalid_graph(self):
        with self.assertRaises(ValueError):
            self.engine.set_dependencies(self.plan["plan_id"], {self.a: [self.c]})
        self.assertEqual([s["step_id"] for s in self.engine.ready_steps(self.plan["plan_id"])], [self.a])

    def test_checkpoint_and_resume_preserve_state_after_restart(self):
        self.engine.start_task(self.plan["plan_id"], self.a)
        self.engine.complete_task(self.plan["plan_id"], self.a, evidence="Source inspected.")
        self.engine.start_task(self.plan["plan_id"], self.b)
        self.engine.checkpoint(self.plan["plan_id"])
        restarted = DAGTaskOrchestrator(AgentTaskPlanner(AgentWorkspace(AgentWorkspaceStore(self.path), "agent-a")))
        result = restarted.resume(self.plan["plan_id"])
        self.assertTrue(result["preserved"])
        self.assertEqual(result["ready"], [])
        statuses = {s["step_id"]: s["status"] for s in restarted.planner.get_plan(self.plan["plan_id"])["steps"]}
        self.assertEqual(statuses[self.a], "completed")
        self.assertEqual(statuses[self.b], "in_progress")
        restarted.complete_task(self.plan["plan_id"], self.b, evidence="Implementation verified.")
        self.assertEqual([s["step_id"] for s in restarted.ready_steps(self.plan["plan_id"])], [self.c])

    def test_blocked_task_requires_review_before_retry(self):
        self.engine.start_task(self.plan["plan_id"], self.a)
        self.engine.block_task(self.plan["plan_id"], self.a, reason="Missing dependency.")
        with self.assertRaises(PermissionError):
            self.engine.review_failure(
                self.plan["plan_id"], self.a, review="Unapproved review.", retry=False,
                operator_authorized=False,
            )
        reviewed = self.engine.review_failure(self.plan["plan_id"], self.a, review="Investigated; waiting for operator.", retry=False, operator_authorized=True)
        self.assertEqual(next(s for s in reviewed["steps"] if s["step_id"] == self.a)["status"], "blocked")
        result = self.engine.review_failure(self.plan["plan_id"], self.a, review="Added fixture.", retry=True, operator_authorized=True)
        self.assertEqual(next(s for s in result["steps"] if s["step_id"] == self.a)["status"], "pending")
        self.assertEqual(len(next(s for s in result["steps"] if s["step_id"] == self.a)["failure_reviews"]), 2)

    def test_existing_planning_capability_exposes_group3_methods(self):
        self.planner.set_dependencies(self.plan["plan_id"], {self.b: [self.a]})
        self.assertEqual([s["step_id"] for s in self.planner.ready_steps(self.plan["plan_id"])], [self.a])
        self.planner.start_task(self.plan["plan_id"], self.a)
        self.planner.complete_task(self.plan["plan_id"], self.a, evidence="Verified through planner capability.")
        self.assertEqual([s["step_id"] for s in self.planner.ready_steps(self.plan["plan_id"])], [self.b])
        with self.assertRaises(ValueError):
            self.planner.record_skill_outcome(
                "Inspection", task_id="task-001", success=True,
                evidence="An arbitrary task ID is not verification evidence.",
            )
        self.assertEqual(self.planner.skill_competency("Inspection")["attempts"], 0)

    def test_dependencies_freeze_after_plan_leaves_draft_and_paused_plan_cannot_start(self):
        self.planner.set_plan_status(self.plan["plan_id"], "paused")
        with self.assertRaises(PermissionError):
            self.engine.start_task(self.plan["plan_id"], self.a)
        self.engine.resume(self.plan["plan_id"])
        self.engine.start_task(self.plan["plan_id"], self.a)
        with self.assertRaises(ValueError):
            self.engine.set_dependencies(self.plan["plan_id"], {self.c: [self.a]})

    def test_completion_requires_verified_evidence(self):
        self.engine.start_task(self.plan["plan_id"], self.a)
        with self.assertRaises(ValueError):
            self.engine.complete_task(self.plan["plan_id"], self.a, evidence=" ")
        with self.assertRaises(ValueError):
            self.engine.complete_task(self.plan["plan_id"], self.b, evidence="Done.")
        
if __name__ == "__main__":
    unittest.main()
