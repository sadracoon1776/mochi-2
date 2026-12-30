"""Agent-owned task plans stored as structured documents in private workspaces."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from .workspace import AgentWorkspace

PLAN_STATUSES = {"draft", "active", "paused", "completed"}
STEP_STATUSES = {"pending", "in_progress", "blocked", "completed"}
MAX_PLAN_STEPS = 50
MAX_TITLE_CHARS = 200
MAX_DETAILS_CHARS = 2000


def _text(value: str, label: str, maximum: int, *, allow_empty: bool = False) -> str:
    if not isinstance(value, str):
        raise TypeError(f"{label} must be text.")
    value = value.strip()
    if (not value and not allow_empty) or len(value) > maximum:
        raise ValueError(f"{label} must contain {'0' if allow_empty else '1'}–{maximum} characters.")
    return value


class AgentTaskPlanner:
    """Structured planning operations scoped to one agent's workspace capability."""

    def __init__(self, workspace: AgentWorkspace) -> None:
        self._workspace = workspace

    @staticmethod
    def _path(plan_id: str) -> str:
        if not isinstance(plan_id, str) or len(plan_id) != 32 or any(c not in "0123456789abcdef" for c in plan_id):
            raise ValueError("Invalid plan ID.")
        return f"plans/{plan_id}.json"

    def _load(self, plan_id: str) -> dict[str, Any]:
        record = self._workspace.read_file(self._path(plan_id))
        try:
            plan = json.loads(record["content"])
        except (TypeError, ValueError) as exc:
            raise ValueError("Stored task plan is invalid JSON.") from exc
        if not isinstance(plan, dict) or plan.get("plan_id") != plan_id:
            raise ValueError("Stored task plan has an invalid structure.")
        return plan

    def _save(self, plan: dict[str, Any]) -> dict[str, Any]:
        self._workspace.write_file(
            self._path(plan["plan_id"]),
            json.dumps(plan, ensure_ascii=False, indent=2),
            overwrite=True,
        )
        return json.loads(json.dumps(plan, ensure_ascii=False))

    def create_plan(self, title: str, steps: list[str], *, rationale: str = "") -> dict[str, Any]:
        title = _text(title, "Plan title", MAX_TITLE_CHARS)
        rationale = _text(rationale, "Plan rationale", MAX_DETAILS_CHARS, allow_empty=True)
        if not isinstance(steps, list) or not 1 <= len(steps) <= MAX_PLAN_STEPS:
            raise ValueError(f"A plan requires 1–{MAX_PLAN_STEPS} steps.")
        cleaned = [_text(step, "Step title", MAX_TITLE_CHARS) for step in steps]
        now = datetime.now(timezone.utc).isoformat()
        plan = {
            "plan_id": uuid4().hex,
            "title": title,
            "rationale": rationale,
            "status": "draft",
            "steps": [
                {"step_id": uuid4().hex, "title": item, "details": "", "status": "pending", "note": "",
                 "outcome_history": [], "revision_history": []}
                for item in cleaned
            ],
            "created_at": now,
            "updated_at": now,
        }
        return self._save(plan)

    def list_plans(self) -> list[dict[str, Any]]:
        plans = []
        for item in self._workspace.list_files():
            path = item.get("path", "")
            if path.startswith("plans/") and path.endswith(".json"):
                plan_id = path[6:-5]
                plans.append(self._load(plan_id))
        return sorted(plans, key=lambda item: item["created_at"], reverse=True)

    def get_plan(self, plan_id: str) -> dict[str, Any]:
        return self._load(plan_id)

    def update_step(self, plan_id: str, step_id: str, status: str, *, note: str = "",
                    _require_failure_review: bool = False) -> dict[str, Any]:
        if status not in STEP_STATUSES:
            raise ValueError(f"Step status must be one of: {', '.join(sorted(STEP_STATUSES))}.")
        note = _text(note, "Step note", MAX_DETAILS_CHARS, allow_empty=True)
        plan = self._load(plan_id)
        step = next((item for item in plan["steps"] if item["step_id"] == step_id), None)
        if step is None:
            raise KeyError(f"Unknown step: {step_id}")
        from .orchestration import DAGTaskOrchestrator
        previous_status, previous_note = step.get("status", "pending"), step.get("note", "")
        dependency_mode = DAGTaskOrchestrator.dependency_controlled(plan)
        if previous_status == "blocked" and status != "blocked" and (
            dependency_mode or step.get("requires_failure_review") is True
        ):
            raise PermissionError("A blocked task requires an operator-authorized failure review before retry.")
        if dependency_mode:
            scheduled = DAGTaskOrchestrator.schedule(plan)
            if status != previous_status:
                allowed = {"pending": {"in_progress"}, "in_progress": {"completed", "blocked"},
                           "blocked": set(), "completed": set()}
                if status not in allowed.get(previous_status, set()):
                    raise PermissionError("Use Start, Done with evidence, or reviewed retry for dependency-controlled tasks.")
                if plan.get("status") in {"paused", "completed"}:
                    raise PermissionError("Resume the plan before changing task execution state.")
                if scheduled["waiting_on"][step_id]:
                    raise PermissionError("Task prerequisites are not complete.")
                if status in {"completed", "blocked"} and not note:
                    raise ValueError("Record completion evidence or a blocking reason.")
            elif previous_status == "completed" and previous_note != note:
                raise PermissionError("Completed dependency-controlled task evidence is immutable; create a new task.")
        if _require_failure_review and status != "blocked":
            raise ValueError("Failure-review markers apply only to blocked tasks.")
        if status == "completed" and step.get("model_execution_ids"):
            from .task_verification import TaskResultVerifier
            review = step.get("result_verification")
            if (
                not isinstance(review, dict)
                or review.get("status") != "passed"
                or review.get("independent_review") is not True
                or not isinstance(review.get("verification_id"), str)
                or len(review["verification_id"]) != 32
                or not isinstance(review.get("reviewer_id"), str)
                or not review["reviewer_id"].strip()
                or review.get("execution_id") != step["model_execution_ids"][-1]
                or not TaskResultVerifier(self)._review_evidence_is_valid(review)
                or not TaskResultVerifier(self)._reviewer_is_valid(review)
                or not TaskResultVerifier(self)._review_execution_is_valid(plan_id, step_id, review)
            ):
                raise PermissionError(
                    "Model-backed tasks require a passed independent review of the latest execution before completion."
                )
        if previous_status != status or previous_note != note:
            history = step.setdefault("outcome_history", [])
            history.append({
                "from": previous_status, "to": status, "note": note,
                "at": datetime.now(timezone.utc).isoformat(),
            })
            step["outcome_history"] = history[-30:]
        step["status"] = status
        step["note"] = note
        if status == "blocked" and (dependency_mode or _require_failure_review):
            step["requires_failure_review"] = True
        if dependency_mode and status == "in_progress":
            plan["status"] = "active"
        plan["updated_at"] = datetime.now(timezone.utc).isoformat()
        if all(item["status"] == "completed" for item in plan["steps"]):
            plan["status"] = "completed"
        elif plan["status"] == "completed":
            plan["status"] = "active"
        return self._save(plan)

    def revise_step(
        self, plan_id: str, step_id: str, *, title: str | None = None, details: str | None = None,
    ) -> dict[str, Any]:
        plan = self._load(plan_id)
        step = next((item for item in plan["steps"] if item["step_id"] == step_id), None)
        if step is None:
            raise KeyError(f"Unknown step: {step_id}")
        previous = {"title": step.get("title", ""), "details": step.get("details", "")}
        next_title = _text(title, "Step title", MAX_TITLE_CHARS) if title is not None else previous["title"]
        next_details = _text(details, "Step details", MAX_DETAILS_CHARS, allow_empty=True) if details is not None else previous["details"]
        if previous != {"title": next_title, "details": next_details}:
            from .orchestration import DAGTaskOrchestrator
            if step.get("model_execution_ids"):
                raise PermissionError("A model-backed task with recorded execution cannot change scope; create a new task.")
            if DAGTaskOrchestrator.dependency_controlled(plan) and step.get("status") != "pending":
                raise PermissionError("Only pending dependency-controlled tasks can be revised; review a blocked task before retry.")
            history = step.setdefault("revision_history", [])
            history.append({
                "before": previous, "after": {"title": next_title, "details": next_details},
                "at": datetime.now(timezone.utc).isoformat(),
            })
            step["revision_history"] = history[-30:]
        step["title"], step["details"] = next_title, next_details
        plan["updated_at"] = datetime.now(timezone.utc).isoformat()
        return self._save(plan)

    def reorder_steps(self, plan_id: str, step_ids: list[str]) -> dict[str, Any]:
        plan = self._load(plan_id)
        from .orchestration import DAGTaskOrchestrator
        if DAGTaskOrchestrator.dependency_controlled(plan) and plan.get("status") != "draft":
            raise PermissionError("Started or paused dependency plans keep stable step numbering.")
        existing = {item["step_id"]: item for item in plan["steps"]}
        if not isinstance(step_ids, list) or len(step_ids) != len(existing) or set(step_ids) != set(existing):
            raise ValueError("Reordering must include every step ID exactly once.")
        plan["steps"] = [existing[item] for item in step_ids]
        plan["updated_at"] = __import__("datetime").datetime.now(__import__("datetime").timezone.utc).isoformat()
        return self._save(plan)

    def set_plan_status(self, plan_id: str, status: str) -> dict[str, Any]:
        if status not in PLAN_STATUSES:
            raise ValueError(f"Plan status must be one of: {', '.join(sorted(PLAN_STATUSES))}.")
        plan = self._load(plan_id)
        from .orchestration import DAGTaskOrchestrator
        if DAGTaskOrchestrator.dependency_controlled(plan):
            DAGTaskOrchestrator.schedule(plan)
            if status == "draft" and plan.get("status") != "draft":
                raise PermissionError("Started or paused dependency graphs cannot revert to draft.")
            if plan.get("status") == "completed" and status != "completed":
                raise PermissionError("Completed dependency-controlled plans cannot reopen; create a new plan.")
        if status == "completed" and not all(item["status"] == "completed" for item in plan["steps"]):
            raise ValueError("A plan can be completed only when every step is complete.")
        plan["status"] = status
        plan["updated_at"] = __import__("datetime").datetime.now(__import__("datetime").timezone.utc).isoformat()
        return self._save(plan)

    # Group 3 orchestration methods are exposed on the existing planning
    # capability so opt-in runtime adapters receive them without a new
    # permission surface. These methods only update this agent's workspace.
    def set_dependencies(self, plan_id: str, dependencies: dict[str, list[str]]) -> dict[str, Any]:
        from .orchestration import DAGTaskOrchestrator
        return DAGTaskOrchestrator(self).set_dependencies(plan_id, dependencies)

    def ready_steps(self, plan_id: str) -> list[dict[str, Any]]:
        from .orchestration import DAGTaskOrchestrator
        return DAGTaskOrchestrator(self).ready_steps(plan_id)

    def start_task(self, plan_id: str, step_id: str) -> dict[str, Any]:
        from .orchestration import DAGTaskOrchestrator
        return DAGTaskOrchestrator(self).start_task(plan_id, step_id)

    def complete_task(self, plan_id: str, step_id: str, *, evidence: str) -> dict[str, Any]:
        from .orchestration import DAGTaskOrchestrator
        return DAGTaskOrchestrator(self).complete_task(plan_id, step_id, evidence=evidence)

    def block_task(self, plan_id: str, step_id: str, *, reason: str) -> dict[str, Any]:
        from .orchestration import DAGTaskOrchestrator
        return DAGTaskOrchestrator(self).block_task(plan_id, step_id, reason=reason)

    def checkpoint(self, plan_id: str) -> dict[str, Any]:
        from .orchestration import DAGTaskOrchestrator
        return DAGTaskOrchestrator(self).checkpoint(plan_id)

    def resume(self, plan_id: str) -> dict[str, Any]:
        from .orchestration import DAGTaskOrchestrator
        return DAGTaskOrchestrator(self).resume(plan_id)

    def review_failure(
        self, plan_id: str, step_id: str, *, review: str, retry: bool = False,
        operator_authorized: bool,
    ) -> dict[str, Any]:
        from .orchestration import DAGTaskOrchestrator
        return DAGTaskOrchestrator(self).review_failure(
            plan_id, step_id, review=review, retry=retry,
            operator_authorized=operator_authorized,
        )

    def record_skill_outcome(
        self, skill_name: str, *, task_id: str, success: bool, evidence: str,
        verifier: str = "operator",
    ) -> dict[str, Any]:
        from .competency import SkillCompetencyTracker
        return SkillCompetencyTracker(self._workspace).record_outcome(
            skill_name, task_id=task_id, success=success, evidence=evidence, verifier=verifier,
        )

    def skill_competency(self, skill_name: str) -> dict[str, Any]:
        from .competency import SkillCompetencyTracker
        return SkillCompetencyTracker(self._workspace).assess(skill_name)

    def list_competencies(self) -> list[dict[str, Any]]:
        from .competency import SkillCompetencyTracker
        return SkillCompetencyTracker(self._workspace).list_competencies()
