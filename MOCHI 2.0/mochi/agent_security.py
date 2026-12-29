"""Operator-pinned Ed25519 authentication for MOCHI agent messages.

Signatures authenticate the sender and protect message integrity. They do NOT
make message content trustworthy, grant capabilities, or authorize execution.
Public keys must be enrolled out-of-band by the operator; private keys remain
with the sending agent and are never stored by MOCHI.
"""
from __future__ import annotations

import base64
import hashlib
import json
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)

from .core import MachineProtocol, atomic_json_write, read_json
from .replay_store import ReplayStore, SQLiteReplayStore

KEYS_FILE = "agent_message_keys.json"
REPLAY_FILE = "agent_message_replays.json"
MAX_KEYS = 500
MAX_KEYS_PER_AGENT = 10
MAX_REPLAYS = 10_000
MAX_MESSAGE_BYTES = 64_000
MAX_CLOCK_SKEW = timedelta(minutes=5)
ZERO_HASH = "0" * 64
_REPLAY_LOCK = threading.RLock()


def _canonical(value: dict[str, Any]) -> bytes:
    try:
        encoded = json.dumps(
            value, ensure_ascii=False, sort_keys=True,
            separators=(",", ":"), allow_nan=False,
        ).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise ValueError("Agent message must contain finite JSON data.") from exc
    if len(encoded) > MAX_MESSAGE_BYTES:
        raise ValueError(f"Signed agent messages are limited to {MAX_MESSAGE_BYTES} bytes.")
    return encoded


def _decode(value: str, expected: int, label: str) -> bytes:
    if not isinstance(value, str) or not value or len(value) > 256:
        raise ValueError(f"{label} encoding is invalid.")
    try:
        decoded = base64.b64decode(value.encode("ascii"), altchars=b"-_", validate=True)
    except (ValueError, UnicodeEncodeError) as exc:
        raise ValueError(f"{label} encoding is invalid.") from exc
    if len(decoded) != expected:
        raise ValueError(f"{label} must decode to exactly {expected} bytes.")
    return decoded


def _timestamp(value: Any) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Message timestamp is missing.")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError("Message timestamp is invalid.") from exc
    if parsed.tzinfo is None:
        raise ValueError("Message timestamp must include a timezone.")
    return parsed.astimezone(timezone.utc)


def _key_id(public_bytes: bytes) -> str:
    return hashlib.sha256(public_bytes).hexdigest()[:24]


