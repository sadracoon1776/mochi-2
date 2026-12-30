"""Independent review of model-produced task results.

Provider output is never evidence by itself. A reviewer records explicit claims,
criteria, classifications and evidence before a model-backed task may complete
or contribute to competency measurements.
"""
from __future__ import annotations

import json
import hashlib
from datetime import datetime, timezone
from typing import Any, Callable
from uuid import uuid4

from .competency import SkillCompetencyTracker
from .orchestration import DAGTaskOrchestrator
from .task_planning import AgentTaskPlanner
from .task_evidence import load_verified_task, scope_matches, evidence_ref_matches
from .evidence_store import EvidenceStore
from .reviewer_registry import ReviewerRegistry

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


class TaskResultVerifier:
    """Record independent result reviews and gate model-backed task completion."""

    def __init__(
        self,
        planner: AgentTaskPlanner,
        *,
        reviewer_authenticator: Callable[[str, str], dict[str, Any]] | None = None,
    ) -> None:
        self.planner = planner
        self.reviewer_authenticator = reviewer_authenticator

    def _resolve_evidence(self, references: Any) -> list[dict[str, str]]:
        if not isinstance(references, list) or not 1 <= len(references) <= 10:
            raise ValueError("Each criterion and claim requires 1–10 registered evidence references.")
        store = EvidenceStore(self.planner._workspace)
        resolved = []
        seen = set()
        for evidence_id in references:
            record = store.resolve(evidence_id)
            if evidence_id in seen:
                raise ValueError("Duplicate evidence references are not permitted.")
            seen.add(evidence_id)
            resolved.append({
                "evidence_id": record["evidence_id"],
                "sha256": record["sha256"],
                "source_uri": record["source_uri"],
                "source_type": record["source_type"],
                "captured_at": record["captured_at"],
                "captured_by": record["captured_by"],
            })
        return resolved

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
        reviewer_record = ReviewerRegistry(self.planner._workspace).require(reviewer_id, reviewer_type)
        if not callable(self.reviewer_authenticator):
            raise PermissionError("A host-authenticated reviewer identity provider is required.")
        authentication = self.reviewer_authenticator(reviewer_id, reviewer_type)
        if (
            not isinstance(authentication, dict)
            or authentication.get("authenticated") is not True
            or authentication.get("subject_id") != reviewer_id
            or not isinstance(authentication.get("auth_method"), str)
            or not authentication["auth_method"].strip()
            or not isinstance(authentication.get("attestation_id"), str)
            or not authentication["attestation_id"].strip()
        ):
            raise PermissionError("The host could not authenticate the independent reviewer identity.")
        if not isinstance(criteria, list) or not 1 <= len(criteria) <= MAX_CRITERIA:
            raise ValueError(f"Provide 1–{MAX_CRITERIA} verification criteria.")
        if not isinstance(claims, list) or not 1 <= len(claims) <= MAX_CLAIMS:
            raise ValueError(f"Provide 1–{MAX_CLAIMS} claim classifications.")

        plan = self.planner._load(plan_id)
        if plan.get("status") != "active":
            raise PermissionError("Only active plans can receive task result reviews.")
        step = next((item for item in plan["steps"] if item.get("step_id") == step_id), None)
        if step is None:
            raise KeyError(step_id)
        if step.get("status") != "in_progress":
            raise PermissionError("Only an in-progress task can be reviewed.")
        if DAGTaskOrchestrator.dependency_controlled(plan):
            DAGTaskOrchestrator.schedule(plan)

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
        if not step.get("model_execution_ids") or execution_id != step["model_execution_ids"][-1]:
            raise PermissionError("Review must reference the latest linked execution for this task.")
        if not scope_matches(plan, step, execution):
            raise PermissionError("Task scope changed since execution; new evidence is required.")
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
            evidence_refs = self._resolve_evidence(item.get("evidence_refs"))
            clean_criteria.append({
                "criterion": name, "status": status, "evidence": evidence,
                "evidence_refs": evidence_refs,
            })

        clean_claims = []
        for item in claims:
            if not isinstance(item, dict):
                raise TypeError("Each claim must be an object.")
            statement = _clean(item.get("claim"), "Model claim", 500)
            classification = item.get("classification")
            if classification not in {"verified", "unverified", "contradicted"}:
                raise ValueError("Claim classification must be verified, unverified, or contradicted.")
            evidence = _clean(item.get("evidence"), "Claim evidence", 1000)
            evidence_refs = self._resolve_evidence(item.get("evidence_refs"))
            clean_claims.append({
                "claim": statement,
                "classification": classification,
                "evidence": evidence,
                "evidence_refs": evidence_refs,
            })

        passed = (
            all(item["status"] in {"verified", "not_applicable"} for item in clean_criteria)
            and all(item["classification"] == "verified" for item in clean_claims)
        )
        references = [ref for item in clean_criteria + clean_claims for ref in item["evidence_refs"]]
        review = {
            "verification_id": uuid4().hex,
            "task_scope_sha256": execution.get("task_scope_sha256"),
            "evidence_summary": {
                "unique_snapshot_ids": len({ref["evidence_id"] for ref in references}),
                "unique_content_digests": len({ref["sha256"] for ref in references}),
                "distinct_source_uris": len({ref["source_uri"] for ref in references}),
                "note": "Counts describe recorded references, not independent factual corroboration.",
            },
            "evidence_register": "workspace-evidence-v2",
            "execution_id": execution_id,
            "model_output_sha256": hashlib.sha256(execution["response"].encode("utf-8")).hexdigest(),
            "reviewer_id": reviewer_id,
            "reviewer_type": reviewer_type,
            "reviewer_registered_at": reviewer_record["registered_at"],
            "reviewer_registered_by": reviewer_record["registered_by"],
            "reviewer_authentication": {
                "subject_id": authentication["subject_id"],
                "auth_method": authentication["auth_method"].strip()[:128],
                "attestation_id": authentication["attestation_id"].strip()[:256],
                "registry_revision": authentication.get("registry_revision"),
                "reviewer_key_sha256": authentication.get("reviewer_key_sha256"),
                "authenticated_at": _now(),
            },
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

    def _review_evidence_is_valid(self, review: dict[str, Any], *, allow_unverified=False) -> bool:
        """Validate registered evidence even for a failed review, for recovery only.

        Completion callers retain the default strict all-criteria-passed check.
        """
        try:
            store = EvidenceStore(self.planner._workspace)
            for group in ("criteria", "claims"):
                items = review.get(group)
                if not isinstance(items, list) or not items:
                    return False
                for item in items:
                    if not isinstance(item, dict):
                        return False
                    refs = item.get("evidence_refs")
                    if not isinstance(refs, list) or not refs:
                        return False
                    if group == "criteria" and item.get("status") not in (
                            {"verified","not_applicable","not_verified"} if allow_unverified else {"verified","not_applicable"}):
                        return False
                    if group == "claims" and item.get("classification") not in (
                            {"verified","unverified","contradicted"} if allow_unverified else {"verified"}):
                        return False
                    if not isinstance(item.get("evidence"), str) or not item["evidence"].strip():
                        return False
                    for ref in refs:
                        if not isinstance(ref, dict):
                            return False
                        record = store.resolve(ref.get("evidence_id"))
                        if not evidence_ref_matches(record, ref, require_capture_identity=(
                            review.get("evidence_register") == "workspace-evidence-v2" or review.get("task_scope_sha256") is not None
                        )):
                            return False
            return True
        except (KeyError, TypeError, ValueError, PermissionError):
            return False

    def _review_execution_is_valid(self, plan_id: str, step_id: str, review: dict[str, Any]) -> bool:
        try:
            executions = json.loads(
                self.planner._workspace.read_file(EXECUTIONS_PATH)["content"]
            )["executions"]
            execution = next(
                (item for item in executions
                 if item.get("execution_id") == review.get("execution_id")
                 and item.get("plan_id") == plan_id
                 and item.get("step_id") == step_id),
                None,
            )
            if not isinstance(execution, dict) or execution.get("status") != "succeeded":
                return False
            plan = self.planner._load(plan_id)
            step = next((item for item in plan["steps"] if item.get("step_id") == step_id), None)
            if not isinstance(step, dict) or not scope_matches(plan, step, execution, review):
                return False
            reviewer_id = review.get("reviewer_id")
            if not isinstance(reviewer_id, str) or reviewer_id.casefold() in {
                str(execution.get("model_id", "")).casefold(),
                str(execution.get("provider", "")).casefold(),
            }:
                return False
            response = execution.get("response")
            if not isinstance(response, str):
                return False
            digest = hashlib.sha256(response.encode("utf-8")).hexdigest()
            return digest == review.get("model_output_sha256")
        except (KeyError, TypeError, ValueError):
            return False

    def _reviewer_is_valid(self, review: dict[str, Any]) -> bool:
        try:
            record = ReviewerRegistry(self.planner._workspace).require(
                review.get("reviewer_id"), review.get("reviewer_type"),
            )
            authentication = review.get("reviewer_authentication")
            return (
                record.get("registered_at") == review.get("reviewer_registered_at")
                and record.get("registered_by") == review.get("reviewer_registered_by")
                and isinstance(authentication, dict)
                and authentication.get("subject_id") == review.get("reviewer_id")
                and isinstance(authentication.get("auth_method"), str)
                and bool(authentication.get("auth_method").strip())
                and isinstance(authentication.get("attestation_id"), str)
                and bool(authentication.get("attestation_id").strip())
                and (
                    authentication.get("auth_method") != "ed25519_signed_operator_registry"
                    or (
                        isinstance(authentication.get("registry_revision"), int)
                        and not isinstance(authentication.get("registry_revision"), bool)
                        and isinstance(authentication.get("reviewer_key_sha256"), str)
                        and len(authentication.get("reviewer_key_sha256")) == 64
                        and all(char in "0123456789abcdef" for char in authentication["reviewer_key_sha256"])
                    )
                )
            )
        except (KeyError, TypeError, ValueError, PermissionError, AttributeError):
            return False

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
            or review.get("independent_review") is not True
            or not execution_ids
            or review.get("execution_id") != execution_ids[-1]
            or not self._review_evidence_is_valid(review)
            or not self._reviewer_is_valid(review)
            or not self._review_execution_is_valid(plan_id, step_id, review)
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
        load_verified_task(self.planner._workspace, f"{plan_id}:{step_id}")
        return SkillCompetencyTracker(self.planner._workspace).record_outcome(
            skill_name,
            task_id=f"{plan_id}:{step_id}",
            success=success,
            evidence=evidence,
            verifier="task-result-verification",
        )
