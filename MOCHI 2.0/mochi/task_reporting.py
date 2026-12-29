"""Verified objective completion reports for operator-reviewed plan outcomes."""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from typing import Any

from .task_evidence import load_verified_task

MAX_STEPS = 100


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


class ObjectiveCompletionReporter:
    """Build a bounded report only from a fully completed, verified plan."""

    def __init__(self, workspace: Any) -> None:
        self.workspace = workspace

    def generate(self, plan_id: str, *, operator_authorized: bool) -> dict[str, Any]:
        if operator_authorized is not True:
            raise PermissionError("Operator authorization is required to publish an objective completion report.")
        if not isinstance(plan_id, str) or len(plan_id) != 32:
            raise ValueError("Plan ID is invalid.")
        try:
            plan = json.loads(self.workspace.read_file(f"plans/{plan_id}.json")["content"])
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError("A persisted plan is required to generate a completion report.") from exc
        if not isinstance(plan, dict):
            raise ValueError("Persisted plan record is malformed.")
        provenance = plan.get("objective_provenance")
        if provenance is not None and (
            not isinstance(provenance, dict)
            or provenance.get("agent_id") != self.workspace.agent_id
            or provenance.get("objective_sha256") != hashlib.sha256(
                str(plan.get("title", "")).encode("utf-8")
            ).hexdigest()
            or type(provenance.get("objective_version")) is not int
            or not isinstance(provenance.get("accepted_proposal_id"), str)
            or not provenance.get("accepted_proposal_id")
        ):
            raise PermissionError("Accepted objective provenance is invalid or no longer matches the plan.")
        steps = plan.get("steps")
        if (
            plan.get("plan_id") != plan_id
            or plan.get("status") != "completed"
            or not isinstance(steps, list)
            or not 1 <= len(steps) <= MAX_STEPS
            or any(not isinstance(step, dict) or step.get("status") != "completed" for step in steps)
        ):
            raise PermissionError("A completion report requires every plan task to be completed.")
        tasks = []
        for step in steps:
            note = step.get("note")
            if not isinstance(note, str) or not note.strip():
                raise PermissionError("Every completed task must include a recorded outcome.")
            verification = step.get("result_verification")
            execution_ids = step.get("model_execution_ids", [])
            if not isinstance(execution_ids, list):
                raise ValueError("Task model execution history is malformed.")
            if execution_ids:
                _, verified_step = load_verified_task(self.workspace, f"{plan_id}:{step.get('step_id')}")
                verification = verified_step["result_verification"]
            elif verification is not None and not isinstance(verification, dict):
                raise ValueError("Task verification record is malformed.")
            tasks.append({
                "task_id": step.get("step_id"),
                "title": step.get("title", ""),
                "status": step.get("status"),
                "outcome": " ".join(note.split())[:2000],
                "model_execution_ids": list(execution_ids),
                "verification_id": verification.get("verification_id") if isinstance(verification, dict) else None,
                "reviewer_id": verification.get("reviewer_id") if isinstance(verification, dict) else None,
                "reviewer_authentication": verification.get("reviewer_authentication") if isinstance(verification, dict) else None,
                "verified_findings": [claim.get("claim") for claim in verification.get("claims", []) if claim.get("classification") == "verified"] if isinstance(verification, dict) else [],
                "evidence_refs": [
                    ref["evidence_id"]
                    for group in ("criteria", "claims")
                    for item in (verification.get(group, []) if isinstance(verification, dict) else [])
                    for ref in item.get("evidence_refs", [])
                ] if isinstance(verification, dict) else [],
            })
        body = {
            "report_id": hashlib.sha256(f"{plan_id}:{_now()}".encode("utf-8")).hexdigest()[:32],
            "plan_id": plan_id,
            "objective": plan.get("title", ""),
            "rationale": plan.get("rationale", ""),
            "objective_provenance": plan.get("objective_provenance"),
            "status": "completed",
            "generated_at": _now(),
            "task_count": len(tasks),
            "completed_task_count": len(tasks),
            "tasks": tasks,
        }
        body["sha256"] = hashlib.sha256(_canonical(body).encode("utf-8")).hexdigest()
        self.workspace.write_file(
            f"reports/{plan_id}.json",
            json.dumps(body, ensure_ascii=False, indent=2),
            overwrite=True,
        )
        return json.loads(json.dumps(body, ensure_ascii=False))


    def verify(self, plan_id: str) -> dict[str, Any]:
        """Verify report digest and ensure it still matches the completed plan."""
        try:
            report = json.loads(self.workspace.read_file(f"reports/{plan_id}.json")["content"])
            plan = json.loads(self.workspace.read_file(f"plans/{plan_id}.json")["content"])
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError("A saved completion report and source plan are required.") from exc
        if not isinstance(report, dict) or not isinstance(plan, dict):
            raise ValueError("Completion report or plan record is malformed.")
        digest = report.get("sha256")
        body = {key: value for key, value in report.items() if key != "sha256"}
        if not isinstance(digest, str) or hashlib.sha256(_canonical(body).encode("utf-8")).hexdigest() != digest:
            raise PermissionError("Completion report digest mismatch; the report may have been altered.")
        steps = plan.get("steps")
        if (
            report.get("plan_id") != plan_id
            or report.get("objective_provenance") != plan.get("objective_provenance")
            or report.get("objective") != plan.get("title")
            or report.get("rationale") != plan.get("rationale", "")
            or (
                plan.get("objective_provenance") is not None
                and (
                    not isinstance(plan.get("objective_provenance"), dict)
                    or plan["objective_provenance"].get("objective_sha256") != hashlib.sha256(
                        str(plan.get("title", "")).encode("utf-8")
                    ).hexdigest()
                )
            )
            or plan.get("plan_id") != plan_id
            or plan.get("status") != "completed"
            or not isinstance(steps, list)
            or not isinstance(report.get("tasks"), list)
            or len(report["tasks"]) != len(steps)
        ):
            raise PermissionError("Completion report no longer matches a completed source plan.")
        by_id = {step.get("step_id"): step for step in steps if isinstance(step, dict)}
        for item in report["tasks"]:
            step = by_id.get(item.get("task_id")) if isinstance(item, dict) else None
            if (
                not isinstance(step, dict)
                or step.get("status") != "completed"
                or item.get("outcome") != " ".join(str(step.get("note", "")).split())[:2000]
                or item.get("model_execution_ids") != step.get("model_execution_ids", [])
            ):
                raise PermissionError("A reported task no longer matches the source plan.")
            if step.get("model_execution_ids"):
                _, verified_step = load_verified_task(self.workspace, f"{plan_id}:{step['step_id']}")
                review = verified_step.get("result_verification", {})
                expected_findings = [
                    claim.get("claim") for claim in review.get("claims", [])
                    if isinstance(claim, dict) and claim.get("classification") == "verified"
                ]
                expected_evidence = [
                    ref.get("evidence_id")
                    for group in ("criteria", "claims")
                    for criterion in review.get(group, [])
                    for ref in criterion.get("evidence_refs", [])
                ]
                if (
                    item.get("verification_id") != review.get("verification_id")
                    or item.get("reviewer_id") != review.get("reviewer_id")
                    or item.get("reviewer_authentication") != review.get("reviewer_authentication")
                    or item.get("verified_findings") != expected_findings
                    or item.get("evidence_refs") != expected_evidence
                ):
                    raise PermissionError("Reported verification provenance no longer matches the source task.")
        return {"valid": True, "plan_id": plan_id, "sha256": digest, "task_count": len(report["tasks"])}
