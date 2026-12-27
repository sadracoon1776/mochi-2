import tempfile
import unittest
from pathlib import Path

from mochi import continuity, links, retrieval, skills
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


    def test_rejected_learning_is_terminal_and_never_enters_context(self):
        store = self.app.runtime.memory
        registry = Registry(store)
        proposal = skills.propose(
            store, self.owner, "Rejected review",
            ["Inspect safely", "Summarize evidence"],
            by="mochi", why="Repeated practice",
        )
        registry.set_status(
            self.owner, proposal["id"], "rejected",
            reason="Insufficient evidence.",
        )

        with self.assertRaises(ValueError):
            registry.set_status(self.owner, proposal["id"], "approved")
        self.assertIsNone(skills.propose(
            store, self.owner, "Rejected review",
            ["Inspect safely", "Summarize evidence"],
            by="mochi", why="Attempt to resubmit rejected learning",
        ))
        context = self.app._memory_context(
            self.app.runtime, self.owner, "Rejected review"
        )
        self.assertFalse(any("Rejected review" in line for line in context))
        self.assertEqual(
            registry.items(self.owner, "skill", "rejected")[0]["id"],
            proposal["id"],
        )

    def test_skill_rollback_restores_only_a_previously_approved_version(self):
        store = self.app.runtime.memory
        first = skills.propose(
            store, self.owner, "Safe rollback",
            ["Read the target", "Verify the result"],
            by="mochi", why="First approved procedure",
        )
        skills.approve(store, self.owner, first["id"])
        second = skills.propose(
            store, self.owner, "Safe rollback",
            ["Read the target", "Check permissions", "Verify the result"],
            by="mochi", why="Improved approved procedure",
        )
        skills.approve(store, self.owner, second["id"])

        restored = skills.rollback(store, self.owner, "Safe rollback")
        self.assertEqual(restored["id"], first["id"])
        statuses = {item["id"]: item["status"]
                    for item in skills.versions(store, self.owner, "Safe rollback")}
        self.assertEqual(statuses[first["id"]], "approved")
        self.assertEqual(statuses[second["id"]], "retired")
        context = self.app._memory_context(
            self.app.runtime, self.owner, "Safe rollback"
        )
        rendered = " ".join(context)
        self.assertIn("Safe rollback v1", rendered)
        self.assertNotIn("Check permissions", rendered)

    def test_contradictory_memories_are_linked_for_review_not_auto_resolved(self):
        store = self.app.runtime.memory
        positive = store.remember(
            "The town market is open at sunrise.",
            category="note", agent_id=self.owner, source="owner",
        )
        negative = store.remember(
            "The town market is not open at sunrise.",
            category="note", agent_id=self.owner, source="owner correction",
        )

        self.assertEqual(links.find_contradictions(store, self.owner), 1)
        registry = Registry(store)
        proposed = registry.items(self.owner, "link", "proposed")
        self.assertEqual(len(proposed), 1)
        self.assertEqual(proposed[0]["data"]["type"], "contradicts")

        # Detection proposes a relationship; it must not silently pick a winner.
        self.assertEqual(
            {item["memory_id"] for item in retrieval.owned(store, self.owner)},
            {positive["memory_id"], negative["memory_id"]},
        )
        self.assertEqual(links.active(store, self.owner), [])
        registry.set_status(self.owner, proposed[0]["id"], "approved")
        rendered = " ".join(links.context(
            store, self.owner, "town market opens sunrise"
        ))
        self.assertIn("not proof", rendered)
        self.assertIn("contradicts", rendered)
        self.assertIn("sunrise", rendered)

    def test_memory_learning_and_action_records_are_owner_isolated(self):
        store = self.app.runtime.memory
        store.remember(
            "Private owner A project detail.",
            category="note", agent_id=self.owner, source="owner",
        )
        store.remember(
            "Private owner B project detail.",
            category="note", agent_id="other-owner", source="owner",
        )
        owner_a_context = " ".join(retrieval.context(
            store, self.owner, "private project detail"
        ))
        owner_b_context = " ".join(retrieval.context(
            store, "other-owner", "private project detail"
        ))
        self.assertIn("Private owner A", owner_a_context)
        self.assertNotIn("Private owner B", owner_a_context)
        self.assertIn("Private owner B", owner_b_context)
        self.assertNotIn("Private owner A", owner_b_context)

        proposal = skills.propose(
            store, self.owner, "Owner A skill",
            ["Read", "Verify"], by="mochi", why="Owner A only",
        )
        self.assertEqual(
            Registry(store).items("other-owner", "skill"), []
        )
        self.assertEqual(
            Registry(store).items(self.owner, "skill")[0]["id"],
            proposal["id"],
        )

        action = self.app.runtime.action_proposals.propose(
            self.owner, "inspect_repository", "Inspect owner A repository",
            "A private read-only review.", ["repository.read"], {},
        )
        self.assertEqual(
            self.app.runtime.action_proposals.list_for_agent("other-owner"), []
        )
        self.assertEqual(
            self.app.runtime.action_proposals.list_for_agent(self.owner)[0]["proposal_id"],
            action["proposal_id"],
        )

    def test_action_review_survives_restart_without_execution_or_permission_grant(self):
        action = self.app.runtime.action_proposals.propose(
            self.owner, "request_code_change", "Prepare a proposed code change",
            "A reviewed change may be useful.", 
            ["repository.read", "repository.propose_change"],
            {"path": "mochi/application.py"},
        )
        restarted = MochiApplication(build_runtime(self.root))
        pending = restarted.runtime.action_proposals.list_for_agent(self.owner)
        self.assertEqual(pending[0]["proposal_id"], action["proposal_id"])
        self.assertEqual(pending[0]["status"], "pending_review")

        reviewed = restarted.runtime.review_action_proposal(
            self.owner, action["proposal_id"], accept=True,
            reason="Accepted for follow-up only.",
            operator_authorized=True,
        )
        self.assertEqual(reviewed["status"], "accepted_for_follow_up")
        self.assertNotIn("executed", reviewed)
        self.assertEqual(
            reviewed["requested_permissions"],
            ["repository.read", "repository.propose_change"],
        )

        after_restart = MochiApplication(build_runtime(self.root))
        persisted = after_restart.runtime.action_proposals.list_for_agent(self.owner)[0]
        self.assertEqual(persisted["status"], "accepted_for_follow_up")
        self.assertNotIn("granted_permissions", persisted)
        self.assertNotIn("execution_result", persisted)


if __name__ == "__main__":
    unittest.main()
