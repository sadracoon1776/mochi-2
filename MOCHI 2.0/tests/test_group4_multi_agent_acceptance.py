"""End-to-end Group 4 acceptance tests with isolated, registered MOCHI agents.

These tests use deterministic provider adapters but exercise the same runtime
registry, private workspaces, routing confirmation, execution records, evidence
registers, collective package review, and recovery paths as a host deployment.
"""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from mochi.application import MochiApplication
from mochi.core import (
    LessonLedger,
    MemoryStore,
    MochiRuntime,
    PersonalityEngine,
)
from mochi.evidence_store import EvidenceStore
from mochi.task_execution import TaskModelExecutor
from mochi.task_planning import AgentTaskPlanner
from mochi.task_routing import TaskModelCoordinator
from mochi.model_routing import ModelRoutingPolicy
from mochi.workspace import AgentWorkspace
from mochi.task_planning import AgentTaskPlanner
from mochi.emotions import EmotionStore


MODEL_PROFILES = [
    {
        "model_id": "test-local",
        "provider": "deterministic-test",
        "model": "fixture-v1",
        "tier": "local",
        "capability": 1,
    },
]


class DeterministicAgent:
    model = "fixture-v1"

    def __init__(self, response: str):
        self.response = response
        self.calls: list[dict[str, str]] = []

    def generate(self, *, system_prompt: str, message: str) -> str:
        self.calls.append({"system_prompt": system_prompt, "message": message})
        return self.response


class InterruptOnceAgent:
    model = "fixture-v1"

    def __init__(self):
        self.calls = 0

    def generate(self, *, system_prompt: str, message: str) -> str:
        self.calls += 1
        if self.calls == 1:
            raise KeyboardInterrupt("Simulated host interruption.")
        return "Recovered result after operator-reviewed restart."


