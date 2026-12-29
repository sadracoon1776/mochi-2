"""Tests for evidence-based skill competency measurement."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from mochi.competency import SkillCompetencyTracker
from mochi.workspace import AgentWorkspace, AgentWorkspaceStore


class SkillCompetencyTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        store = AgentWorkspaceStore(Path(self.temp.name) / "workspace.json")
        self.tracker = SkillCompetencyTracker(AgentWorkspace(store, "agent-a"))

    def tearDown(self):
        self.temp.cleanup()

    def test_usage_alone_does_not_create_competency(self):
        self.assertEqual(self.tracker.assess("Research")["confidence"], "insufficient")
        self.assertEqual(self.tracker.assess("Research")["attempts"], 0)

    def test_verified_outcomes_update_persistent_measure(self):
        self.tracker.record_outcome("Research", task_id="task-1", success=True, evidence="Sources checked.")
        self.tracker.record_outcome("Research", task_id="task-2", success=False, evidence="Source was stale.")
        result = self.tracker.record_outcome("Research", task_id="task-3", success=True, evidence="Finding reproduced.")
        self.assertEqual(result["attempts"], 3)
        self.assertEqual(result["success_rate"], 0.6667)
        self.assertEqual(result["confidence"], "medium")
        restarted_store = AgentWorkspaceStore(Path(self.temp.name) / "workspace.json")
        restarted = SkillCompetencyTracker(AgentWorkspace(restarted_store, "agent-a"))
        self.assertEqual(restarted.assess("research")["attempts"], 3)

    def test_duplicate_task_evidence_is_rejected(self):
        self.tracker.record_outcome("Writing", task_id="task-1", success=True, evidence="Review passed.")
        with self.assertRaises(ValueError):
            self.tracker.record_outcome("Writing", task_id="task-1", success=True, evidence="Duplicate.")

    def test_invalid_outcome_is_rejected(self):
        with self.assertRaises(ValueError):
            self.tracker.record_outcome("Writing", task_id="", success=True, evidence="Proof.")
        with self.assertRaises(TypeError):
            self.tracker.record_outcome("Writing", task_id="task-2", success="yes", evidence="Proof.")


if __name__ == "__main__":
    unittest.main()
