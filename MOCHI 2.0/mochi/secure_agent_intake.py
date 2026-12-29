"""Authenticated remote-message intake into MOCHI's untrusted quarantine.

This adapter is deliberately not an execution router. A valid signature proves
which enrolled key sent a message and that its contents were not altered; it
does not make the payload trusted or grant capabilities.
"""
from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any
from uuid import uuid4

from .agent_security import SignedAgentMessageGateway
from .core import atomic_json_write, read_json

MAX_INBOX_ITEMS = 10_000
MAX_RECIPIENT_CHARS = 128
_INBOX_LOCK = threading.RLock()


class SecureAgentMessageInbox:
    """Verify signed messages, bind sender identity, and persist for review only."""

    def __init__(
        self,
        runtime: Any,
        gateway: SignedAgentMessageGateway,
        *,
        recipient_id: str = "mochi-local",
        path: Path | None = None,
    ) -> None:
        if not isinstance(recipient_id, str) or not recipient_id.strip() or len(recipient_id) > MAX_RECIPIENT_CHARS:
            raise ValueError("A local recipient ID of 1–128 characters is required.")
        if not isinstance(gateway, SignedAgentMessageGateway):
            raise TypeError("A SignedAgentMessageGateway is required.")
        self.runtime = runtime
        self.gateway = gateway
        self.recipient_id = recipient_id.strip()
        self.path = path or Path(runtime.registry_path).with_name("agent_message_inbox.json")

    def _load(self) -> list[dict[str, Any]]:
        records = read_json(self.path, [])
        if (
            not isinstance(records, list)
            or len(records) > MAX_INBOX_ITEMS
            or not all(isinstance(item, dict) for item in records)
        ):
            raise ValueError("Agent message inbox is malformed or exceeds its limit.")
        return records

    def receive(self, message: dict[str, Any]) -> dict[str, Any]:
        """Authenticate, bind to a known sender, and quarantine without execution."""
        self.runtime._assert_audit_healthy()
        verified = self.gateway.verify(message)
        sender = verified["sender"]
        if verified["recipient"] != self.recipient_id:
            raise PermissionError("Signed message is addressed to a different recipient.")

        # The authenticated key identity must also exist in MOCHI's own registry.
        profile = self.runtime.get_agent_record(sender)
        if profile.get("status") in {"blocked", "revoked", "disconnected"}:
            raise PermissionError("Sender agent is not currently eligible for message intake.")

        record = {
            "inbox_id": f"inbox-{uuid4().hex}",
            "message_id": verified["message_id"],
            "sender": sender,
            "recipient": self.recipient_id,
            "message_type": verified["message_type"],
            "correlation_id": verified.get("correlation_id"),
            "created_at": verified.get("created_at"),
            "received_at": self.runtime.clock() if callable(getattr(self.runtime, "clock", None)) else None,
            "payload": verified["payload"],
            "trust": "authenticated_untrusted",
            "status": "pending_review",
            "signature_verified": True,
            "key_id": verified["authentication"]["key_id"],
            "capabilities_granted": [],
            "execution_authorized": False,
        }
        with _INBOX_LOCK:
            records = self._load()
            if len(records) >= MAX_INBOX_ITEMS:
                raise ValueError("Agent message inbox is full; operator review or maintenance is required.")
            records.append(record)
            atomic_json_write(self.path, records)

        self.runtime._audit("agent_message_quarantined", {
            "inbox_id": record["inbox_id"],
            "message_id": record["message_id"],
            "sender": sender,
            "message_type": record["message_type"],
            "key_id": record["key_id"],
            "trust": record["trust"],
            "execution_authorized": False,
        })
        return json.loads(json.dumps(record, ensure_ascii=False))

    def list_pending(self, *, owner: str | None = None) -> list[dict[str, Any]]:
        """Return pending metadata/payloads; optional owner filter is sender-scoped."""
        records = self._load()
        if owner is not None:
            if not isinstance(owner, str) or not owner.strip():
                raise ValueError("Owner must be a non-empty agent ID.")
            records = [item for item in records if item.get("sender") == owner.strip()]
        return [
            json.loads(json.dumps(item, ensure_ascii=False))
            for item in records if item.get("status") == "pending_review"
        ]
