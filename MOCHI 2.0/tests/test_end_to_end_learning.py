import tempfile
import unittest
from pathlib import Path

from mochi import continuity, retrieval, skills
from mochi.application import MochiApplication
from mochi.governance import Registry
from run import build_runtime


def completed_plan(plan_id):
    return {
        "plan_id": plan_id,
        "title": "Safe repository review",
        "status": "completed",
        "steps": [
            {"title": "Inspect files", "status": "completed"},
            {"title": "Review changes", "status": "completed"},
            {"title": "Run tests", "status": "completed"},
        ],
    }


class EndToEndLearningTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.owner = "mochi-local"
        self.app = MochiApplication(build_runtime(self.root))

    def test_repeated_experience_requires_approval_before_context_use(self):
        store = self.app.runtime.memory
        self.assertEqual(
            skills.from_plans(store, self.owner,
                              [completed_plan("one"), completed_plan("two")]),
            1,
        )
        registry = Registry(store)
        proposed = registry.items(self.owner, "skill", "proposed")
        self.assertEqual(len(proposed), 1)
        skill_id = proposed[0]["id"]

        before = self.app._memory_context(
            self.app.runtime, self.owner, "safe repository review"
        )
        self.assertFalse(any("Safe repository review" in line for line in before))

        skills.approve(store, self.owner, skill_id)
        after = self.app._memory_context(
            self.app.runtime, self.owner, "safe repository review"
        )
        self.assertTrue(any("Safe repository review v1" in line for line in after))

        skills.retire(store, self.owner, "Safe repository review")
        retired = self.app._memory_context(
            self.app.runtime, self.owner, "safe repository review"
        )
        self.assertFalse(any("Safe repository review" in line for line in retired))

    def test_superseded_memory_does_not_return_through_context(self):
        store = self.app.runtime.memory
        old = store.remember(
            "The project uses the old legacy retrieval pipeline.",
            category="note", agent_id=self.owner, source="owner",
        )
        new = store.remember(
            "The project uses the new progressive retrieval pipeline.",
            category="note", agent_id=self.owner, source="owner correction",
        )
        retrieval.supersede(store, old, new)

        context = self.app._memory_context(
            self.app.runtime, self.owner, "project retrieval pipeline"
        )
        rendered = " ".join(context)
        self.assertIn("new progressive retrieval pipeline", rendered)
        self.assertNotIn("old legacy retrieval pipeline", rendered)

    def test_session_history_survives_application_restart(self):
        session_id = "restart-safe-session"
        self.app.record_turn(
            self.owner, session_id,
            "We are testing durable continuity.",
            "The next step is to verify recovery.",
        )

        restarted = MochiApplication(build_runtime(self.root))
        self.assertEqual(
            restarted.said(self.owner),
            ["We are testing durable continuity."],
        )
        self.assertEqual(
            restarted._sessions[session_id]["messages"][-1]["content"],
            "The next step is to verify recovery.",
        )

    def test_handoff_reports_pending_learning_without_resuming_work(self):
        store = self.app.runtime.memory
        proposal = skills.propose(
            store, self.owner, "Pending safe review",
            ["Inspect read-only", "Summarize findings"],
            by="mochi", why="Repeated safe review experience",
        )
        snapshot = continuity.handoff(self.app, self.owner)

        self.assertEqual(snapshot["pending_approvals"]["learning"], 1)
        self.assertEqual(snapshot["waiting_for_you"], 1)
        self.assertEqual(
            snapshot["recovery_policy"],
            "read_only_confirm_before_resuming",
        )
        self.assertEqual(
            Registry(store).items(self.owner, "skill", "proposed")[0]["id"],
            proposal["id"],
        )


if __name__ == "__main__":
    unittest.main()
