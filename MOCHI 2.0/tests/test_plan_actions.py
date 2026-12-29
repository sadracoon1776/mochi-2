"""Integration tests for task-linked, operator-approved action execution."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from mochi.action_executor import BoundedActionExecutor, ExecutionApprovalStore
from mochi.action_proposals import ActionProposalStore
from mochi.orchestration import DAGTaskOrchestrator
from mochi.plan_actions import PlanActionCoordinator
from mochi.task_planning import AgentTaskPlanner
from mochi.workspace import AgentWorkspace, AgentWorkspaceStore


class PlanActionCoordinatorTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="mochi-plan-actions-")
        root = Path(self.temp.name)
        self.workspace_store = AgentWorkspaceStore(root / "workspaces.json")
        self.workspace = AgentWorkspace(self.workspace_store, "agent-a")
        self.workspace.write_file("notes/source.txt", "Verified source material.")
        self.planner = AgentTaskPlanner(self.workspace)
        self.plan = self.planner.create_plan("Review source", ["Read and verify source"])
        self.step_id = self.plan["steps"][0]["step_id"]
        self.planner.start_task(self.plan["plan_id"], self.step_id)
        self.proposals = ActionProposalStore(root / "proposals.json")
        self.approvals = ExecutionApprovalStore(root / "approvals.json")
        self.executor = BoundedActionExecutor(
            self.proposals, self.workspace_store, self.approvals,
            audit_path=root / "executions.json",
        )
        self.bridge = PlanActionCoordinator(
            self.planner, self.proposals, self.approvals, self.executor,
        )

    def tearDown(self):
        self.temp.cleanup()

    def make_proposal(self, payload=None):
        return self.bridge.propose(
            self.plan["plan_id"], self.step_id,
            "read_workspace_document", "Read source document",
            "The task needs the source contents for review.",
            ["workspace.read"],
            payload if payload is not None else {"path": "notes/source.txt"},
        )["proposal"]

    def test_proposal_requires_operator_approval_and_execution_is_one_shot(self):
        proposal = self.make_proposal()
        with self.assertRaises(PermissionError):
            self.bridge.execute(self.plan["plan_id"], self.step_id, proposal["proposal_id"])
        with self.assertRaises(PermissionError):
            self.bridge.approve(
                self.plan["plan_id"], self.step_id, proposal["proposal_id"],
                approved_scopes=["workspace.read"], reason="Not authorized.",
                operator_authorized=False,
            )
        approved = self.bridge.approve(
            self.plan["plan_id"], self.step_id, proposal["proposal_id"],
            approved_scopes=["workspace.read"], reason="Reviewed exact read operation.",
            operator_authorized=True,
        )
        result = self.bridge.execute(self.plan["plan_id"], self.step_id, proposal["proposal_id"])
        self.assertEqual(result["status"], "executed")
        self.assertEqual(result["result"]["content"], "Verified source material.")
        self.assertFalse(result["task_completed"])
        self.assertEqual(
            self.planner.get_plan(self.plan["plan_id"])["steps"][0]["status"],
            "in_progress",
        )
        with self.assertRaises(PermissionError):
            self.bridge.execute(self.plan["plan_id"], self.step_id, proposal["proposal_id"])
        self.planner.complete_task(
            self.plan["plan_id"], self.step_id,
            evidence="Read result inspected and source facts verified.",
        )
        self.assertEqual(
            self.planner.get_plan(self.plan["plan_id"])["steps"][0]["status"],
            "completed",
        )
        self.assertTrue(approved["approval_id"])

    def test_action_failure_blocks_task_for_review(self):
        proposal = self.make_proposal({"path": "notes/missing.txt"})
        self.bridge.approve(
            self.plan["plan_id"], self.step_id, proposal["proposal_id"],
            approved_scopes=["workspace.read"], reason="Approve bounded read.",
            operator_authorized=True,
        )
        with self.assertRaises(KeyError):
            self.bridge.execute(self.plan["plan_id"], self.step_id, proposal["proposal_id"])
        plan = self.planner.get_plan(self.plan["plan_id"])
        self.assertEqual(plan["steps"][0]["status"], "blocked")
        link = plan["action_links"][0]
        self.assertEqual(link["status"], "failed")
        self.assertEqual(link["execution"]["error_type"], "KeyError")
        DAGTaskOrchestrator(self.planner).review_failure(
            self.plan["plan_id"], self.step_id,
            review="Confirmed path typo; corrected task instructions.", retry=True, operator_authorized=True,
        )
        self.assertEqual(
            self.planner.get_plan(self.plan["plan_id"])["steps"][0]["status"],
            "pending",
        )

    def test_proposal_only_allowed_for_active_in_progress_task(self):
        self.planner.set_plan_status(self.plan["plan_id"], "paused")
        with self.assertRaises(PermissionError):
            self.make_proposal()


if __name__ == "__main__":
    unittest.main()
