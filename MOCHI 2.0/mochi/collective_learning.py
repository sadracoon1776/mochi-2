"""Provenance-preserving, operator-validated cross-agent knowledge packages.

Packages remain quarantined until an independent agent supplies locally
registered evidence and an authorized operator approves the review. Approval
makes a package available for reference only; it never writes private memory,
changes identity, trains a model, or grants execution capabilities.
"""
from __future__ import annotations

import hashlib
import json
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable
from uuid import uuid4

MAX_PACKAGES = 2_000
MAX_CLAIM_CHARS = 2_000
MAX_SUMMARY_CHARS = 8_000
MAX_REFERENCES = 20
_LOCK = threading.RLock()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _clean(value: Any, label: str, maximum: int) -> str:
    if not isinstance(value, str):
        raise TypeError(f"{label} must be text.")
    value = " ".join(value.split())
    if not value or len(value) > maximum:
        raise ValueError(f"{label} must contain 1–{maximum} characters.")
    return value


def _canonical(value: Any) -> bytes:
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")


def _references(value: Any, label: str) -> list[dict[str, str]]:
    if not isinstance(value, list) or not 1 <= len(value) <= MAX_REFERENCES:
        raise ValueError(f"{label} must contain 1–{MAX_REFERENCES} evidence references.")
    result = []
    seen = set()
    required = ("evidence_id", "sha256", "source_uri", "source_type", "captured_at")
    for item in value:
        if not isinstance(item, dict):
            raise ValueError(f"{label} contains a malformed reference.")
        clean = {}
        for field in required:
            clean[field] = _clean(item.get(field), f"{label} {field}", 2_000)
        if len(clean["evidence_id"]) != 32 or len(clean["sha256"]) != 64:
            raise ValueError(f"{label} contains an invalid evidence identifier or digest.")
        if any(c not in "0123456789abcdef" for c in clean["sha256"]):
            raise ValueError(f"{label} contains an invalid evidence digest.")
        if clean["evidence_id"] in seen:
            raise ValueError(f"{label} contains duplicate evidence identifiers.")
        seen.add(clean["evidence_id"])
        result.append(clean)
    return result


