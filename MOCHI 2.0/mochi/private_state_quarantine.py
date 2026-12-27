"""Separate, bounded inbox for restored private-state review candidates.

Entries are inert data. This module deliberately provides no accept/promote
operation and never writes to the active lesson ledger or objective store.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .core import atomic_json_write, read_json

MAX_INBOX_RECORDS = 1000
MAX_INBOX_BYTES = 2_000_000


class PrivateStateQuarantine:
    """Persist restored lessons/objectives as untrusted, non-active candidates."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = path or Path("data/private_state_quarantine.json")

    def list(self, *, agent_id: str | None = None) -> list[dict[str, Any]]:
        if agent_id is not None and (not isinstance(agent_id, str) or not agent_id.strip()):
            raise ValueError("Private-state quarantine agent ID is invalid.")
        if self.path.exists() and self.path.stat().st_size > MAX_INBOX_BYTES:
            raise ValueError("Private-state quarantine size limit exceeded.")
        records = read_json(self.path, [])
        if not isinstance(records, list) or len(records) > MAX_INBOX_RECORDS:
            raise ValueError("Private-state quarantine must be a bounded JSON list.")
        base_fields = {
            "quarantine_id", "agent_id", "record_type", "record_id", "source",
            "created_at", "content", "original_status", "status", "trust",
        }
        seen_ids: set[str] = set()
        for item in records:
            if not isinstance(item, dict):
                raise ValueError("Private-state quarantine entries must be objects.")
            record_type = item.get("record_type")
            if not isinstance(record_type, str) or record_type not in {"lesson", "objective", "lesson_proposal"}:
                raise ValueError("Private-state quarantine record type is invalid.")
            required = base_fields | ({"category", "evidence"} if record_type == "lesson_proposal" else set())
            if set(item) != required:
                raise ValueError("Private-state quarantine record fields are invalid.")
            if any(not isinstance(item.get(key), str) for key in required):
                raise ValueError("Private-state quarantine record values must be text.")
            if any(not item[key].strip() for key in (
                "quarantine_id", "agent_id", "record_id", "source", "created_at", "content"
            )):
                raise ValueError("Private-state quarantine identity and content are required.")
            quarantine_id = item["quarantine_id"]
            if quarantine_id in seen_ids:
                raise ValueError("Private-state quarantine IDs must be unique.")
            seen_ids.add(quarantine_id)
            if item["status"] != "untrusted_quarantined" or item["trust"] != "untrusted":
                raise ValueError("Private-state quarantine records must remain untrusted.")
            limits = {
                "quarantine_id": 512, "agent_id": 128, "record_id": 128,
                "source": 256, "created_at": 40, "content": 20000,
                "original_status": 64, "status": 32, "trust": 32,
                "category": 80, "evidence": 5000,
            }
            if any(len(item[key]) > limit for key, limit in limits.items() if key in item):
                raise ValueError("Private-state quarantine record field exceeds its limit.")
        if agent_id is not None:
            records = [item for item in records if item.get("agent_id") == agent_id]
        return json.loads(json.dumps(records, ensure_ascii=False))



    def export_snapshot_records(self, *, agent_id: str) -> dict[str, list[dict[str, str]]]:
        """Return quarantined review candidates in the encrypted snapshot schema."""
        records = self.list(agent_id=agent_id)
        result: dict[str, list[dict[str, str]]] = {
            "lessons": [], "objectives": [], "pending_proposals": []
        }
        for item in records:
            if item.get("status") != "untrusted_quarantined" or item.get("trust") != "untrusted":
                continue
            if item.get("record_type") == "lesson":
                result["lessons"].append({
                    "record_id": item["record_id"], "source": item["source"],
                    "created_at": item["created_at"], "content": item["content"],
                    "status": "accepted",
                })
            elif item.get("record_type") == "objective":
                result["objectives"].append({
                    "record_id": item["record_id"], "source": item["source"],
                    "created_at": item["created_at"], "content": item["content"],
                    "status": "active_untrusted",
                })
            elif item.get("record_type") == "lesson_proposal":
                result["pending_proposals"].append({
                    "proposal_id": item["record_id"], "proposed_by": item["source"],
                    "lesson": item["content"], "category": item["category"],
                    "evidence": item["evidence"], "created_at": item["created_at"],
                })
        return result

    def export_pending_proposals(self, *, agent_id: str) -> list[dict[str, str]]:
        """Re-serialize only untrusted quarantined proposals for encrypted continuity."""
        exported = []
        for item in self.list(agent_id=agent_id):
            if (
                item.get("record_type") != "lesson_proposal"
                or item.get("status") != "untrusted_quarantined"
                or item.get("trust") != "untrusted"
            ):
                continue
            exported.append({
                "proposal_id": item["record_id"],
                "proposed_by": item["source"],
                "lesson": item["content"],
                "category": item["category"],
                "evidence": item["evidence"],
                "created_at": item["created_at"],
            })
        return exported

    def stage_snapshot_records(self, snapshot: dict[str, Any]) -> dict[str, int]:
        """Atomically stage validated lesson/objective records; duplicates are ignored."""
        from .private_state import validate_state

        clean = validate_state(snapshot)
        existing = self.list()
        known = {item.get("quarantine_id") for item in existing}
        pending: list[dict[str, Any]] = []
        staged = {"lessons": 0, "objectives": 0, "proposals": 0}
        for kind in ("lessons", "objectives"):
            for record in clean[kind]:
                quarantine_id = f"{clean['owner_id']}:{kind}:{record['record_id']}"
                if quarantine_id in known:
                    continue
                item = {
                    "quarantine_id": quarantine_id,
                    "agent_id": clean["owner_id"],
                    "record_type": kind[:-1],
                    "record_id": record["record_id"],
                    "source": record["source"],
                    "created_at": record["created_at"],
                    "content": record["content"],
                    "original_status": record["status"],
                    "status": "untrusted_quarantined",
                    "trust": "untrusted",
                }
                pending.append(item)
                known.add(quarantine_id)
                staged[kind] += 1

        for proposal in clean["pending_proposals"]:
            quarantine_id = f"{clean['owner_id']}:proposals:{proposal['proposed_by']}:{proposal['proposal_id']}"
            if quarantine_id in known:
                continue
            pending.append({
                "quarantine_id": quarantine_id,
                "agent_id": clean["owner_id"],
                "record_type": "lesson_proposal",
                "record_id": proposal["proposal_id"],
                "source": proposal["proposed_by"],
                "created_at": proposal["created_at"],
                "content": proposal["lesson"],
                "category": proposal["category"],
                "evidence": proposal["evidence"],
                "original_status": "pending_review",
                "status": "untrusted_quarantined",
                "trust": "untrusted",
            })
            known.add(quarantine_id)
            staged["proposals"] += 1

        combined = existing + pending
        if len(combined) > MAX_INBOX_RECORDS:
            raise ValueError("Private-state quarantine record limit exceeded.")
        encoded = json.dumps(combined, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        if len(encoded) > MAX_INBOX_BYTES:
            raise ValueError("Private-state quarantine size limit exceeded.")
        if pending:
            atomic_json_write(self.path, combined)
        return staged
