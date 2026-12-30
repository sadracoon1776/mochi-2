"""Dependency-aware orchestration over MOCHI's persistent agent task plans.

This layer schedules work; it does not execute tools. A host must separately
authorize and invoke any action, then report its verified outcome here.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from .task_planning import AgentTaskPlanner, PLAN_STATUSES, STEP_STATUSES


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class DAGTaskOrchestrator:
    """DAG validation, ready-task selection, checkpoints and reviewed recovery."""

    def __init__(self, planner: AgentTaskPlanner) -> None:
        self.planner = planner

    @staticmethod
    def _graph(plan: dict[str, Any]) -> dict[str, set[str]]:
        steps = plan.get("steps")
        if not isinstance(steps, list):
            raise ValueError("Plan steps must be a list.")
        ids = [step.get("step_id") for step in steps if isinstance(step, dict)]
        if len(ids) != len(steps) or any(not isinstance(x, str) or not x for x in ids) or len(ids) != len(set(ids)):
            raise ValueError("Plan contains invalid or duplicate step IDs.")
        known = set(ids)
        graph: dict[str, set[str]] = {}
        for step in steps:
            deps = step.get("depends_on", [])
            if not isinstance(deps, list) or any(not isinstance(x, str) for x in deps):
                raise ValueError("Task dependencies must be a list of step IDs.")
            if len(deps) != len(set(deps)) or step["step_id"] in deps or not set(deps).issubset(known):
                raise ValueError("Task dependencies contain duplicates, self-links or unknown steps.")
            graph[step["step_id"]] = set(deps)
        DAGTaskOrchestrator._topological_order(graph)
        return graph

    @staticmethod
    def _topological_order(graph: dict[str, set[str]]) -> list[str]:
        remaining = {node: set(deps) for node, deps in graph.items()}
        order: list[str] = []
        while remaining:
            ready = sorted(node for node, deps in remaining.items() if not deps)
            if not ready:
                raise ValueError("Task dependencies contain a cycle.")
            for node in ready:
                order.append(node)
                remaining.pop(node)
            for deps in remaining.values():
                deps.difference_update(ready)
        return order

    def set_dependencies(self, plan_id: str, dependencies: dict[str, list[str]]) -> dict[str, Any]:
        if not isinstance(dependencies, dict):
            raise TypeError("Dependencies must map step IDs to lists of prerequisite IDs.")
        plan = self.planner._load(plan_id)
        if plan.get("status") != "draft" or any(step.get("status", "pending") != "pending" for step in plan.get("steps", [])):
            raise ValueError("Dependencies can only be changed while every task is pending in a draft plan.")
        by_id = {step["step_id"]: step for step in plan["steps"]}
        unknown = set(dependencies) - set(by_id)
        if unknown:
            raise KeyError(f"Unknown task IDs: {', '.join(sorted(unknown))}")
        for step_id, required in dependencies.items():
            if not isinstance(required, list):
                raise TypeError("Each dependency list must be a list.")
            by_id[step_id]["depends_on"] = list(required)
        # Validate the complete graph before persisting any mutation.
        self._graph(plan)
        plan["dependency_controlled"] = True
        plan["updated_at"] = _now()
        return self.planner._save(plan)

    @staticmethod
    def dependency_controlled(plan: dict[str, Any]) -> bool:
        """An explicitly configured graph keeps its stricter transition rules."""
        return bool(plan.get("dependency_controlled")) or any(
            "depends_on" in step for step in plan.get("steps", []) if isinstance(step, dict)
        )

    @classmethod
    def schedule(cls, plan: dict[str, Any]) -> dict[str, Any]:
        """Read a stable plan snapshot. Rank ready work by remaining downstream
        chain length, then original step order (not guessed durations or cost).
        """
        graph = cls._graph(plan)
        order = cls._topological_order(graph)
        by_id = {step["step_id"]: step for step in plan["steps"]}
        statuses = {key: step.get("status", "pending") for key, step in by_id.items()}
        waiting_on = {
            key: [other for other in by_id if other in deps and statuses[other] != "completed"]
            for key, deps in graph.items()
        }
        if cls.dependency_controlled(plan):
            if (not isinstance(plan.get("status"), str) or plan["status"] not in PLAN_STATUSES
                    or any(not isinstance(value, str) or value not in STEP_STATUSES for value in statuses.values())):
                raise ValueError("Stored dependency plan contains invalid status values.")
            if any(statuses[key] in {"in_progress", "completed"} and waiting_on[key] for key in by_id):
                raise PermissionError("Stored task state violates its prerequisites. Review or create a corrected plan before continuing.")
        successors = {key: [] for key in by_id}
        for key, deps in graph.items():
            for dep in deps:
                successors[dep].append(key)
        remaining_chain = {}
        for key in reversed(order):
            remaining_chain[key] = 0 if statuses[key] == "completed" else (
                1 + max((remaining_chain[child] for child in successors[key]), default=0)
            )
        ready = [key for key in by_id if statuses[key] == "pending" and not waiting_on[key]]
        position = {key: index for index, key in enumerate(by_id)}
        ready.sort(key=lambda key: (-remaining_chain[key], position[key]))
        runnable = plan.get("status") not in {"paused", "completed"}
        return {
            "ready": ready if runnable else [],
            "in_progress": [key for key in by_id if statuses[key] == "in_progress"],
            "blocked": [key for key in by_id if statuses[key] == "blocked"],
            "waiting": [key for key in by_id if statuses[key] == "pending" and waiting_on[key]],
            "waiting_on": waiting_on,
            "remaining_chain_steps": remaining_chain,
        }

    @classmethod
    def next_candidate(cls, plan: dict[str, Any]) -> dict[str, Any] | None:
        """Selection used by chat, handoff and greeting; does not start a task."""
        if plan.get("status") in {"paused", "completed"}:
            return None
        if not cls.dependency_controlled(plan):
            return next((s for s in plan["steps"] if s.get("status") != "completed"), None)
        schedule = cls.schedule(plan)
        choices = schedule["ready"] or schedule["in_progress"] or schedule["blocked"]
        if not choices:
            return None
        return next(s for s in plan["steps"] if s["step_id"] == choices[0])

    def ready_steps(self, plan_id: str) -> list[dict[str, Any]]:
        plan = self.planner._load(plan_id)
        schedule = self.schedule(plan)
        by_id = {step["step_id"]: step for step in plan["steps"]}
        return [dict(by_id[key]) for key in schedule["ready"]]

    def start_task(self, plan_id: str, step_id: str) -> dict[str, Any]:
        plan = self.planner._load(plan_id)
        if plan.get("status") in {"paused", "completed"}:
            raise PermissionError("A paused or completed plan cannot start new tasks; resume it first.")
        ready_ids = {step["step_id"] for step in self.ready_steps(plan_id)}
        if step_id not in ready_ids:
            raise PermissionError("Task is not ready: prerequisites must be completed first.")
        plan = self.planner.update_step(plan_id, step_id, "in_progress", note="Started by DAG scheduler.")
        if plan["status"] != "active":
            plan = self.planner.set_plan_status(plan_id, "active")
        step = next(item for item in plan["steps"] if item["step_id"] == step_id)
        return {"plan_id": plan_id, "task": step, "reason": "All declared prerequisites are complete."}

    def complete_task(self, plan_id: str, step_id: str, *, evidence: str) -> dict[str, Any]:
        if not isinstance(evidence, str) or not evidence.strip() or len(evidence) > 2000:
            raise ValueError("Completion requires concise evidence of the verified result.")
        plan = self.planner._load(plan_id)
        graph = self._graph(plan)
        by_id = {step["step_id"]: step for step in plan["steps"]}
        if step_id not in by_id:
            raise KeyError(step_id)
        if by_id[step_id].get("status") != "in_progress":
            raise ValueError("Only an in-progress task can be completed.")
        if not all(by_id[dep].get("status") == "completed" for dep in graph[step_id]):
            raise PermissionError("Prerequisites are not complete.")
        return self.planner.update_step(plan_id, step_id, "completed", note=evidence.strip())

    def block_task(self, plan_id: str, step_id: str, *, reason: str) -> dict[str, Any]:
        if not isinstance(reason, str) or not reason.strip():
            raise ValueError("A failure or blocking reason is required.")
        plan = self.planner._load(plan_id)
        step = next((item for item in plan["steps"] if item["step_id"] == step_id), None)
        if step is None:
            raise KeyError(step_id)
        if step.get("status") != "in_progress":
            raise ValueError("Only an in-progress task can be marked blocked.")
        return self.planner.update_step(plan_id, step_id, "blocked", note=reason[:2000],
                                        _require_failure_review=True)

    def checkpoint(self, plan_id: str) -> dict[str, Any]:
        plan = self.planner._load(plan_id)
        graph = self._graph(plan)
        checkpoint = {
            "created_at": _now(),
            "plan_status": plan.get("status", "draft"),
            "task_statuses": {step["step_id"]: step.get("status", "pending") for step in plan["steps"]},
            "dependency_count": sum(len(deps) for deps in graph.values()),
            "ready_task_ids": [step["step_id"] for step in self.ready_steps(plan_id)],
        }
        plan.setdefault("checkpoints", []).append(checkpoint)
        plan["checkpoints"] = plan["checkpoints"][-20:]
        plan["updated_at"] = _now()
        self.planner._save(plan)
        return checkpoint

    def resume(self, plan_id: str) -> dict[str, Any]:
        """Resume persisted state without resetting completed, running or blocked tasks."""
        plan = self.planner._load(plan_id)
        self.schedule(plan)
        if plan.get("status") == "completed":
            return {"status": "completed", "ready": [], "preserved": True}
        plan = self.planner.set_plan_status(plan_id, "active")
        return {
            "status": "active",
            "ready": self.ready_steps(plan_id),
            "blocked": [dict(s) for s in plan["steps"] if s.get("status") == "blocked"],
            "in_progress": [dict(s) for s in plan["steps"] if s.get("status") == "in_progress"],
            "preserved": True,
        }

    def review_failure(self, plan_id: str, step_id: str, *, review: str, retry: bool = False, operator_authorized: bool) -> dict[str, Any]:
        """A blocked task is retried only after an explicit review decision."""
        if operator_authorized is not True:
            raise PermissionError("Operator authorization is required to review a blocked task.")
        if not isinstance(review, str) or not review.strip() or len(review) > 2000:
            raise ValueError("Failure review must contain 1–2000 characters.")
        if not isinstance(retry, bool):
            raise TypeError("retry must be a boolean.")
        plan = self.planner._load(plan_id)
        step = next((s for s in plan["steps"] if s["step_id"] == step_id), None)
        if step is None:
            raise KeyError(step_id)
        if step.get("status") != "blocked":
            raise ValueError("Only blocked tasks can undergo failure review.")
        self.schedule(plan)
        history = step.setdefault("failure_reviews", [])
        history.append({"review": review.strip(), "retry_authorized": retry, "operator_authorized": True, "at": _now()})
        step["failure_reviews"] = history[-20:]
        if retry:
            step["status"] = "pending"
            step["note"] = f"Reviewed for retry: {review.strip()}"
            outcomes = step.setdefault("outcome_history", [])
            outcomes.append({"from": "blocked", "to": "pending", "note": step["note"], "at": _now()})
            step["outcome_history"] = outcomes[-30:]
        else:
            step["note"] = f"Reviewed; retry not authorized: {review.strip()}"
        plan["updated_at"] = _now()
        return self.planner._save(plan)
