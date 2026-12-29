"""Quarantine inbox for authenticated inter-agent messages.

Authentication is only sender identity/integrity. Every accepted envelope is
stored as untrusted and awaits an explicit operator review; nothing is routed,
executed, or promoted into memory by this module.
"""
from __future__ import annotations

import hashlib
import json
import threading
from pathlib import Path
from typing import Any

from .core import atomic_json_write, read_json
from .agent_security import SignedAgentMessageGateway

INBOX_FILE = "agent_message_quarantine.json"
MAX_INBOX_RECORDS = 5000
MAX_PAYLOAD_BYTES = 64_000
_LOCK = threading.RLock()


class SignedAgentQuarantineInbox:
    """Verify signed messages, then stage them for human review only."""

    def __init__(
        self,
        gateway: SignedAgentMessageGateway,
        path: Path | None = None,
    ) -> None:
        self.gateway = gateway
        self.path = path or gateway.keys.path.with_name(INBOX_FILE)

    def _load(self) -> dict[str, Any]:
        data = read_json(self.path, {"format": "mochi-agent-quarantine/1", "messages": []})
        if (
            not isinstance(data, dict)
            or data.get("format") != "mochi-agent-quarantine/1"
            or not isinstance(data.get("messages"), list)
            or len(data["messages"]) > MAX_INBOX_RECORDS
            or not all(isinstance(item, dict) for item in data["messages"])
        ):
            raise ValueError("Agent quarantine inbox is malformed.")
        return data

    def receive(self, envelope: dict[str, Any]) -> dict[str, Any]:
        """Authenticate and durably quarantine; never dispatch or trust the payload."""
        verified = self.gateway.verify(envelope)
        payload_bytes = json.dumps(
            verified["payload"], sort_keys=True, separators=(",", ":"),
            ensure_ascii=False, allow_nan=False,
        ).encode("utf-8")
        if len(payload_bytes) > MAX_PAYLOAD_BYTES:
            raise ValueError("Agent message payload exceeds the quarantine limit.")
        record = {
            "message_id": verified["message_id"],
            "sender": verified["sender"],
            "recipient": verified["recipient"],
            "message_type": verified["message_type"],
            "created_at": verified.get("created_at"),
            "received_at": self.gateway.clock().isoformat(),
            "payload": verified["payload"],
            "payload_sha256": hashlib.sha256(payload_bytes).hexdigest(),
            "key_id": verified["authentication"]["key_id"],
            "signature_verified": True,
            "trust": "authenticated_untrusted",
            "status": "pending_operator_review",
            "capabilities_granted": [],
            "execution_authorized": False,
        }
        with _LOCK:
            data = self._load()
            if any(item.get("message_id") == record["message_id"] for item in data["messages"]):
                raise PermissionError("Message already exists in the quarantine inbox.")
            if len(data["messages"]) >= MAX_INBOX_RECORDS:
                raise ValueError("Agent quarantine inbox is full; operator maintenance is required.")
            data["messages"].append(record)
            atomic_json_write(self.path, data)
        return {key: value for key, value in record.items() if key != "payload"} | {
            "payload": json.loads(json.dumps(record["payload"], ensure_ascii=False))
        }

    def list_pending(self, *, recipient: str | None = None) -> list[dict[str, Any]]:
        """List quarantined messages; payloads remain explicitly untrusted."""
        with _LOCK:
            records = self._load()["messages"]
        if recipient is not None:
            records = [item for item in records if item.get("recipient") == recipient]
        return json.loads(json.dumps(
            [item for item in records if item.get("status") == "pending_operator_review"],
            ensure_ascii=False,
        ))

    def decide(
        self,
        message_id: str,
        decision: str,
        *,
        reason: str,
        operator_authorized: bool,
    ) -> dict[str, Any]:
        """Record a review disposition; approval still does not execute the message."""
        if operator_authorized is not True:
            raise PermissionError("Explicit operator authorization is required.")
        if decision not in {"approve_for_manual_use", "reject"}:
            raise ValueError("Decision must be approve_for_manual_use or reject.")
        if not isinstance(reason, str) or not reason.strip() or len(reason) > 2000:
            raise ValueError("A reason of 1–2000 characters is required.")
        with _LOCK:
            data = self._load()
            record = next((item for item in data["messages"] if item.get("message_id") == message_id), None)
            if record is None:
                raise KeyError(message_id)
            if record.get("status") != "pending_operator_review":
                raise ValueError("Only pending messages can be reviewed.")
            record["status"] = "approved_for_manual_use" if decision == "approve_for_manual_use" else "rejected"
            record["review_reason"] = " ".join(reason.split())
            record["reviewed_at"] = self.gateway.clock().isoformat()
            record["execution_authorized"] = False
            record["capabilities_granted"] = []
            atomic_json_write(self.path, data)
            return {key: value for key, value in record.items() if key != "payload"}
