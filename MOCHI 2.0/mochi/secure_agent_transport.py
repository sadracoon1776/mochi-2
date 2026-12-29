"""Recipient-confidential agent transport using X25519, HKDF-SHA256 and AES-256-GCM.

Callers sign the MachineProtocol envelope with Ed25519 before sealing it. The
transport encrypts that signed envelope for one recipient. Opening a packet
only decrypts bytes: the caller must still verify the inner Ed25519 signature
and quarantine the message. Encryption does not grant trust or capabilities.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric.x25519 import (
    X25519PrivateKey,
    X25519PublicKey,
)
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from .core import atomic_json_write, read_json

FORMAT = "mochi-encrypted-agent-message/1"
MAX_PACKET_BYTES = 96_000


def _b64(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).decode("ascii")


def _unb64(value: Any, length: int, label: str) -> bytes:
    if not isinstance(value, str) or not value or len(value) > 2_000_000:
        raise ValueError(f"{label} encoding is invalid.")
    try:
        raw = base64.b64decode(value.encode("ascii"), altchars=b"-_", validate=True)
    except (ValueError, UnicodeEncodeError) as exc:
        raise ValueError(f"{label} encoding is invalid.") from exc
    if len(raw) != length:
        raise ValueError(f"{label} must decode to exactly {length} bytes.")
    return raw


def _public_bytes(key: X25519PublicKey) -> bytes:
    return key.public_bytes_raw()


def encryption_key_id(public_key: X25519PublicKey) -> str:
    """Stable non-secret identifier used to select a recipient encryption key."""
    return hashlib.sha256(_public_bytes(public_key)).hexdigest()[:24]


class AgentEncryptionKeyRegistry:
    """Operator-pinned recipient X25519 public keys; private keys remain host-owned."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self._lock = threading.RLock()

    def _load(self) -> dict[str, Any]:
        data = read_json(self.path, {"format": "mochi-agent-encryption-keys/1", "keys": []})
        if (
            not isinstance(data, dict)
            or data.get("format") != "mochi-agent-encryption-keys/1"
            or not isinstance(data.get("keys"), list)
            or len(data["keys"]) > 500
        ):
            raise ValueError("Agent encryption key registry is malformed.")
        seen: set[tuple[str, str]] = set()
        for item in data["keys"]:
            if not isinstance(item, dict):
                raise ValueError("Agent encryption key record is malformed.")
            agent_id, key_id = item.get("agent_id"), item.get("key_id")
            if (
                not isinstance(agent_id, str) or not agent_id.strip()
                or not isinstance(key_id, str) or len(key_id) != 24
                or not isinstance(item.get("public_key"), str)
                or not isinstance(item.get("active"), bool)
                or (agent_id, key_id) in seen
            ):
                raise ValueError("Agent encryption key record has invalid fields.")
            raw = _unb64(item["public_key"], 32, "Recipient public key")
            if hashlib.sha256(raw).hexdigest()[:24] != key_id:
                raise ValueError("Recipient encryption key fingerprint does not match.")
            seen.add((agent_id, key_id))
        return data

    def enroll(
        self, agent_id: str, public_key: X25519PublicKey, *,
        operator_authorized: bool,
    ) -> dict[str, Any]:
        if operator_authorized is not True:
            raise PermissionError("Operator authorization is required to enroll a recipient encryption key.")
        if not isinstance(agent_id, str) or not agent_id.strip() or len(agent_id) > 128:
            raise ValueError("Agent ID must contain 1–128 characters.")
        if not isinstance(public_key, X25519PublicKey):
            raise TypeError("An X25519 public key is required.")
        raw = _public_bytes(public_key)
        key_id = hashlib.sha256(raw).hexdigest()[:24]
        normalized = _b64(raw)
        with self._lock:
            data = self._load()
            for item in data["keys"]:
                if item["key_id"] == key_id and item["agent_id"] != agent_id.strip():
                    raise ValueError("A recipient encryption key may belong to only one agent identity.")
            existing = next((
                item for item in data["keys"]
                if item["agent_id"] == agent_id.strip() and item["key_id"] == key_id
            ), None)
            if existing is not None:
                if existing["active"] is not True:
                    raise PermissionError("A revoked encryption key cannot be silently reactivated.")
                return dict(existing)
            if len(data["keys"]) >= 500 or sum(
                item["agent_id"] == agent_id.strip() for item in data["keys"]
            ) >= 10:
                raise ValueError("Recipient encryption key registry capacity has been reached.")
            record = {
                "agent_id": agent_id.strip(),
                "key_id": key_id,
                "public_key": normalized,
                "active": True,
            }
            data["keys"].append(record)
            atomic_json_write(self.path, data)
            return dict(record)

    def revoke(
        self, agent_id: str, key_id: str, *,
        operator_authorized: bool, reason: str,
    ) -> dict[str, Any]:
        if operator_authorized is not True:
            raise PermissionError("Operator authorization is required to revoke an encryption key.")
        if not isinstance(reason, str) or not reason.strip() or len(reason) > 1000:
            raise ValueError("A revocation reason of 1–1000 characters is required.")
        with self._lock:
            data = self._load()
            record = next((
                item for item in data["keys"]
                if item["agent_id"] == agent_id and item["key_id"] == key_id
            ), None)
            if record is None:
                raise KeyError(key_id)
            record["active"] = False
            record["revoked_at"] = datetime.now(timezone.utc).isoformat()
            record["revocation_reason"] = " ".join(reason.split())
            atomic_json_write(self.path, data)
            return dict(record)

    def resolve_public(self, agent_id: str, state: str = "active") -> X25519PublicKey:
        if state != "active":
            raise ValueError("Only active recipient encryption keys can be resolved.")
        records = self._load()["keys"]
        active = [item for item in records if item["agent_id"] == agent_id and item["active"] is True]
        if not active:
            raise PermissionError("Recipient has no active encryption key.")
        # Most recently enrolled active key is used for new outbound messages.
        item = active[-1]
        return X25519PublicKey.from_public_bytes(
            _unb64(item["public_key"], 32, "Recipient public key")
        )


