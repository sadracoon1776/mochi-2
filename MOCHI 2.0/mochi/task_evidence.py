"""Shared validation for task-backed competency evidence."""
from __future__ import annotations

import json
from typing import Any


def load_verified_task(workspace: Any, task_id: str) -> tuple[dict[str, Any], dict[str, Any]]:
    """Resolve a completed plan task with an independent passed result review."""
    if not isinstance(task_id, str) or task_id.count(":") != 1:
        raise ValueError("Competency task IDs must be plan_id:step_id references.")
    plan_id, step_id = task_id.split(":")
    if (
        len(plan_id) != 32 or len(step_id) != 32
        or any(c not in "0123456789abcdef" for c in plan_id + step_id)
    ):
        raise ValueError("Competency task reference is invalid.")
    try:
        plan = json.loads(workspace.read_file(f"plans/{plan_id}.json")["content"])
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError("Competency requires a persisted verified plan task.") from exc
    if not isinstance(plan, dict) or plan.get("plan_id") != plan_id:
        raise ValueError("Competency plan record is invalid.")
    step = next((item for item in plan.get("steps", []) if item.get("step_id") == step_id), None)
    if not isinstance(step, dict) or step.get("status") != "completed":
        raise PermissionError("Competency requires a completed task.")
    review = step.get("result_verification")
    if (
        not isinstance(review, dict)
        or review.get("status") != "passed"
        or review.get("independent_review") is not True
        or not isinstance(review.get("verification_id"), str)
        or len(review["verification_id"]) != 32
        or not isinstance(review.get("reviewer_id"), str)
        or not review["reviewer_id"].strip()
    ):
        raise PermissionError("Competency requires a valid passed independent result verification.")
    execution_ids = step.get("model_execution_ids", [])
    if execution_ids and review.get("execution_id") != execution_ids[-1]:
        raise PermissionError("Competency review does not cover the task's latest model execution.")
    return plan, step
