"""Persistent, privacy-minimal runtime observations for bounded self-review.

Only lifecycle event types, owner IDs, timestamps, outcomes, and input lengths
are retained. Task text, prompts, model responses, memories, and evidence
contents are never written to this telemetry store.
"""
from __future__ import annotations

import json
from contextlib import contextmanager
from contextvars import ContextVar
import time
from datetime import datetime, timezone
from pathlib import Path
from threading import RLock
from typing import Any
from uuid import uuid4

from .core import atomic_json_write, read_json

MAX_AGENTS = 500
MAX_EVENTS = 5_000
DEFAULT_EVENT_LIMIT = 50


# Live request observations are fixed-size per owner and never persisted.
# Provider usage is a reported metric, not factual or permission authority.
_MAX_TOTAL = (1 << 63) - 1
_CURRENT_TURN = ContextVar("mochi_operational_turn", default=None)
_LANES = ("deterministic", "provider", "local_other", "failed")
# Fault receipts are independent of conversational performance observations.
# Fixed labels and aggregate counts only: no prompt, identifiers, content,
# error detail, timestamps, or persisted records.
_INTERNAL_FAULTS = ("memory_control_guard_collision", "memory_write_not_saved",
                    "memory_write_unverified")
# Stable, bounded summary labels. No node IDs, receipt IDs, claims, words,
# prompts or user sources are exposed; these counters never change trust.
_REFERENCE_ROUTES = ("reference_chain_supported", "reference_chain_missing",
                     "reference_chain_conflict", "reference_chain_withheld",
                     "reference_expression_accepted", "reference_expression_fallback",
                     "reference_expression_native")


def _zero_turn():
    return {"provider_attempts": 0, "provider_transport_failures": 0,
            "provider_usage_reported": 0, "provider_usage_missing": 0,
            "provider_input_tokens": 0, "provider_output_tokens": 0,
            "provider_wall_us": 0, "review_attempts": 0,
            "provider_budget_denials": 0, "provider_length_refusals": 0,
            **{route:0 for route in _REFERENCE_ROUTES}}


def _add(record, key, n=1):
    if type(n) is int and 0 <= n <= _MAX_TOTAL:
        record[key] = min(_MAX_TOTAL, record[key] + n)


def reference_route_observation(route):
    """One in-memory outcome counter, scoped to the current included turn."""
    record=_CURRENT_TURN.get()
    if record is not None and isinstance(route,str) and route in _REFERENCE_ROUTES:
        _add(record,route)


def provider_budget_denial():
    record = _CURRENT_TURN.get()
    if record is not None:
        _add(record,"provider_budget_denials")


def provider_observation(result, *, duration_us, failed=False, review=False):
    """Count only a local provider attempt in an active owner turn.

    Never retain model name, text, headers, URLs, session IDs or response
    fields other than strictly validated usage counters.
    """
    record = _CURRENT_TURN.get()
    if record is None:
        return
    _add(record, "provider_attempts")
    _add(record, "provider_wall_us", duration_us)
    if review:
        _add(record, "review_attempts")
    if failed:
        _add(record, "provider_transport_failures")
        return
    if isinstance(result,dict) and result.get("done_reason")=="length":
        _add(record,"provider_length_refusals")
    a = result.get("prompt_eval_count") if isinstance(result, dict) else None
    b = result.get("eval_count") if isinstance(result, dict) else None
    if type(a) is int and 0 <= a <= 100_000_000 and type(b) is int and 0 <= b <= 100_000_000:
        _add(record, "provider_usage_reported")
        _add(record, "provider_input_tokens", a)
        _add(record, "provider_output_tokens", b)
    else:
        _add(record, "provider_usage_missing")


# Standalone optional API wake runs have their own process, not the local
# foreground chat owner counter. They use the same observation module,
# bounded numeric receipts, and no additional persistent store.
_API_COUNTERS = (
    "attempts","completed","transport_failures","response_rejected",
    "usage_reported","usage_missing","cached_reported","cached_missing",
    "input_tokens","cached_input_tokens","output_tokens","wall_us",
    "budget_blocked","length_rejected",
)
_API_RECEIPT_FIELDS = {"input_tokens","cached_input_tokens","output_tokens","wall_us","outcome","length_rejected"}
_API_OUTCOMES = {"completed","transport_failure","response_rejected"}
_API_RECENT_LIMIT = 32

def _reported_count(value):
    return value if type(value) is int and 0 <= value <= 100_000_000 else None