class OneTimePreKeyVault:
    """In-memory single-use recipient prekeys; private material never reaches disk.

    Hosts may publish public_bundles() through their authenticated directory.
    A production host should replenish the pool and protect its process memory.
    """

    def __init__(self, *, maximum_per_agent: int = 100, lifetime: timedelta = timedelta(days=7)) -> None:
        if isinstance(maximum_per_agent, bool) or not isinstance(maximum_per_agent, int) or not 1 <= maximum_per_agent <= 1000:
            raise ValueError("Prekey capacity must be between 1 and 1000.")
        if not isinstance(lifetime, timedelta) or lifetime <= timedelta(0) or lifetime > timedelta(days=30):
            raise ValueError("Prekey lifetime must be positive and no longer than 30 days.")
        self.maximum_per_agent = maximum_per_agent
        self.lifetime = lifetime
        self._lock = threading.RLock()
        self._keys: dict[str, list[tuple[str, X25519PrivateKey, datetime]]] = {}
        self._issued: dict[str, set[str]] = {}

    @staticmethod
    def _validate_agent(agent_id: str) -> str:
        if not isinstance(agent_id, str) or not agent_id.strip() or len(agent_id) > 128:
            raise ValueError("Agent ID must contain 1–128 characters.")
        return agent_id.strip()

    def _prune(self, agent_id: str, now: datetime) -> None:
        keys = self._keys.get(agent_id, [])
        retained = [item for item in keys if now - item[2] <= self.lifetime]
        self._keys[agent_id] = retained
        retained_ids = {item[0] for item in retained}
        self._issued[agent_id] = self._issued.get(agent_id, set()) & retained_ids

    def replenish(self, agent_id: str, *, count: int = 10) -> list[dict[str, str]]:
        owner = self._validate_agent(agent_id)
        if isinstance(count, bool) or not isinstance(count, int) or not 1 <= count <= 100:
            raise ValueError("Prekey replenishment count must be between 1 and 100.")
        now = datetime.now(timezone.utc)
        with self._lock:
            self._prune(owner, now)
            keys = self._keys.setdefault(owner, [])
            if len(keys) + count > self.maximum_per_agent:
                raise ValueError("Recipient prekey pool capacity would be exceeded.")
            created = []
            for _ in range(count):
                private_key = X25519PrivateKey.generate()
                key_id = encryption_key_id(private_key.public_key())
                keys.append((key_id, private_key, now))
                created.append({
                    "agent_id": owner,
                    "key_id": key_id,
                    "public_key": _b64(_public_bytes(private_key.public_key())),
                })
            return created

    def claim_public_bundles(
        self, agent_id: str, *, count: int = 10,
    ) -> list[dict[str, str]]:
        """Atomically claim up to count public prekeys for one authenticated requester."""
        owner = self._validate_agent(agent_id)
        if isinstance(count, bool) or not isinstance(count, int) or not 1 <= count <= 100:
            raise ValueError("Prekey claim count must be between 1 and 100.")
        now = datetime.now(timezone.utc)
        with self._lock:
            self._prune(owner, now)
            issued = self._issued.setdefault(owner, set())
            bundles = []
            for key_id, private_key, _created in self._keys.get(owner, []):
                if key_id in issued:
                    continue
                issued.add(key_id)
                bundles.append({
                    "agent_id": owner,
                    "key_id": key_id,
                    "public_key": _b64(_public_bytes(private_key.public_key())),
                })
                if len(bundles) >= count:
                    break
            if not bundles:
                raise PermissionError("Recipient has no unreserved one-time prekeys; replenish its pool.")
            return bundles

    def public_bundles(self, agent_id: str) -> list[dict[str, str]]:
        """Export and reserve every currently unissued public prekey."""
        owner = self._validate_agent(agent_id)
        now = datetime.now(timezone.utc)
        with self._lock:
            self._prune(owner, now)
            available = self.available_count(owner)
            if available == 0:
                return []
            return self.claim_public_bundles(owner, count=available)

    def available_count(self, agent_id: str) -> int:
        owner = self._validate_agent(agent_id)
        now = datetime.now(timezone.utc)
        with self._lock:
            self._prune(owner, now)
            issued = self._issued.get(owner, set())
            return sum(
                key_id not in issued
                for key_id, _private_key, _created in self._keys.get(owner, [])
            )

    def resolve_public(self, agent_id: str, state: str = "active") -> X25519PublicKey:
        if state != "active":
            raise ValueError("Only active one-time prekeys can be resolved.")
        owner = self._validate_agent(agent_id)
        now = datetime.now(timezone.utc)
        with self._lock:
            self._prune(owner, now)
            keys = self._keys.get(owner, [])
            issued = self._issued.setdefault(owner, set())
            available = next((item for item in keys if item[0] not in issued), None)
            if available is None:
                raise PermissionError("Recipient has no unreserved one-time prekeys; replenish its pool.")
            issued.add(available[0])
            return available[1].public_key()

    def decrypt_once(self, agent_id: str, key_id: str, decrypt_callback: Callable[[X25519PrivateKey], bytes]) -> bytes:
        """Run authenticated decryption under lock; consume the prekey only on success."""
        owner = self._validate_agent(agent_id)
        if not isinstance(key_id, str) or len(key_id) != 24 or not callable(decrypt_callback):
            raise ValueError("One-time prekey ID or decrypt callback is invalid.")
        now = datetime.now(timezone.utc)
        with self._lock:
            self._prune(owner, now)
            keys = self._keys.get(owner, [])
            match = next((item for item in keys if item[0] == key_id), None)
            if match is None:
                raise PermissionError("One-time recipient prekey is unknown, expired, or already consumed.")
            plaintext = decrypt_callback(match[1])
            self._keys[owner] = [item for item in keys if item[0] != key_id]
            self._issued.get(owner, set()).discard(key_id)
            return plaintext


