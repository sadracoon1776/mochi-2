"""Persistent, privacy-minimal runtime observations for bounded self-review.

Only lifecycle event types, owner IDs, timestamps, outcomes, and input lengths
are retained. Task text, prompts, model responses, memories, and evidence
contents are never written to this telemetry store.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from threading import RLock
from typing import Any
from uuid import uuid4

from .core import atomic_json_write, read_json

MAX_AGENTS = 500
MAX_EVENTS = 5_000
DEFAULT_EVENT_LIMIT = 50


class RuntimeTelemetryCollector:
    """Track durable task lifecycle counters independently for each agent."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = Path(path) if path is not None else None
        self._lock = RLock()
        self._agents: dict[str, dict[str, Any]] = {}
        self._events: list[dict[str, Any]] = []
        if self.path is not None:
            self._load()

    @staticmethod
    def _agent_id(agent_id: str) -> str:
        if not isinstance(agent_id, str) or not agent_id.strip() or len(agent_id) > 128:
            raise ValueError("Agent ID must contain 1–128 characters.")
        return agent_id.strip()

    @staticmethod
    def _timestamp() -> str:
        return datetime.now(timezone.utc).isoformat()

    @staticmethod
    def _empty_record() -> dict[str, Any]:
        return {
            "active_tasks": 0,
            "started_tasks": 0,
            "completed_tasks": 0,
            "failed_tasks": 0,
            "total_input_characters": 0,
            "last_input_characters": None,
            "max_concurrent_tasks": 0,
            "last_event_at": None,
        }

    def _load(self) -> None:
        data = read_json(
            self.path,
            {"schema_version": 1, "agents": {}, "events": []},
        )
        if (
            not isinstance(data, dict)
            or set(data) != {"schema_version", "agents", "events"}
            or data.get("schema_version") != 1
            or not isinstance(data.get("agents"), dict)
            or len(data["agents"]) > MAX_AGENTS
            or not isinstance(data.get("events"), list)
            or len(data["events"]) > MAX_EVENTS
        ):
            raise ValueError("Runtime telemetry store is malformed or exceeds its limits.")
        validated: dict[str, dict[str, Any]] = {}
        for agent_id, record in data["agents"].items():
            if not isinstance(agent_id, str) or not agent_id.strip() or len(agent_id) > 128:
                raise ValueError("Runtime telemetry contains an invalid owner ID.")
            if not isinstance(record, dict) or set(record) != set(self._empty_record()):
                raise ValueError("Runtime telemetry agent record is malformed.")
            for key in (
                "active_tasks", "started_tasks", "completed_tasks", "failed_tasks",
                "total_input_characters", "max_concurrent_tasks",
            ):
                value = record[key]
                if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                    raise ValueError("Runtime telemetry contains an invalid counter.")
            last_input = record["last_input_characters"]
            if last_input is not None and (
                isinstance(last_input, bool) or not isinstance(last_input, int) or last_input < 0
            ):
                raise ValueError("Runtime telemetry contains an invalid input length.")
            if record["last_event_at"] is not None and not isinstance(record["last_event_at"], str):
                raise ValueError("Runtime telemetry timestamp is malformed.")
            validated[agent_id] = dict(record)
        seen_event_ids: set[str] = set()
        for event in data["events"]:
            if (
                not isinstance(event, dict)
                or set(event) - {"event_id", "agent_id", "event", "at", "input_characters", "outcome"}
                or not isinstance(event.get("event_id"), str)
                or not event["event_id"]
                or event["event_id"] in seen_event_ids
                or not isinstance(event.get("agent_id"), str)
                or event.get("event") not in {"task_started", "task_finished"}
                or not isinstance(event.get("at"), str)
            ):
                raise ValueError("Runtime telemetry event is malformed.")
            try:
                parsed_at = datetime.fromisoformat(event["at"].replace("Z", "+00:00"))
            except ValueError as exc:
                raise ValueError("Runtime telemetry event timestamp is invalid.") from exc
            if parsed_at.tzinfo is None:
                raise ValueError("Runtime telemetry event timestamp must include a timezone.")
            if event["agent_id"] not in validated:
                raise ValueError("Runtime telemetry event owner is not registered in the store.")
            if event["event"] == "task_started":
                value = event.get("input_characters")
                if (
                    set(event) != {"event_id", "agent_id", "event", "at", "input_characters"}
                    or isinstance(value, bool) or not isinstance(value, int) or value < 0
                ):
                    raise ValueError("Runtime telemetry task-start event is malformed.")
            elif (
                set(event) != {"event_id", "agent_id", "event", "at", "outcome"}
                or event.get("outcome") not in {"completed", "failed"}
            ):
                raise ValueError("Runtime telemetry task-finish event is malformed.")
            seen_event_ids.add(event["event_id"])
        self._agents = validated
        self._events = [dict(item) for item in data["events"]]

    def _persist(self) -> None:
        if self.path is not None:
            atomic_json_write(self.path, {
                "schema_version": 1,
                "agents": self._agents,
                "events": self._events[-MAX_EVENTS:],
            })

    def _record(self, agent_id: str) -> dict[str, Any]:
        record = self._agents.get(agent_id)
        if record is None:
            if len(self._agents) >= MAX_AGENTS:
                raise ValueError("Runtime telemetry owner limit has been reached.")
            record = self._empty_record()
            self._agents[agent_id] = record
        return record

    def _event(
        self, agent_id: str, event: str, *,
        input_characters: int | None = None, outcome: str | None = None,
    ) -> None:
        record = {
            "event_id": uuid4().hex,
            "agent_id": agent_id,
            "event": event,
            "at": self._timestamp(),
        }
        if input_characters is not None:
            record["input_characters"] = input_characters
        if outcome is not None:
            record["outcome"] = outcome
        self._events.append(record)
        if len(self._events) > MAX_EVENTS:
            del self._events[:-MAX_EVENTS]

    def task_started(self, agent_id: str, input_characters: int) -> dict[str, Any]:
        owner = self._agent_id(agent_id)
        if isinstance(input_characters, bool) or not isinstance(input_characters, int) or input_characters < 0:
            raise ValueError("Input character count must be a non-negative integer.")
        with self._lock:
            record = self._record(owner)
            record["active_tasks"] += 1
            record["started_tasks"] += 1
            record["total_input_characters"] += input_characters
            record["last_input_characters"] = input_characters
            record["max_concurrent_tasks"] = max(
                record["max_concurrent_tasks"], record["active_tasks"]
            )
            record["last_event_at"] = self._timestamp()
            self._event(owner, "task_started", input_characters=input_characters)
            self._persist()
            return dict(record)

    def task_finished(self, agent_id: str, *, outcome: str) -> dict[str, Any]:
        owner = self._agent_id(agent_id)
        if outcome not in {"completed", "failed"}:
            raise ValueError("Outcome must be 'completed' or 'failed'.")
        with self._lock:
            record = self._record(owner)
            if record["active_tasks"] <= 0:
                raise ValueError("No active task exists for this agent.")
            record["active_tasks"] -= 1
            record[f"{outcome}_tasks"] += 1
            record["last_event_at"] = self._timestamp()
            self._event(owner, "task_finished", outcome=outcome)
            self._persist()
            return dict(record)

    def snapshot(self, agent_id: str) -> dict[str, Any]:
        owner = self._agent_id(agent_id)
        with self._lock:
            record = self._agents.get(owner)
            return dict(record) if record is not None else self._empty_record()

    def recent_events(self, agent_id: str, *, limit: int = DEFAULT_EVENT_LIMIT) -> list[dict[str, Any]]:
        owner = self._agent_id(agent_id)
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 200:
            raise ValueError("Event limit must be between 1 and 200.")
        with self._lock:
            return [
                dict(item) for item in self._events
                if item.get("agent_id") == owner
            ][-limit:]

    def reflection_snapshot(self, agent_id: str, *, limit: int = DEFAULT_EVENT_LIMIT) -> dict[str, Any]:
        """Return bounded, owner-scoped operational evidence for self-review."""
        owner = self._agent_id(agent_id)
        return {
            "agent_id": owner,
            "metrics": self.snapshot(owner),
            "recent_events": self.recent_events(owner, limit=limit),
            "privacy_policy": "no_task_text_prompts_model_responses_memories_or_evidence_contents",
            "trust": "operational_observation_not_identity_or_capability_authority",
            "automatic_trust_change": False,
            "automatic_routing_change": False,
            "automatic_disable": False,
        }
