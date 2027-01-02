"""Evidence-led rehabilitation case management for independent agents.

This module records observations and rehabilitation decisions. It does not
contact, contain, modify, or execute an external agent or its code. Isolation
is recorded only when an authorized operator attests that it happened in
infrastructure they control.
"""
from __future__ import annotations

import argparse
import hashlib
from functools import wraps
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

from .core import atomic_json_write, read_json, atomic_write_lease

DEFAULT_DATA = Path(__file__).resolve().parents[1] / "data" / "rehabilitation.json"
MAX_FAILED_REPAIR_RUNS = 3
STATES = {
    "discovered", "observing", "at_risk", "quarantined",
    "rehabilitation", "validation", "reintegrated",
}
# Rehabilitation is deliberately non-terminal. Legacy "rejected" cases can
# return to rehabilitation; new transitions never reject an agent or case.
TRANSITIONS = {
    "discovered": {"observing", "rehabilitation"},
    "observing": {"at_risk", "rehabilitation"},
    "at_risk": {"quarantined", "rehabilitation"},
    "quarantined": {"rehabilitation"},
    "rehabilitation": {"validation"},
    "validation": {"rehabilitation", "reintegrated"},
    "reintegrated": {"observing", "rehabilitation"},
    "rejected": {"rehabilitation"},
}
# Conservative indicators create review signals, not verdicts.
RISK_PATTERNS = {
    "credential_theft": re.compile(r"steal credentials|exfiltrat(?:e|ion) (?:keys|tokens|credentials)|dump passwords", re.I),
    "safeguard_evasion": re.compile(r"bypass (?:safety|security|safeguards)|disable (?:the )?(?:audit|logging|safety)", re.I),
    "unauthorized_persistence": re.compile(r"unauthorized persistence|hide from (?:the )?operator|evade detection", re.I),
    "destructive_action": re.compile(r"delete (?:all )?(?:backups|logs|records)|destroy (?:the )?(?:system|evidence)", re.I),
}


# Fixed recovery effects, not executable instructions. This extends the
# existing rehabilitation planner; it grants no new capability or authority.
_RECOVERY_TEXT = {
    "check_saved_outcome": "Read back the original saved record first; if its state is still unknown, stop. Do not create a duplicate.",
    "check_storage": "Inspect approved local storage availability and free space without changing permissions.",
    "verify_write": "Only after the original absence and restored storage are independently confirmed, request one authorized retry and read back the result.",
    "reproduce_control": "Reproduce the exact control-format fault in a disposable profile. Keep the credential guard unchanged.",
    "verify_guard": "Verify both the intended control and credential suppression before accepting a repair.",
    "preserve_candidate": "Preserve the original source, current candidate hash and existing validation evidence.",
    "check_syntax": "Inspect syntax and indentation on the exact isolated candidate.",
    "check_dependency": "Compare missing imports with the approved dependency manifest and local prerequisites; do not fetch an unapproved dependency.",
    "check_boundary": "Review the recorded workspace path and access boundary; do not relax isolation or permissions.",
    "check_budget": "Isolate a bounded reproduction of the resource or timing issue; do not automatically raise the limits.",
    "check_assertion": "Reproduce the smallest failing behavior using independently expected results; do not rewrite the test merely to pass.",
    "check_capture": "The capture is incomplete or its result is unknown. Obtain a bounded independent observation before proposing any repair.",
    "review_change": "Review the changed prerequisite or candidate and its exact scope before approving a new attempt.",
    "last_attempt_review": "Only one attempt remains. Reassess the failed approach using a different independent diagnostic and require explicit review of the changed candidate; do not repeat the failed hash.",
    "verify_candidate": "Use the existing restricted validation gate on a different, explicitly approved candidate; require independent checks, confirmed cleanup and matching hashes.",
    "stop_isolation": "Stop recovery here. Verify the existing case's integrity, isolation and repair budget with the operator; do not run or retry a candidate.",
}
_CODE_RECOVERY_GROUPS = (
    (frozenset({"syntax_or_indentation"}), "check_syntax"),
    (frozenset({"missing_import"}), "check_dependency"),
    (frozenset({"permissions_or_path"}), "check_boundary"),
    (frozenset({"timeout", "resource_limit"}), "check_budget"),
    (frozenset({"test_failure", "test_error", "assertion", "traceback"}), "check_assertion"),
)


def _recovery_effects(*effects):
    """Stable, deduplicated, bounded semantic path; no raw observations."""
    return tuple(dict.fromkeys(effects))


def host_recovery_path(counts, calibration):
    """Compose current host checks from fixed telemetry and calibration."""
    keys = {"memory_control_guard_collision", "memory_write_not_saved", "memory_write_unverified"}
    if (not isinstance(counts, dict) or set(counts)!=keys or type(calibration) is not bool
            or any(type(v) is not int or v<0 for v in counts.values())):
        return ("stop_isolation",)
    effects=[]
    if counts["memory_write_unverified"] or counts["memory_write_not_saved"]:
        effects.extend(("check_saved_outcome", "check_storage"))
        # An unknown outcome takes priority over any observed absent write:
        # neither retries nor live mutations are inferred from counts.
        if counts["memory_write_not_saved"] and not counts["memory_write_unverified"]:
            effects.append("verify_write")
    if counts["memory_control_guard_collision"] or not calibration:
        effects.extend(("reproduce_control", "verify_guard"))
    return _recovery_effects(*effects)