class OneTimePreKeyBundleDirectory:
    """Sender-side cache of authenticated recipient public prekey bundles.

    The caller must authenticate the directory response (for example, via a
    pinned signature or mutually authenticated TLS) before importing bundles.
    This cache contains public keys only and reserves each bundle once.
    """

    def __init__(self, *, maximum_per_agent: int = 100) -> None:
        if isinstance(maximum_per_agent, bool) or not isinstance(maximum_per_agent, int) or not 1 <= maximum_per_agent <= 1000:
            raise ValueError("Prekey directory capacity must be between 1 and 1000.")
        self.maximum_per_agent = maximum_per_agent
        self._lock = threading.RLock()
        self._bundles: dict[str, list[tuple[str, X25519PublicKey, bool]]] = {}

    def import_bundles(self, agent_id: str, bundles: list[dict[str, str]]) -> int:
        owner = OneTimePreKeyVault._validate_agent(agent_id)
        if not isinstance(bundles, list) or not 1 <= len(bundles) <= self.maximum_per_agent:
            raise ValueError("A bounded non-empty recipient prekey bundle list is required.")
        parsed: list[tuple[str, X25519PublicKey]] = []
        seen: set[str] = set()
        for bundle in bundles:
            if (
                not isinstance(bundle, dict)
                or set(bundle) != {"agent_id", "key_id", "public_key"}
                or bundle.get("agent_id") != owner
                or not isinstance(bundle.get("key_id"), str)
                or len(bundle["key_id"]) != 24
            ):
                raise ValueError("Recipient prekey bundle has invalid fields or owner.")
            raw = _unb64(bundle.get("public_key"), 32, "Recipient prekey public key")
            if hashlib.sha256(raw).hexdigest()[:24] != bundle["key_id"]:
                raise ValueError("Recipient prekey fingerprint does not match its public key.")
            if bundle["key_id"] in seen:
                raise ValueError("Recipient prekey bundle list contains a duplicate key ID.")
            seen.add(bundle["key_id"])
            parsed.append((bundle["key_id"], X25519PublicKey.from_public_bytes(raw)))
        with self._lock:
            current = self._bundles.setdefault(owner, [])
            known = {item[0] for item in current}
            additions = [item for item in parsed if item[0] not in known]
            if len(current) + len(additions) > self.maximum_per_agent:
                raise ValueError("Recipient prekey directory capacity would be exceeded.")
            current.extend((key_id, public_key, False) for key_id, public_key in additions)
            return len(additions)

    def resolve_public(self, agent_id: str, state: str = "active") -> X25519PublicKey:
        if state != "active":
            raise ValueError("Only active recipient prekeys can be resolved.")
        owner = OneTimePreKeyVault._validate_agent(agent_id)
        with self._lock:
            bundles = self._bundles.get(owner, [])
            for index, (key_id, public_key, reserved) in enumerate(bundles):
                if not reserved:
                    bundles[index] = (key_id, public_key, True)
                    return public_key
        raise PermissionError("No unreserved recipient prekeys are cached; refresh the directory.")

    def available_count(self, agent_id: str) -> int:
        owner = OneTimePreKeyVault._validate_agent(agent_id)
        with self._lock:
            return sum(not item[2] for item in self._bundles.get(owner, []))


