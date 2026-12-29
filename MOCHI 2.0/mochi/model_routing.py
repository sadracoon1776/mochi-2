"""Advisory, evidence-transparent model routing for Group 3 task planning.

The host supplies the models it has actually configured. This policy never probes
providers, invents availability, invokes a model, grants tools, or changes approvals.
Routing decisions are persisted in the agent's private workspace for review.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from .workspace import AgentWorkspace

PATH = "routing/decisions.json"
MAX_MODELS = 50
MAX_DECISIONS = 200
MAX_TASK_CHARS = 1000
MAX_SKILLS = 50

COMPLEXITY = {"simple": 1, "moderate": 2, "complex": 3, "expert": 4}
RISK_FLOOR = {"low": 1, "medium": 2, "high": 3, "critical": 4}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _text(value: str, label: str, limit: int) -> str:
    if not isinstance(value, str):
        raise TypeError(f"{label} must be text.")
    value = " ".join(value.split())
    if not value or len(value) > limit:
        raise ValueError(f"{label} must contain 1–{limit} characters.")
    return value


def _models(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if not isinstance(records, list) or len(records) > MAX_MODELS:
        raise ValueError(f"Provide no more than {MAX_MODELS} configured model profiles.")
    clean: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in records:
        if not isinstance(item, dict):
            raise ValueError("Each model profile must be an object.")
        model_id = _text(item.get("model_id"), "Model ID", 100)
        provider = _text(item.get("provider"), "Provider", 100)
        model = _text(item.get("model"), "Model name", 200)
        tier = _text(item.get("tier"), "Model tier", 40).lower()
        capability = item.get("capability")
        enabled = item.get("enabled", True)
        if model_id in seen:
            raise ValueError("Model IDs must be unique.")
        if tier not in {"local", "standard", "advanced", "reasoning"}:
            raise ValueError("Model tier must be local, standard, advanced, or reasoning.")
        if not isinstance(capability, int) or isinstance(capability, bool) or not 1 <= capability <= 4:
            raise ValueError("Model capability must be an integer from 1 to 4.")
        if not isinstance(enabled, bool):
            raise TypeError("Model enabled status must be boolean.")
        seen.add(model_id)
        clean.append({
            "model_id": model_id, "provider": provider, "model": model,
            "tier": tier, "capability": capability, "enabled": enabled,
        })
    return clean


class ModelRoutingPolicy:
    """Recommend a configured model tier without invoking it or authorizing tools."""

    def __init__(
        self,
        workspace: AgentWorkspace,
        configured_models: list[dict[str, Any]],
        *,
        specialist_registry: Any = None,
    ) -> None:
        self.workspace = workspace
        self.models = _models(configured_models)
        self.specialist_registry = specialist_registry

    def _load(self) -> dict[str, Any]:
        try:
            raw = self.workspace.read_file(PATH)["content"]
        except KeyError:
            return {"decisions": []}
        try:
            data = json.loads(raw)
        except (TypeError, ValueError) as exc:
            raise ValueError("Model routing history is invalid JSON.") from exc
        if (
            not isinstance(data, dict)
            or not isinstance(data.get("decisions"), list)
            or len(data["decisions"]) > MAX_DECISIONS
            or not all(isinstance(x, dict) for x in data["decisions"])
        ):
            raise ValueError("Model routing history has an invalid structure.")
        return data

    def _save(self, data: dict[str, Any]) -> None:
        self.workspace.write_file(
            PATH, json.dumps(data, ensure_ascii=False, indent=2), overwrite=True,
        )

    def route(
        self,
        *,
        task_id: str,
        task_summary: str,
        complexity: str,
        risk: str,
        required_skills: list[str] | None = None,
        specialist_id: str | None = None,
    ) -> dict[str, Any]:
        """Persist a recommendation; a missing suitable model is an explicit outcome."""
        task_id = _text(task_id, "Task ID", 128)
        task_summary = _text(task_summary, "Task summary", MAX_TASK_CHARS)
        if complexity not in COMPLEXITY:
            raise ValueError("Complexity must be simple, moderate, complex, or expert.")
        if risk not in RISK_FLOOR:
            raise ValueError("Risk must be low, medium, high, or critical.")
        skills = required_skills if required_skills is not None else []
        if not isinstance(skills, list) or len(skills) > MAX_SKILLS:
            raise ValueError(f"Required skills must be a list of at most {MAX_SKILLS} items.")
        cleaned_skills = []
        seen_skills = set()
        for skill in skills:
            value = _text(skill, "Required skill", 100)
            if value.casefold() not in seen_skills:
                cleaned_skills.append(value)
                seen_skills.add(value.casefold())

        specialist_snapshot = None
        if specialist_id is not None:
            if self.specialist_registry is None:
                raise ValueError("A specialist registry is required to route with a specialist.")
            specialist = self.specialist_registry.get(_text(specialist_id, "Specialist ID", 128))
            if not specialist["enabled"]:
                raise PermissionError("Disabled specialists cannot be used for routing context.")
            declared = {item.casefold() for item in specialist["skills"]}
            missing = [skill for skill in cleaned_skills if skill.casefold() not in declared]
            if missing:
                raise ValueError("Specialist lacks required declared skills: " + ", ".join(missing))
            specialist_snapshot = {
                "specialist_id": specialist["specialist_id"],
                "name": specialist["name"],
                "role": specialist["role"],
                "declared_skills": list(specialist["skills"]),
            }

        floor = max(COMPLEXITY[complexity], RISK_FLOOR[risk])
        candidates = [
            item for item in self.models
            if item["enabled"] and item["capability"] >= floor
        ]
        candidates.sort(key=lambda item: (item["capability"], item["model_id"]))
        selected = candidates[0] if candidates else None
        if selected:
            rationale = (
                f"Required capability {floor}/4 from complexity '{complexity}' "
                f"and risk '{risk}'; selected the least-capable enabled configured "
                f"profile that meets the floor."
            )
            status = "recommended"
        elif not any(item["enabled"] for item in self.models):
            rationale = "No enabled model profiles are configured; no model was selected."
            status = "no_model_configured"
        else:
            rationale = (
                f"No enabled configured model meets the required capability {floor}/4; "
                "human review or a model configuration change is required."
            )
            status = "no_suitable_model"

        decision = {
            "decision_id": uuid4().hex,
            "task_id": task_id,
            "task_summary": task_summary,
            "complexity": complexity,
            "risk": risk,
            "required_capability": floor,
            "required_skills": cleaned_skills,
            "specialist_context": specialist_snapshot,
            "status": status,
            "selected_model": dict(selected) if selected else None,
            "rationale": rationale,
            "tool_authorization_changed": False,
            "approval_state_changed": False,
            "created_at": _now(),
        }
        data = self._load()
        data["decisions"].append(decision)
        data["decisions"] = data["decisions"][-MAX_DECISIONS:]
        self._save(data)
        return json.loads(json.dumps(decision, ensure_ascii=False))

    def override(
        self,
        decision_id: str,
        model_id: str,
        *,
        reason: str,
        operator_authorized: bool,
    ) -> dict[str, Any]:
        """Record a human model choice from configured enabled profiles only."""
        if operator_authorized is not True:
            raise PermissionError("Explicit operator authorization is required for a routing override.")
        reason = _text(reason, "Override reason", 1000)
        model_id = _text(model_id, "Model ID", 100)
        data = self._load()
        decision = next(
            (item for item in data["decisions"] if item.get("decision_id") == decision_id),
            None,
        )
        if decision is None:
            raise KeyError(decision_id)
        chosen = next(
            (item for item in self.models if item["model_id"] == model_id and item["enabled"]),
            None,
        )
        if chosen is None:
            raise ValueError("Override must select an enabled configured model profile.")
        previous = decision.get("selected_model")
        override_record = {
            "previous_model": previous,
            "selected_model": dict(chosen),
            "reason": reason,
            "authorized_by": "operator",
            "recorded_at": _now(),
        }
        history = decision.setdefault("override_history", [])
        history.append(override_record)
        decision["override_history"] = history[-20:]
        decision["selected_model"] = dict(chosen)
        decision["status"] = "operator_override"
        decision["rationale"] = "Operator-selected configured model. " + reason
        # An override changes only the advisory model choice, never action authority.
        decision["tool_authorization_changed"] = False
        decision["approval_state_changed"] = False
        self._save(data)
        return json.loads(json.dumps(decision, ensure_ascii=False))

    def list_decisions(self, *, task_id: str | None = None) -> list[dict[str, Any]]:
        records = self._load()["decisions"]
        if task_id is not None:
            task_id = _text(task_id, "Task ID", 128)
            records = [item for item in records if item.get("task_id") == task_id]
        return json.loads(json.dumps(records, ensure_ascii=False))
