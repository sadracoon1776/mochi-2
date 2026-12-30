"""Shared validation for task-backed competency evidence."""
from __future__ import annotations

import json
import hashlib
from typing import Any


def task_scope_sha256(plan: dict[str, Any], step: dict[str, Any]) -> str:
    """Bind an execution to the task definition, not mutable progress state."""
    scope = {
        "schema": "task-scope-v1",
        "plan_id": plan.get("plan_id"),
        "plan_title": plan.get("title", ""),
        "plan_rationale": plan.get("rationale", ""),
        "step_id": step.get("step_id"),
        "title": step.get("title", ""),
        "details": step.get("details", ""),
        "revision_history": step.get("revision_history", []),
        "depends_on": sorted(step.get("depends_on", [])),
        "specialist_id": (step.get("assignment") or {}).get("specialist_id"),
    }
    canonical = json.dumps(scope, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def scope_matches(plan: dict[str, Any], step: dict[str, Any],
                  execution: dict[str, Any], review: dict[str, Any] | None = None) -> bool:
    """Legacy unbound records remain historical; revised work needs a new proof."""
    recorded = execution.get("task_scope_sha256")
    if recorded is None:
        return not step.get("revision_history") and (review is None or review.get("task_scope_sha256") is None)
    try:
        current = task_scope_sha256(plan, step)
        return recorded == current and (review is None or review.get("task_scope_sha256") == current)
    except (TypeError, ValueError, AttributeError):
        return False


def evidence_ref_matches(evidence: dict[str, Any], reference: dict[str, Any], *, require_capture_identity: bool = False) -> bool:
    """New reviews bind capture identity; old references retain earlier checks."""
    fields = ["sha256", "source_uri", "source_type", "captured_at"]
    if require_capture_identity and not reference.get("captured_by"):
        return False
    if "captured_by" in reference:
        fields.append("captured_by")
    return all(evidence.get(field) == reference.get(field) for field in fields)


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
    try:
        from .evidence_store import EvidenceStore
        from .reviewer_registry import ReviewerRegistry
        reviewer = ReviewerRegistry(workspace).require(
            review.get("reviewer_id"), review.get("reviewer_type"),
        )
        authentication = review.get("reviewer_authentication")
        if (
            reviewer.get("registered_at") != review.get("reviewer_registered_at")
            or reviewer.get("registered_by") != review.get("reviewer_registered_by")
            or not isinstance(authentication, dict)
            or authentication.get("subject_id") != review.get("reviewer_id")
            or not isinstance(authentication.get("auth_method"), str)
            or not authentication.get("auth_method", "").strip()
            or not isinstance(authentication.get("attestation_id"), str)
            or not authentication.get("attestation_id", "").strip()
            or (
                authentication.get("auth_method") == "ed25519_signed_operator_registry"
                and (
                    isinstance(authentication.get("registry_revision"), bool)
                    or not isinstance(authentication.get("registry_revision"), int)
                    or authentication.get("registry_revision") < 1
                    or not isinstance(authentication.get("reviewer_key_sha256"), str)
                    or len(authentication.get("reviewer_key_sha256")) != 64
                    or any(char not in "0123456789abcdef" for char in authentication["reviewer_key_sha256"])
                )
            )
        ):
            raise PermissionError("Review provenance does not contain a valid authenticated reviewer attestation.")
        evidence_store = EvidenceStore(workspace)
        for group in ("criteria", "claims"):
            items = review.get(group)
            if not isinstance(items, list) or not items:
                raise PermissionError("Verification is missing structured evidence.")
            for item in items:
                if not isinstance(item, dict):
                    raise PermissionError("Verification contains a malformed criterion or claim.")
                refs = item.get("evidence_refs")
                if not isinstance(refs, list) or not refs:
                    raise PermissionError("Verification is missing registered evidence references.")
                if group == "criteria" and item.get("status") not in {"verified", "not_applicable"}:
                    raise PermissionError("A passed review contains an unmet criterion.")
                if group == "claims" and item.get("classification") != "verified":
                    raise PermissionError("A passed review contains an unverified or contradicted claim.")
                if not isinstance(item.get("evidence"), str) or not item["evidence"].strip():
                    raise PermissionError("Verification evidence notes are missing.")
                for reference in refs:
                    if not isinstance(reference, dict):
                        raise PermissionError("Verification evidence reference is malformed.")
                    evidence = evidence_store.resolve(reference.get("evidence_id"))
                    if not evidence_ref_matches(evidence, reference, require_capture_identity=(
                        review.get("evidence_register") == "workspace-evidence-v2" or review.get("task_scope_sha256") is not None
                    )):
                        raise PermissionError("Verification evidence digest or source provenance no longer matches.")
    except (KeyError, TypeError, ValueError) as exc:
        raise PermissionError("Verification evidence could not be validated.") from exc
    execution_ids = step.get("model_execution_ids", [])
    if execution_ids:
        if review.get("execution_id") != execution_ids[-1]:
            raise PermissionError("Competency review does not cover the task's latest model execution.")
        try:
            history = json.loads(workspace.read_file("routing/executions.json")["content"])["executions"]
        except (KeyError, TypeError, ValueError) as exc:
            raise PermissionError("The reviewed model execution record is unavailable.") from exc
        execution = next(
            (item for item in history
             if item.get("execution_id") == execution_ids[-1]
             and item.get("plan_id") == plan_id
             and item.get("step_id") == step_id),
            None,
        )
        if not isinstance(execution, dict) or execution.get("status") != "succeeded":
            raise PermissionError("Competency requires a successful linked model execution.")
        if not scope_matches(plan, step, execution, review):
            raise PermissionError("Task scope changed since the reviewed execution; new evidence is required.")
        reviewer_id = review.get("reviewer_id")
        if not isinstance(reviewer_id, str) or reviewer_id.casefold() in {
            str(execution.get("model_id", "")).casefold(),
            str(execution.get("provider", "")).casefold(),
        }:
            raise PermissionError("Competency review identity must remain separate from the producing model/provider.")
        digest = hashlib.sha256(execution.get("response", "").encode("utf-8")).hexdigest()
        if review.get("model_output_sha256") != digest:
            raise PermissionError("The independent review does not match the exact model output.")
    elif step.get("revision_history") or review.get("task_scope_sha256") is not None:
        raise PermissionError("Revised or scope-bound work needs a matching execution before competency credit.")
    return plan, step
