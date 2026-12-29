"""Host-governed DAG coordination across isolated specialist workspaces.

The coordinator owns workflow metadata and dependencies only. Every task plan
remains in its assigned agent's private workspace; this module never copies
private memory, exposes workspace contents to another agent, invokes providers,
or grants capabilities.
"""
from __future__ import annotations

import json
import re
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable
from uuid import uuid4

from .core import atomic_json_write
from .task_planning import AgentTaskPlanner

MAX_WORKFLOWS = 100
MAX_TASKS = 50
MAX_TITLE = 200
MAX_DETAILS = 2_000
_ID = re.compile(r"^[a-zA-Z0-9_-]{1,64}$")
_LOCK = threading.RLock()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _text(value: Any, label: str, maximum: int) -> str:
    if not isinstance(value, str):
        raise TypeError(f"{label} must be text.")
    value = " ".join(value.split())
    if not value or len(value) > maximum:
        raise ValueError(f"{label} must contain 1–{maximum} characters.")
    return value


class CollectiveWorkflowCoordinator:
    """Coordinate cross-agent task dependencies without sharing private workspaces."""

    def __init__(
        self,
        path: Path,
        *,
        workspace_factory: Callable[[str], Any],
        agent_validator: Callable[[str], Any],
    ) -> None:
        if not callable(workspace_factory) or not callable(agent_validator):
            raise TypeError("Workspace factory and agent validator are required.")
        self.path = Path(path)
        self.workspace_factory = workspace_factory
        self.agent_validator = agent_validator

    def _load(self) -> dict[str, Any]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {"schema_version": 1, "workflows": []}
        except (OSError, TypeError, ValueError) as exc:
            raise ValueError("Collective workflow store is unreadable.") from exc
        if (
            not isinstance(data, dict) or data.get("schema_version") != 1
            or not isinstance(data.get("workflows"), list)
            or len(data["workflows"]) > MAX_WORKFLOWS
            or not all(isinstance(item, dict) for item in data["workflows"])
        ):
            raise ValueError("Collective workflow store has an invalid structure.")
        return data

    def _save(self, data: dict[str, Any]) -> None:
        atomic_json_write(self.path, data)

    @staticmethod
    def _validate_graph(tasks: list[dict[str, Any]]) -> None:
        by_id = {item["task_id"]: item for item in tasks}
        if len(by_id) != len(tasks):
            raise ValueError("Collective workflow task IDs must be unique.")
        for item in tasks:
            dependencies = item["depends_on"]
            if len(dependencies) != len(set(dependencies)):
                raise ValueError(f"Task {item['task_id']!r} has duplicate dependencies.")
            if item["task_id"] in dependencies:
                raise ValueError("A collective task cannot depend on itself.")
            missing = set(dependencies) - set(by_id)
            if missing:
                raise ValueError(f"Unknown collective task dependencies: {sorted(missing)}")
        visiting: set[str] = set()
        visited: set[str] = set()

        def visit(task_id: str) -> None:
            if task_id in visiting:
                raise ValueError("Collective workflow dependencies must be acyclic.")
            if task_id in visited:
                return
            visiting.add(task_id)
            for dependency in by_id[task_id]["depends_on"]:
                visit(dependency)
            visiting.remove(task_id)
            visited.add(task_id)

        for task_id in by_id:
            visit(task_id)

    def create_workflow(
        self,
        title: str,
        tasks: list[dict[str, Any]],
        *,
        operator_authorized: bool,
    ) -> dict[str, Any]:
        if operator_authorized is not True:
            raise PermissionError("Explicit operator authorization is required to create a collective workflow.")
        title = _text(title, "Workflow title", MAX_TITLE)
        if not isinstance(tasks, list) or not 1 <= len(tasks) <= MAX_TASKS:
            raise ValueError(f"A collective workflow requires 1–{MAX_TASKS} tasks.")
        clean: list[dict[str, Any]] = []
        for item in tasks:
            if not isinstance(item, dict):
                raise TypeError("Each collective task must be an object.")
            task_id = _text(item.get("task_id"), "Task ID", 64)
            if not _ID.fullmatch(task_id):
                raise ValueError("Task IDs may contain only letters, digits, underscores, and hyphens.")
            owner = _text(item.get("agent_id"), "Agent ID", 128)
            task_title = _text(item.get("title"), "Task title", MAX_TITLE)
            details = item.get("details", "")
            if not isinstance(details, str) or len(details) > MAX_DETAILS:
                raise ValueError(f"Task details must be text up to {MAX_DETAILS} characters.")
            details = " ".join(details.split())
            dependencies = item.get("depends_on", [])
            if (
                not isinstance(dependencies, list)
                or len(dependencies) > MAX_TASKS
                or any(not isinstance(value, str) or not _ID.fullmatch(value) for value in dependencies)
            ):
                raise ValueError("Task dependencies must be a list of valid task IDs.")
            clean.append({
                "task_id": task_id,
                "agent_id": owner,
                "title": task_title,
                "details": details,
                "depends_on": list(dependencies),
            })
        self._validate_graph(clean)

        # Validate every assignee before creating any private plan.
        for item in clean:
            self.agent_validator(item["agent_id"])

        workflow_id = uuid4().hex
        created_tasks = []
        for item in clean:
            planner = AgentTaskPlanner(self.workspace_factory(item["agent_id"]))
            plan = planner.create_plan(
                f"{title}: {item['title']}",
                [item["title"]],
                rationale=item["details"],
            )
            created_tasks.append({
                **item,
                "plan_id": plan["plan_id"],
                "step_id": plan["steps"][0]["step_id"],
                "status": "waiting_dependencies" if item["depends_on"] else "ready",
                "created_at": _now(),
                "started_at": None,
            })
        workflow = {
            "workflow_id": workflow_id,
            "title": title,
            "status": "active",
            "created_at": _now(),
            "tasks": created_tasks,
            "coordination_policy": "host_managed_dag_agent_private_workspaces",
            "private_workspace_sharing": False,
            "provider_invoked": False,
            "capabilities_granted": [],
        }
        with _LOCK:
            data = self._load()
            if len(data["workflows"]) >= MAX_WORKFLOWS:
                raise ValueError("Collective workflow store has reached its limit.")
            data["workflows"].append(workflow)
            self._save(data)
        return self._refresh(workflow)

    def _refresh(self, workflow: dict[str, Any]) -> dict[str, Any]:
        tasks = workflow["tasks"]
        observed: dict[str, str] = {}
        # Read every owner-scoped plan first; dependency order must not depend
        # on how the operator happened to submit the task list.
        for item in tasks:
            planner = AgentTaskPlanner(self.workspace_factory(item["agent_id"]))
            plan = planner.get_plan(item["plan_id"])
            step = next(
                (entry for entry in plan["steps"] if entry.get("step_id") == item["step_id"]),
                None,
            )
            if step is None:
                raise ValueError("Collective workflow task no longer exists in its owner's workspace.")
            status = step.get("status")
            if status not in {"pending", "in_progress", "blocked", "completed"}:
                raise ValueError("Collective workflow contains an unknown task state.")
            observed[item["task_id"]] = status
        by_id = {item["task_id"]: item for item in tasks}
        for item in tasks:
            status = observed[item["task_id"]]
            if status == "pending":
                dependencies = [observed[dep] for dep in item["depends_on"]]
                item["status"] = "ready" if all(value == "completed" for value in dependencies) else "waiting_dependencies"
            else:
                item["status"] = status
        all_complete = all(item["status"] == "completed" for item in tasks)
        has_runnable_work = any(item["status"] in {"ready", "in_progress"} for item in tasks)
        workflow["status"] = (
            "completed" if all_complete
            else "blocked" if not has_runnable_work and any(item["status"] == "blocked" for item in tasks)
            else "active"
        )
        return json.loads(json.dumps(workflow, ensure_ascii=False))

    def get_workflow(self, workflow_id: str) -> dict[str, Any]:
        if not isinstance(workflow_id, str) or not re.fullmatch(r"[0-9a-f]{32}", workflow_id):
            raise ValueError("Workflow ID is invalid.")
        workflow = next(
            (item for item in self._load()["workflows"] if item.get("workflow_id") == workflow_id),
            None,
        )
        if workflow is None:
            raise KeyError(workflow_id)
        return self._refresh(workflow)

    def list_workflows(self) -> list[dict[str, Any]]:
        return [self._refresh(item) for item in self._load()["workflows"]]

    def ready_tasks(self, workflow_id: str) -> list[dict[str, Any]]:
        workflow = self.get_workflow(workflow_id)
        return [
            json.loads(json.dumps(item, ensure_ascii=False))
            for item in workflow["tasks"] if item["status"] == "ready"
        ]

    def start_task(
        self,
        workflow_id: str,
        task_id: str,
        *,
        operator_authorized: bool,
    ) -> dict[str, Any]:
        if operator_authorized is not True:
            raise PermissionError("Explicit operator authorization is required to start a collective task.")
        workflow = self.get_workflow(workflow_id)
        if workflow["status"] != "active":
            raise PermissionError("Only active collective workflows can start tasks.")
        task = next((item for item in workflow["tasks"] if item["task_id"] == task_id), None)
        if task is None:
            raise KeyError(task_id)
        if task["status"] != "ready":
            raise PermissionError("Task dependencies must be completed before this task can start.")
        self.agent_validator(task["agent_id"])
        planner = AgentTaskPlanner(self.workspace_factory(task["agent_id"]))
        planner.start_task(task["plan_id"], task["step_id"])
        planner.set_plan_status(task["plan_id"], "active")
        with _LOCK:
            data = self._load()
            saved = next(
                (item for item in data["workflows"] if item.get("workflow_id") == workflow_id),
                None,
            )
            if saved is None:
                raise KeyError(workflow_id)
            saved_task = next(
                item for item in saved["tasks"] if item.get("task_id") == task_id
            )
            saved_task["started_at"] = _now()
            self._save(data)
        refreshed = self.get_workflow(workflow_id)
        return next(item for item in refreshed["tasks"] if item["task_id"] == task_id)
