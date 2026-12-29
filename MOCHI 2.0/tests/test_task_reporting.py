"""Tests for completion reporting from persisted objective plans."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from mochi.task_planning import AgentTaskPlanner
from mochi.task_reporting import ObjectiveCompletionReporter
from mochi.workspace import AgentWorkspace, AgentWorkspaceStore


class ObjectiveCompletionReporterTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.workspace = AgentWorkspace(
            AgentWorkspaceStore(Path(self.temp.name) / "workspace.json"), "report-agent",
        )
        self.planner = AgentTaskPlanner(self.workspace)
        self.plan = self.planner.create_plan(
            "Prepare a verified release report", ["Summarize the reviewed result"],
        )
        self.reporter = ObjectiveCompletionReporter(self.workspace)

    def tearDown(self):
        self.temp.cleanup()

    def test_report_requires_operator_and_completed_plan(self):
        with self.assertRaises(PermissionError):
            self.reporter.generate(self.plan["plan_id"], operator_authorized=False)
        with self.assertRaises(PermissionError):
            self.reporter.generate(self.plan["plan_id"], operator_authorized=True)

    def test_report_contains_only_completed_task_outcomes(self):
        step_id = self.plan["steps"][0]["step_id"]
        self.planner.start_task(self.plan["plan_id"], step_id)
        self.planner.update_step(
            self.plan["plan_id"], step_id, "completed",
            note="The release checklist was reviewed and the required result recorded.",
        )
        self.planner.set_plan_status(self.plan["plan_id"], "completed")
        report = self.reporter.generate(
            self.plan["plan_id"], operator_authorized=True,
        )
        self.assertEqual(report["status"], "completed")
        self.assertEqual(report["task_count"], 1)
        self.assertEqual(report["completed_task_count"], 1)
        self.assertEqual(report["tasks"][0]["status"], "completed")
        self.assertTrue(report["sha256"])
        verification = self.reporter.verify(self.plan["plan_id"])
        self.assertTrue(verification["valid"])
        saved = self.workspace.read_file(f"reports/{self.plan['plan_id']}.json")
        self.assertIn(report["report_id"], saved["content"])
        altered = json.loads(saved["content"])
        altered["objective"] = "tampered"
        self.workspace.write_file(
            f"reports/{self.plan['plan_id']}.json",
            json.dumps(altered), overwrite=True,
        )
        with self.assertRaises(PermissionError):
            self.reporter.verify(self.plan["plan_id"])


if __name__ == "__main__":
    unittest.main()