class Group4MultiAgentAcceptanceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        self.audit_path = root / "audit.json"
        runtime = MochiRuntime(
            personality=PersonalityEngine(),
            lessons=LessonLedger(root / "lessons.json"),
            memory=MemoryStore(root / "memory.json"),
            audit_path=self.audit_path,
            registry_path=root / "agents.json",
            rehabilitation_path=root / "rehabilitation.json",
            objective_path=root / "objectives.json",
            workspace_path=root / "workspaces.json",
            action_proposal_path=root / "action_proposals.json",
            internal_state_path=root / "internal_state.json",
        )
        self.app = MochiApplication(
            runtime, emotions=EmotionStore(root / "emotions.json"),
        )
        self.adapters: dict[str, object] = {}
        for agent_id, role in (
            ("research-agent", "research"),
            ("review-agent", "independent-review"),
        ):
            adapter = DeterministicAgent(f"{role} result: verified fixture observation.")
            self.adapters[agent_id] = adapter
            self.app.connect_agent(
                agent_id=agent_id,
                identity={
                    "name": agent_id,
                    "role": "specialist",
                    "specialization": role,
                },
                adapter=adapter,
                consent=True,
                operator_authorized=True,
                declared_capabilities=["text_generation"],
            )

    def _run_private_task(self, agent_id: str, adapter=None):
        workspace = AgentWorkspace(self.app.runtime.workspace, agent_id)
        planner = AgentTaskPlanner(workspace)
        plan = planner.create_plan(
            f"{agent_id} acceptance task",
            [f"Complete the {agent_id} acceptance task"],
        )
        step_id = plan["steps"][0]["step_id"]
        routing = ModelRoutingPolicy(workspace, MODEL_PROFILES)
        coordinator = TaskModelCoordinator(planner, routing)
        recommendation = coordinator.recommend(
            plan["plan_id"], step_id, complexity="simple", risk="low",
        )
        coordinator.confirm(
            plan["plan_id"], step_id,
            recommendation["decision"]["decision_id"],
            operator_authorized=True,
            reason="Operator approved this isolated acceptance-test assignment.",
        )
        planner.start_task(plan["plan_id"], step_id)
        planner.set_plan_status(plan["plan_id"], "active")
        executor = TaskModelExecutor(
            planner, routing,
            {"test-local": adapter or self.adapters[agent_id]},
        )
        result = executor.execute(
            plan["plan_id"], step_id,
            system_prompt="You are a bounded test specialist.",
            task_input="Analyze only the supplied acceptance-test task.",
            operator_authorized=True,
        )
        return planner, executor, plan["plan_id"], step_id, result

    @staticmethod
    def _reference(record):
        return {
            key: record[key]
            for key in (
                "evidence_id", "sha256", "source_uri", "source_type", "captured_at",
            )
        }

    def test_two_registered_agents_execute_in_isolation_and_exchange_reviewed_knowledge(self):
        research_adapter = self.adapters["research-agent"]
        review_adapter = self.adapters["review-agent"]

        _, _, _, _, research_result = self._run_private_task("research-agent")
        _, _, _, _, review_result = self._run_private_task("review-agent")

        self.assertEqual(research_result["status"], "succeeded")
        self.assertEqual(review_result["status"], "succeeded")
        self.assertEqual(len(research_adapter.calls), 1)
        self.assertEqual(len(review_adapter.calls), 1)
        research_workspace = AgentWorkspace(
            self.app.runtime.workspace, "research-agent",
        )
        review_workspace = AgentWorkspace(
            self.app.runtime.workspace, "review-agent",
        )
        research_evidence = EvidenceStore(research_workspace).capture(
            research_result["execution"]["response"],
            source_uri="test://research-agent/result",
            source_type="deterministic-agent-output",
            captured_by="research-agent",
            operator_authorized=True,
        )
        reviewer_evidence = EvidenceStore(review_workspace).capture(
            "Independent review: the research finding is corroborated by a separate fixture.",
            source_uri="test://review-agent/independent-check",
            source_type="independent-review-fixture",
            captured_by="review-agent",
            operator_authorized=True,
        )

        package = self.app.publish_collective_knowledge(
            "research-agent",
            "The test research finding is supported by independent evidence.",
            "A bounded, attributable acceptance-test knowledge package.",
            [self._reference(research_evidence)],
        )
        self.assertEqual(package["status"], "pending_independent_review")
        with self.assertRaises(PermissionError):
            self.app.review_collective_knowledge(
                package["package_id"], "research-agent",
                [self._reference(research_evidence)],
                decision="validate",
                reason="Attempted author self-review.",
                operator_authorized=True,
            )
        with self.assertRaises(PermissionError):
            self.app.review_collective_knowledge(
                package["package_id"], "review-agent",
                [self._reference(research_evidence)],
                decision="validate",
                reason="Attempted cross-workspace evidence reuse.",
                operator_authorized=True,
            )

        reviewed = self.app.review_collective_knowledge(
            package["package_id"], "review-agent",
            [self._reference(reviewer_evidence)],
            decision="validate",
            reason="Independent agent corroborated the finding.",
            operator_authorized=True,
        )
        self.assertEqual(reviewed["status"], "validated_for_reference")
        self.assertEqual(reviewed["review"]["reviewer_agent_id"], "review-agent")
        self.assertFalse(reviewed["memory_write_authorized"])
        self.assertFalse(reviewed["execution_authorized"])
        self.assertEqual(
            self.app.get_validated_collective_knowledge(package["package_id"])["claim"],
            package["claim"],
        )
        self.assertEqual(self.app.runtime.memory.recall_agent("research-agent"), [])
        self.assertEqual(self.app.runtime.memory.recall_agent("review-agent"), [])

        audit = __import__("json").loads(self.audit_path.read_text(encoding="utf-8"))
        events = [item.get("event") for item in audit if isinstance(item, dict)]
        self.assertIn("collective_knowledge_published", events)
        self.assertIn("collective_knowledge_reviewed", events)

    def test_host_coordinator_schedules_cross_agent_dag_without_sharing_workspaces(self):
        workflow = self.app.create_collective_workflow(
            "Research then independent review",
            [
                {
                    "task_id": "review",
                    "agent_id": "review-agent",
                    "title": "Independently review the research",
                    "details": "Challenge the research finding using separate evidence.",
                    "depends_on": ["research"],
                },
                {
                    "task_id": "research",
                    "agent_id": "research-agent",
                    "title": "Research the question",
                    "details": "Produce a bounded evidence-backed finding.",
                    "depends_on": [],
                },
            ],
            operator_authorized=True,
        )
        workflow_id = workflow["workflow_id"]
        self.assertFalse(workflow["private_workspace_sharing"])
        self.assertEqual(workflow["capabilities_granted"], [])
        self.assertEqual(
            [item["task_id"] for item in self.app.ready_collective_tasks(workflow_id)],
            ["research"],
        )
        with self.assertRaises(PermissionError):
            self.app.start_collective_task(
                workflow_id, "review", operator_authorized=True,
            )
        with self.assertRaises(PermissionError):
            self.app.start_collective_task(
                workflow_id, "research", operator_authorized=False,
            )

        started = self.app.start_collective_task(
            workflow_id, "research", operator_authorized=True,
        )
        research_planner = AgentTaskPlanner(AgentWorkspace(
            self.app.runtime.workspace, "research-agent",
        ))
        research_planner.update_step(
            started["plan_id"], started["step_id"], "completed",
            note="Research task completed by its owner.",
        )
        self.assertEqual(
            [item["task_id"] for item in self.app.ready_collective_tasks(workflow_id)],
            ["review"],
        )

        review_task = self.app.start_collective_task(
            workflow_id, "review", operator_authorized=True,
        )
        review_planner = AgentTaskPlanner(AgentWorkspace(
            self.app.runtime.workspace, "review-agent",
        ))
        review_planner.update_step(
            review_task["plan_id"], review_task["step_id"], "completed",
            note="Independent review completed by its owner.",
        )
        final = self.app.get_collective_workflow(workflow_id)
        self.assertEqual(final["status"], "completed")
        self.assertEqual(
            {item["task_id"]: item["status"] for item in final["tasks"]},
            {"review": "completed", "research": "completed"},
        )
        research_plans = AgentTaskPlanner(AgentWorkspace(
            self.app.runtime.workspace, "research-agent",
        )).list_plans()
        review_plans = AgentTaskPlanner(AgentWorkspace(
            self.app.runtime.workspace, "review-agent",
        )).list_plans()
        self.assertEqual(len(research_plans), 1)
        self.assertEqual(len(review_plans), 1)
        self.assertNotEqual(research_plans[0]["plan_id"], review_plans[0]["plan_id"])

    def test_collective_workflow_rejects_cycles_and_unconnected_assignees(self):
        with self.assertRaises(ValueError):
            self.app.create_collective_workflow(
                "Cyclic workflow",
                [
                    {"task_id": "a", "agent_id": "research-agent", "title": "A", "depends_on": ["b"]},
                    {"task_id": "b", "agent_id": "review-agent", "title": "B", "depends_on": ["a"]},
                ],
                operator_authorized=True,
            )
        with self.assertRaises(PermissionError):
            self.app.create_collective_workflow(
                "Unapproved workflow",
                [{"task_id": "a", "agent_id": "research-agent", "title": "A"}],
                operator_authorized=False,
            )
        with self.assertRaises(KeyError):
            self.app.create_collective_workflow(
                "Unknown agent workflow",
                [{"task_id": "a", "agent_id": "not-connected", "title": "A"}],
                operator_authorized=True,
            )

    def test_interrupted_specialist_recovers_only_after_operator_review(self):
        adapter = InterruptOnceAgent()
        # Build a fresh task for a provider that interrupts exactly once.
        workspace = AgentWorkspace(self.app.runtime.workspace, "research-agent")
        planner = AgentTaskPlanner(workspace)
        plan = planner.create_plan("Interruption recovery", ["Recover interrupted work"])
        plan_id = plan["plan_id"]
        step_id = plan["steps"][0]["step_id"]
        routing = ModelRoutingPolicy(workspace, MODEL_PROFILES)
        coordinator = TaskModelCoordinator(planner, routing)
        recommendation = coordinator.recommend(
            plan_id, step_id, complexity="simple", risk="low",
        )
        coordinator.confirm(
            plan_id, step_id, recommendation["decision"]["decision_id"],
            operator_authorized=True,
            reason="Operator approved deterministic recovery fixture.",
        )
        planner.start_task(plan_id, step_id)
        planner.set_plan_status(plan_id, "active")
        executor = TaskModelExecutor(
            planner, routing, {"test-local": adapter},
        )

        with self.assertRaises(KeyboardInterrupt):
            executor.execute(
                plan_id, step_id,
                system_prompt="Bounded recovery test.",
                task_input="Simulate one interrupted provider call.",
                operator_authorized=True,
            )
        interrupted = executor.list_executions()[-1]
        self.assertEqual(interrupted["status"], "running")

        recovered = executor.recover_interrupted(
            plan_id, step_id, interrupted["execution_id"],
            operator_authorized=True,
            reason="Host restart confirmed no terminal provider result was recorded.",
        )
        self.assertEqual(recovered["status"], "interrupted")
        with self.assertRaises(PermissionError):
            executor.execute(
                plan_id, step_id,
                system_prompt="Bounded recovery test.",
                task_input="Retry without an operator review.",
                operator_authorized=True,
                retry_interrupted=True,
            )

        planner.review_failure(
            plan_id, step_id,
            review="Operator reviewed the interruption and authorized one retry.",
            retry=True,
            operator_authorized=True,
        )
        planner.start_task(plan_id, step_id)
        planner.set_plan_status(plan_id, "active")
        result = executor.execute(
            plan_id, step_id,
            system_prompt="Bounded recovery test.",
            task_input="Retry the interrupted task once.",
            operator_authorized=True,
            retry_interrupted=True,
        )
        self.assertEqual(result["status"], "succeeded")
        self.assertEqual(result["execution"]["retry_of"], interrupted["execution_id"])
        self.assertEqual(adapter.calls, 2)


if __name__ == "__main__":
    unittest.main()
