"""Independent review of model-produced task results.

Provider output is never evidence by itself. A reviewer records explicit claims,
criteria, classifications and evidence before a model-backed task may complete
or contribute to competency measurements.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from .competency import SkillCompetencyTracker
from .orchestration import DAGTaskOrchestrator
from .task_planning import AgentTaskPlanner

EXECUTIONS_PATH = "routing/executions.json"
MAX_CRITERIA = 50
MAX_CLAIMS = 100
MAX_TEXT = 2000


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _clean(value: str, label: str, limit: int = MAX_TEXT) -> str:
    if not isinstance(value, str):
        raise TypeError(f"{label} must be text.")
    value = " ".join(value.split())
    if not value or len(value) > limit:
        raise ValueError(f"{label} must contain 1–{limit} characters.")
    return value


def _verified_task(workspace: Any, task_id: str) -> tuple[dict[str, Any], dict[str, Any]]:
    """Resolve a completed plan task whose latest model output passed review."""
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
    if not isinstance(review, dict) or review.get("status") != "passed":
        raise PermissionError("Competency requires a passed independent result verification.")
    execution_ids = step.get("model_execution_ids", [])
    if execution_ids and review.get("execution_id") != execution_ids[-1]:
        raise PermissionError("Competency review does not cover the task's latest model execution.")
    return plan, step


class TaskResultVerifier:
    """Record independent result reviews and gate model-backed task completion."""

    def __init__(self, planner: AgentTaskPlanner) -> None:
        self.planner = planner

    def review(
        self,
        plan_id: str,
        step_id: str,
        execution_id: str,
        *,
        reviewer_id: str,
        reviewer_type: str,
        criteria: list[dict[str, str]],
        claims: list[dict[str, str]],
        operator_authorized: bool,
    ) -> dict[str, Any]:
        if operator_authorized is not True:
            raise PermissionError("Explicit operator authorization is required to record a result review.")
        reviewer_id = _clean(reviewer_id, "Reviewer ID", 128)
        if reviewer_type not in {"human", "independent_system"}:
            raise ValueError("Reviewer type must be human or independent_system.")
        if not isinstance(criteria, list) or not 1 <= len(criteria) <= MAX_CRITERIA:
            raise ValueError(f"Provide 1–{MAX_CRITERIA} verification criteria.")
        if not isinstance(claims, list) or len(claims) > MAX_CLAIMS:
            raise ValueError(f"Provide no more than {MAX_CLAIMS} claim classifications.")

        plan = self.planner._load(plan_id)
        if plan.get("status") != "active":
            raise PermissionError("Only active plans can receive task result reviews.")
        step = next((item for item in plan["steps"] if item.get("step_id") == step_id), None)
        if step is None:
            raise KeyError(step_id)
        if step.get("status") != "in_progress":
            raise PermissionError("Only an in-progress task can be reviewed.")

        try:
            executions = json.loads(self.planner._workspace.read_file(EXECUTIONS_PATH)["content"])["executions"]
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError("No persisted model execution history is available.") from exc
        execution = next(
            (item for item in executions
             if item.get("execution_id") == execution_id
             and item.get("plan_id") == plan_id
             and item.get("step_id") == step_id),
            None,
        )
        if not isinstance(execution, dict) or execution.get("status") != "succeeded":
            raise PermissionError("Review must reference a successful model execution for this task.")
        if execution_id not in step.get("model_execution_ids", []):
            raise PermissionError("Execution is not linked to this task.")
        if reviewer_id.casefold() in {
            str(execution.get("model_id", "")).casefold(),
            str(execution.get("provider", "")).casefold(),
        }:
            raise PermissionError("The reviewer must be distinct from the producing model and provider.")

        clean_criteria = []
        for item in criteria:
            if not isinstance(item, dict):
                raise TypeError("Each criterion must be an object.")
            name = _clean(item.get("criterion"), "Criterion", 300)
            status = item.get("status")
            if status not in {"verified", "not_verified", "not_applicable"}:
                raise ValueError("Criterion status must be verified, not_verified, or not_applicable.")
            evidence = _clean(item.get("evidence"), "Criterion evidence", 1000)
            clean_criteria.append({"criterion": name, "status": status, "evidence": evidence})

        clean_claims = []
        for item in claims:
            if not isinstance(item, dict):
                raise TypeError("Each claim must be an object.")
            statement = _clean(item.get("claim"), "Model claim", 500)
            classification = item.get("classification")
            if classification not in {"verified", "unverified", "contradicted"}:
                raise ValueError("Claim classification must be verified, unverified, or contradicted.")
            evidence = _clean(item.get("evidence"), "Claim evidence", 1000)
            clean_claims.append({
                "claim": statement,
                "classification": classification,
                "evidence": evidence,
            })

        passed = (
            all(item["status"] in {"verified", "not_applicable"} for item in clean_criteria)
            and all(item["classification"] != "unverified" for item in clean_claims)
        )
        review = {
            "verification_id": uuid4().hex,
            "execution_id": execution_id,
            "reviewer_id": reviewer_id,
            "reviewer_type": reviewer_type,
            "status": "passed" if passed else "not_passed",
            "criteria": clean_criteria,
            "claims": clean_claims,
            "verified_findings": [item["claim"] for item in clean_claims if item["classification"] == "verified"],
            "unverified_claims": [item["claim"] for item in clean_claims if item["classification"] == "unverified"],
            "contradicted_claims": [item["claim"] for item in clean_claims if item["classification"] == "contradicted"],
            "reviewed_at": _now(),
            "independent_review": True,
        }
        history = step.setdefault("verification_history", [])
        if not isinstance(history, list):
            raise ValueError("Task verification history is invalid.")
        history.append(review)
        step["verification_history"] = history[-20:]
        step["result_verification"] = review
        plan["updated_at"] = _now()
        self.planner._save(plan)
        return json.loads(json.dumps(review, ensure_ascii=False))

    def complete_task(self, plan_id: str, step_id: str) -> dict[str, Any]:
        """Complete only after a passed review of the latest model execution."""
        plan = self.planner._load(plan_id)
        step = next((item for item in plan["steps"] if item.get("step_id") == step_id), None)
        if step is None:
            raise KeyError(step_id)
        review = step.get("result_verification")
        execution_ids = step.get("model_execution_ids", [])
        if (
            not isinstance(review, dict)
            or review.get("status") != "passed"
            or not execution_ids
            or review.get("execution_id") != execution_ids[-1]
        ):
            raise PermissionError("Task completion requires a passed review of its latest model execution.")
        evidence = (
            f"Independent review {review['verification_id']} by {review['reviewer_id']}; "
            f"{len(review['criteria'])} criteria reviewed and all passed."
        )
        return DAGTaskOrchestrator(self.planner).complete_task(plan_id, step_id, evidence=evidence)

    def record_skill_outcome(
        self,
        skill_name: str,
        plan_id: str,
        step_id: str,
        *,
        success: bool,
        evidence: str,
    ) -> dict[str, Any]:
        """Record competency only against a completed, independently reviewed task."""
        _verified_task(self.planner._workspace, f"{plan_id}:{step_id}")
        return SkillCompetencyTracker(self.planner._workspace).record_outcome(
            skill_name,
            task_id=f"{plan_id}:{step_id}",
            success=success,
            evidence=evidence,
            verifier="task-result-verification",
        )
