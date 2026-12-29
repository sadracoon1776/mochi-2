"""Operator-maintained reviewer identities for task-result governance.

Registration records an operator's declaration of reviewer identity and type.
It is not cryptographic authentication and does not establish trustworthiness.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

PATH = "verification/reviewers.json"
MAX_REVIEWERS = 100


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class ReviewerRegistry:
    def __init__(self, workspace: Any) -> None:
        self.workspace = workspace

    def _load(self) -> dict[str, Any]:
        try:
            raw = self.workspace.read_file(PATH)["content"]
        except KeyError:
            return {"reviewers": []}
        try:
            data = json.loads(raw)
        except (TypeError, ValueError) as exc:
            raise ValueError("Reviewer registry is invalid JSON.") from exc
        if (
            not isinstance(data, dict)
            or not isinstance(data.get("reviewers"), list)
            or len(data["reviewers"]) > MAX_REVIEWERS
            or not all(isinstance(item, dict) for item in data["reviewers"])
        ):
            raise ValueError("Reviewer registry has an invalid structure.")
        return data

    def register(
        self,
        reviewer_id: str,
        reviewer_type: str,
        *,
        registered_by: str,
        operator_authorized: bool,
    ) -> dict[str, Any]:
        if operator_authorized is not True:
            raise PermissionError("Operator authorization is required to register a reviewer.")
        if not isinstance(reviewer_id, str) or not reviewer_id.strip() or len(reviewer_id.strip()) > 128:
            raise ValueError("Reviewer ID must contain 1–128 characters.")
        if reviewer_type not in {"human", "independent_system"}:
            raise ValueError("Reviewer type must be human or independent_system.")
        if not isinstance(registered_by, str) or not registered_by.strip() or len(registered_by.strip()) > 128:
            raise ValueError("Registrar identity must contain 1–128 characters.")
        data = self._load()
        existing = next(
            (item for item in data["reviewers"] if item.get("reviewer_id", "").casefold() == reviewer_id.strip().casefold()),
            None,
        )
        if existing:
            if existing.get("reviewer_type") != reviewer_type:
                raise ValueError("Reviewer identity is already registered with a different type.")
            return dict(existing)
        if len(data["reviewers"]) >= MAX_REVIEWERS:
            raise ValueError("Reviewer registry has reached its record limit.")
        record = {
            "reviewer_id": reviewer_id.strip(),
            "reviewer_type": reviewer_type,
            "registered_by": registered_by.strip(),
            "registered_at": _now(),
            "enabled": True,
        }
        data["reviewers"].append(record)
        self.workspace.write_file(PATH, json.dumps(data, ensure_ascii=False, indent=2), overwrite=True)
        return dict(record)

    def require(self, reviewer_id: str, reviewer_type: str) -> dict[str, Any]:
        record = next(
            (item for item in self._load()["reviewers"]
             if item.get("reviewer_id", "").casefold() == reviewer_id.casefold()),
            None,
        )
        if (
            not isinstance(record, dict)
            or record.get("enabled") is not True
            or record.get("reviewer_type") != reviewer_type
        ):
            raise PermissionError("Reviewer must be enabled and registered with the declared identity type.")
        return dict(record)