class ApiUsageObservation:
    """Bounded, thread-safe numeric accounting. Never retain endpoint or content."""
    def __init__(self):
        self._lock = RLock()
        self._totals = {name:0 for name in _API_COUNTERS}
        self._recent = []

    def blocked(self):
        with self._lock:
            _add(self._totals,"budget_blocked")

    def record(self, result, *, duration_us, outcome, length_rejected=False):
        if outcome not in _API_OUTCOMES or type(duration_us) is not int or duration_us < 0:
            return
        duration_us = min(duration_us,_MAX_TOTAL)
        usage = result.get("usage") if isinstance(result,dict) else None
        usage = usage if isinstance(usage,dict) else {}
        a = _reported_count(usage.get("prompt_tokens"))
        b = _reported_count(usage.get("completion_tokens"))
        details = usage.get("prompt_tokens_details")
        cached = _reported_count(details.get("cached_tokens")) if isinstance(details,dict) else None
        if a is None or cached is None or cached > a:
            cached = None
        receipt={"input_tokens":a,"cached_input_tokens":cached,"output_tokens":b,"wall_us":duration_us,
                 "outcome":outcome,"length_rejected":bool(length_rejected)}
        with self._lock:
            t=self._totals
            _add(t,"attempts")
            _add(t,{"completed":"completed","transport_failure":"transport_failures","response_rejected":"response_rejected"}[outcome])
            _add(t,"usage_reported" if a is not None and b is not None else "usage_missing")
            _add(t,"cached_reported" if cached is not None else "cached_missing")
            if a is not None: _add(t,"input_tokens",a)
            if b is not None: _add(t,"output_tokens",b)
            if cached is not None: _add(t,"cached_input_tokens",cached)
            if length_rejected: _add(t,"length_rejected")
            _add(t,"wall_us",duration_us)
            self._recent.append(receipt)
            if len(self._recent)>_API_RECENT_LIMIT: self._recent.pop(0)

    def snapshot(self):
        with self._lock:
            return {"totals":dict(self._totals),"recent_calls":[dict(row) for row in self._recent]}

def validate_api_usage_snapshot(snapshot):
    """Only the fixed bounded numeric receipt schema can enter a wake report."""
    if not isinstance(snapshot,dict) or set(snapshot)!={"totals","recent_calls"}:
        raise ValueError("Invalid API usage summary.")
    totals=snapshot["totals"];recent=snapshot["recent_calls"]
    if not isinstance(totals,dict) or set(totals)!=set(_API_COUNTERS) or any(type(v) is not int or not 0<=v<=_MAX_TOTAL for v in totals.values()):
        raise ValueError("Invalid API usage counters.")
    if not isinstance(recent,list) or len(recent)>_API_RECENT_LIMIT:
        raise ValueError("Invalid API usage receipts.")
    for row in recent:
        if not isinstance(row,dict) or set(row)!=_API_RECEIPT_FIELDS or row["outcome"] not in _API_OUTCOMES or type(row["length_rejected"]) is not bool:
            raise ValueError("Invalid API usage receipt.")
        if type(row["wall_us"]) is not int or not 0<=row["wall_us"]<=_MAX_TOTAL:
            raise ValueError("Invalid API usage latency.")
        for name in ("input_tokens","cached_input_tokens","output_tokens"):
            if row[name] is not None and _reported_count(row[name]) is None:
                raise ValueError("Invalid API token count.")
        if row["cached_input_tokens"] is not None and (row["input_tokens"] is None or row["cached_input_tokens"]>row["input_tokens"]):
            raise ValueError("Invalid cached-input count.")
    return {"totals":dict(totals),"recent_calls":[dict(row) for row in recent]}


def _empty_performance():
    return {**_zero_turn(), "turns": 0, "completed": 0, "failed": 0,
            "wall_us": 0, "max_wall_us": 0, "process_cpu_us": 0,
            "lanes": {lane: 0 for lane in _LANES}}


