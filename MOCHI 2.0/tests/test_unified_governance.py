import tempfile
import unittest
from pathlib import Path

from mochi.application import MochiApplication
from mochi.governance import Registry
from run import build_runtime


class UnifiedGovernanceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.app = MochiApplication(build_runtime(Path(self.temp.name)))
        self.owner = "mochi-local"
        self.other = "other-agent"

    def test_unified_queue_aggregates_owner_scoped_registry_and_action_reviews(self):
        registry = Registry(self.app.runtime.memory)
        skill = registry.propose(self.owner, "skill", {"name": "Safe inspect", "evidence": ["plan-1"]},
                                 by="mochi", why="Repeated successful plans", key="safe-inspect")
        registry.propose(self.other, "skill", {"name": "Private"}, by="mochi",
                         why="Other owner", key="private")
        action = self.app.runtime.action_proposals.propose(
            self.owner, "inspect_repository", "Inspect repository", "Read-only check",
            ["repository.read"], {"path": "src"},
        )
        items = self.app.list_review_queue(self.owner)
        refs = {item["ref"] for item in items}
        self.assertIn(f"registry/{skill['id']}", refs)
        self.assertIn(f"action/{action['proposal_id']}", refs)
        self.assertNotIn("Private", " ".join(item["title"] for item in items))
        self.assertTrue(all(item["status"] == "pending" for item in items))

    def test_action_approval_is_follow_up_only_and_requires_operator_authorization(self):
        action = self.app.runtime.action_proposals.propose(
            self.owner, "inspect_repository", "Inspect repo", "Need a read-only review",
            ["repository.read"], {},
        )
        ref = f"action/{action['proposal_id']}"
        with self.assertRaises(PermissionError):
            self.app.decide_review_item(self.owner, ref, "approve", reason="ok",
                                        operator_authorized=False)
        result = self.app.decide_review_item(self.owner, ref, "approve", reason="Reviewed",
                                             operator_authorized=True)
        self.assertEqual(result["status"], "accepted_for_follow_up")
        self.assertEqual(result["effect"], "no_execution_or_permission_grant")
        self.assertEqual(self.app.runtime.action_proposals.list_for_agent(self.owner)[0]["status"],
                         "accepted_for_follow_up")

    def test_registry_rejection_is_owner_scoped_and_disappears_from_queue(self):
        item = Registry(self.app.runtime.memory).propose(
            self.owner, "link", {"a": "x", "b": "y", "type": "related_to"},
            by="mochi", why="Possible relation", key="x-y",
        )
        with self.assertRaises(KeyError):
            self.app.decide_review_item(self.other, f"registry/{item['id']}", "reject",
                                        reason="not mine", operator_authorized=True)
        result = self.app.decide_review_item(self.owner, f"registry/{item['id']}", "reject",
                                             reason="Not supported", operator_authorized=True)
        self.assertEqual(result["status"], "rejected")
        history = Registry(self.app.runtime.memory).history(self.owner)
        decision_event = next(event for event in reversed(history) if event["item"] == item["id"])
        self.assertEqual(decision_event["decision_reason"], "Not supported")
        self.assertNotIn(f"registry/{item['id']}",
                         {item["ref"] for item in self.app.list_review_queue(self.owner)})

    def test_objective_decisions_remain_with_the_subject_agent(self):
        proposal = self.app.runtime.objectives.propose(
            self.owner, "Learn safely", proposed_by="mochi", rationale="Clear purpose",
        )
        with self.assertRaises(PermissionError):
            self.app.decide_review_item(self.owner, f"objective/{proposal['proposal_id']}",
                                        "approve", reason="ok", operator_authorized=True)

    def test_only_approved_skills_enter_conversational_context(self):
        registry = Registry(self.app.runtime.memory)
        proposed = registry.propose(
            self.owner, "skill", {"name": "Safe inspect", "steps": ["read", "summarize"],
                                  "version": 1},
            by="mochi", why="Repeated safe inspections", key="safe-inspect",
        )
        before = self.app._memory_context(self.app.runtime, self.owner, "safe inspect")
        self.assertFalse(any("Safe inspect" in line for line in before))
        registry.set_status(self.owner, proposed["id"], "approved")
        after = self.app._memory_context(self.app.runtime, self.owner, "safe inspect")
        self.assertTrue(any("Safe inspect v1" in line for line in after))

    def test_queue_provenance_is_exposed_without_treating_evidence_as_trusted(self):
        registry = Registry(self.app.runtime.memory)
        item = registry.propose(
            self.owner, "skill", {"name": "Evidence skill", "evidence": ["plan-a"],
                                  "evidence_details": [{"plan_id": "plan-a", "status": "completed"}]},
            by="mochi", why="Two repeated plans", key="evidence-skill",
        )
        queued = next(entry for entry in self.app.list_review_queue(self.owner)
                      if entry["ref"] == f"registry/{item['id']}")
        self.assertEqual(queued["provenance"]["proposed_by"], "mochi")
        self.assertEqual(queued["evidence"]["references"], ["plan-a"])
        self.assertEqual(queued["evidence"]["details"][0]["plan_id"], "plan-a")
        self.assertEqual(queued["decision_policy"], "owner_review")


if __name__ == "__main__":
    unittest.main()
