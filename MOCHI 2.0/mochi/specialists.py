"""Human-governed specialist profiles and evidence-aware task assignment.

Profiles describe capabilities; they grant no tools, permissions, or execution
authority. Recommendations are advisory. Assignments require explicit operator
authorization and are stored with the task for provenance.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from .task_planning import AgentTaskPlanner
from .workspace import AgentWorkspace
from .task_evidence import load_verified_task

PATH = "specialists/registry.json"
MAX_SPECIALISTS = 50
MAX_SKILLS = 50
MAX_OUTCOMES_PER_SKILL = 500


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _clean_text(value: str, label: str, maximum: int) -> str:
    if not isinstance(value, str):
        raise TypeError(f"{label} must be text.")
    value = " ".join(value.split())
    if not value or len(value) > maximum:
        raise ValueError(f"{label} must contain 1–{maximum} characters.")
    return value


def _clean_skills(skills: list[str]) -> list[str]:
    if not isinstance(skills, list) or not 1 <= len(skills) <= MAX_SKILLS:
        raise ValueError(f"Provide 1–{MAX_SKILLS} skills.")
    cleaned = []
    seen = set()
    for item in skills:
        skill = _clean_text(item, "Skill", 100)
        key = skill.casefold()
        if key not in seen:
            cleaned.append(skill)
            seen.add(key)
    return cleaned


class SpecialistRegistry:
    """Persist specialist profiles and verified, specialist-specific outcomes."""

    def __init__(self, workspace: AgentWorkspace) -> None:
        self.workspace = workspace

    def _load(self) -> dict[str, Any]:
        try:
            raw = self.workspace.read_file(PATH)["content"]
        except KeyError:
            return {"specialists": []}
        try:
            data = json.loads(raw)
        except (TypeError, ValueError) as exc:
            raise ValueError("Specialist registry is invalid JSON.") from exc
        records = data.get("specialists") if isinstance(data, dict) else None
        if not isinstance(records, list) or len(records) > MAX_SPECIALISTS:
            raise ValueError("Specialist registry has an invalid structure.")
        seen = set()
        for item in records:
            if not isinstance(item, dict):
                raise ValueError("Specialist profile must be an object.")
            sid = item.get("specialist_id")
            if not isinstance(sid, str) or not sid or sid in seen:
                raise ValueError("Specialist IDs must be unique non-empty strings.")
            if not isinstance(item.get("name"), str) or not item["name"].strip():
                raise ValueError("Specialist name is invalid.")
            if not isinstance(item.get("role"), str) or not item["role"].strip():
                raise ValueError("Specialist role is invalid.")
            _clean_skills(item.get("skills"))
            if not isinstance(item.get("enabled"), bool) or not isinstance(item.get("outcomes"), dict):
                raise ValueError("Specialist status or competency records are invalid.")
            seen.add(sid)
        return data

    def _save(self, data: dict[str, Any]) -> None:
        self.workspace.write_file(PATH, json.dumps(data, ensure_ascii=False, indent=2), overwrite=True)

    def create(
        self, name: str, role: str, skills: list[str], *,
        operator_authorized: bool,
    ) -> dict[str, Any]:
        if operator_authorized is not True:
            raise PermissionError("Operator authorization is required to create a specialist profile.")
        name = _clean_text(name, "Specialist name", 100)
        role = _clean_text(role, "Specialist role", 200)
        skills = _clean_skills(skills)
        data = self._load()
        if len(data["specialists"]) >= MAX_SPECIALISTS:
            raise ValueError(f"Registry is limited to {MAX_SPECIALISTS} specialist profiles.")
        if any(item["name"].casefold() == name.casefold() for item in data["specialists"]):
            raise ValueError("A specialist with this name already exists.")
        timestamp = _now()
        item = {
            "specialist_id": uuid4().hex,
            "name": name,
            "role": role,
            "skills": skills,
            "enabled": True,
            "outcomes": {},
            "created_at": timestamp,
            "updated_at": timestamp,
        }
        data["specialists"].append(item)
        self._save(data)
        return json.loads(json.dumps(item))

    def list_profiles(self, *, include_disabled: bool = False) -> list[dict[str, Any]]:
        if not isinstance(include_disabled, bool):
            raise TypeError("include_disabled must be a boolean.")
        records = self._load()["specialists"]
        return [
            json.loads(json.dumps(item))
            for item in records
            if include_disabled or item["enabled"]
        ]

    def get(self, specialist_id: str) -> dict[str, Any]:
        for item in self._load()["specialists"]:
            if item["specialist_id"] == specialist_id:
                return json.loads(json.dumps(item))
        raise KeyError(specialist_id)

    def set_enabled(
        self, specialist_id: str, enabled: bool, *, operator_authorized: bool,
    ) -> dict[str, Any]:
        if operator_authorized is not True:
            raise PermissionError("Operator authorization is required to change specialist availability.")
        if not isinstance(enabled, bool):
            raise TypeError("enabled must be a boolean.")
        data = self._load()
        item = next((x for x in data["specialists"] if x["specialist_id"] == specialist_id), None)
        if item is None:
            raise KeyError(specialist_id)
        item["enabled"] = enabled
        item["updated_at"] = _now()
        self._save(data)
        return json.loads(json.dumps(item))

    def record_outcome(
        self, specialist_id: str, skill: str, *, task_id: str, success: bool,
        evidence: str, verifier: str, operator_authorized: bool,
    ) -> dict[str, Any]:
        if operator_authorized is not True:
            raise PermissionError("Operator authorization is required to record verified competency.")
        skill = _clean_text(skill, "Skill", 100)
        task_id = _clean_text(task_id, "Task ID", 128)
        load_verified_task(self.workspace, task_id)
        evidence = _clean_text(evidence, "Evidence", 2000)
        verifier = _clean_text(verifier, "Verifier", 128)
        if not isinstance(success, bool):
            raise TypeError("success must be a verified boolean outcome.")
        data = self._load()
        item = next((x for x in data["specialists"] if x["specialist_id"] == specialist_id), None)
        if item is None:
            raise KeyError(specialist_id)
        if skill.casefold() not in {x.casefold() for x in item["skills"]}:
            raise ValueError("Competency can only be recorded for a declared specialist skill.")
        history = item["outcomes"].setdefault(skill.casefold(), [])
        if not isinstance(history, list):
            raise ValueError("Specialist competency history is invalid.")
        if any(x.get("task_id") == task_id for x in history if isinstance(x, dict)):
            raise ValueError("This specialist task outcome has already been recorded.")
        if len(history) >= MAX_OUTCOMES_PER_SKILL:
            raise ValueError("Specialist competency history is full.")
        history.append({
            "task_id": task_id, "success": success, "evidence": evidence,
            "verifier": verifier, "recorded_at": _now(),
        })
        item["updated_at"] = _now()
        self._save(data)
        return self.assess(specialist_id, skill)

    def assess(self, specialist_id: str, skill: str) -> dict[str, Any]:
        skill = _clean_text(skill, "Skill", 100)
        item = self.get(specialist_id)
        if skill.casefold() not in {x.casefold() for x in item["skills"]}:
            raise ValueError("Skill is not declared by this specialist.")
        outcomes = item["outcomes"].get(skill.casefold(), [])
        attempts = len(outcomes)
        successes = sum(1 for x in outcomes if x.get("success") is True)
        return {
            "specialist_id": specialist_id,
            "skill": skill,
            "attempts": attempts,
            "successes": successes,
            "failures": attempts - successes,
            "success_rate": round(successes / attempts, 4) if attempts else None,
            "confidence": "insufficient" if attempts < 3 else ("medium" if attempts < 10 else "high"),
            "evidence": list(outcomes[-10:]),
        }

    def recommend(self, required_skills: list[str]) -> list[dict[str, Any]]:
        """Rank enabled specialists; competency is evidence-weighted, not inferred from titles."""
        required = _clean_skills(required_skills)
        ranked = []
        for profile in self.list_profiles():
            declared = {skill.casefold() for skill in profile["skills"]}
            covered = [skill for skill in required if skill.casefold() in declared]
            coverage = len(covered) / len(required)
            if not covered:
                continue
            assessments = [self.assess(profile["specialist_id"], skill) for skill in covered]
            measured = [a for a in assessments if a["attempts"]]
            # Unknown competence contributes a neutral prior, but is labelled as unverified.
            reliability = (
                sum(a["success_rate"] for a in measured) / len(measured)
                if measured else 0.5
            )
            confidence = (
                sum(min(a["attempts"] / 10, 1.0) for a in assessments) / len(assessments)
            )
            score = round(100 * (0.60 * coverage + 0.30 * reliability + 0.10 * confidence), 2)
            ranked.append({
                "specialist_id": profile["specialist_id"],
                "name": profile["name"],
                "role": profile["role"],
                "score": score,
                "coverage": round(coverage, 4),
                "covered_skills": covered,
                "missing_skills": [s for s in required if s.casefold() not in declared],
                "competency": assessments,
                "fully_qualified": coverage == 1.0,
                "unverified_skills": [a["skill"] for a in assessments if not a["attempts"]],
            })
        return sorted(ranked, key=lambda x: (-x["score"], -x["coverage"], x["name"].casefold()))

    def assign_task(
        self, planner: AgentTaskPlanner, plan_id: str, step_id: str,
        specialist_id: str, required_skills: list[str], *,
        operator_authorized: bool,
    ) -> dict[str, Any]:
        """Record a human-approved assignment; does not start or authorize the task."""
        if operator_authorized is not True:
            raise PermissionError("Explicit operator authorization is required to assign a task.")
        required = _clean_skills(required_skills)
        plan = planner._load(plan_id)
        if plan.get("status") not in {"draft", "active"}:
            raise PermissionError("Tasks in paused or completed plans cannot be assigned.")
        step = next((x for x in plan["steps"] if x.get("step_id") == step_id), None)
        if step is None:
            raise KeyError(step_id)
        if step.get("status", "pending") != "pending":
            raise PermissionError("Only pending tasks can be assigned or reassigned.")
        profile = self.get(specialist_id)
        if not profile["enabled"]:
            raise PermissionError("Disabled specialists cannot receive assignments.")
        declared = {s.casefold() for s in profile["skills"]}
        missing = [s for s in required if s.casefold() not in declared]
        if missing:
            raise ValueError("Specialist does not declare required skills: " + ", ".join(missing))
        recommendation = next(
            (r for r in self.recommend(required) if r["specialist_id"] == specialist_id),
            None,
        )
        if recommendation is None or not recommendation["fully_qualified"]:
            raise ValueError("Specialist is not qualified for all required skills.")
        assignment = {
            "specialist_id": specialist_id,
            "specialist_name": profile["name"],
            "required_skills": required,
            "recommendation_score": recommendation["score"],
            "competency_snapshot": recommendation["competency"],
            "assigned_by": "operator",
            "assigned_at": _now(),
        }
        history = step.setdefault("assignment_history", [])
        if not isinstance(history, list):
            raise ValueError("Task assignment history is invalid.")
        history.append(assignment)
        step["assignment_history"] = history[-20:]
        step["assignment"] = assignment
        plan["updated_at"] = _now()
        planner._save(plan)
        return {"plan_id": plan_id, "task_id": step_id, "assignment": assignment}