@contextmanager
def performance_turn(collector, owner):
    """Isolated aggregate observation; private turns may opt out entirely."""
    if collector is None or owner != "mochi-local" or _CURRENT_TURN.get() is not None:
        yield None
        return
    sample = _zero_turn()
    outcome = {"include": True, "lane": "failed"}
    token = _CURRENT_TURN.set(sample)
    wall, cpu = time.perf_counter_ns(), time.process_time_ns()
    try:
        yield outcome
    finally:
        _CURRENT_TURN.reset(token)
        if outcome["include"]:
            # Observation failures must never block an otherwise valid reply.
            try:
                lane = outcome["lane"] if outcome["lane"] in _LANES else "failed"
                if sample["provider_attempts"] and lane != "failed":
                    lane = "provider"
                collector.record_performance(sample, lane=lane,
                    wall_us=max(0, (time.perf_counter_ns()-wall)//1000),
                    cpu_us=max(0, (time.process_time_ns()-cpu)//1000))
            except (AttributeError, ValueError, TypeError, OverflowError):
                pass


def process_peak_memory_bytes():
    """High-water mark of this backend process only, not browser/provider/OS."""
    try:
        import sys
        if sys.platform in ("linux", "darwin"):
            import resource
            value=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
            return int(value if sys.platform == "darwin" else value * 1024)
        if sys.platform == "win32":
            import ctypes
            from ctypes import wintypes
            class Counters(ctypes.Structure):
                _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD)] + [
                    (name, ctypes.c_size_t) for name in ("PeakWorkingSetSize", "WorkingSetSize",
                    "QuotaPeakPagedPoolUsage", "QuotaPagedPoolUsage", "QuotaPeakNonPagedPoolUsage",
                    "QuotaNonPagedPoolUsage", "PagefileUsage", "PeakPagefileUsage")]
            counters= Counters()
            counters.cb=ctypes.sizeof(counters)
            kernel=ctypes.WinDLL("kernel32")
            kernel.GetCurrentProcess.restype=wintypes.HANDLE
            psapi=ctypes.WinDLL("psapi")
            psapi.GetProcessMemoryInfo.argtypes=[wintypes.HANDLE, ctypes.POINTER(Counters), wintypes.DWORD]
            psapi.GetProcessMemoryInfo.restype=wintypes.BOOL
            if psapi.GetProcessMemoryInfo(kernel.GetCurrentProcess(),ctypes.byref(counters),counters.cb):
                return int(counters.PeakWorkingSetSize)
    except (OSError, AttributeError, ImportError, ValueError):
        pass
    return None


class RuntimeTelemetryCollector:
    """Track durable task lifecycle counters independently for each agent."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = Path(path) if path is not None else None
        self._lock = RLock()
        self._agents: dict[str, dict[str, Any]] = {}
        self._events: list[dict[str, Any]] = []
        self._performance = _empty_performance()
        self._internal_faults = dict.fromkeys(_INTERNAL_FAULTS, 0)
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
            if owner not in self._agents:
                return []
            # Each event belongs to a registered agent (validated on load and
            # enforced at append). The single-owner case needs no filtering.
            # Keep the existing multi-owner path unchanged.
            if len(self._agents) == 1:
                return [dict(item) for item in (self._events if len(self._events) <= limit else self._events[-limit:])]
            return [
                dict(item) for item in self._events
                if item.get("agent_id") == owner
            ][-limit:]

    def record_performance(self, sample: dict[str, Any], *, lane: str,
                           wall_us: int, cpu_us: int) -> None:
        """Fixed counters only; never changes the durable task-event schema."""
        if lane not in _LANES or set(sample) != set(_zero_turn()):
            raise ValueError("Invalid operational lane or counter set.")
        values = [*sample.values(), wall_us, cpu_us]
        if any(type(v) is not int or not 0 <= v <= _MAX_TOTAL for v in values):
            raise ValueError("Invalid operational measurement.")
        with self._lock:
            record = self._performance
            for key, value in sample.items():
                _add(record, key, value)
            _add(record, "turns")
            _add(record, "failed" if lane == "failed" else "completed")
            _add(record, "wall_us", wall_us)
            _add(record, "process_cpu_us", cpu_us)
            record["max_wall_us"] = max(record["max_wall_us"], wall_us)
            _add(record["lanes"], lane)

    def performance_snapshot(self, owner: str) -> dict[str, Any]:
        """Owner-only read-only local process counters; no per-turn records."""
        if owner != "mochi-local":
            raise PermissionError("Only the local owner can read performance observations.")
        with self._lock:
            r={**self._performance, "lanes": dict(self._performance["lanes"])}
        return {**r, "backend_peak_memory_bytes": process_peak_memory_bytes(),
                "scope": "current_process_only_private_turns_excluded",
                "provider_usage": "reported_counts_not_estimated",
                "automatic_trust_change": False, "automatic_routing_change": False}

    def record_internal_fault(self, owner: str, kind: str) -> None:
        """Accept a fixed host-issued marker, never arbitrary diagnostic text."""
        if owner != "mochi-local":
            raise PermissionError("Only the local owner runtime has a fault view.")
        if not isinstance(kind, str) or kind not in _INTERNAL_FAULTS:
            raise ValueError("Unknown internal fault marker.")
        with self._lock:
            _add(self._internal_faults, kind)

    def internal_fault_snapshot(self, owner: str) -> dict[str, Any]:
        if owner != "mochi-local":
            raise PermissionError("Only the local owner may read internal fault observations.")
        with self._lock:
            return dict(self._internal_faults)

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


def observe_internal_fault(application, owner, kind):
    """Best-effort, local-only, no new model, I/O or authority."""
    try:
        runtime = application.runtime
        if owner == "mochi-local" and runtime.consent_ledger is None and not runtime.require_operator_sessions:
            runtime.telemetry.record_internal_fault(owner, kind)
    except (AttributeError, ValueError, TypeError, OSError, PermissionError, OverflowError):
        pass