class CollectiveKnowledgeStore:
    """Persist immutable package claims with independent review provenance."""

    def __init__(
        self,
        path: Path,
        *,
        evidence_resolver: Callable[[str, dict[str, str]], dict[str, Any]],
    ) -> None:
        if not callable(evidence_resolver):
            raise TypeError("An evidence resolver is required.")
        self.path = Path(path)
        self.evidence_resolver = evidence_resolver

    @staticmethod
    def _validate_package(record: dict[str, Any]) -> None:
        payload = {
            "author_agent_id": record.get("author_agent_id"),
            "claim": record.get("claim"),
            "summary": record.get("summary"),
            "evidence_refs": record.get("evidence_refs"),
        }
        digest = hashlib.sha256(_canonical(payload)).hexdigest()
        if digest != record.get("content_sha256"):
            raise PermissionError("Collective knowledge package digest mismatch.")
        events = record.get("provenance")
        if not isinstance(events, list) or not events:
            raise PermissionError("Collective knowledge provenance chain is missing.")
        previous = None
        for index, event in enumerate(events):
            if not isinstance(event, dict):
                raise PermissionError("Collective knowledge provenance event is malformed.")
            unsigned = {key: value for key, value in event.items() if key != "event_sha256"}
            if index == 0:
                if "previous_event_sha256" in unsigned:
                    raise PermissionError("Initial provenance event has an invalid predecessor.")
            elif unsigned.get("previous_event_sha256") != previous:
                raise PermissionError("Collective knowledge provenance chain is broken.")
            event_digest = hashlib.sha256(_canonical(unsigned)).hexdigest()
            if event.get("event_sha256") != event_digest:
                raise PermissionError("Collective knowledge provenance event digest mismatch.")
            previous = event_digest
        status = record.get("status")
        review = record.get("review")
        if status == "pending_independent_review":
            if review is not None or len(events) != 1 or record.get("trust") != "untrusted":
                raise PermissionError("Pending package review state is inconsistent.")
        elif status in {"validated_for_reference", "rejected"}:
            expected_decision = "validate" if status == "validated_for_reference" else "reject"
            if (
                not isinstance(review, dict)
                or review.get("decision") != expected_decision
                or review.get("reviewer_agent_id") == record.get("author_agent_id")
                or len(events) < 2
                or events[-1].get("event") != "independently_reviewed"
                or events[-1].get("agent_id") != review.get("reviewer_agent_id")
                or events[-1].get("decision") != expected_decision
            ):
                raise PermissionError("Reviewed package state does not match its provenance.")
            expected_trust = "validated_reference" if expected_decision == "validate" else "untrusted"
            if record.get("trust") != expected_trust:
                raise PermissionError("Reviewed package trust label is inconsistent.")
        else:
            raise PermissionError("Collective knowledge package has an unknown lifecycle state.")
        if record.get("execution_authorized") is not False or record.get("memory_write_authorized") is not False:
            raise PermissionError("Collective knowledge package contains an unauthorized capability flag.")

    def _load(self) -> dict[str, Any]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {"schema_version": 1, "packages": []}
        except (OSError, TypeError, ValueError) as exc:
            raise ValueError("Collective knowledge store is unreadable.") from exc
        if (
            not isinstance(data, dict) or data.get("schema_version") != 1
            or not isinstance(data.get("packages"), list)
            or len(data["packages"]) > MAX_PACKAGES
            or not all(isinstance(item, dict) for item in data["packages"])
        ):
            raise ValueError("Collective knowledge store has an invalid structure.")
        for record in data["packages"]:
            self._validate_package(record)
        return data

    def _save(self, data: dict[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_name(self.path.name + ".tmp")
        temporary.write_text(
            json.dumps(data, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        temporary.replace(self.path)

    @staticmethod
    def _verify_refs(agent_id: str, refs: list[dict[str, str]], resolver: Callable) -> None:
        for reference in refs:
            try:
                record = resolver(agent_id, reference)
            except (KeyError, ValueError) as exc:
                raise PermissionError(
                    "Evidence reference is not available to the reviewing agent."
                ) from exc
            if not isinstance(record, dict):
                raise PermissionError("Evidence resolver did not return a verified record.")
            for field in ("evidence_id", "sha256", "source_uri", "source_type", "captured_at"):
                if record.get(field) != reference[field]:
                    raise PermissionError("Evidence reference provenance does not match its registered snapshot.")

    def publish(
        self,
        author_agent_id: str,
        claim: str,
        summary: str,
        evidence_refs: list[dict[str, Any]],
    ) -> dict[str, Any]:
        author = _clean(author_agent_id, "Author agent ID", 128)
        claim = _clean(claim, "Knowledge claim", MAX_CLAIM_CHARS)
        summary = _clean(summary, "Knowledge summary", MAX_SUMMARY_CHARS)
        refs = _references(evidence_refs, "Author evidence")
        self._verify_refs(author, refs, self.evidence_resolver)
        payload = {
            "author_agent_id": author,
            "claim": claim,
            "summary": summary,
            "evidence_refs": refs,
        }
        digest = hashlib.sha256(_canonical(payload)).hexdigest()
        published_at = _now()
        initial_event = {
            "event": "published",
            "agent_id": author,
            "at": published_at,
            "content_sha256": digest,
        }
        initial_event["event_sha256"] = hashlib.sha256(_canonical(initial_event)).hexdigest()
        record = {
            "package_id": "knowledge-" + uuid4().hex,
            "schema_version": 1,
            **payload,
            "content_sha256": digest,
            "created_at": published_at,
            "status": "pending_independent_review",
            "provenance": [initial_event],
            "review": None,
            "trust": "untrusted",
            "execution_authorized": False,
            "memory_write_authorized": False,
        }
        with _LOCK:
            data = self._load()
            if len(data["packages"]) >= MAX_PACKAGES:
                raise ValueError("Collective knowledge package store is full.")
            data["packages"].append(record)
            self._save(data)
        return json.loads(json.dumps(record, ensure_ascii=False))

    def review(
        self,
        package_id: str,
        reviewer_agent_id: str,
        reviewer_evidence_refs: list[dict[str, Any]],
        *,
        decision: str,
        reason: str,
        operator_authorized: bool,
    ) -> dict[str, Any]:
        if operator_authorized is not True:
            raise PermissionError("Explicit operator authorization is required for collective knowledge review.")
        reviewer = _clean(reviewer_agent_id, "Reviewer agent ID", 128)
        if decision not in {"validate", "reject"}:
            raise ValueError("Decision must be validate or reject.")
        reason = _clean(reason, "Review reason", 2_000)
        refs = _references(reviewer_evidence_refs, "Independent reviewer evidence")
        with _LOCK:
            data = self._load()
            target = next((item for item in data["packages"] if item.get("package_id") == package_id), None)
            if target is None:
                raise KeyError(package_id)
            if target.get("status") != "pending_independent_review":
                raise ValueError("Only packages pending independent review can be decided.")
            if target.get("author_agent_id") == reviewer:
                raise PermissionError("An author cannot independently review their own package.")
            payload = {
                "author_agent_id": target["author_agent_id"],
                "claim": target["claim"],
                "summary": target["summary"],
                "evidence_refs": target["evidence_refs"],
            }
            actual = hashlib.sha256(_canonical(payload)).hexdigest()
            if actual != target.get("content_sha256"):
                raise PermissionError("Package content digest mismatch; review is blocked.")
            # Reviewer evidence is resolved from the reviewer's own isolated workspace.
            self._verify_refs(reviewer, refs, self.evidence_resolver)
            at = _now()
            target["status"] = "validated_for_reference" if decision == "validate" else "rejected"
            target["review"] = {
                "decision": decision,
                "reviewer_agent_id": reviewer,
                "reason": reason,
                "evidence_refs": refs,
                "reviewed_at": at,
                "operator_authorized": True,
            }
            review_event = {
                "event": "independently_reviewed",
                "agent_id": reviewer,
                "at": at,
                "decision": decision,
                "evidence_refs": refs,
                "previous_event_sha256": target["provenance"][-1]["event_sha256"],
            }
            review_event["event_sha256"] = hashlib.sha256(_canonical(review_event)).hexdigest()
            target["provenance"].append(review_event)
            # Validation is deliberately reference-only, never an authority grant.
            target["trust"] = "validated_reference" if decision == "validate" else "untrusted"
            target["execution_authorized"] = False
            target["memory_write_authorized"] = False
            self._save(data)
            return json.loads(json.dumps(target, ensure_ascii=False))

    def list_packages(self, *, status: str | None = None) -> list[dict[str, Any]]:
        if status is not None and status not in {
            "pending_independent_review", "validated_for_reference", "rejected",
        }:
            raise ValueError("Unknown collective knowledge package status.")
        records = self._load()["packages"]
        return [
            json.loads(json.dumps(item, ensure_ascii=False))
            for item in records if status is None or item.get("status") == status
        ]

    def get_validated(self, package_id: str) -> dict[str, Any]:
        record = next(
            (item for item in self._load()["packages"] if item.get("package_id") == package_id),
            None,
        )
        if record is None:
            raise KeyError(package_id)
        if record.get("status") != "validated_for_reference":
            raise PermissionError("Only independently validated reference packages are available.")
        return json.loads(json.dumps(record, ensure_ascii=False))
