"""Explicit logistical dependency planning, recovery and chat integration."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from mochi.application import MochiApplication
from mochi.orchestration import DAGTaskOrchestrator
from mochi.task_planning import AgentTaskPlanner
from mochi.workspace import AgentWorkspace, AgentWorkspaceStore
from mochi_model import brain, panel, talk
from run import build_runtime


class PlannerInvariantTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.store = AgentWorkspaceStore(Path(temp.name) / "workspace.json")
        self.planner = AgentTaskPlanner(AgentWorkspace(self.store, "operator"))
        self.plan = self.planner.create_plan("Meal prep", ["Set table", "Check pantry", "Prepare food", "Serve"])
        self.plan_id = self.plan["plan_id"]
        self.a, self.b, self.c, self.d = [step["step_id"] for step in self.plan["steps"]]
        self.planner.set_dependencies(self.plan_id, {self.c: [self.b], self.d: [self.a, self.c]})

    def test_ready_rank_is_longest_remaining_chain_then_original_number(self):
        schedule = DAGTaskOrchestrator.schedule(self.planner.get_plan(self.plan_id))
        self.assertEqual(schedule["ready"], [self.b, self.a])
        self.assertEqual(schedule["remaining_chain_steps"][self.b], 3)
        self.assertEqual(schedule["remaining_chain_steps"][self.a], 2)
        self.assertEqual(schedule["waiting_on"][self.d], [self.a, self.c])

    def test_direct_updates_cannot_skip_start_prerequisites_or_review(self):
        before = self.planner.get_plan(self.plan_id)
        for step, status, note in (
            (self.c, "in_progress", ""),
            (self.c, "completed", "Premature"),
            (self.b, "completed", "Not started"),
            (self.b, "blocked", "Not started"),
        ):
            with self.subTest(step=step, status=status), self.assertRaises(PermissionError):
                self.planner.update_step(self.plan_id, step, status, note=note)
        self.assertEqual(self.planner.get_plan(self.plan_id), before)
        self.planner.update_step(self.plan_id, self.b, "in_progress")
        with self.assertRaises(ValueError):
            self.planner.update_step(self.plan_id, self.b, "completed")
        self.planner.block_task(self.plan_id, self.b, reason="Missing supplies.")
        for status in ("pending", "completed", "in_progress"):
            with self.assertRaises(PermissionError):
                self.planner.update_step(self.plan_id, self.b, status, note="Bypass")
        self.planner.review_failure(self.plan_id, self.b, review="Rechecked supplies.",
                                    retry=True, operator_authorized=True)
        self.planner.start_task(self.plan_id, self.b)
        self.planner.complete_task(self.plan_id, self.b, evidence="Supplies checked.")
        self.assertIn(self.c, [s["step_id"] for s in self.planner.ready_steps(self.plan_id)])
        with self.assertRaises(PermissionError):
            self.planner.update_step(self.plan_id, self.b, "pending")
        with self.assertRaises(PermissionError):
            self.planner.revise_step(self.plan_id, self.b, title="Changed completed scope")

    def test_paused_or_started_graph_does_not_revert_or_reorder(self):
        self.planner.start_task(self.plan_id, self.b)
        self.planner.set_plan_status(self.plan_id, "paused")
        self.assertEqual([], self.planner.ready_steps(self.plan_id))
        with self.assertRaises(PermissionError):
            self.planner.update_step(self.plan_id, self.b, "completed", note="Bypass pause")
        with self.assertRaises(PermissionError):
            self.planner.set_plan_status(self.plan_id, "draft")
        with self.assertRaises(PermissionError):
            self.planner.reorder_steps(self.plan_id, [self.d, self.c, self.b, self.a])
        self.planner.resume(self.plan_id)
        self.planner.complete_task(self.plan_id, self.b, evidence="Checked.")
        with self.assertRaises(ValueError):
            self.planner.set_dependencies(self.plan_id, {self.d: []})

    def test_legacy_simple_checklists_preserve_done_without_evidence(self):
        simple = self.planner.create_plan("Checklist", ["One"])
        key = simple["steps"][0]["step_id"]
        self.planner.update_step(simple["plan_id"], key, "blocked", note="Waiting")
        result = self.planner.update_step(simple["plan_id"], key, "completed")
        self.assertEqual(result["status"], "completed")

    def test_orchestrated_block_review_required_even_without_explicit_graph(self):
        simple = self.planner.create_plan("Orchestrated", ["One"])
        key = simple["steps"][0]["step_id"]
        self.planner.start_task(simple["plan_id"], key)
        self.planner.block_task(simple["plan_id"], key, reason="Failure")
        with self.assertRaises(PermissionError):
            self.planner.update_step(simple["plan_id"], key, "completed", note="Bypass")
        with self.assertRaises(PermissionError):
            self.planner.update_step(simple["plan_id"], key, "pending")
        self.planner.review_failure(simple["plan_id"], key, review="Reviewed", retry=True,
                                    operator_authorized=True)
        self.planner.start_task(simple["plan_id"], key)
        self.planner.complete_task(simple["plan_id"], key, evidence="Confirmed.")

    def test_completed_task_with_model_execution_cannot_change_scope(self):
        plan = self.planner._load(self.plan_id)
        plan["steps"][0]["model_execution_ids"] = ["a" * 32]
        self.planner._save(plan)
        with self.assertRaises(PermissionError):
            self.planner.revise_step(self.plan_id, self.a, title="Different objective")
        self.assertEqual(self.planner.get_plan(self.plan_id)["steps"][0]["title"], "Set table")

    def test_legacy_inconsistent_graph_fails_closed(self):
        plan = self.planner._load(self.plan_id)
        plan["steps"][2]["status"] = "completed"  # older direct update bypassed prerequisites
        self.planner._save(plan)
        before = self.planner.get_plan(self.plan_id)
        with self.assertRaises(PermissionError):
            self.planner.ready_steps(self.plan_id)
        with self.assertRaises(PermissionError):
            self.planner.update_step(self.plan_id, self.d, "in_progress")
        self.assertEqual(before, self.planner.get_plan(self.plan_id))


class NoAnswer:
    def generate(self, **kwargs):
        raise AssertionError("Logistics commands must be deterministic local routes")


class LogisticsChatTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name)
        off = patch.dict("os.environ", {"MOCHI_OFFLINE_LOCK": "1", "MOCHI_BRAIN": "off"})
        off.start()
        self.addCleanup(off.stop)
        talk.STATES.clear()
        self.start()

    def start(self):
        self.app = MochiApplication(build_runtime(self.path))
        self.app.connect_agent(agent_id="mochi-local", identity={"name": "Mochi"},
                               adapter=brain.BrainAdapter(NoAnswer()), consent=True,
                               operator_authorized=True, declared_capabilities=["text_generation"])

    def say(self, prompt):
        # Match the primary HTML's /panel-before-/chat precedence.
        reply = panel.handle(self.app, "mochi-local", prompt)
        return reply if reply is not None else talk.respond(
            self.app, "mochi-local", prompt, session_id="session-logistics")["text"]

    def test_primary_chat_schedule_review_restart_and_completion(self):
        self.assertIn("saved", self.say("Plan: Meal prep = Set table; Check pantry; Prepare food; Serve"))
        self.assertIn("Dependency plan updated", self.say("Dependencies in Meal prep: 3 <- 2; 4 <- 1,3"))
        next_task = self.say("Next step")
        self.assertIn("Check pantry", next_task)
        self.assertIn("Check pantry", self.say("Handoff"))
        self.assertIn("prerequisites", self.say("Start step 3").lower())
        self.assertIn("in progress", self.say("Start step 2"))
        self.assertIn("completion requires", self.say("Done 2"))
        self.assertIn("marked as stuck", self.say("Blocked 2: pantry empty"))
        self.assertIn("Set table", self.say("Next step"))
        self.assertIn("requires", self.say("Ready steps").lower())
        self.start()
        self.assertIn("pantry empty", self.say("Ready steps"))
        self.assertIn("Set table", self.say("Handoff"))
        self.assertIn("reviewed", self.say("Retry step 2: checked new supplies"))
        self.assertIn("revised", self.say("Revise step 2: Verify pantry supplies"))
        self.assertIn("Verify pantry supplies", self.say("Next step"))
        self.say("Start step 2")
        self.assertIn("done", self.say("Done 2: supplies confirmed"))
        self.assertIn("Prepare food", self.say("Ready steps"))
        self.assertIn("Set table", self.say("Next step"))  # equal chain length: stable plan order
        self.say("Start step 3")
        self.say("Done 3: food prepared")
        self.say("Start step 1")
        self.say("Done 1: table set")
        self.say("Start step 4")
        self.assertIn("whole plan is complete", self.say("Done 4: served"))
        self.assertIn("no unfinished plans", self.say("Next step"))

    def test_cycle_invalid_numbers_and_duplicate_mapping_do_not_change_plan(self):
        self.say("Plan: Errand = First; Second; Third")
        self.say("Dependencies: 2 <- 1")
        before = self.app.list_plans("mochi-local")[0]
        for command in ("Dependencies: 1 <- 2", "Dependencies: 3 <- 9",
                        "Dependencies: 3 <- 1; 3 <- 2", "Dependencies: 3 <- 1,1"):
            self.assertIn("couldn't", self.say(command), command)
            self.assertEqual(before, self.app.list_plans("mochi-local")[0])
        self.assertIn("Ready steps", self.say("Ready steps"))
        self.assertIn("updated", self.say("Dependencies: 2 <- none"))
        self.assertIn("2. Second", self.say("Ready steps"))

    def test_sensitive_completion_evidence_waits_for_consent(self):
        self.say("Plan: Sample = Collect evidence")
        self.say("Dependencies: 1 <- none")
        self.say("Start step 1")
        self.assertIn("Save it?", self.say("Done 1: recorded medication"))
        self.assertIn("didn't save", self.say("No"))
        self.assertEqual(self.app.list_plans("mochi-local")[0]["steps"][0]["status"], "in_progress")


if __name__ == "__main__":
    unittest.main()
