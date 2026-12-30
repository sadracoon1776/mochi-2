"""Real local HTTP round trips for evidence-bound task memory references."""
from __future__ import annotations

import json
import re
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import HTTPServer
from pathlib import Path
from unittest.mock import patch

from mochi import retrieval
from mochi.application import MochiApplication
from mochi.evidence_store import EvidenceStore
from mochi.model_routing import ModelRoutingPolicy
from mochi.reviewer_registry import ReviewerRegistry
from mochi.task_execution import TaskModelExecutor
from mochi.task_planning import AgentTaskPlanner
from mochi.task_routing import TaskModelCoordinator
from mochi.task_verification import TaskResultVerifier
from mochi.workspace import AgentWorkspace
from mochi_model import interface, task_memory_panel
from run import build_runtime


class FixtureAdapter:
    model = "tiny"
    def generate(self, *, system_prompt, message):
        return "The fixture contains a blue marker."


class TaskMemoryHTTPTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.directory = Path(tmp.name)
        env = patch.dict("os.environ", {"MOCHI_BRAIN": "off", "MOCHI_OFFLINE_LOCK": "1"})
        env.start()
        self.addCleanup(env.stop)
        self.application = MochiApplication(build_runtime(self.directory))
        self.application.connect_agent(agent_id="mochi-local", identity={"name": "Mochi"},
                                       adapter=FixtureAdapter(), consent=True, operator_authorized=True,
                                       declared_capabilities=["text_generation"])
        handler = type("FixtureHandler", (interface.InterfaceHandler,), {"application": self.application})
        server = HTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.url = f"http://127.0.0.1:{server.server_port}"
        self.workspace = AgentWorkspace(self.application.runtime.workspace, "mochi-local")

    def post(self, path, body, headers=None):
        req = urllib.request.Request(self.url + path, json.dumps(body).encode(),
                                     {"Content-Type": "application/json", **(headers or {})})
        with urllib.request.urlopen(req, timeout=10) as response:
            return json.load(response)

    def say(self, prompt):
        return self.post("/panel", {"prompt": prompt})["text"]

    def task(self, workspace=None, *, passed=True, complete=True):
        workspace = workspace or self.workspace
        planner = AgentTaskPlanner(workspace)
        plan = planner.create_plan("Fixture inspect", ["Review blue marker"])
        pid, sid = plan["plan_id"], plan["steps"][0]["step_id"]
        routing = ModelRoutingPolicy(workspace, [
            {"model_id": "local", "provider": "local-fixture", "model": "tiny", "tier": "local", "capability": 1},
        ])
        coordinator = TaskModelCoordinator(planner, routing)
        recommendation = coordinator.recommend(pid, sid, complexity="simple", risk="low")
        coordinator.confirm(pid, sid, recommendation["decision"]["decision_id"],
                            operator_authorized=True, reason="Local fixture route.")
        planner.start_task(pid, sid)
        planner.set_plan_status(pid, "active")
        executed = TaskModelExecutor(planner, routing, {"local": FixtureAdapter()}).execute(
            pid, sid, system_prompt="Check the fixture.", task_input="marker",
            operator_authorized=True)
        ReviewerRegistry(workspace).register("fixture-reviewer", "human", registered_by="fixture-operator",
                                             operator_authorized=True)
        verifier = TaskResultVerifier(planner, reviewer_authenticator=lambda reviewer, kind: {
            "authenticated": True, "subject_id": reviewer, "auth_method": "fixture-auth",
            "attestation_id": "fixture-attestation",
        })
        evidence = EvidenceStore(workspace).capture("Synthetic fixture blue marker", source_uri="test://marker",
                                                   source_type="test-fixture", captured_by="fixture-operator",
                                                   operator_authorized=True)
        review = verifier.review(
            pid, sid, executed["execution"]["execution_id"], reviewer_id="fixture-reviewer",
            reviewer_type="human",
            criteria=[{"criterion": "Marker matches", "status": "verified" if passed else "not_verified",
                       "evidence": "Checked fixture marker", "evidence_refs": [evidence["evidence_id"]]}],
            claims=[{"claim": "Fixture contains a blue marker", "classification": "verified" if passed else "unverified",
                     "evidence": "Compared fixture source", "evidence_refs": [evidence["evidence_id"]]}],
            operator_authorized=True)
        if passed and complete:
            verifier.complete_task(pid, sid)
        return f"{pid}:{sid}", planner, review

    def records(self):
        return self.application.runtime.memory.records_for_agent("mochi-local")

    def test_passed_review_explicit_hash_save_dedup_and_live_recall(self):
        task_id, planner, review = self.task()
        before = self.records()
        self.assertIn(task_id, self.say("Task reviews"))
        displayed = self.say(f"Task review {task_id}")
        self.assertIn("Fixture contains a blue marker", displayed)
        digest = re.search(r"Reference SHA-256: ([a-f0-9]{64})", displayed)[1]
        self.assertEqual(before, self.records())
        self.assertIn("Nothing saved", self.say(f"Task remember {task_id} {'0'*64}"))
        self.assertIn("only the exact", self.say(f"Task remember {task_id} {digest}"))
        self.assertIn("already saved", self.say(f"Task remember {task_id} {digest}"))
        references = [r for r in self.records() if r.get("category") == task_memory_panel.CATEGORY]
        self.assertEqual(len(references), 1)
        contents = json.loads(references[0]["content"])
        self.assertEqual(contents["task_id"], task_id)
        self.assertEqual(contents["verification_id"], review["verification_id"])
        self.assertNotIn("blue marker", references[0]["content"])
        self.assertEqual(retrieval.context(self.application.runtime.memory, "mochi-local", task_id), [])
        self.assertIn("Saved reference revalidated", self.say(f"Task recall {task_id}"))
        # New runtime reads durable memory and current workspace rather than an in-memory cache.
        restarted = MochiApplication(build_runtime(self.directory))
        self.assertIn("Saved reference revalidated", task_memory_panel.handle(restarted, "mochi-local", f"Task recall {task_id}"))
        # A direct API write cannot manufacture the reserved memory category.
        with self.assertRaises(urllib.error.HTTPError) as caught:
            self.post("/memory", {"content": references[0]["content"], "category": task_memory_panel.CATEGORY})
        self.assertEqual(caught.exception.code, 400)

    def test_scope_and_review_tamper_prevent_recall_and_new_save(self):
        task_id, planner, _ = self.task()
        digest = re.search(r"Reference SHA-256: ([a-f0-9]{64})", self.say(f"Task review {task_id}"))[1]
        self.say(f"Task remember {task_id} {digest}")
        original = planner.get_plan(task_id.split(":")[0])
        plan = planner.get_plan(original["plan_id"])
        plan["steps"][0]["details"] = "Changed requirement."
        planner._save(plan)
        self.assertIn("not currently verified", self.say(f"Task recall {task_id}"))
        self.assertIn("Nothing saved", self.say(f"Task remember {task_id} {digest}"))
        planner._save(original)
        plan = planner.get_plan(original["plan_id"])
        plan["steps"][0]["result_verification"]["claims"][0]["claim"] = "Tampered marker claim"
        planner._save(plan)
        self.assertIn("not currently verified", self.say(f"Task recall {task_id}"))
        self.assertNotIn("Tampered marker claim", self.say(f"Task review {task_id}"))
        # Even coherently altered history cannot match the saved exact digest.
        plan["steps"][0]["verification_history"][-1] = plan["steps"][0]["result_verification"]
        planner._save(plan)
        self.assertIn("missing or stale", self.say(f"Task recall {task_id}"))
        self.assertIn("Nothing saved", self.say(f"Task remember {task_id} {digest}"))
        self.assertEqual(len([r for r in self.records() if r["category"] == task_memory_panel.CATEGORY]), 1)

    def test_changed_evidence_and_imported_pointer_cannot_restore_review(self):
        task_id, _, review = self.task()
        digest = re.search(r"Reference SHA-256: ([a-f0-9]{64})", self.say(f"Task review {task_id}"))[1]
        self.say(f"Task remember {task_id} {digest}")
        # Imported references are not local owner saves, even if payload matches.
        row = next(r for r in self.records() if r["category"] == task_memory_panel.CATEGORY)
        self.application.runtime.memory.forget(row["memory_id"], agent_id="mochi-local")
        self.application.runtime.memory.remember(row["content"], category=row["category"],
            agent_id="mochi-local", source=row["source"], trust="untrusted")
        self.assertIn("missing or stale", self.say(f"Task recall {task_id}"))
        self.assertIn("only the exact", self.say(f"Task remember {task_id} {digest}"))
        # Corrupted snapshot invalidates both a saved reference and a new save.
        register = json.loads(self.workspace.read_file("evidence/records.json")["content"])
        register["records"][0]["content"] = "Altered source"
        self.workspace.write_file("evidence/records.json", json.dumps(register), overwrite=True)
        self.assertIn("not currently verified", self.say(f"Task recall {task_id}"))
        self.assertIn("Nothing saved", self.say(f"Task remember {task_id} {digest}"))

    def test_failed_review_recovery_is_scope_bound_and_read_only(self):
        task_id,planner,_=self.task(passed=False)
        plan_id,step_id=task_id.split(":")
        before=planner.get_plan(plan_id)
        memory=self.records()
        for prompt in (f"Task alternatives {task_id}","What alternatives are there for the task Review blue marker?",
                       "Was the task Review blue marker verified?"):
            reply=self.say(prompt)
            self.assertIn("Marker matches",reply)
            self.assertIn("new independent",reply.lower().replace("different independent","new independent"))
            self.assertIn("Nothing changed",reply)
        direct=self.post("/chat",{"prompt":f"Task alternatives {task_id}","session_id":"recovery-direct"})["text"]
        self.assertIn("Marker matches",direct)
        self.assertEqual(planner.get_plan(plan_id),before)
        self.assertEqual(self.records(),memory)
        with self.assertRaises(PermissionError):
            TaskResultVerifier(planner).complete_task(plan_id,step_id)
        plan=planner.get_plan(plan_id)
        plan["steps"][0]["details"]="Scope changed"
        planner._save(plan)
        stale=self.say(f"Task alternatives {task_id}")
        self.assertNotIn("Marker matches",stale)
        self.assertIn("fresh independent review",stale)

    def test_dependency_recovery_identifies_other_ready_work(self):
        planner=AgentTaskPlanner(self.workspace)
        plan=planner.create_plan("Print workshop",["Acquire paper","Check ink","Print draft"])
        pid=plan["plan_id"]
        paper,ink,printing=[row["step_id"] for row in plan["steps"]]
        planner.set_dependencies(pid,{printing:[paper]})
        before=planner.get_plan(pid)
        reply=self.say("What alternatives are there for the task Print draft?")
        self.assertIn("Resolve unmet prerequisites first: Acquire paper",reply)
        self.assertIn("Check ink",reply)
        self.assertEqual(planner.get_plan(pid),before)
        self.assertEqual(self.records(),[])
        direct=self.post("/chat",{"prompt":"Done 3 in Print workshop: printed","session_id":"recovery-unready"})["text"]
        self.assertIn("couldn't update",direct)
        self.assertIn("Acquire paper",direct)
        self.assertEqual(planner.get_plan(pid),before)

    def test_failed_manual_foreign_and_permission_gates(self):
        failed, _, _ = self.task(passed=False)
        pending, _, _ = self.task(complete=False)
        foreign, _, _ = self.task(AgentWorkspace(self.application.runtime.workspace, "other-agent"))
        manual_planner = AgentTaskPlanner(self.workspace)
        manual = manual_planner.create_plan("Basic checklist", ["Mark complete"])
        pid, sid = manual["plan_id"], manual["steps"][0]["step_id"]
        manual_planner.set_plan_status(pid, "active")
        manual_planner.start_task(pid, sid)
        manual_planner.complete_task(pid, sid, evidence="Operator reports completion.")
        manual_id = f"{pid}:{sid}"
        self.assertIn("Operator-reported completion only", self.say(f"Task review {manual_id}"))
        for task_id in (failed, pending, foreign):
            self.assertIn("not", self.say(f"Task review {task_id}").lower())
            self.assertIn("Nothing saved", self.say(f"Task remember {task_id} {'0'*64}"))
        self.assertEqual(self.records(), [])
        with self.assertRaises(PermissionError):
            task_memory_panel.handle(self.application, "other-agent", f"Task review {foreign}")
        with patch.object(self.application.runtime, "consent_ledger", object()):
            with self.assertRaisesRegex(PermissionError, "Strict consent"):
                task_memory_panel.handle(self.application, "mochi-local", f"Task review {failed}")
        with self.assertRaises(urllib.error.HTTPError) as caught:
            self.post("/panel", {"prompt": f"Task review {failed}"}, {"Origin": "http://evil.example"})
        self.assertEqual(caught.exception.code, 403)

    def test_named_task_queries_resolve_review_and_memory_without_implicit_save(self):
        task_id, planner, _ = self.task()
        before = self.records()
        question = "Was the task Review blue marker verified?"
        for prompt in (question, 'Did you verify the task "Review blue marker"?'):
            displayed = self.say(prompt)
            self.assertIn(task_id, displayed)
            self.assertIn("Verified reviewer finding", displayed)
        direct = self.post("/chat", {"prompt": question, "session_id": "task-title-direct"})["text"]
        self.assertIn(task_id, direct)
        self.assertEqual(self.records(), before)
        recall = "What do you remember about the task Review blue marker?"
        self.assertIn("No saved reference", self.say(recall))
        digest = re.search(r"Reference SHA-256: ([a-f0-9]{64})", displayed)[1]
        self.say(f"Task remember {task_id} {digest}")
        self.assertIn("Saved reference revalidated", self.say(recall))
        self.assertIn("Saved reference revalidated", self.post("/chat", {"prompt": recall, "session_id": "task-title-recall"})["text"])
        # A changed task scope invalidates both title-based read paths.
        plan = planner.get_plan(task_id.split(":")[0])
        plan["steps"][0]["details"] = "New unreviewed requirement."
        planner._save(plan)
        self.assertIn("not currently verified", self.say(question))
        self.assertIn("not currently verified", self.say(recall))

    def test_named_task_never_guesses_ambiguous_missing_or_foreign_titles(self):
        self.task()
        self.task()
        self.assertIn("More than one", self.say("Was the task Review blue marker verified?"))
        self.assertIn("don't have an exact", self.say("Did you verify the task Review red marker?"))
        self.assertEqual(self.records(), [])
        with self.assertRaises(PermissionError):
            task_memory_panel.handle(self.application, "other-agent", "Was the task Review blue marker verified?")
        with patch.object(self.application.runtime, "consent_ledger", object()):
            with self.assertRaisesRegex(PermissionError, "Strict consent"):
                task_memory_panel.handle(self.application, "mochi-local", "Was the task Review blue marker verified?")

    def test_title_or_review_change_mid_lookup_prevents_display(self):
        task_id, _, _ = self.task()
        with patch.object(task_memory_panel, "_resolve_named", side_effect=[(task_id, None), (None, "ambiguous")]):
            result = self.say("Was the task Review blue marker verified?")
        self.assertIn("changed during my check", result)
        self.assertNotIn("Fixture contains a blue marker", result)
        self.assertEqual(self.records(), [])

    def test_named_manual_completion_is_not_independent_verification(self):
        planner = AgentTaskPlanner(self.workspace)
        manual = planner.create_plan("Basic checklist", ["Mark complete"])
        pid, sid = manual["plan_id"], manual["steps"][0]["step_id"]
        planner.set_plan_status(pid, "active")
        planner.start_task(pid, sid)
        planner.complete_task(pid, sid, evidence="Operator reports completion.")
        self.assertIn("Operator-reported completion only", self.say("Was the task Mark complete independently verified?"))
        self.assertEqual(self.records(), [])


if __name__ == "__main__":
    unittest.main()
