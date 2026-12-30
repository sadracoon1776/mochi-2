"""Authenticated remote-message intake into MOCHI's untrusted quarantine.

This adapter is deliberately not an execution router. A valid signature proves
which enrolled key sent a message and that its contents were not altered; it
does not make the payload trusted or grant capabilities.
"""
from __future__ import annotations

import hashlib
import json
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

from .agent_security import SignedAgentMessageGateway
from .core import atomic_json_write, read_json

MAX_INBOX_ITEMS = 5_000
MAX_PAYLOAD_BYTES = 64_000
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
        if not isinstance(message, dict):
            raise TypeError("Signed message must be an object.")
        # Reject misaddressed or unknown identities before consuming a replay ID.
        # These fields are only used for early rejection; signature verification
        # still authenticates them before any payload is persisted.
        if message.get("recipient") != self.recipient_id:
            raise PermissionError("Signed message is addressed to a different recipient.")
        sender_hint = message.get("sender")
        if not isinstance(sender_hint, str) or not sender_hint.strip():
            raise PermissionError("Signed message sender is missing.")
        profile = self.runtime.get_agent_record(sender_hint.strip())
        self.runtime._assert_audit_healthy()
        verified = self.gateway.verify(message)
        sender = verified["sender"]
        if sender != sender_hint.strip():
            raise PermissionError("Authenticated sender does not match the requested agent identity.")
        if profile.get("status") in {"blocked", "revoked", "disconnected"}:
            raise PermissionError("Sender agent is not currently eligible for message intake.")

        payload_bytes = json.dumps(
            verified["payload"], sort_keys=True, separators=(",", ":"),
            ensure_ascii=False, allow_nan=False,
        ).encode("utf-8")
        if len(payload_bytes) > MAX_PAYLOAD_BYTES:
            raise ValueError("Agent message payload exceeds the quarantine limit.")
        record = {
            "inbox_id": f"inbox-{uuid4().hex}",
            "message_id": verified["message_id"],
            "sender": sender,
            "recipient": self.recipient_id,
            "message_type": verified["message_type"],
            "correlation_id": verified.get("correlation_id"),
            "created_at": verified.get("created_at"),
            "received_at": datetime.now(timezone.utc).isoformat(),
            "payload": verified["payload"],
            "payload_sha256": hashlib.sha256(payload_bytes).hexdigest(),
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
            if record["message_type"] == "PEER_DIALOGUE":
                # Sequence is scoped to authenticated direction and dialogue,
                # not to the owner chat session. A fresh signed message ID
                # cannot revive an older or duplicate peer utterance.
                payload = record["payload"]
                peer_turns = [
                    other["payload"]["turn"] for other in records
                    if other.get("message_type") == "PEER_DIALOGUE"
                    and other.get("sender") == sender
                    and other.get("recipient") == self.recipient_id
                    and other.get("payload", {}).get("dialogue_id") == payload["dialogue_id"]
                ]
                if peer_turns and payload["turn"] <= max(peer_turns):
                    raise PermissionError("Peer dialogue turn is duplicate or out of order; no chat or memory changed.")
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

    def review(
        self,
        inbox_id: str,
        decision: str,
        *,
        reason: str,
        operator_authorized: bool,
    ) -> dict[str, Any]:
        """Record a human disposition; neither decision executes nor trusts payloads."""
        if operator_authorized is not True:
            raise PermissionError("Explicit operator authorization is required.")
        if decision not in {"accept_for_reference", "reject"}:
            raise ValueError("Decision must be accept_for_reference or reject.")
        if not isinstance(reason, str) or not reason.strip() or len(reason) > 2000:
            raise ValueError("A review reason of 1–2000 characters is required.")
        self.runtime._assert_audit_healthy()
        with _INBOX_LOCK:
            records = self._load()
            target = next((item for item in records if item.get("inbox_id") == inbox_id), None)
            if target is None:
                raise KeyError(inbox_id)
            if target.get("status") != "pending_review":
                raise ValueError("Only pending inbox messages can be reviewed.")
            target["status"] = "accepted_for_reference" if decision == "accept_for_reference" else "rejected"
            target["review"] = {
                "decision": decision,
                "reason": " ".join(reason.split()),
                "reviewed_at": datetime.now(timezone.utc).isoformat(),
                "reviewer": "authorized_operator",
            }
            target["trust"] = "authenticated_untrusted"
            target["execution_authorized"] = False
            atomic_json_write(self.path, records)
            result = json.loads(json.dumps(target, ensure_ascii=False))
        self.runtime._audit("agent_message_reviewed", {
            "inbox_id": inbox_id,
            "message_id": result["message_id"],
            "sender": result["sender"],
            "decision": decision,
            "execution_authorized": False,
        })
        return result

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