class AgentMessageKeyRegistry:
    """Persist operator-pinned public keys. This store contains no private keys."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = path or Path(__file__).resolve().parents[1] / "data" / KEYS_FILE
        self._lock = threading.RLock()

    def _load(self) -> dict[str, Any]:
        data = read_json(self.path, {"format": "mochi-agent-keys/1", "keys": []})
        if (
            not isinstance(data, dict)
            or data.get("format") != "mochi-agent-keys/1"
            or not isinstance(data.get("keys"), list)
            or len(data["keys"]) > MAX_KEYS
        ):
            raise ValueError("Agent message key registry is malformed.")
        seen = set()
        for item in data["keys"]:
            if not isinstance(item, dict):
                raise ValueError("Agent message key record is malformed.")
            agent_id, key_id = item.get("agent_id"), item.get("key_id")
            if (
                not isinstance(agent_id, str) or not agent_id.strip()
                or not isinstance(key_id, str) or not key_id
                or (agent_id, key_id) in seen
                or not isinstance(item.get("public_key"), str)
                or not isinstance(item.get("active"), bool)
            ):
                raise ValueError("Agent message key record has invalid fields.")
            raw = _decode(item["public_key"], 32, "Public key")
            if _key_id(raw) != key_id:
                raise ValueError("Agent message key fingerprint does not match.")
            seen.add((agent_id, key_id))
        return data

    def enroll(
        self,
        agent_id: str,
        public_key: str,
        *,
        operator_authorized: bool,
    ) -> dict[str, Any]:
        """Pin a sender key after the operator verifies it out-of-band."""
        if operator_authorized is not True:
            raise PermissionError("Operator authorization is required to enroll an agent key.")
        if not isinstance(agent_id, str) or not agent_id.strip() or len(agent_id) > 128:
            raise ValueError("Agent ID must contain 1–128 characters.")
        raw = _decode(public_key, 32, "Public key")
        fingerprint = _key_id(raw)
        normalized = base64.urlsafe_b64encode(raw).decode("ascii")
        with self._lock:
            data = self._load()
            if any(
                item["key_id"] == fingerprint and item["agent_id"] != agent_id.strip()
                for item in data["keys"]
            ):
                raise ValueError("A public signing key may belong to only one agent identity.")
            matching = [
                item for item in data["keys"]
                if item["agent_id"] == agent_id.strip() and item["key_id"] == fingerprint
            ]
            if matching:
                if matching[0]["active"] is False:
                    raise PermissionError("A revoked key cannot be silently reactivated; enroll a new key.")
                return dict(matching[0])
            if len(data["keys"]) >= MAX_KEYS:
                raise ValueError("Agent message key registry is full.")
            if sum(item["agent_id"] == agent_id.strip() for item in data["keys"]) >= MAX_KEYS_PER_AGENT:
                raise ValueError("An agent may have at most 10 enrolled message keys.")
            record = {
                "agent_id": agent_id.strip(),
                "key_id": fingerprint,
                "public_key": normalized,
                "active": True,
                "enrolled_at": datetime.now(timezone.utc).isoformat(),
            }
            data["keys"].append(record)
            atomic_json_write(self.path, data)
            return dict(record)

    def revoke(
        self,
        agent_id: str,
        key_id: str,
        *,
        operator_authorized: bool,
        reason: str,
    ) -> dict[str, Any]:
        if operator_authorized is not True:
            raise PermissionError("Operator authorization is required to revoke an agent key.")
        if not isinstance(reason, str) or not reason.strip() or len(reason) > 1000:
            raise ValueError("A revocation reason of 1–1000 characters is required.")
        with self._lock:
            data = self._load()
            record = next(
                (item for item in data["keys"]
                 if item["agent_id"] == agent_id and item["key_id"] == key_id),
                None,
            )
            if record is None:
                raise KeyError(key_id)
            record["active"] = False
            record["revoked_at"] = datetime.now(timezone.utc).isoformat()
            record["revocation_reason"] = " ".join(reason.split())
            atomic_json_write(self.path, data)
            return dict(record)

    def resolve(self, agent_id: str, key_id: str) -> bytes:
        with self._lock:
            record = next(
                (item for item in self._load()["keys"]
                 if item["agent_id"] == agent_id and item["key_id"] == key_id),
                None,
            )
            if record is None or record.get("active") is not True:
                raise PermissionError("Sender key is unknown or revoked.")
            return _decode(record["public_key"], 32, "Public key")


class SignedAgentMessageGateway:
    """Sign and verify MachineProtocol envelopes with replay protection."""

    def __init__(
        self,
        key_registry: AgentMessageKeyRegistry,
        replay_path: Path | None = None,
        *,
        clock: Callable[[], datetime] | None = None,
        audit_callback: Callable[[str, dict[str, Any]], None] | None = None,
        replay_store: ReplayStore | None = None,
    ) -> None:
        if audit_callback is not None and not callable(audit_callback):
            raise TypeError("audit_callback must be callable.")
        self.keys = key_registry
        self.replay_path = replay_path or key_registry.path.with_name(REPLAY_FILE)
        if replay_store is not None and not isinstance(replay_store, ReplayStore):
            raise TypeError("replay_store must implement atomic claim(message_id).")
        if replay_store is None:
            sqlite_path = self.replay_path.with_suffix(".sqlite3")
            replay_store = SQLiteReplayStore(sqlite_path, maximum=MAX_REPLAYS)
            # Preserve replay protection when upgrading from the former JSON ledger.
            if self.replay_path.exists():
                legacy = read_json(self.replay_path, None)
                if (
                    not isinstance(legacy, dict)
                    or legacy.get("format") != "mochi-agent-replays/1"
                    or not isinstance(legacy.get("message_ids"), list)
                    or len(legacy["message_ids"]) > MAX_REPLAYS
                    or not all(isinstance(item, str) and item for item in legacy["message_ids"])
                ):
                    raise ValueError("Legacy agent message replay ledger is malformed.")
                replay_store.seed(legacy["message_ids"])
        self.replay_store = replay_store
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        self.audit_callback = audit_callback

    def sign(self, message: dict[str, Any], private_key: Ed25519PrivateKey) -> dict[str, Any]:
        if not isinstance(private_key, Ed25519PrivateKey):
            raise TypeError("An Ed25519 private key is required.")
        normalized = MachineProtocol.validate(message)
        if "authentication" in normalized:
            raise ValueError("Message is already signed.")
        body = {key: value for key, value in normalized.items() if key != "trust"}
        public_bytes = private_key.public_key().public_bytes_raw()
        signature = private_key.sign(_canonical(body))
        signed = dict(body)
        signed["authentication"] = {
            "algorithm": "Ed25519",
            "key_id": _key_id(public_bytes),
            "signature": base64.urlsafe_b64encode(signature).decode("ascii"),
        }
        return signed

    def _load_replays(self) -> dict[str, Any]:
        data = read_json(self.replay_path, {"format": "mochi-agent-replays/1", "message_ids": []})
        if (
            not isinstance(data, dict)
            or data.get("format") != "mochi-agent-replays/1"
            or not isinstance(data.get("message_ids"), list)
            or len(data["message_ids"]) > MAX_REPLAYS
            or not all(isinstance(item, str) and item for item in data["message_ids"])
        ):
            raise ValueError("Agent message replay ledger is malformed.")
        return data

    def verify(self, message: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(message, dict):
            raise TypeError("Signed message must be an object.")
        auth = message.get("authentication")
        if (
            not isinstance(auth, dict)
            or set(auth) != {"algorithm", "key_id", "signature"}
            or auth.get("algorithm") != "Ed25519"
            or not isinstance(auth.get("key_id"), str)
        ):
            raise PermissionError("Message authentication metadata is missing or unsupported.")
        body = {key: value for key, value in message.items() if key != "authentication"}
        normalized = MachineProtocol.validate(body)
        sender = normalized["sender"]
        created = _timestamp(normalized.get("created_at"))
        now = self.clock()
        if now.tzinfo is None:
            raise ValueError("Verifier clock must include a timezone.")
        if abs(now.astimezone(timezone.utc) - created) > MAX_CLOCK_SKEW:
            raise PermissionError("Message is expired or outside the allowed clock window.")
        public_bytes = self.keys.resolve(sender, auth["key_id"])
        signature = _decode(auth.get("signature"), 64, "Message signature")
        try:
            Ed25519PublicKey.from_public_bytes(public_bytes).verify(signature, _canonical({
                key: value for key, value in normalized.items() if key != "trust"
            }))
        except (InvalidSignature, ValueError) as exc:
            raise PermissionError("Message signature verification failed.") from exc

        message_id = normalized["message_id"]
        if not self.replay_store.claim(message_id):
            raise PermissionError("This signed message has already been received.")
        if self.audit_callback is not None:
            payload_digest = hashlib.sha256(_canonical(normalized["payload"])).hexdigest()
            self.audit_callback("agent_message_authenticated", {
                "message_id": message_id,
                "sender": sender,
                "recipient": normalized["recipient"],
                "message_type": normalized["message_type"],
                "key_id": auth["key_id"],
                "payload_sha256": payload_digest,
                "trust": "authenticated_untrusted",
                "execution_authorized": False,
            })
        normalized["trust"] = "authenticated_untrusted"
        normalized["authentication"] = dict(auth)
        normalized["signature_verified"] = True
        normalized["capabilities_granted"] = []
        normalized["execution_authorized"] = False
        return normalized