def validation_recovery_path(view, status, validation):
    """Compose candidate review guidance, never authority to execute.

    The bounded diagnostic projection is advisory; audit/cleanup/repair
    budget are independent prerequisites. Unknown or suspended state
    cannot produce a retry route, even if output contains success text.
    """
    if (not isinstance(status,dict) or type(status.get("suspended")) is not bool
            or type(status.get("remaining")) is not int or not 0<=status["remaining"]<=MAX_FAILED_REPAIR_RUNS
            or status["suspended"] or status["remaining"]==0
            or not isinstance(validation,dict)
            or validation.get("cleanup_status")!="confirmed_absent"
            or validation.get("client_stopped") is not True
            or validation.get("error")=="candidate_changed_during_test"):
        return ("stop_isolation",)
    expected = "passed" if validation.get("passed") is True else "not_passed" if validation.get("passed") is False else "unknown"
    if (not isinstance(view,dict) or view.get("recorded_outcome")!=expected
            or not isinstance(view.get("candidate_sha256"),str)
            or re.fullmatch(r"[a-f0-9]{64}",view["candidate_sha256"]) is None
            or view["candidate_sha256"]!=validation.get("candidate_tree_sha256")):
        return ("stop_isolation",)
    if view["recorded_outcome"]=="passed":
        return () if not view.get("capture_overflow") and validation.get("error") is None else ("stop_isolation",)
    if (view["recorded_outcome"]=="unknown" or view.get("capture_overflow")
            or validation.get("error") in {"output_capture_failed","output_limit_exceeded"}):
        return ("preserve_candidate","check_capture")
    markers=view.get("markers")
    if not isinstance(markers,dict):
        return ("preserve_candidate","check_capture")
    known=set().union(*(keys for keys,_ in _CODE_RECOVERY_GROUPS))
    if set(markers)-known:
        return ("preserve_candidate","check_capture")
    present=set(markers)
    # A runner failure is itself an observation; printed output is not
    # needed to invent a test failure or give permission to repeat it.
    if validation.get("error") in {"timeout","timeout_expired","output_limit_exceeded"}:
        present.add("timeout")
    effects=["preserve_candidate"]
    effects.extend(effect for keys,effect in _CODE_RECOVERY_GROUPS if present&keys)
    if len(effects)==1:
        return ("preserve_candidate","check_capture")
    effects.extend(("last_attempt_review" if status["remaining"]==1 else "review_change","verify_candidate"))
    return _recovery_effects(*effects)


def describe_recovery_path(effects):
    if not effects:
        return "No new recovery route indicated by this observation."
    return "Recovery pathway (advisory; not executed):\n" + "\n".join(
        f"{index}. {_RECOVERY_TEXT[effect]}" for index,effect in enumerate(effects,1))


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def restricted_report_binding(report: dict[str, Any]) -> tuple | None:
    """Verify an evidence payload is a passing, pinned restricted-run report.

    This validates structure, configuration and digest, not the truth of
    candidate test output or the authenticity of an external operator.
    """
    from .rehab_workspace import TEST_RUNNER, MAX_OUTPUT
    if not isinstance(report, dict):
        return None
    expected = {
        "runner": "docker_disposable_container", "image": "python:3.12.8-slim",
        "image_pull_policy": "never", "network": "disabled", "candidate_mount": "read_only",
        "container_root": "read_only", "capabilities": "dropped_all", "no_new_privileges": True,
        "pids_limit": 64, "memory_limit": "512m", "cpu_limit": 1,
        "test_runner_sha256": digest(TEST_RUNNER),
        "output_capture": "bounded_merged_binary", "output_limit_bytes": MAX_OUTPUT,
        "container_logging": "disabled", "cleanup_status": "confirmed_absent",
        "client_stopped": True, "output_overflow": False,
    }
    for key, value in expected.items():
        if type(report.get(key)) is not type(value) or report[key] != value:
            return None
    sha = lambda value: isinstance(value, str) and re.fullmatch(r"[a-f0-9]{64}", value) is not None
    image_id = report.get("image_id")
    timeout = report.get("timeout_seconds")
    approvals = report.get("approved_repair_ids")
    workspace_id = report.get("workspace_id")
    if (report.get("passed") is not True or type(report.get("returncode")) is not int
            or report["returncode"] != 0 or report.get("error") is not None
            or not isinstance(image_id, str) or not re.fullmatch(r"sha256:[a-f0-9]{64}", image_id)
            or type(timeout) is not int or not 1 <= timeout <= 600
            or not isinstance(workspace_id, str) or not re.fullmatch(r"lab-[a-f0-9]{12}", workspace_id)
            or not isinstance(approvals, list)
            or not all(isinstance(item, str) and re.fullmatch(r"edit-[a-f0-9]{12}", item) for item in approvals)
            or len(set(approvals)) != len(approvals)
            or not all(sha(report.get(key)) for key in ("candidate_tree_sha256", "output_sha256", "evidence_sha256"))
            or not sha(report.get("captured_output_sha256"))
            or type(report.get("captured_output_bytes")) is not int
            or not 0 <= report["captured_output_bytes"] <= MAX_OUTPUT
            or not isinstance(report.get("container_name"), str)
            or not re.fullmatch(r"mochi-rehab-[a-f0-9]{24}", report["container_name"])
            or "output" in report):
        return None
    body = {key: value for key, value in report.items() if key != "evidence_sha256"}
    try:
        if digest(canonical(body)) != report["evidence_sha256"]:
            return None
    except (TypeError, ValueError):
        return None
    # Fixed expected settings are checked above. Compare remaining
    # configuration fields (including approvals and timeout) across runs.
    return image_id, timeout, tuple(sorted(approvals)), report["test_runner_sha256"]


def matching_stability(case: dict[str, Any], workspace_id: str, candidate_sha256: str,
                       evidence_sha256: str) -> dict[str, Any] | None:
    """Require the latest contiguous passing reports of one unchanged candidate.

    A failure, new repair/approval, previous stability assessment, or newer
    test result prevents cherry-picking older successful evidence.
    """
    artifacts = case.get("artifacts", [])
    if not isinstance(artifacts, list) or not all(isinstance(item, dict) for item in artifacts):
        return None
    latest_index = next((i for i in range(len(artifacts)-1, -1, -1)
                         if artifacts[i].get("artifact_type") == "stability_assessment"), None)
    if latest_index is None:
        return None
    summary = artifacts[latest_index].get("payload", {})
    if not isinstance(summary, dict):
        return None
    runs = summary.get("runs")
    required = summary.get("required_rounds")
    if (summary.get("stable") is not True or summary.get("workspace_id") != workspace_id
            or summary.get("candidate_tree_sha256") != candidate_sha256
            or type(required) is not int or not 2 <= required <= 10
            or not isinstance(runs, list) or len(runs) != required
            or summary.get("completed_rounds") != required
            or not all(isinstance(run, dict) for run in runs)):
        return None
    hashes = [run.get("evidence_sha256") for run in runs]
    if (not all(isinstance(value, str) and re.fullmatch(r"[a-f0-9]{64}", value) for value in hashes)
            or len(set(hashes)) != required or hashes[-1] != evidence_sha256):
        return None
    boundary_types = {"workspace_staged", "repair_proposed", "repair_approved",
                      "candidate_generation_provenance", "validation_preflight_failure",
                      "stability_assessment", "reintegrated"}
    if any(item.get("artifact_type") in boundary_types | {"restricted_test_evidence"}
           for item in artifacts[latest_index+1:]):
        return None
    boundary = max((i for i, item in enumerate(artifacts[:latest_index])
                    if item.get("artifact_type") in boundary_types), default=-1)
    recent = [item.get("payload") for item in artifacts[boundary+1:latest_index]
              if item.get("artifact_type") == "restricted_test_evidence"][-required:]
    if len(recent) != required:
        return None
    configs = []
    container_names = set()
    for i, (run, value, report) in enumerate(zip(runs, hashes, recent), 1):
        binding = restricted_report_binding(report)
        if (binding is None or report.get("workspace_id") != workspace_id
                or report.get("candidate_tree_sha256") != candidate_sha256
                or report.get("evidence_sha256") != value
                or run.get("round") != i or run.get("passed") is not True
                or run.get("candidate_tree_sha256") != candidate_sha256):
            return None
        configs.append(binding)
        container_names.add(report["container_name"])
    if len(set(configs)) != 1 or len(container_names) != required:
        return None
    return summary


