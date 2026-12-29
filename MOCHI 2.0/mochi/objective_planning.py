"""Bridge an accepted persistent objective into a provenance-linked task plan."""
from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from typing import Any

from .task_planning import AgentTaskPlanner


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class ObjectivePlanCoordinator:
    """Create plans only from the subject agent's currently accepted objective."""

    def __init__(self, objective_access: Any, planner: AgentTaskPlanner) -> None:
        if getattr(objective_access, "_agent_id", None) != planner._workspace.agent_id:
            raise ValueError("Objective capability and task planner must share the same agent owner.")
        self.objective_access = objective_access
        self.planner = planner

    def create_plan(self, steps: list[str], *, rationale: str) -> dict[str, Any]:
        objective = self.objective_access.current()
        if not isinstance(objective, dict):
            raise PermissionError("The agent must accept an objective before a plan can be created.")
        statement = objective.get("objective")
        if not isinstance(statement, str) or not statement.strip():
            raise ValueError("The accepted objective record is invalid.")
        plan = self.planner.create_plan(statement, steps, rationale=rationale)
        plan["objective_provenance"] = {
            "agent_id": objective["agent_id"],
            "objective_version": objective["version"],
            "accepted_proposal_id": objective["accepted_proposal_id"],
            "objective_sha256": hashlib.sha256(statement.encode("utf-8")).hexdigest(),
            "linked_at": _now(),
        }
        return self.planner._save(plan)
