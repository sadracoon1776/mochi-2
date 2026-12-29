"""Append-only, content-addressed evidence snapshots for task verification.

The host supplies the retrieved content. This module does not fetch URLs or
assert that a source is trustworthy; it records provenance and verifies that
the reviewed snapshot has not changed since capture.
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

PATH = "evidence/records.json"
MAX_RECORDS = 500
MAX_CONTENT_CHARS = 50_000
MAX_SOURCE_CHARS = 2_000


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _clean(value: str, label: str, limit: int) -> str:
    if not isinstance(value, str):
        raise TypeError(f"{label} must be text.")
    value = value.strip()
    if not value or len(value) > limit:
        raise ValueError(f"{label} must contain 1–{limit} characters.")
    return value


class EvidenceStore:
    """Persist bounded evidence snapshots and resolve them by stable ID."""

    def __init__(self, workspace: Any) -> None:
        self.workspace = workspace

    def _load(self) -> dict[str, Any]:
        try:
            raw = self.workspace.read_file(PATH)["content"]
        except KeyError:
            return {"records": []}
        try:
            data = json.loads(raw)
        except (TypeError, ValueError) as exc:
            raise ValueError("Evidence register is invalid JSON.") from exc
        if (
            not isinstance(data, dict)
            or not isinstance(data.get("records"), list)
            or len(data["records"]) > MAX_RECORDS
            or not all(isinstance(item, dict) for item in data["records"])
        ):
            raise ValueError("Evidence register has an invalid structure.")
        return data

    def _save(self, data: dict[str, Any]) -> None:
        self.workspace.write_file(
            PATH, json.dumps(data, ensure_ascii=False, indent=2), overwrite=True,
        )

    def capture(
        self,
        content: str,
        *,
        source_uri: str,
        source_type: str,
        captured_by: str,
        operator_authorized: bool,
    ) -> dict[str, Any]:
        """Record the exact content returned by a host-controlled source resolver."""
        if operator_authorized is not True:
            raise PermissionError("Operator authorization is required to register evidence.")
        if not isinstance(content, str) or not content.strip() or len(content) > MAX_CONTENT_CHARS:
            raise ValueError(f"Evidence content must contain 1–{MAX_CONTENT_CHARS} characters.")
        source_uri = _clean(source_uri, "Evidence source", MAX_SOURCE_CHARS)
        source_type = _clean(source_type, "Evidence source type", 80)
        captured_by = _clean(captured_by, "Evidence capture identity", 128)
        data = self._load()
        if len(data["records"]) >= MAX_RECORDS:
            raise ValueError("Evidence register has reached its record limit.")
        digest = hashlib.sha256(content.encode("utf-8")).hexdigest()
        record = {
            "evidence_id": uuid4().hex,
            "source_uri": source_uri,
            "source_type": source_type,
            "captured_by": captured_by,
            "captured_at": _now(),
            "content": content,
            "sha256": digest,
        }
        data["records"].append(record)
        self._save(data)
        return {key: value for key, value in record.items() if key != "content"}

    def resolve(self, evidence_id: str) -> dict[str, Any]:
        """Return a snapshot only when its stored content still matches its digest."""
        if not isinstance(evidence_id, str) or len(evidence_id) != 32:
            raise ValueError("Evidence ID is invalid.")
        record = next(
            (item for item in self._load()["records"] if item.get("evidence_id") == evidence_id),
            None,
        )
        if not isinstance(record, dict):
            raise KeyError(f"Unknown evidence reference: {evidence_id}")
        content = record.get("content")
        if not isinstance(content, str):
            raise ValueError("Evidence content is invalid.")
        actual = hashlib.sha256(content.encode("utf-8")).hexdigest()
        if record.get("sha256") != actual:
            raise PermissionError("Evidence content digest mismatch; the snapshot may have been altered.")
        for field in ("source_uri", "source_type", "captured_by", "captured_at"):
            _clean(record.get(field), f"Evidence {field}", MAX_SOURCE_CHARS)
        return json.loads(json.dumps(record, ensure_ascii=False))

    def list_records(self) -> list[dict[str, Any]]:
        return [
            {key: value for key, value in item.items() if key != "content"}
            for item in self._load()["records"]
        ]
