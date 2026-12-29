"""Evidence-grounded agent evaluation and operator-reviewed circuit-breaker advice.

This module deliberately avoids a single opaque "trust score". It reports
verifiable outcomes, execution reliability, reviewer concentration and
evidence coverage. It never disables agents, changes routing, or grants trust.
"""
from __future__ import annotations

import json
from collections import Counter
from typing import Any

from .task_evidence import load_verified_task

MAX_PLANS = 200
MAX_EXECUTIONS = 200
VALID_EXECUTION_STATES = {"succeeded", "failed", "interrupted"}
MIN_VERIFIED_TASKS = 3


def _read_json(workspace: Any, path: str, default: Any) -> Any:
    try:
        raw = workspace.read_file(path)["content"]
    except KeyError:
        return default
    try:
        return json.loads(raw)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Evaluation source {path!r} is not valid JSON.") from exc


def _safe_id(value: Any, label: str) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > 128:
        raise ValueError(f"{label} must contain 1–128 characters.")
    return value.strip()


class AgentEvaluationEngine:
    """Assess one or more owner-scoped workspaces using independently reviewed tasks."""

    def evaluate_agent(self, agent_id: str, workspace: Any) -> dict[str, Any]:
        owner = _safe_id(agent_id, "Agent ID")
        if getattr(workspace, "agent_id", None) != owner:
            raise PermissionError("Evaluation workspace must belong to the requested agent.")

        files = workspace.list_files()
        plan_paths = [
            item["path"] for item in files
            if isinstance(item, dict)
            and isinstance(item.get("path"), str)
            and item["path"].startswith("plans/")
            and item["path"].endswith(".json")
        ]
        if len(plan_paths) > MAX_PLANS:
            raise ValueError("Agent plan history exceeds the evaluation limit.")

        verified_tasks: list[dict[str, Any]] = []
        completed_unverified = 0
        blocked_tasks = 0
        seen_task_ids: set[str] = set()
        for path in plan_paths:
            plan = _read_json(workspace, path, None)
            if not isinstance(plan, dict) or not isinstance(plan.get("steps"), list):
                raise ValueError(f"Malformed plan document: {path}")
            plan_id = plan.get("plan_id")
            if (
                not isinstance(plan_id, str) or len(plan_id) != 32
                or path != f"plans/{plan_id}.json"
            ):
                raise ValueError(f"Invalid or mismatched plan identity in {path}")
            for step in plan["steps"]:
                if not isinstance(step, dict):
                    raise ValueError(f"Malformed task in {path}")
                step_id = step.get("step_id")
                if not isinstance(step_id, str) or len(step_id) != 32:
                    raise ValueError(f"Invalid task identity in {path}")
                task_id = f"{plan_id}:{step_id}"
                if task_id in seen_task_ids:
                    raise ValueError("Duplicate task identity found across plan documents.")
                seen_task_ids.add(task_id)
                status = step.get("status")
                if status == "blocked":
                    blocked_tasks += 1
                if status != "completed":
                    continue
                try:
                    verified_plan, verified_step = load_verified_task(workspace, task_id)
                except (KeyError, TypeError, ValueError, PermissionError):
                    completed_unverified += 1
                    continue
                review = verified_step["result_verification"]
                verified_tasks.append({
                    "task_id": task_id,
                    "plan_id": verified_plan["plan_id"],
                    "reviewer_id": review["reviewer_id"],
                    "reviewer_type": review["reviewer_type"],
                    "claims": len(review["claims"]),
                    "criteria": len(review["criteria"]),
                    "evidence_refs": sum(
                        len(item.get("evidence_refs", []))
                        for group in ("claims", "criteria")
                        for item in review[group]
                    ),
                    "execution_id": review.get("execution_id"),
                })

        execution_data = _read_json(workspace, "routing/executions.json", {"executions": []})
        if (
            not isinstance(execution_data, dict)
            or not isinstance(execution_data.get("executions"), list)
            or len(execution_data["executions"]) > MAX_EXECUTIONS
            or not all(isinstance(item, dict) for item in execution_data["executions"])
        ):
            raise ValueError("Model execution history is malformed or exceeds its limit.")

        executions = execution_data["executions"]
        terminal = [item for item in executions if item.get("status") in VALID_EXECUTION_STATES]
        counts = Counter(item["status"] for item in terminal)
        reviewer_counts = Counter(item["reviewer_id"] for item in verified_tasks)
        total_verified = len(verified_tasks)
        total_claims = sum(item["claims"] for item in verified_tasks)
        total_criteria = sum(item["criteria"] for item in verified_tasks)
        total_evidence_refs = sum(item["evidence_refs"] for item in verified_tasks)
        execution_total = sum(counts.values())
        execution_success_rate = (
            round(counts["succeeded"] / execution_total, 4) if execution_total else None
        )
        reviewer_total = sum(reviewer_counts.values())
        reviewer_concentration = (
            round(max(reviewer_counts.values()) / reviewer_total, 4)
            if reviewer_total else None
        )

        return {
            "agent_id": owner,
            "evaluation_version": "mochi-agent-evaluation/1",
            "measurement_basis": "independently_verified_task_outcomes_and_recorded_execution_states",
            "verified_task_count": total_verified,
            "completed_unverified_count": completed_unverified,
            "blocked_task_count": blocked_tasks,
            "verified_claim_count": total_claims,
            "verified_criterion_count": total_criteria,
            "registered_evidence_reference_count": total_evidence_refs,
            "distinct_independent_reviewers": len(reviewer_counts),
            "reviewer_outcome_counts": dict(sorted(reviewer_counts.items())),
            "reviewer_concentration": reviewer_concentration,
            "provider_execution_counts": {
                "succeeded": counts["succeeded"],
                "failed": counts["failed"],
                "interrupted": counts["interrupted"],
                "terminal_total": execution_total,
            },
            "provider_execution_success_rate": execution_success_rate,
            "confidence": (
                "insufficient" if total_verified < MIN_VERIFIED_TASKS
                else "low" if total_verified < 10
                else "moderate" if total_verified < 25
                else "high"
            ),
            "assessment": (
                "insufficient_evidence" if total_verified < MIN_VERIFIED_TASKS
                else "evidence_available"
            ),
            "automatic_trust_change": False,
            "automatic_routing_change": False,
            "automatic_disable": False,
            "verified_tasks": verified_tasks[-50:],
        }

    def evaluate_collective(self, workspaces: dict[str, Any]) -> dict[str, Any]:
        """Return comparable owner-scoped assessments without pooling private content."""
        if (
            not isinstance(workspaces, dict) or not 1 <= len(workspaces) <= 100
            or any(not isinstance(agent_id, str) for agent_id in workspaces)
        ):
            raise ValueError("Collective evaluation requires 1–100 workspaces keyed by agent ID.")
        results = []
        for agent_id in sorted(workspaces):
            results.append(self.evaluate_agent(agent_id, workspaces[agent_id]))
        sufficient = [item for item in results if item["assessment"] == "evidence_available"]
        return {
            "evaluation_version": "mochi-collective-evaluation/1",
            "agent_count": len(results),
            "agents_with_sufficient_evidence": len(sufficient),
            "agents": results,
            "collective_status": (
                "insufficient_evidence" if not sufficient else "partial_evidence_available"
                if len(sufficient) < len(results) else "evidence_available"
            ),
            "cross_agent_collusion_assessment": "not_assessed",
            "reason": "Private workspaces are evaluated independently; this report does not infer collusion or correlated intent.",
            "automatic_trust_change": False,
            "automatic_routing_change": False,
            "automatic_disable": False,
        }

    def evaluate_correlated_failures(
        self,
        workspaces: dict[str, Any],
        *,
        window_seconds: int = 300,
        minimum_agents: int = 2,
    ) -> dict[str, Any]:
        """Detect temporally clustered, matching provider failures without inferring intent."""
        from datetime import datetime, timezone

        if (
            not isinstance(workspaces, dict) or not 2 <= len(workspaces) <= 100
            or any(not isinstance(agent_id, str) for agent_id in workspaces)
        ):
            raise ValueError("Correlated-failure analysis requires 2–100 owner-scoped workspaces.")
        if isinstance(window_seconds, bool) or not isinstance(window_seconds, int) or not 30 <= window_seconds <= 3600:
            raise ValueError("Failure correlation window must be 30–3600 seconds.")
        if isinstance(minimum_agents, bool) or not isinstance(minimum_agents, int) or not 2 <= minimum_agents <= 20:
            raise ValueError("Minimum agent count must be an integer from 2 to 20.")
        events = []
        for agent_id, workspace in workspaces.items():
            owner = _safe_id(agent_id, "Agent ID")
            if getattr(workspace, "agent_id", None) != owner:
                raise PermissionError("Failure-analysis workspace must belong to its requested agent.")
            data = _read_json(workspace, "routing/executions.json", {"executions": []})
            if (
                not isinstance(data, dict) or not isinstance(data.get("executions"), list)
                or len(data["executions"]) > MAX_EXECUTIONS
                or not all(isinstance(item, dict) for item in data["executions"])
            ):
                raise ValueError("Model execution history is malformed or exceeds its limit.")
            for record in data["executions"]:
                if record.get("status") != "failed":
                    continue
                timestamp = record.get("failed_at")
                if not isinstance(timestamp, str):
                    continue
                try:
                    parsed = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
                    if parsed.tzinfo is None:
                        raise ValueError("Failure timestamp must include a timezone.")
                    parsed = parsed.astimezone(timezone.utc)
                except ValueError as exc:
                    raise ValueError("Failure history contains an invalid timestamp.") from exc
                provider = record.get("provider")
                model_id = record.get("model_id")
                error_type = record.get("error_type")
                if not all(isinstance(value, str) and value.strip() for value in (provider, model_id, error_type)):
                    continue
                events.append({
                    "agent_id": owner,
                    "at": parsed,
                    "provider": provider[:128],
                    "model_id": model_id[:128],
                    "error_type": error_type[:128],
                })
        events.sort(key=lambda item: item["at"])
        clusters = []
        for index, first in enumerate(events):
            matching = [
                item for item in events[index:]
                if item["provider"] == first["provider"]
                and item["model_id"] == first["model_id"]
                and item["error_type"] == first["error_type"]
                and (item["at"] - first["at"]).total_seconds() <= window_seconds
            ]
            owners = sorted({item["agent_id"] for item in matching})
            if len(owners) < minimum_agents:
                continue
            # Emit one deterministic cluster per signature/time window.
            signature = (first["provider"], first["model_id"], first["error_type"], tuple(owners))
            if any(item["_signature"] == signature for item in clusters):
                continue
            clusters.append({
                "_signature": signature,
                "provider": first["provider"],
                "model_id": first["model_id"],
                "error_type": first["error_type"],
                "affected_agent_ids": owners,
                "affected_agent_count": len(owners),
                "first_failure_at": first["at"].isoformat(),
                "last_failure_at": max(item["at"] for item in matching).isoformat(),
                "window_seconds": window_seconds,
                "assessment": "possible_shared_provider_or_infrastructure_failure",
            })
        public_clusters = [{key: value for key, value in item.items() if key != "_signature"} for item in clusters]
        return {
            "evaluation_version": "mochi-correlated-failure-analysis/1",
            "agents_examined": len(workspaces),
            "failure_clusters": public_clusters,
            "cluster_count": len(public_clusters),
            "interpretation": "Temporal and provider-signature correlation only; not proof of common cause, collusion, or agent misconduct.",
            "automatic_trust_change": False,
            "automatic_disable": False,
            "automatic_routing_change": False,
        }

    def evaluate_collaboration_benchmark(
        self,
        benchmark_id: str,
        expected_criteria: list[str],
        workspaces: dict[str, Any],
        solo_task: dict[str, str],
        collaborative_tasks: list[dict[str, str]],
    ) -> dict[str, Any]:
        """Compare independently verified solo and multi-agent work on one rubric.

        Each task reference is resolved through load_verified_task, which checks
        the independent review, reviewer authentication, linked execution, and
        evidence provenance. Collaborative credit is the union of verified
        rubric criteria across distinct specialist workspaces; duplicate
        coverage does not inflate the score.
        """
        benchmark = _safe_id(benchmark_id, "Benchmark ID")
        if (
            not isinstance(expected_criteria, list)
            or not 1 <= len(expected_criteria) <= 50
        ):
            raise ValueError("A benchmark requires 1–50 explicit rubric criteria.")
        criteria = []
        for item in expected_criteria:
            if not isinstance(item, str):
                raise TypeError("Benchmark criteria must be text.")
            name = " ".join(item.split())
            if not name or len(name) > 300 or name in criteria:
                raise ValueError("Benchmark criteria must be unique and contain 1–300 characters.")
            criteria.append(name)
        expected = set(criteria)

        if (
            not isinstance(workspaces, dict) or not 3 <= len(workspaces) <= 100
            or any(not isinstance(agent_id, str) for agent_id in workspaces)
        ):
            raise ValueError("Benchmark evaluation requires 3–100 owner-scoped workspaces.")
        for agent_id, workspace in workspaces.items():
            owner = _safe_id(agent_id, "Workspace agent ID")
            if getattr(workspace, "agent_id", None) != owner:
                raise PermissionError("Benchmark workspace must belong to its registry identity.")

        def validate_task_ref(value: Any, label: str) -> tuple[str, str]:
            if (
                not isinstance(value, dict) or set(value) != {"agent_id", "task_id"}
            ):
                raise ValueError(f"{label} must contain exactly agent_id and task_id.")
            agent_id = _safe_id(value.get("agent_id"), f"{label} agent ID")
            task_id = value.get("task_id")
            if not isinstance(task_id, str) or len(task_id) != 65 or task_id[32:33] != ":":
                raise ValueError(f"{label} task ID must be a plan_id:step_id reference.")
            if agent_id not in workspaces:
                raise KeyError(f"{label} references an unknown workspace.")
            return agent_id, task_id

        solo_agent, solo_id = validate_task_ref(solo_task, "Solo baseline")
        if not isinstance(collaborative_tasks, list) or not 2 <= len(collaborative_tasks) <= 100:
            raise ValueError("A collaboration benchmark requires 2–100 specialist task references.")
        collaborative_refs = [
            validate_task_ref(item, "Collaborative task")
            for item in collaborative_tasks
        ]
        collaborative_agents = [item[0] for item in collaborative_refs]
        if (
            len(set(collaborative_agents)) != len(collaborative_agents)
            or solo_agent in set(collaborative_agents)
        ):
            raise ValueError("The solo baseline and each collaborative specialist must be distinct agents.")
        if len(set(collaborative_refs)) != len(collaborative_refs):
            raise ValueError("Collaborative task references must be unique.")

        def assess(agent_id: str, task_id: str) -> dict[str, Any]:
            try:
                _plan, step = load_verified_task(workspaces[agent_id], task_id)
            except (KeyError, PermissionError):
                return {
                    "agent_id": agent_id,
                    "task_id": task_id,
                    "verified": False,
                    "covered_criteria": [],
                    "evidence_reference_count": 0,
                    "reviewer_id": None,
                }
            review = step.get("result_verification")
            if not isinstance(review, dict) or review.get("status") != "passed":
                raise PermissionError("Verified task loader returned a task without a passed review.")
            reviewed_criteria = review.get("criteria")
            if not isinstance(reviewed_criteria, list):
                raise ValueError("Verified benchmark task has malformed rubric evidence.")
            covered = set()
            for item in reviewed_criteria:
                if not isinstance(item, dict) or item.get("criterion") not in expected:
                    raise ValueError("Verified task contains a criterion outside the benchmark rubric.")
                if item.get("status") == "verified":
                    covered.add(item["criterion"])
            evidence_count = sum(
                len(item.get("evidence_refs", []))
                for group in ("criteria", "claims")
                for item in review.get(group, [])
                if isinstance(item, dict)
            )
            return {
                "agent_id": agent_id,
                "task_id": task_id,
                "verified": True,
                "covered_criteria": sorted(covered),
                "evidence_reference_count": evidence_count,
                "reviewer_id": review.get("reviewer_id"),
            }

        solo = assess(solo_agent, solo_id)
        collaborative = [
            assess(agent_id, task_id) for agent_id, task_id in collaborative_refs
        ]
        solo_covered = set(solo["covered_criteria"])
        collective_covered = set().union(*(
            set(item["covered_criteria"]) for item in collaborative
        ))
        solo_score = len(solo_covered) / len(criteria)
        collective_score = len(collective_covered) / len(criteria)
        enough_evidence = solo["verified"] and sum(
            item["verified"] for item in collaborative
        ) >= 2
        if not enough_evidence:
            assessment = "insufficient_evidence"
        elif collective_score > solo_score:
            assessment = "collaboration_improved_rubric_coverage"
        elif collective_score < solo_score:
            assessment = "collaboration_reduced_rubric_coverage"
        else:
            assessment = "no_measurable_rubric_gain"

        return {
            "benchmark_version": "mochi-collaboration-benchmark/1",
            "benchmark_id": benchmark,
            "rubric_criterion_count": len(criteria),
            "solo_baseline": {
                **solo,
                "verified_criterion_count": len(solo_covered),
                "score": round(solo_score, 4),
            },
            "collaboration": {
                "agent_count": len(collaborative_agents),
                "verified_task_count": sum(item["verified"] for item in collaborative),
                "unverified_task_count": sum(not item["verified"] for item in collaborative),
                "verified_criterion_count": len(collective_covered),
                "evidence_reference_count": sum(item["evidence_reference_count"] for item in collaborative),
                "covered_criteria": sorted(collective_covered),
                "tasks": collaborative,
                "score": round(collective_score, 4),
            },
            "improvement_percentage_points": round((collective_score - solo_score) * 100, 2),
            "relative_improvement": (
                round((collective_score - solo_score) / solo_score, 4)
                if solo_score > 0 else None
            ),
            "criterion_comparison": [
                {
                    "criterion": item,
                    "solo_verified": item in solo_covered,
                    "collective_verified": item in collective_covered,
                }
                for item in criteria
            ],
            "assessment": assessment,
            "measurement_basis": "union_of_independently_verified_rubric_criteria_with_registered_evidence",
            "automatic_trust_change": False,
            "automatic_memory_write": False,
            "automatic_execution_authorization": False,
        }

    def circuit_breaker_advice(
        self, agent_id: str, workspace: Any, *, failure_threshold: int = 3,
    ) -> dict[str, Any]:
        """Suggest an operator review after a consecutive run of failed executions."""
        owner = _safe_id(agent_id, "Agent ID")
        if getattr(workspace, "agent_id", None) != owner:
            raise PermissionError("Circuit-breaker workspace must belong to the requested agent.")
        if isinstance(failure_threshold, bool) or not isinstance(failure_threshold, int) or not 2 <= failure_threshold <= 5:
            raise ValueError("Failure threshold must be an integer from 2 to 5.")
        data = _read_json(workspace, "routing/executions.json", {"executions": []})
        if (
            not isinstance(data, dict) or not isinstance(data.get("executions"), list)
            or len(data["executions"]) > MAX_EXECUTIONS
            or not all(isinstance(item, dict) for item in data["executions"])
        ):
            raise ValueError("Model execution history is malformed or exceeds its limit.")
        terminal = [
            item for item in data["executions"]
            if item.get("status") in VALID_EXECUTION_STATES
        ]
        tail = terminal[-failure_threshold:]
        triggered = (
            len(tail) == failure_threshold
            and all(item.get("status") == "failed" for item in tail)
        )
        return {
            "agent_id": owner,
            "status": "operator_review_recommended" if triggered else "no_trigger",
            "consecutive_failures": (
                len(tail) if triggered else
                sum(1 for item in reversed(terminal) if item.get("status") == "failed")
                if terminal and terminal[-1].get("status") == "failed" else 0
            ),
            "failure_threshold": failure_threshold,
            "basis": "most_recent_terminal_execution_records",
            "operator_review_required": triggered,
            "automatic_disable": False,
            "automatic_retry": False,
            "automatic_routing_change": False,
        }
