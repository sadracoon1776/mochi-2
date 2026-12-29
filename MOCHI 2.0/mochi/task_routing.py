"""Governed bridge from advisory model routing to persistent plan tasks.

A recommendation is attached to one real task, but cannot start a task or call
a provider. An operator must explicitly confirm a still-configured model before
the task records it as selected. Tool permissions and action approvals remain
owned by their existing independent governance paths.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from .model_routing import ModelRoutingPolicy
from .task_planning import AgentTaskPlanner

MAX_HISTORY = 20


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class TaskModelCoordinator:
    """Attach reviewable routing decisions to plan steps and confirm by operator."""

    def __init__(self, planner: AgentTaskPlanner, routing: ModelRoutingPolicy) -> None:
        if planner._workspace is not routing.workspace:
            raise ValueError("Planner and model router must share the same agent workspace.")
        self.planner = planner
        self.routing = routing

    def recommend(
        self,
        plan_id: str,
        step_id: str,
        *,
        complexity: str,
        risk: str,
        required_skills: list[str] | None = None,
        specialist_id: str | None = None,
    ) -> dict[str, Any]:
        """Create and attach a recommendation to a pending or active task."""
        plan = self.planner._load(plan_id)
        if plan.get("status") not in {"draft", "active"}:
            raise PermissionError("Only draft or active plans can receive model recommendations.")
        step = next((item for item in plan["steps"] if item.get("step_id") == step_id), None)
        if step is None:
            raise KeyError(step_id)
        if step.get("status", "pending") not in {"pending", "in_progress"}:
            raise PermissionError("Only pending or in-progress tasks can receive model recommendations.")

        assignment = step.get("assignment")
        if specialist_id is not None:
            if not isinstance(assignment, dict) or assignment.get("specialist_id") != specialist_id:
                raise PermissionError("Routing specialist must match the task's operator-approved assignment.")
        elif isinstance(assignment, dict):
            specialist_id = assignment.get("specialist_id")

        decision = self.routing.route(
            task_id=f"{plan_id}:{step_id}",
            task_summary=step.get("details") or step.get("title", "Untitled task"),
            complexity=complexity,
            risk=risk,
            required_skills=required_skills,
            specialist_id=specialist_id,
        )
        record = {
            "decision_id": decision["decision_id"],
            "status": "awaiting_operator",
            "recommended_model": decision["selected_model"],
            "required_capability": decision["required_capability"],
            "rationale": decision["rationale"],
            "created_at": _now(),
            "confirmed_model": None,
            "confirmed_at": None,
        }
        history = step.setdefault("model_routing_history", [])
        if not isinstance(history, list):
            raise ValueError("Task model-routing history is invalid.")
        history.append(record)
        step["model_routing_history"] = history[-MAX_HISTORY:]
        step["model_routing"] = record
        plan["updated_at"] = _now()
        self.planner._save(plan)
        return {
            "plan_id": plan_id,
            "task_id": step_id,
            "routing": record,
            "decision": decision,
            "task_started": step.get("status") == "in_progress",
            "provider_invoked": False,
            "tool_authorization_changed": False,
        }

    def confirm(
        self,
        plan_id: str,
        step_id: str,
        decision_id: str,
        *,
        operator_authorized: bool,
        reason: str,
    ) -> dict[str, Any]:
        """Confirm the current recommendation without starting execution."""
        if operator_authorized is not True:
            raise PermissionError("Explicit operator authorization is required to confirm model selection.")
        if not isinstance(reason, str) or not reason.strip() or len(reason.strip()) > 1000:
            raise ValueError("A confirmation reason of 1–1000 characters is required.")

        plan = self.planner._load(plan_id)
        if plan.get("status") not in {"draft", "active"}:
            raise PermissionError("Paused or completed plans cannot confirm model selection.")
        step = next((item for item in plan["steps"] if item.get("step_id") == step_id), None)
        if step is None:
            raise KeyError(step_id)
        if step.get("status", "pending") not in {"pending", "in_progress"}:
            raise PermissionError("Only pending or in-progress tasks can confirm model selection.")
        record = step.get("model_routing")
        if not isinstance(record, dict) or record.get("decision_id") != decision_id:
            raise ValueError("Decision is not the current routing recommendation for this task.")
        if record.get("status") != "awaiting_operator":
            raise ValueError("This routing recommendation has already been confirmed or superseded.")

        decisions = self.routing.list_decisions(task_id=f"{plan_id}:{step_id}")
        decision = next((item for item in decisions if item.get("decision_id") == decision_id), None)
        if decision is None:
            raise ValueError("Routing decision is missing from its audit history.")
        selected = decision.get("selected_model")
        if not isinstance(selected, dict):
            raise PermissionError("No suitable model was recommended; operator confirmation is unavailable.")
        configured = next(
            (item for item in self.routing.models
             if item.get("model_id") == selected.get("model_id") and item.get("enabled") is True),
            None,
        )
        if configured is None or configured != selected:
            raise PermissionError("Recommended model is no longer an enabled, matching configured profile.")

        confirmation = {
            "model": dict(configured),
            "confirmed_by": "operator",
            "reason": " ".join(reason.split()),
            "confirmed_at": _now(),
            "decision_id": decision_id,
        }
        record["status"] = "confirmed"
        record["confirmed_model"] = dict(configured)
        record["confirmed_at"] = confirmation["confirmed_at"]
        record["confirmation"] = confirmation
        step["model_routing"] = record
        history = step.setdefault("model_routing_history", [])
        for item in history:
            if isinstance(item, dict) and item.get("decision_id") == decision_id:
                item.update(record)
        step["model_selection"] = confirmation
        plan["updated_at"] = _now()
        self.planner._save(plan)
        return {
            "plan_id": plan_id,
            "task_id": step_id,
            "status": "confirmed",
            "model": dict(configured),
            "provider_invoked": False,
            "task_started": step.get("status") == "in_progress",
            "tool_authorization_changed": False,
            "approval_state_changed": False,
        }

    def current(self, plan_id: str, step_id: str) -> dict[str, Any] | None:
        """Read the task's current recommendation/confirmation without mutation."""
        plan = self.planner._load(plan_id)
        step = next((item for item in plan["steps"] if item.get("step_id") == step_id), None)
        if step is None:
            raise KeyError(step_id)
        record = step.get("model_routing")
        if record is None:
            return None
        if not isinstance(record, dict):
            raise ValueError("Task model-routing record is invalid.")
        return dict(record)