def _aad(sender: str, recipient: str, key_id: str) -> bytes:
    return json.dumps(
        {"format": FORMAT, "sender": sender, "recipient": recipient, "recipient_key_id": key_id},
        sort_keys=True, separators=(",", ":"), ensure_ascii=False,
    ).encode("utf-8")


def _derive(shared_secret: bytes, nonce: bytes, aad: bytes) -> bytes:
    return HKDF(
        algorithm=hashes.SHA256(),
        length=32,
        salt=nonce,
        info=b"MOCHI-2 agent transport v1\x00" + aad,
    ).derive(shared_secret)


class EncryptedAgentMessageTransport:
    """Seal signed envelopes for one recipient and decrypt only with its private key."""

    def __init__(
        self,
        recipient_public_key_resolver: Callable[[str, str], X25519PublicKey],
        recipient_private_key_resolver: Callable[[str, str], X25519PrivateKey] | None = None,
    ) -> None:
        if not callable(recipient_public_key_resolver):
            raise TypeError("A recipient public-key resolver is required.")
        if recipient_private_key_resolver is not None and not (
            callable(recipient_private_key_resolver)
            or callable(getattr(recipient_private_key_resolver, "decrypt_once", None))
        ):
            raise TypeError("Recipient private-key resolver must be callable or provide decrypt_once().")
        self._public_resolver = recipient_public_key_resolver
        self._private_resolver = recipient_private_key_resolver

    def seal(self, signed_message: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(signed_message, dict):
            raise TypeError("Signed message must be an object.")
        sender = signed_message.get("sender")
        recipient = signed_message.get("recipient")
        if not isinstance(sender, str) or not sender.strip() or len(sender) > 128:
            raise ValueError("Signed message sender is invalid.")
        if not isinstance(recipient, str) or not recipient.strip() or len(recipient) > 128:
            raise ValueError("Signed message recipient is invalid.")
        recipient_key = self._public_resolver(recipient, "active")
        if not isinstance(recipient_key, X25519PublicKey):
            raise TypeError("Recipient resolver must return an X25519 public key.")
        recipient_key_id = encryption_key_id(recipient_key)
        ephemeral = X25519PrivateKey.generate()
        ephemeral_public = ephemeral.public_key()
        nonce = os.urandom(12)
        aad = _aad(sender, recipient, recipient_key_id)
        plaintext = json.dumps(
            signed_message, ensure_ascii=False, sort_keys=True,
            separators=(",", ":"), allow_nan=False,
        ).encode("utf-8")
        if len(plaintext) > MAX_PACKET_BYTES:
            raise ValueError("Signed message exceeds encrypted transport size limit.")
        shared = ephemeral.exchange(recipient_key)
        key = _derive(shared, nonce, aad)
        ciphertext = AESGCM(key).encrypt(nonce, plaintext, aad)
        return {
            "format": FORMAT,
            "sender": sender,
            "recipient": recipient,
            "recipient_key_id": recipient_key_id,
            "ephemeral_public_key": _b64(_public_bytes(ephemeral_public)),
            "nonce": _b64(nonce),
            "ciphertext": _b64(ciphertext),
        }

    def open(self, packet: dict[str, Any]) -> dict[str, Any]:
        if self._private_resolver is None:
            raise PermissionError("This transport instance has no recipient private-key resolver.")
        if not isinstance(packet, dict) or set(packet) != {
            "format", "sender", "recipient", "recipient_key_id",
            "ephemeral_public_key", "nonce", "ciphertext",
        }:
            raise ValueError("Encrypted agent packet has an invalid shape.")
        if packet.get("format") != FORMAT:
            raise ValueError("Encrypted agent packet format is unsupported.")
        sender, recipient, key_id = (
            packet.get("sender"), packet.get("recipient"), packet.get("recipient_key_id")
        )
        if (
            not isinstance(sender, str) or not sender.strip() or len(sender) > 128
            or not isinstance(recipient, str) or not recipient.strip() or len(recipient) > 128
            or not isinstance(key_id, str) or len(key_id) != 24
        ):
            raise ValueError("Encrypted agent packet routing metadata is invalid.")
        ephemeral_bytes = _unb64(packet.get("ephemeral_public_key"), 32, "Ephemeral public key")
        nonce = _unb64(packet.get("nonce"), 12, "Transport nonce")
        ciphertext_text = packet.get("ciphertext")
        if not isinstance(ciphertext_text, str) or len(ciphertext_text) > 2 * MAX_PACKET_BYTES:
            raise ValueError("Encrypted packet ciphertext is invalid or too large.")
        try:
            ciphertext = base64.b64decode(
                ciphertext_text.encode("ascii"), altchars=b"-_", validate=True,
            )
        except (ValueError, UnicodeEncodeError) as exc:
            raise ValueError("Encrypted packet ciphertext encoding is invalid.") from exc
        if len(ciphertext) < 16 or len(ciphertext) > MAX_PACKET_BYTES + 16:
            raise ValueError("Encrypted packet ciphertext size is invalid.")
        aad = _aad(sender, recipient, key_id)
        ephemeral_public = X25519PublicKey.from_public_bytes(ephemeral_bytes)

        def decrypt_with(private_key: X25519PrivateKey) -> bytes:
            if not isinstance(private_key, X25519PrivateKey):
                raise TypeError("Recipient resolver must return an X25519 private key.")
            if encryption_key_id(private_key.public_key()) != key_id:
                raise PermissionError("Recipient encryption key ID does not match the packet.")
            shared = private_key.exchange(ephemeral_public)
            key = _derive(shared, nonce, aad)
            try:
                return AESGCM(key).decrypt(nonce, ciphertext, aad)
            except InvalidTag as exc:
                raise PermissionError("Encrypted agent packet authentication failed.") from exc

        one_time_decrypt = getattr(self._private_resolver, "decrypt_once", None)
        if callable(one_time_decrypt):
            plaintext = one_time_decrypt(recipient, key_id, decrypt_with)
        else:
            private_key = self._private_resolver(recipient, key_id)
            plaintext = decrypt_with(private_key)
        try:
            message = json.loads(plaintext.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError("Decrypted agent message is not valid JSON.") from exc
        if (
            not isinstance(message, dict)
            or message.get("sender") != sender
            or message.get("recipient") != recipient
        ):
            raise PermissionError("Decrypted message routing does not match authenticated transport metadata.")
        return message