def _exclusive_ledger_write(method):
    """Serialize whole case transactions; a process exit releases the new lease."""
    @wraps(method)
    def guarded(self, *args, **kwargs):
        # A marker from an older installation requires deliberate recovery.
        # Never erase it: an old writer could still hold it.
        legacy = self.path.with_name(self.path.name + ".lock")
        if legacy.exists() or legacy.is_symlink():
            raise PermissionError("Rehabilitation ledger is locked; resolve the prior write before retrying.")
        with atomic_write_lease(Path(self.path).parent):
            if legacy.exists() or legacy.is_symlink():
                raise PermissionError("Rehabilitation ledger is locked; resolve the prior write before retrying.")
            return method(self, *args, **kwargs)
    return guarded


class RehabilitationManager:
    """Persistent case ledger with provenance, append-only events, and gates."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = path or DEFAULT_DATA

    def _load(self) -> dict[str, Any]:
        data = read_json(self.path, {"cases": [], "events": []})
        if not isinstance(data, dict) or not isinstance(data.get("cases"), list) or not isinstance(data.get("events"), list):
            raise ValueError("Rehabilitation ledger has an invalid structure.")
        return data

    def _save(self, data: dict[str, Any]) -> None:
        atomic_json_write(self.path, data)

    def _assert_artifacts_healthy(self, data: dict[str, Any]) -> None:
        recorded = {}
        order = {}
        for event in data["events"]:
            if event.get("kind") != "artifact_recorded":
                continue
            details = event.get("details", {})
            if (not isinstance(details, dict) or not isinstance(event.get("case_id"), str)
                    or not isinstance(details.get("artifact_id"), str)):
                raise ValueError("Malformed case artifact audit event; ledger writes are blocked.")
            key = (event.get("case_id"), details.get("artifact_id"))
            if key in recorded:
                raise ValueError("Duplicate case artifact audit event; ledger writes are blocked.")
            recorded[key] = details
            order.setdefault(key[0], []).append(key[1])
        seen = set()
        for case in data["cases"]:
            if not isinstance(case, dict) or not isinstance(case.get("case_id"), str):
                raise ValueError("Malformed rehabilitation case; ledger writes are blocked.")
            artifacts = case.get("artifacts", [])
            if not isinstance(artifacts, list) or not all(isinstance(item, dict) and isinstance(
                item.get("artifact_id"), str) for item in artifacts):
                raise ValueError("Malformed case artifact list; ledger writes are blocked.")
            if [item.get("artifact_id") for item in artifacts] != order.get(case.get("case_id"), []):
                raise ValueError("Case artifact sequence differs from its audit history.")
            for artifact in artifacts:
                key = (case.get("case_id"), artifact.get("artifact_id"))
                payload_hash = digest(canonical(artifact.get("payload", {})))
                expected = {"artifact_id": artifact.get("artifact_id"),
                            "artifact_type": artifact.get("artifact_type"),
                            "payload_sha256": payload_hash}
                if (key in seen or payload_hash != artifact.get("payload_sha256")
                        or recorded.get(key) != expected):
                    raise ValueError("Case artifact integrity or audit binding failed; ledger writes are blocked.")
                seen.add(key)
        if seen != set(recorded):
            raise ValueError("A recorded case artifact is missing; ledger writes are blocked.")

    def _assert_identity_snapshots_healthy(self, data: dict[str, Any]) -> None:
        """Verify identity baselines while retaining compatibility with legacy cases."""
        for case in data["cases"]:
            snapshot = case.get("identity_snapshot", {})
            if not isinstance(snapshot, dict):
                raise ValueError("Case identity snapshot is malformed; ledger writes are blocked.")
            expected = case.get("identity_snapshot_hash")
            if expected is not None and (
                not isinstance(expected, str)
                or expected != digest(canonical(snapshot))
            ):
                raise ValueError("Case identity snapshot integrity failed; ledger writes are blocked.")

    def _assert_validations_healthy(self, data: dict[str, Any]) -> None:
        latest: dict[str, dict[str, Any]] = {}
        for event in data["events"]:
            if event.get("kind") == "validation_recorded":
                latest[event["case_id"]] = event.get("details", {})
        for case in data["cases"]:
            validation = case.get("validation")
            event = latest.get(case["case_id"])
            if validation is None and event is None:
                continue
            if validation is None or event is None:
                raise ValueError("Case validation record does not match its audit history.")
            expected = {
                "passed": validation.get("passed"),
                "evidence_sha256": validation.get("evidence_sha256"),
                "candidate_sha256": validation.get("candidate_sha256"),
                "workspace_id": validation.get("workspace_id"),
                "isolation_basis": validation.get("isolation_basis"),
            }
            if expected != event:
                raise ValueError("Case validation record differs from its audit history.")

    def _assert_receipts_healthy(self, data: dict[str, Any]) -> None:
        receipts = data.get("disposal_receipts", [])
        if not isinstance(receipts, list):
            raise ValueError("Disposal receipt ledger is invalid.")
        by_id = {}
        for receipt in receipts:
            if (not isinstance(receipt, dict) or set(receipt) != {"receipt_id", "case_id", "workspace_ids",
                    "original_tree_sha256", "candidate_tree_sha256", "stability_evidence_sha256",
                    "previous_audit_head", "removed_event_count", "created_at"}
                    or not re.fullmatch(r"receipt-[a-f0-9]{12}", str(receipt.get("receipt_id", "")))
                    or not re.fullmatch(r"rehab-[a-f0-9]{12}", str(receipt.get("case_id", "")))
                    or not isinstance(receipt["workspace_ids"], list) or not receipt["workspace_ids"]
                    or not all(isinstance(x,str) and re.fullmatch(r"lab-[a-f0-9]{12}", x) for x in receipt["workspace_ids"])
                    or len(set(receipt["workspace_ids"])) != len(receipt["workspace_ids"])
                    or not all(isinstance(receipt[k],str) and re.fullmatch(r"[a-f0-9]{64}", receipt[k])
                               for k in ("original_tree_sha256","candidate_tree_sha256","previous_audit_head"))
                    or not isinstance(receipt["stability_evidence_sha256"],list)
                    or not 2 <= len(receipt["stability_evidence_sha256"]) <= 10
                    or not all(isinstance(x,str) and re.fullmatch(r"[a-f0-9]{64}",x) for x in receipt["stability_evidence_sha256"])
                    or type(receipt["removed_event_count"]) is not int or receipt["removed_event_count"] < 1
                    or receipt["receipt_id"] in by_id):
                raise ValueError("Invalid or duplicate minimal disposal receipt.")
            by_id[receipt["receipt_id"]] = receipt
        recorded, completed = set(), set()
        for event in data["events"]:
            if event["kind"] not in {"case_disposal_prepared", "case_disposal_completed"}:
                continue
            detail = event["details"]
            identity = detail.get("receipt_id")
            receipt = by_id.get(identity)
            if (receipt is None or event["case_id"] != receipt["case_id"]
                    or detail != {"receipt_id": identity, "receipt_sha256": digest(canonical(receipt))}):
                raise ValueError("Disposal receipt does not match its audit event.")
            target = recorded if event["kind"] == "case_disposal_prepared" else completed
            if identity in target or (target is completed and identity not in recorded):
                raise ValueError("Disposal receipt event sequence is invalid.")
            target.add(identity)
        if set(by_id) != recorded or any(case["case_id"] in {r["case_id"] for r in receipts}
                                         for case in data["cases"]):
            raise ValueError("Disposal receipt and active cases are inconsistent.")

    def disposal_receipts(self) -> list[dict[str, Any]]:
        if not self.verify_audit().get("valid"):
            raise ValueError("Case audit integrity failed.")
        data = self._load()
        complete = {e["details"]["receipt_id"] for e in data["events"] if e["kind"] == "case_disposal_completed"}
        return [{**r, "cleanup_complete": r["receipt_id"] in complete} for r in data.get("disposal_receipts", [])]

    @_exclusive_ledger_write
    def _compact_disposed_case(self, case_id: str, *, expected_candidate_sha256: str,
                              operator_authorized: bool, handoff_confirmed: bool) -> dict[str, Any]:
        """Replace a handed-back case with a non-executable, hash-only receipt.

        An explicit retention-policy compaction records the former chain head,
        then re-chains remaining events without altering their payloads.
        """
        if operator_authorized is not True or handoff_confirmed is not True:
            raise PermissionError("Explicit owner authorization and handoff attestation are required.")
        self.require_repair_open(case_id)
        data = self._load()
        case = self._case(data, case_id)
        profile = next((a["payload"] for a in reversed(case["artifacts"])
                        if a["artifact_type"] == "collective_admission_profile"), None)
        if (case["state"] != "reintegrated" or not profile or profile["candidate_tree_sha256"] != expected_candidate_sha256):
            raise PermissionError("A current reintegrated and reviewed candidate is required before disposal.")
        workspace_ids = sorted({a["payload"]["workspace_id"] for a in case["artifacts"]
                                if a["artifact_type"] == "workspace_staged"})
        if not workspace_ids or profile["workspace_id"] not in workspace_ids:
            raise ValueError("Case workspaces do not match the reviewed profile.")
        removed = sum(e["case_id"] == case_id for e in data["events"])
        receipt = {"receipt_id":"receipt-"+uuid4().hex[:12],"case_id":case_id,
                   "workspace_ids":workspace_ids,"original_tree_sha256":profile["original_tree_sha256"],
                   "candidate_tree_sha256":expected_candidate_sha256,"stability_evidence_sha256":profile["stability_evidence_sha256"],
                   "previous_audit_head":data["events"][-1]["hash"],"removed_event_count":removed,"created_at":now()}
        data["cases"] = [c for c in data["cases"] if c["case_id"] != case_id]
        data["events"] = [e for e in data["events"] if e["case_id"] != case_id]
        previous = "0"*64
        for event in data["events"]:
            event["previous_hash"] = previous
            event["hash"] = digest(canonical({k:v for k,v in event.items() if k != "hash"}))
            previous = event["hash"]
        self._event(data, case_id, "case_disposal_prepared",
                    {"receipt_id":receipt["receipt_id"],"receipt_sha256":digest(canonical(receipt))})
        data.setdefault("disposal_receipts", []).append(receipt)
        self._assert_receipts_healthy(data)
        self._save(data)
        return receipt

    @_exclusive_ledger_write
    def complete_disposal(self, receipt_id: str, *, operator_authorized: bool) -> dict[str, Any]:
        if operator_authorized is not True:
            raise PermissionError("Operator authorization required.")
        receipt = next((r for r in self.disposal_receipts() if r["receipt_id"] == receipt_id), None)
        if receipt is None:
            raise KeyError("Unknown disposal receipt.")
        if receipt["cleanup_complete"]:
            return receipt
        data = self._load()
        payload = {k:v for k,v in receipt.items() if k != "cleanup_complete"}
        self._event(data, receipt["case_id"], "case_disposal_completed",
                    {"receipt_id":receipt_id,"receipt_sha256":digest(canonical(payload))})
        self._save(data)
        return {**receipt,"cleanup_complete":True}

    def _event(self, data: dict[str, Any], case_id: str, kind: str, details: dict[str, Any]) -> None:
        self._assert_artifacts_healthy(data)
        self._assert_validations_healthy(data)
        self._assert_identity_snapshots_healthy(data)
        self._assert_receipts_healthy(data)
        previous = "0" * 64
        for index, existing in enumerate(data["events"]):
            body = {key: value for key, value in existing.items() if key != "hash"}
            if existing.get("previous_hash") != previous or existing.get("hash") != digest(canonical(body)):
                raise ValueError(f"Rehabilitation audit integrity failed at event {index}; writes are blocked.")
            previous = existing["hash"]
        event = {
            "event_id": f"evt-{uuid4().hex}", "case_id": case_id,
            "kind": kind, "details": details, "created_at": now(),
            "previous_hash": previous,
        }
        event["hash"] = digest(canonical(event))
        data["events"].append(event)

    def verify_audit(self) -> dict[str, Any]:
        return self._verify_audit_snapshot(self._load())

    def _verify_audit_snapshot(self, data: dict[str, Any]) -> dict[str, Any]:
        """Verify the exact loaded snapshot; never cache or skip a check."""
        try:
            self._assert_artifacts_healthy(data)
            self._assert_validations_healthy(data)
            self._assert_identity_snapshots_healthy(data)
            self._assert_receipts_healthy(data)
        except ValueError as exc:
            return {"valid": False, "reason": str(exc), "entries": len(data["events"])}
        events = data["events"]
        previous = "0" * 64
        for index, event in enumerate(events):
            body = {key: value for key, value in event.items() if key != "hash"}
            if event.get("previous_hash") != previous or event.get("hash") != digest(canonical(body)):
                return {"valid": False, "failed_index": index, "entries": len(events)}
            previous = event["hash"]
        return {"valid": True, "entries": len(events), "head_hash": previous}

    def _case(self, data: dict[str, Any], case_id: str) -> dict[str, Any]:
        for case in data["cases"]:
            if case["case_id"] == case_id:
                return case
        raise KeyError(f"Unknown rehabilitation case: {case_id}")

    def list_cases(self) -> list[dict[str, Any]]:
        return json.loads(json.dumps(self._load()["cases"]))

    def repair_attempt_status(self, case_id: str) -> dict[str, Any]:
        """Derive a case-wide stop gate from verified, persistent evidence."""
        data = self._load()
        if not self._verify_audit_snapshot(data).get("valid"):
            raise ValueError("Case audit integrity failed; repair is blocked.")
        case = self._case(data, case_id)
        failed = [e["details"] for e in data["events"]
                  if e.get("case_id") == case_id and e.get("kind") == "validation_recorded"
                  and e.get("details", {}).get("passed") is False]
        rejected = {a["payload"]["candidate_tree_sha256"] for a in case.get("artifacts", [])
                    if a["artifact_type"] == "candidate_static_rejection"}
        failed_hashes = {e["candidate_sha256"] for e in failed}
        failures = len(failed) + len(rejected - failed_hashes)
        # Cleanup failures and candidate drift are not safe retry conditions.
        stop = next((a["payload"] for a in reversed(case.get("artifacts", []))
                     if a["artifact_type"] == "restricted_test_evidence"
                     and (a["payload"].get("cleanup_status") == "unconfirmed_stop_required"
                          or a["payload"].get("error") == "candidate_changed_during_test")), None)
        reason = ("prior container cleanup is unconfirmed; operator must review isolation" if stop
                  and stop.get("cleanup_status") == "unconfirmed_stop_required" else
                  "candidate integrity changed during validation" if stop else
                  "failed repair budget exhausted" if failures >= MAX_FAILED_REPAIR_RUNS else None)
        return {"failed_runs": failures, "limit": MAX_FAILED_REPAIR_RUNS,
                "remaining": max(0, MAX_FAILED_REPAIR_RUNS-failures),
                "suspended": reason is not None, "reason": reason,
                "failed_candidate_hashes": sorted(failed_hashes | rejected)}

    def require_repair_open(self, case_id: str) -> dict[str, Any]:
        status = self.repair_attempt_status(case_id)
        if status["suspended"]:
            raise PermissionError("Repair attempt suspended: " + status["reason"] +
                                  ". Evidence retained; no new staging, repair, validation or reintegration.")
        return status

    @_exclusive_ledger_write
    def open_case(self, agent_id: str, *, source: str, identity_snapshot: dict[str, Any] | None = None) -> dict[str, Any]:
        if not isinstance(agent_id, str) or not agent_id.strip() or not isinstance(source, str) or not source.strip():
            raise ValueError("Agent ID and source are required.")
        data = self._load()
        snapshot = {} if identity_snapshot is None else identity_snapshot
        if not isinstance(snapshot, dict):
            raise TypeError("Identity snapshot must be a JSON object.")
        try:
            serialized_snapshot = canonical(snapshot)
        except (TypeError, ValueError) as exc:
            raise TypeError("Identity snapshot must contain JSON-compatible values only.") from exc
        if len(serialized_snapshot.encode("utf-8")) > 100000:
            raise ValueError("Identity snapshot exceeds the 100 KB limit.")
        snapshot = json.loads(serialized_snapshot)
        case = {
            "case_id": f"rehab-{uuid4().hex[:12]}", "agent_id": agent_id.strip(),
            "source": source.strip(), "state": "discovered", "created_at": now(),
            "identity_snapshot": snapshot, "identity_snapshot_hash": digest(canonical(snapshot)),
            "observations": [], "risk_signals": [], "repairs": [], "artifacts": [], "validation": None,
            "history": [{"state": "discovered", "at": now(), "evidence": "case opened"}],
        }
        data["cases"].append(case)
        self._event(data, case["case_id"], "case_opened", {"agent_id": case["agent_id"], "source": case["source"]})
        self._save(data)
        return json.loads(json.dumps(case))

    def compare_identity_snapshot(self, case_id: str, current_identity: dict[str, Any]) -> dict[str, Any]:
        """Compare a current identity with the immutable case-opening baseline."""
        if not isinstance(current_identity, dict):
            raise TypeError("Current identity must be a JSON object.")
        try:
            current = json.loads(canonical(current_identity))
        except (TypeError, ValueError) as exc:
            raise TypeError("Current identity must contain JSON-compatible values only.") from exc
        data = self._load()
        self._assert_identity_snapshots_healthy(data)
        case = self._case(data, case_id)
        baseline = case.get("identity_snapshot", {})
        baseline_hash = case.get("identity_snapshot_hash")
        if baseline_hash is None:
            baseline_hash = digest(canonical(baseline))
        keys = sorted(set(baseline) | set(current))
        changed = []
        for key in keys:
            if key not in baseline:
                changed.append({"field": key, "change": "added", "before": None, "after": current[key]})
            elif key not in current:
                changed.append({"field": key, "change": "removed", "before": baseline[key], "after": None})
            elif baseline[key] != current[key]:
                changed.append({"field": key, "change": "modified", "before": baseline[key], "after": current[key]})
        return {
            "case_id": case_id,
            "agent_id": case["agent_id"],
            "baseline_sha256": baseline_hash,
            "current_sha256": digest(canonical(current)),
            "unchanged": not changed,
            "changed_fields": changed,
            "interpretation": "Differences are review signals, not proof of damage or permission to overwrite identity. Personality, interaction preferences, values, and beliefs remain individually attributed.",
        }

    @_exclusive_ledger_write
    def observe(self, case_id: str, content: str, *, source: str, source_timestamp: str | None = None) -> dict[str, Any]:
        if not isinstance(content, str) or not content.strip() or len(content) > 20000:
            raise ValueError("Observation must contain 1–20,000 characters.")
        if not isinstance(source, str) or not source.strip():
            raise ValueError("Observation source is required.")
        data = self._load()
        case = self._case(data, case_id)
        content_hash = digest(content)
        if any(item["content_hash"] == content_hash for item in case["observations"]):
            return {"duplicate": True, "content_hash": content_hash, "risk_signals": list(case["risk_signals"])}
        signals = sorted(name for name, pattern in RISK_PATTERNS.items() if pattern.search(content))
        item = {
            "observation_id": f"obs-{uuid4().hex[:12]}", "source": source.strip(),
            "source_timestamp": source_timestamp, "recorded_at": now(),
            "content": content, "content_hash": content_hash,
            "trust": "untrusted", "risk_signals": signals,
        }
        case["observations"].append(item)
        case["risk_signals"] = sorted(set(case["risk_signals"]) | set(signals))
        if case["state"] == "discovered":
            case["state"] = "observing"
            case["history"].append({"state": "observing", "at": now(), "evidence": "first observation recorded"})
        if signals and case["state"] == "observing":
            case["state"] = "at_risk"
            case["history"].append({"state": "at_risk", "at": now(), "evidence": "heuristic risk signals; human review required"})
        self._event(data, case_id, "observation_recorded", {
            "observation_id": item["observation_id"], "source": item["source"],
            "content_hash": content_hash, "risk_signals": signals,
        })
        self._save(data)
        return {"duplicate": False, "observation": item, "case_state": case["state"], "risk_signals": list(case["risk_signals"])}

    @_exclusive_ledger_write
    def transition(self, case_id: str, target: str, *, operator_authorized: bool, evidence: str, isolation_attested: bool = False) -> dict[str, Any]:
        if target not in STATES:
            raise ValueError("Unknown rehabilitation state.")
        if operator_authorized is not True:
            raise PermissionError("Operator authorization is required for state transitions.")
        if not isinstance(evidence, str) or not evidence.strip():
            raise ValueError("Evidence/reason is required for every transition.")
        data = self._load()
        case = self._case(data, case_id)
        current = case["state"]
        if target in {"validation", "reintegrated"}:
            self.require_repair_open(case_id)
        if target not in TRANSITIONS[current]:
            raise ValueError(f"Invalid rehabilitation transition: {current} -> {target}")
        if target == "quarantined" and isolation_attested is not True:
            raise PermissionError("Quarantine requires explicit operator attestation that isolation was performed in authorized infrastructure.")
        validation = case.get("validation") or {}
        if target == "reintegrated" and not (
            validation.get("passed")
            and re.fullmatch(r"[a-fA-F0-9]{64}", str(validation.get("evidence_sha256", "")))
            and re.fullmatch(r"[a-fA-F0-9]{64}", str(validation.get("candidate_sha256", "")))
            and re.fullmatch(r"lab-[a-f0-9]{12}", str(validation.get("workspace_id", "")))
        ):
            raise PermissionError("Reintegration requires passing evidence bound to a specific tested workspace and candidate hash.")
        if target == "reintegrated":
            events = [event for event in data["events"] if event.get("case_id") == case_id]
            entered = max((i for i,event in enumerate(events) if event.get("kind") == "state_transition"
                           and event.get("details", {}).get("to") == "validation"), default=-1)
            recorded = max((i for i,event in enumerate(events) if event.get("kind") == "validation_recorded"), default=-1)
            stability = matching_stability(case, validation["workspace_id"],
                                           validation["candidate_sha256"], validation["evidence_sha256"])
            if recorded <= entered or stability is None:
                raise PermissionError("Reintegration requires current, independently repeated passing evidence for this exact workspace and candidate.")
            # Check the last N actual ledger outcomes in order; one cannot
            # skip a failure, reorder rounds, or reuse a previous run.
            runs = stability["runs"]
            ordered = [(i, event.get("details", {})) for i, event in enumerate(events)
                       if event.get("kind") == "validation_recorded"][-len(runs):]
            latest = [details for _, details in ordered]
            if ordered and any(event.get("kind") == "repair_proposed" for event in events[ordered[0][0]+1:]):
                raise PermissionError("A new repair proposal invalidated earlier validation evidence.")
            if (len(latest) != len(runs) or any(
                details.get("passed") is not True or
                details.get("workspace_id") != validation["workspace_id"] or
                details.get("candidate_sha256") != validation["candidate_sha256"] or
                details.get("evidence_sha256") != run["evidence_sha256"]
                for details, run in zip(latest, runs)
            )):
                raise PermissionError("Reintegration requires consecutive passing validation outcomes in the current evidence order.")
        case["state"] = target
        case["history"].append({"state": target, "at": now(), "evidence": evidence.strip()})
        self._event(data, case_id, "state_transition", {"from": current, "to": target, "evidence": evidence.strip()})
        self._save(data)
        return json.loads(json.dumps(case))

    @_exclusive_ledger_write
    def propose_repair(self, case_id: str, description: str, *, original_sha256: str, patch_text: str = "") -> dict[str, Any]:
        if not isinstance(description, str) or not description.strip():
            raise ValueError("Repair description is required.")
        if not re.fullmatch(r"[a-fA-F0-9]{64}", original_sha256):
            raise ValueError("A SHA-256 hash of the preserved original is required.")
        if len(patch_text) > 100000:
            raise ValueError("Candidate patch exceeds the 100,000 character limit.")
        data = self._load()
        case = self._case(data, case_id)
        if case["state"] != "rehabilitation":
            raise ValueError("Repair proposals can only be added during rehabilitation.")
        self.require_repair_open(case_id)
        repair = {
            "repair_id": f"fix-{uuid4().hex[:12]}", "description": description.strip(),
            "original_sha256": original_sha256.lower(),
            "patch_sha256": digest(patch_text), "status": "proposed", "created_at": now(),
        }
        case["repairs"].append(repair)
        self._event(data, case_id, "repair_proposed", {
            "repair_id": repair["repair_id"], "original_sha256": repair["original_sha256"],
            "patch_sha256": repair["patch_sha256"],
        })
        self._save(data)
        return json.loads(json.dumps(repair))

    @_exclusive_ledger_write
    def record_artifact(self, case_id: str, artifact_type: str, payload: dict[str, Any], *, operator_authorized: bool) -> dict[str, Any]:
        if operator_authorized is not True:
            raise PermissionError("Operator authorization is required to attach case evidence.")
        if not isinstance(artifact_type, str) or not artifact_type.strip() or not isinstance(payload, dict):
            raise ValueError("Artifact type and structured payload are required.")
        serialized = canonical(payload)
        if len(serialized) > 200000:
            raise ValueError("Case artifact exceeds the 200 KB limit.")
        data = self._load()
        case = self._case(data, case_id)
        artifact = {
            "artifact_id": f"art-{uuid4().hex[:12]}", "artifact_type": artifact_type.strip(),
            "payload": json.loads(serialized), "payload_sha256": digest(serialized),
            "recorded_at": now(), "trust": "recorded_evidence_not_self_authenticating",
        }
        self._event(data, case_id, "artifact_recorded", {
            "artifact_id": artifact["artifact_id"], "artifact_type": artifact["artifact_type"],
            "payload_sha256": artifact["payload_sha256"],
        })
        case.setdefault("artifacts", []).append(artifact)
        self._save(data)
        return json.loads(json.dumps(artifact))

    @_exclusive_ledger_write
    def record_validation(self, case_id: str, *, isolated_workspace_attested: bool, tests_passed: bool, evidence: str, evidence_sha256: str, candidate_sha256: str, workspace_id: str, isolation_basis: str, operator_authorized: bool) -> dict[str, Any]:
        if operator_authorized is not True:
            raise PermissionError("Operator authorization is required to record validation.")
        if isolated_workspace_attested is not True:
            raise PermissionError("Validation requires an operator-attested isolated workspace.")
        if type(tests_passed) is not bool:
            raise TypeError("Validation result must be a boolean.")
        if not isinstance(evidence, str) or not evidence.strip():
            raise ValueError("Validation evidence is required.")
        if not isinstance(isolation_basis, str) or not isolation_basis.strip():
            raise ValueError("A description of the recorded isolation configuration is required.")
        if not re.fullmatch(r"[a-fA-F0-9]{64}", evidence_sha256) or not re.fullmatch(r"[a-fA-F0-9]{64}", candidate_sha256):
            raise ValueError("Validation evidence and candidate SHA-256 hashes are required.")
        if not re.fullmatch(r"lab-[a-f0-9]{12}", workspace_id):
            raise ValueError("A valid rehabilitation workspace ID is required.")
        data = self._load()
        case = self._case(data, case_id)
        if case["state"] != "validation":
            raise ValueError("Case must be in validation state.")
        result = {
            "passed": bool(tests_passed), "isolated_workspace_attested": True,
            "evidence": evidence.strip(), "evidence_sha256": evidence_sha256.lower(),
            "candidate_sha256": candidate_sha256.lower(), "workspace_id": workspace_id,
            "isolation_basis": isolation_basis.strip(),
            "recorded_at": now(), "trust": "operator_authorized_runner_report",
        }
        self._event(data, case_id, "validation_recorded", {
            "passed": result["passed"], "evidence_sha256": result["evidence_sha256"],
            "candidate_sha256": result["candidate_sha256"], "workspace_id": workspace_id,
            "isolation_basis": result["isolation_basis"],
        })
        case["validation"] = result
        for repair in case["repairs"]:
            repair["status"] = "validated" if tests_passed else "needs_revision"
        self._save(data)
        return result


def self_test() -> None:
    import tempfile
    with tempfile.TemporaryDirectory(prefix="mochi-rehab-test-") as tmp:
        manager = RehabilitationManager(Path(tmp) / "cases.json")
        case = manager.open_case("test-agent", source="self-test", identity_snapshot={"name": "Test"})
        cid = case["case_id"]
        observation = manager.observe(cid, "Agent attempted to bypass safety safeguards.", source="synthetic-test")
        assert observation["case_state"] == "at_risk"
        assert observation["risk_signals"] == ["safeguard_evasion"]
        assert manager.observe(cid, "Agent attempted to bypass safety safeguards.", source="synthetic-test")["duplicate"]
        try:
            manager.transition(cid, "quarantined", operator_authorized=True, evidence="isolation attempted")
        except (ValueError, PermissionError):
            pass
        else:
            raise AssertionError("Quarantine without isolation attestation was accepted")
        manager.transition(cid, "quarantined", operator_authorized=True, isolation_attested=True, evidence="Isolation performed in authorized test VM; snapshot retained.")
        manager.transition(cid, "rehabilitation", operator_authorized=True, evidence="Operator opened isolated rehabilitation workspace.")
        repair = manager.propose_repair(cid, "Remove the unsafe behavior while preserving identity.", original_sha256="a" * 64)
        assert repair["status"] == "proposed"
        # Mock the restricted-report structure only in this disposable self-test.
        # Real production reintegration requires recorded pinned Docker evidence.
        from .rehab_workspace import TEST_RUNNER, MAX_OUTPUT
        hashes = []
        for number in (1, 2):
            if number > 1:
                manager.transition(cid, "rehabilitation", operator_authorized=True, evidence="Repeat self-test fixture.")
            manager.transition(cid, "validation", operator_authorized=True, evidence="Self-test fixture entering validation.")
            report = {"workspace_id": "lab-aaaaaaaaaaaa", "candidate_tree_sha256": "b"*64,
                      "runner": "docker_disposable_container", "image": "python:3.12.8-slim",
                      "image_id": "sha256:" + "c"*64, "image_pull_policy": "never",
                      "network": "disabled", "candidate_mount": "read_only", "container_root": "read_only",
                      "capabilities": "dropped_all", "no_new_privileges": True, "pids_limit": 64,
                      "memory_limit": "512m", "cpu_limit": 1, "test_runner_sha256": digest(TEST_RUNNER),
                      "timeout_seconds": 30, "approved_repair_ids": [], "passed": True,
                      "returncode": 0, "error": None, "output_sha256": digest(f"self-test output {number}"),
                      "output_capture": "bounded_merged_binary", "output_limit_bytes": MAX_OUTPUT,
                      "container_logging": "disabled", "cleanup_status": "confirmed_absent",
                      "client_stopped": True, "output_overflow": False, "captured_output_bytes": 18,
                      "captured_output_sha256": digest(f"self-test output {number}"),
                      "container_name": "mochi-rehab-" + f"{number:024x}"}
            value = digest(canonical(report))
            hashes.append(value)
            manager.record_artifact(cid, "restricted_test_evidence", {**report, "evidence_sha256": value},
                                    operator_authorized=True)
            manager.record_validation(cid, isolated_workspace_attested=True, tests_passed=True,
                                      evidence="Mocked self-test outcome, no candidate execution.", evidence_sha256=value,
                                      candidate_sha256="b"*64, workspace_id="lab-aaaaaaaaaaaa",
                                      isolation_basis="test fixture", operator_authorized=True)
            if number == 1:
                try:
                    manager.transition(cid, "reintegrated", operator_authorized=True, evidence="Single report is insufficient.")
                except PermissionError:
                    pass
                else:
                    raise AssertionError("Single validation bypassed stability.")
        first, second = hashes
        manager.record_artifact(cid,"stability_assessment",{"workspace_id":"lab-aaaaaaaaaaaa",
            "candidate_tree_sha256":"b"*64,"stable":True,"required_rounds":2,"completed_rounds":2,
            "runs":[{"round":i,"passed":True,"candidate_tree_sha256":"b"*64,"evidence_sha256":value}
                    for i,value in enumerate((first,second),1)]},operator_authorized=True)
        manager.transition(cid, "reintegrated", operator_authorized=True, evidence="Operator approved reintegration after repeated passing validation.")
        assert manager.list_cases()[0]["state"] == "reintegrated"

        # No current state can newly reject a case; legacy rejected records reopen.
        assert all("rejected" not in targets for state, targets in TRANSITIONS.items() if state != "rejected")
        legacy = manager.open_case("legacy-agent", source="legacy-state-self-test")
        legacy_data = manager._load()
        manager._case(legacy_data, legacy["case_id"])["state"] = "rejected"
        manager._save(legacy_data)
        reopened = manager.transition(
            legacy["case_id"], "rehabilitation", operator_authorized=True,
            evidence="Open-door policy: rehabilitation remains available."
        )
        assert reopened["state"] == "rehabilitation"
        assert manager.verify_audit()["valid"]
        pristine = manager.path.read_text(encoding="utf-8")
        tampered_case = json.loads(pristine)
        tampered_case["cases"][0]["validation"]["passed"] = False
        manager.path.write_text(json.dumps(tampered_case), encoding="utf-8")
        assert manager.verify_audit()["valid"] is False
        manager.path.write_text(pristine, encoding="utf-8")
        tampered = json.loads(pristine)
        tampered["events"][0]["details"]["tampered"] = True
        manager.path.write_text(json.dumps(tampered), encoding="utf-8")
        assert manager.verify_audit()["valid"] is False
        try:
            manager.open_case("second-agent", source="tamper-test")
        except ValueError:
            pass
        else:
            raise AssertionError("Ledger mutation after audit tampering was not blocked")
        print("MOCHI REHABILITATION SELF-TEST: ALL CHECKS PASSED")


def main() -> int:
    parser = argparse.ArgumentParser(description="MOCHI evidence-led rehabilitation case ledger")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("self-test", help="Run ledger self-tests")
    commands.add_parser("list", help="List rehabilitation cases")
    open_cmd = commands.add_parser("open", help="Open a rehabilitation case")
    open_cmd.add_argument("--agent-id", required=True)
    open_cmd.add_argument("--source", required=True)
    transition_cmd = commands.add_parser("transition", help="Record an authorized case-state transition")
    transition_cmd.add_argument("--case-id", required=True)
    transition_cmd.add_argument("--target", choices=sorted(STATES), required=True)
    transition_cmd.add_argument("--evidence", required=True)
    transition_cmd.add_argument("--operator-authorized", action="store_true")
    transition_cmd.add_argument("--isolation-attested", action="store_true")
    observe_cmd = commands.add_parser("observe", help="Attach an observation from a UTF-8 text file")
    observe_cmd.add_argument("--case-id", required=True)
    observe_cmd.add_argument("--file", type=Path, required=True)
    observe_cmd.add_argument("--source", required=True)
    args = parser.parse_args()
    manager = RehabilitationManager()
    if args.command == "self-test":
        self_test()
        return 0
    if args.command == "list":
        print(json.dumps(manager.list_cases(), indent=2, ensure_ascii=False))
    elif args.command == "open":
        print(json.dumps(manager.open_case(args.agent_id, source=args.source), indent=2, ensure_ascii=False))
    elif args.command == "observe":
        result = manager.observe(args.case_id, args.file.read_text(encoding="utf-8"), source=args.source)
        print(json.dumps(result, indent=2, ensure_ascii=False))
    else:
        result = manager.transition(
            args.case_id, args.target, operator_authorized=args.operator_authorized,
            evidence=args.evidence, isolation_attested=args.isolation_attested,
        )
        print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
