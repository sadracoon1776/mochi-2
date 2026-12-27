"""One place for proposals, owner decisions and history (links and skills)."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any
from uuid import uuid4

from .core import atomic_json_write, read_json, utc_now


class Registry:
    """Items and their history, saved together so one can't be written without the other."""

    def __init__(self, memory_store: Any) -> None:
        self.path = Path(memory_store.path).with_name("learning.json")

    def _read(self) -> dict[str, list]:
        return read_json(self.path, {"items": [], "history": []})

    def items(self, owner: str, kind: str | None = None, status: str | None = None) -> list[dict]:
        return [i for i in self._read()["items"] if i["owner"] == owner
                and kind in (None, i["kind"]) and status in (None, i["status"])]

    def history(self, owner: str) -> list[dict]:
        return [h for h in self._read()["history"] if h["owner"] == owner]

    def propose(self, owner: str, kind: str, data: dict, *, by: str, why: str, key: Any) -> dict | None:
        """None if the same thing is already waiting, in use, rejected or retired."""
        state = self._read()
        fingerprint = hashlib.sha256(json.dumps([kind, key], sort_keys=True).encode()).hexdigest()
        if any(i["owner"] == owner and i["fingerprint"] == fingerprint for i in state["items"]):
            return None
        item = {"id": uuid4().hex[:12], "owner": owner, "kind": kind, "status": "proposed",
                "fingerprint": fingerprint, "data": data, "by": by, "why": why, "created": utc_now()}
        state["items"].append(item)
        self._log(state, item, "proposed", by)
        return item

    def enrich_proposal(self, owner: str, item_id: str, **fields: Any) -> dict:
        """Attach inert evidence metadata to a pending proposal; never change its status."""
        allowed = {"evidence_details", "corrections", "failures"}
        if not fields or set(fields) - allowed:
            raise ValueError("Only evidence metadata may be added to a pending proposal.")
        state = self._read()
        for item in state["items"]:
            if item["id"] == item_id and item["owner"] == owner and item["status"] == "proposed":
                item["data"].update(fields)
                atomic_json_write(self.path, state)
                return item
        raise KeyError(item_id)

    def set_status(self, owner: str, item_id: str, status: str, *, reason: str | None = None) -> dict:
        """Only owner commands call this; model output never does."""
        if status not in {"approved", "rejected", "retired"}:
            raise ValueError("Unknown status.")
        if reason is not None and (not isinstance(reason, str) or not reason.strip() or len(reason) > 2000):
            raise ValueError("Decision reason must contain 1–2000 characters.")
        state = self._read()
        for item in state["items"]:
            if item["id"] == item_id and item["owner"] == owner:
                previous = item["status"]
                allowed = (
                    previous == "proposed"
                    or (previous == "approved" and status == "retired")
                )
                if not allowed:
                    raise ValueError(
                        "Rejected and retired items are terminal; approved items may only be retired. "
                        "Use the explicit skill rollback path to restore an earlier approved skill."
                    )
                item["status"] = status
                self._log(state, item, f"{previous} -> {status}", "owner", decision_reason=reason)
                return item
        raise KeyError(item_id)

    def restore_retired_skill(self, owner: str, item_id: str) -> dict:
        """Explicit rollback for a skill version that was approved before retirement."""
        state = self._read()
        target = next((item for item in state["items"]
                       if item.get("id") == item_id and item.get("owner") == owner), None)
        if target is None:
            raise KeyError(item_id)
        if target.get("kind") != "skill" or target.get("status") != "retired":
            raise ValueError("Only a retired skill version can be restored.")
        previously_approved = any(
            event.get("owner") == owner and event.get("item") == item_id
            and event.get("change", "").endswith("-> approved")
            for event in state["history"]
        )
        if not previously_approved:
            raise ValueError("A skill must have been approved before it can be restored.")
        name = str(target.get("data", {}).get("name", "")).casefold()
        for item in state["items"]:
            if (item.get("owner") == owner and item.get("kind") == "skill"
                    and str(item.get("data", {}).get("name", "")).casefold() == name
                    and item.get("status") == "approved"):
                item["status"] = "retired"
                self._log(state, item, "approved -> retired", "owner_rollback")
        target["status"] = "approved"
        self._log(state, target, "retired -> approved", "owner_rollback")
        return target

    def _log(self, state: dict, item: dict, change: str, by: str, *, decision_reason: str | None = None) -> None:
        state["history"].append({"owner": item["owner"], "item": item["id"], "kind": item["kind"],
                                 "change": change, "by": by, "why": item["why"],
                                 "decision_reason": decision_reason, "at": utc_now()})
        atomic_json_write(self.path, state)
