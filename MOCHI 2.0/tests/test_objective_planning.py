"""Tests for accepted-objective to task-plan provenance linking."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from mochi.objectives import AgentObjectiveAccess, ObjectiveStore
from mochi.objective_planning import ObjectivePlanCoordinator
from mochi.task_planning import AgentTaskPlanner
from mochi.workspace import AgentWorkspace, AgentWorkspaceStore


class ObjectivePlanCoordinatorTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.agent_id = "objective-plan-agent"
        self.workspace = AgentWorkspace(
            AgentWorkspaceStore(Path(self.temp.name) / "workspace.json"), self.agent_id,
        )
        self.planner = AgentTaskPlanner(self.workspace)
        self.access = AgentObjectiveAccess(
            ObjectiveStore(Path(self.temp.name) / "objectives.json"), self.agent_id,
        )
        self.coordinator = ObjectivePlanCoordinator(self.access, self.planner)

    def tearDown(self):
        self.temp.cleanup()

    def test_plan_requires_accepted_objective_and_records_provenance(self):
        with self.assertRaises(PermissionError):
            self.coordinator.create_plan(["Research sources"], rationale="No accepted objective yet.")
        proposal = self.access.propose(
            "Prepare an evidence-backed release assessment",
            rationale="The agent proposes a measurable deliverable.",
        )
        accepted = self.access.decide(
            proposal["proposal_id"], accept=True,
            note="The subject agent accepts this objective.",
        )
        plan = self.coordinator.create_plan(
            ["Acquire sources", "Prepare assessment"],
            rationale="Convert the accepted objective into dependent tasks.",
        )
        self.assertEqual(plan["title"], accepted["objective"])
        self.assertEqual(plan["objective_provenance"]["agent_id"], self.agent_id)
        self.assertEqual(
            plan["objective_provenance"]["accepted_proposal_id"], accepted["proposal_id"],
        )
        self.assertEqual(plan["objective_provenance"]["objective_version"], 1)

    def test_objective_capability_must_match_planner_owner(self):
        other = AgentWorkspace(
            AgentWorkspaceStore(Path(self.temp.name) / "other.json"), "other-agent",
        )
        with self.assertRaises(ValueError):
            ObjectivePlanCoordinator(self.access, AgentTaskPlanner(other))


if __name__ == "__main__":
    unittest.main()
