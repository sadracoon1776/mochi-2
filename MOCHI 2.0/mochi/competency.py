"""Evidence-based skill competency records.

Invoking a skill is not evidence of proficiency. Only an explicit, verified
outcome with a unique task reference contributes to measured competency.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

from .workspace import AgentWorkspace
from .task_evidence import load_verified_task

MAX_RECORDS_PER_SKILL = 500
MAX_SKILL_NAME = 100
MAX_EVIDENCE = 2000


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _clean_name(value: str) -> str:
    if not isinstance(value, str):
        raise TypeError("Skill name must be text.")
    value = " ".join(value.split())
    if not value or len(value) > MAX_SKILL_NAME:
        raise ValueError(f"Skill name must contain 1–{MAX_SKILL_NAME} characters.")
    return value


class SkillCompetencyTracker:
    """Track observed outcomes in an agent-private workspace document."""

    PATH = "competency/skills.json"

    def __init__(self, workspace: AgentWorkspace) -> None:
        self.workspace = workspace

    def _load(self) -> dict[str, Any]:
        try:
            raw = self.workspace.read_file(self.PATH)["content"]
        except KeyError:
            return {"skills": {}}
        try:
            data = json.loads(raw)
        except (TypeError, ValueError) as exc:
            raise ValueError("Competency record is invalid JSON.") from exc
        if not isinstance(data, dict) or not isinstance(data.get("skills"), dict):
            raise ValueError("Competency record has an invalid structure.")
        return data

    def record_outcome(
        self, skill_name: str, *, task_id: str, success: bool, evidence: str,
        verifier: str = "operator",
    ) -> dict[str, Any]:
        name = _clean_name(skill_name)
        if not isinstance(task_id, str) or not task_id.strip() or len(task_id) > 128:
            raise ValueError("A unique task ID of 1–128 characters is required.")
        if not isinstance(success, bool):
            raise TypeError("success must be a boolean verified outcome.")
        if not isinstance(evidence, str) or not evidence.strip() or len(evidence) > MAX_EVIDENCE:
            raise ValueError("Evidence must contain 1–2000 characters.")
        if not isinstance(verifier, str) or not verifier.strip() or len(verifier) > 128:
            raise ValueError("Verifier must contain 1–128 characters.")
        _, step = load_verified_task(self.workspace, task_id)
        review = step["result_verification"]
        data = self._load()
        key = name.casefold()
        record = data["skills"].setdefault(key, {"name": name, "outcomes": []})
        outcomes = record.get("outcomes")
        if not isinstance(outcomes, list):
            raise ValueError("Skill outcome history is invalid.")
        if any(item.get("task_id") == task_id for item in outcomes if isinstance(item, dict)):
            raise ValueError("This task outcome has already been recorded.")
        if len(outcomes) >= MAX_RECORDS_PER_SKILL:
            raise ValueError("Skill outcome history is full; archive it before adding more.")
        outcomes.append({
            "task_id": task_id,
            "success": success,
            "evidence": evidence.strip(),
            "verifier": verifier.strip(),
            "verification_id": review["verification_id"],
            "execution_id": review.get("execution_id"),
            "task_scope_sha256": review.get("task_scope_sha256"),
            "recorded_at": _now(),
        })
        record["outcomes"] = outcomes
        record["updated_at"] = _now()
        self.workspace.write_file(self.PATH, json.dumps(data, ensure_ascii=False, indent=2), overwrite=True)
        return self.assess(name)

    def assess(self, skill_name: str) -> dict[str, Any]:
        name = _clean_name(skill_name)
        record = self._load()["skills"].get(name.casefold())
        outcomes = record.get("outcomes", []) if record else []
        if not isinstance(outcomes, list) or len(outcomes) > MAX_RECORDS_PER_SKILL:
            raise ValueError("Skill outcome history is invalid.")
        valid = []
        seen = set()
        for item in outcomes:
            try:
                if not isinstance(item, dict) or type(item.get("success")) is not bool:
                    continue
                task_id = item.get("task_id")
                if task_id in seen:
                    continue
                _, step = load_verified_task(self.workspace, task_id)
                review = step["result_verification"]
                if any(item[field] != review.get(field) for field in
                       ("verification_id", "execution_id", "task_scope_sha256") if field in item):
                    continue
                seen.add(task_id)
                valid.append(item)
            except (KeyError, TypeError, ValueError, PermissionError, AttributeError):
                # Keep the historical trial, but don't credit an outcome
                # whose evidence or review can no longer be resolved.
                continue
        attempts = len(valid)
        successes = sum(1 for item in valid if item.get("success") is True)
        failures = attempts - successes
        rate = successes / attempts if attempts else None
        confidence = "insufficient" if attempts < 3 else ("medium" if attempts < 10 else "high")
        return {
            "skill": record.get("name", name) if record else name,
            "attempts": attempts,
            "successes": successes,
            "failures": failures,
            "success_rate": round(rate, 4) if rate is not None else None,
            "confidence": confidence,
            "evidence_based": attempts > 0,
            "outcomes": list(valid[-20:]),
            "historical_outcomes": len(outcomes),
            "excluded_unverified_outcomes": len(outcomes) - len(valid),
            "confidence_note": "Sample-size category, not a calibrated probability.",
            "updated_at": record.get("updated_at") if record else None,
        }

    def list_competencies(self) -> list[dict[str, Any]]:
        skills = self._load()["skills"]
        return [self.assess(record["name"]) for record in sorted(
            skills.values(), key=lambda item: item.get("name", "").casefold()
        )]
