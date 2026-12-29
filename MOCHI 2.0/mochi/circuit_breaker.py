"""Owner-scoped execution circuit breaker with explicit operator reset.

The breaker only gates provider execution for one agent workspace. It does not
disable an agent, revoke identity, change model routing, or grant another agent
access. A reset is a host/operator action and is recorded durably.
"""
from __future__ import annotations

import json
import threading
from datetime import datetime, timezone
from typing import Any

PATH = "routing/circuit_breaker.json"
_LOCK = threading.RLock()
TERMINAL = {"succeeded", "failed", "interrupted"}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class ExecutionCircuitBreaker:
    def __init__(self, workspace: Any, *, failure_threshold: int = 3) -> None:
        if (
            isinstance(failure_threshold, bool)
            or not isinstance(failure_threshold, int)
            or not 2 <= failure_threshold <= 5
        ):
            raise ValueError("Circuit-breaker threshold must be an integer from 2 to 5.")
        self.workspace = workspace
        self.failure_threshold = failure_threshold

    def _load(self) -> dict[str, Any]:
        try:
            data = json.loads(self.workspace.read_file(PATH)["content"])
        except KeyError:
            return {"schema_version": 1, "reset_at": None, "reviews": []}
        except (TypeError, ValueError) as exc:
            raise ValueError("Circuit-breaker state is invalid JSON.") from exc
        if (
            not isinstance(data, dict) or data.get("schema_version") != 1
            or not isinstance(data.get("reviews"), list)
            or len(data["reviews"]) > 100
        ):
            raise ValueError("Circuit-breaker state has an invalid structure.")
        reset_at = data.get("reset_at")
        if reset_at is not None and not isinstance(reset_at, str):
            raise ValueError("Circuit-breaker reset timestamp is invalid.")
        return data

    def _save(self, data: dict[str, Any]) -> None:
        self.workspace.write_file(
            PATH, json.dumps(data, ensure_ascii=False, indent=2), overwrite=True,
        )

    def inspect(self, executions: list[dict[str, Any]]) -> dict[str, Any]:
        if not isinstance(executions, list) or not all(isinstance(item, dict) for item in executions):
            raise ValueError("Execution history is malformed.")
        state = self._load()
        reset_at = state.get("reset_at")
        terminal = []
        for record in executions:
            status = record.get("status")
            if status not in TERMINAL:
                continue
            stamp = record.get({
                "succeeded": "completed_at",
                "failed": "failed_at",
                "interrupted": "interrupted_at",
            }[status])
            if not isinstance(stamp, str):
                continue
            if reset_at is not None and stamp <= reset_at:
                continue
            terminal.append(record)
        trailing = 0
        for record in reversed(terminal):
            if record.get("status") == "succeeded":
                break
            if record.get("status") in {"failed", "interrupted"}:
                trailing += 1
        opened = trailing >= self.failure_threshold
        return {
            "status": "open" if opened else "closed",
            "consecutive_failures": trailing,
            "failure_threshold": self.failure_threshold,
            "reset_at": reset_at,
            "provider_execution_allowed": not opened,
            "scope": getattr(self.workspace, "agent_id", "owner-scoped-workspace"),
            "agent_disabled": False,
            "identity_revoked": False,
            "routing_changed": False,
        }

    def assert_allowed(self, executions: list[dict[str, Any]]) -> dict[str, Any]:
        status = self.inspect(executions)
        if status["status"] == "open":
            raise PermissionError(
                "Execution circuit breaker is open; an operator must review and explicitly reset it."
            )
        return status

    def review(
        self, reason: str, *, operator_authorized: bool, reset: bool,
    ) -> dict[str, Any]:
        if operator_authorized is not True:
            raise PermissionError("Explicit operator authorization is required for circuit-breaker review.")
        if not isinstance(reset, bool):
            raise TypeError("reset must be a boolean.")
        if not isinstance(reason, str) or not reason.strip() or len(reason) > 2_000:
            raise ValueError("Review reason must contain 1–2000 characters.")
        with _LOCK:
            data = self._load()
            event = {
                "reviewed_at": _now(),
                "reviewer": "authorized_operator",
                "reason": " ".join(reason.split()),
                "reset_authorized": reset,
            }
            data["reviews"].append(event)
            data["reviews"] = data["reviews"][-100:]
            if reset:
                data["reset_at"] = event["reviewed_at"]
            self._save(data)
        return {
            "status": "reset" if reset else "review_recorded",
            "reset_at": data.get("reset_at"),
            "automatic_disable": False,
            "automatic_routing_change": False,
        }
