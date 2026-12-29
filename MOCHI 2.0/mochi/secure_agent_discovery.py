"""Authenticated, trust-neutral discovery for already enrolled MOCHI agents.

A directory snapshot proves who signed the directory response, not that listed
agents are safe. Every listed identity remains discovered_untrusted until the
existing operator-governed enrollment and review flows decide otherwise.
"""
from __future__ import annotations

import base64
import copy
import hashlib
import json
import threading
from datetime import datetime, timedelta, timezone
from typing import Any

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)

from .agent_security import AgentMessageKeyRegistry
from .secure_agent_transport import AgentEncryptionKeyRegistry, OneTimePreKeyVault
from .replay_store import ReplayStore, SQLiteReplayStore

DIRECTORY_FORMAT = "mochi-agent-directory/1"
MAX_DIRECTORY_AGENTS = 500
MAX_DIRECTORY_BYTES = 256_000
MAX_DIRECTORY_AGE = timedelta(minutes=5)
MAX_DIRECTORY_FUTURE_SKEW = timedelta(seconds=30)


def _canonical(value: dict[str, Any]) -> bytes:
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
    ).encode("utf-8")


def _b64(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).decode("ascii")


def _decode(value: Any, expected: int, label: str) -> bytes:
    if not isinstance(value, str) or not value or len(value) > 400_000:
        raise ValueError(f"{label} encoding is invalid.")
    try:
        raw = base64.b64decode(value.encode("ascii"), altchars=b"-_", validate=True)
    except (ValueError, UnicodeEncodeError) as exc:
        raise ValueError(f"{label} encoding is invalid.") from exc
    if len(raw) != expected:
        raise ValueError(f"{label} must decode to exactly {expected} bytes.")
    return raw


class AuthenticatedAgentDirectory:
    """Publish signed public-key bundles for agents already enrolled by an operator.

    The directory is a discovery aid, not an enrollment authority. It never
    accepts identities from peers, grants capabilities, or changes trust state.
    """

    def __init__(
        self,
        signing_registry: AgentMessageKeyRegistry,
        encryption_registry: AgentEncryptionKeyRegistry,
        prekey_vault: OneTimePreKeyVault,
        *,
        claim_replay_store: ReplayStore | None = None,
    ) -> None:
        self.signing_registry = signing_registry
        self.encryption_registry = encryption_registry
        self.prekey_vault = prekey_vault
        if claim_replay_store is not None and not isinstance(claim_replay_store, ReplayStore):
            raise TypeError("claim_replay_store must implement atomic claim(request_id).")
        self.claim_replay_store = claim_replay_store or SQLiteReplayStore(
            signing_registry.path.with_name("agent_prekey_claims.sqlite3"),
            maximum=10_000,
        )
        self._claim_lock = threading.RLock()
        self._claim_results: dict[str, tuple[str, dict[str, Any]]] = {}

    def replenish_prekeys(
        self, agent_id: str, *, count: int = 10, operator_authorized: bool,
    ) -> int:
        if operator_authorized is not True:
            raise PermissionError("Operator authorization is required to replenish an agent prekey pool.")
        self._active_identity(agent_id)
        return len(self.prekey_vault.replenish(agent_id, count=count))

    def _active_identity(self, agent_id: str) -> tuple[dict[str, Any], dict[str, Any]]:
        if not isinstance(agent_id, str) or not agent_id.strip() or len(agent_id) > 128:
            raise ValueError("Agent ID must contain 1–128 characters.")
        owner = agent_id.strip()
        signing = [
            item for item in self.signing_registry._load()["keys"]
            if item.get("agent_id") == owner and item.get("active") is True
        ]
        encryption = [
            item for item in self.encryption_registry._load()["keys"]
            if item.get("agent_id") == owner and item.get("active") is True
        ]
        if not signing or not encryption:
            raise PermissionError("Agent must have active operator-enrolled signing and encryption keys.")
        return signing[-1], encryption[-1]

    def claim_prekeys(
        self,
        request: dict[str, Any],
        *,
        directory_id: str,
        directory_signing_key: Ed25519PrivateKey,
    ) -> dict[str, Any]:
        """Authenticate an enrolled requester and atomically issue recipient prekeys.

        Request IDs are claimed in the local SQLite replay ledger before keys
        are released. The response is signed by the pinned directory identity.
        """
        if not isinstance(request, dict) or set(request) != {
            "format", "request_id", "sender_id", "recipient_id", "created_at",
            "count", "authentication",
        }:
            raise ValueError("Prekey claim request has an invalid schema.")
        if request.get("format") != "mochi-prekey-claim/1":
            raise ValueError("Prekey claim request format is unsupported.")
        request_id = request.get("request_id")
        sender_id = request.get("sender_id")
        recipient_id = request.get("recipient_id")
        if (
            not isinstance(request_id, str) or not request_id.strip() or len(request_id) > 128
            or not isinstance(sender_id, str) or not sender_id.strip() or len(sender_id) > 128
            or not isinstance(recipient_id, str) or not recipient_id.strip() or len(recipient_id) > 128
        ):
            raise ValueError("Prekey claim request identities are invalid.")
        count = request.get("count")
        if isinstance(count, bool) or not isinstance(count, int) or not 1 <= count <= 20:
            raise ValueError("Prekey claim count must be between 1 and 20.")
        if not isinstance(directory_signing_key, Ed25519PrivateKey):
            raise TypeError("A directory Ed25519 private signing key is required.")
        if not isinstance(directory_id, str) or not directory_id.strip() or len(directory_id) > 128:
            raise ValueError("Directory ID must contain 1–128 characters.")

        created_at = request.get("created_at")
        if not isinstance(created_at, str):
            raise ValueError("Prekey claim timestamp is missing.")
        try:
            created = datetime.fromisoformat(created_at.replace("Z", "+00:00"))
        except ValueError as exc:
            raise ValueError("Prekey claim timestamp is invalid.") from exc
        if created.tzinfo is None:
            raise ValueError("Prekey claim timestamp must include a timezone.")
        age = datetime.now(timezone.utc) - created.astimezone(timezone.utc)
        if abs(age) > timedelta(minutes=5):
            raise PermissionError("Prekey claim request is expired or outside the allowed clock window.")

        auth = request.get("authentication")
        if (
            not isinstance(auth, dict)
            or set(auth) != {"algorithm", "key_id", "signature"}
            or auth.get("algorithm") != "Ed25519"
            or not isinstance(auth.get("key_id"), str)
        ):
            raise PermissionError("Prekey claim authentication metadata is missing.")
        public = Ed25519PublicKey.from_public_bytes(
            self.signing_registry.resolve(sender_id.strip(), auth["key_id"])
        )
        body = {key: value for key, value in request.items() if key != "authentication"}
        try:
            public.verify(_decode(auth.get("signature"), 64, "Prekey claim signature"), _canonical(body))
        except InvalidSignature as exc:
            raise PermissionError("Prekey claim signature verification failed.") from exc

        self._active_identity(sender_id)
        self._active_identity(recipient_id)
        claim_fingerprint = hashlib.sha256(_canonical({
            "format": request["format"],
            "request_id": request_id,
            "sender_id": sender_id.strip(),
            "recipient_id": recipient_id.strip(),
            "count": count,
        })).hexdigest()
        with self._claim_lock:
            cached = self._claim_results.get(request_id)
            if cached is not None:
                if cached[0] != claim_fingerprint:
                    raise PermissionError("A prekey claim request ID cannot be reused for different claim parameters.")
                return copy.deepcopy(cached[1])
            if not self.claim_replay_store.claim(request_id):
                raise PermissionError("This prekey claim request was already processed by this directory instance.")
            bundles = self.prekey_vault.claim_public_bundles(recipient_id, count=count)
            response_body = {
                "format": "mochi-prekey-claim-response/1",
                "request_id": request_id,
                "directory_id": directory_id.strip(),
                "recipient_id": recipient_id.strip(),
                "issued_at": datetime.now(timezone.utc).isoformat(),
                "bundles": bundles,
            }
            public_bytes = directory_signing_key.public_key().public_bytes_raw()
            response_signature = directory_signing_key.sign(_canonical(response_body))
            response = {
                **response_body,
                "authentication": {
                    "algorithm": "Ed25519",
                    "key_id": hashlib.sha256(public_bytes).hexdigest()[:24],
                    "signature": _b64(response_signature),
                },
            }
            self._claim_results[request_id] = (claim_fingerprint, response)
            return copy.deepcopy(response)

    def create_snapshot(
        self,
        agent_ids: list[str],
        *,
        directory_id: str,
        directory_signing_key: Ed25519PrivateKey,
    ) -> dict[str, Any]:
        if not isinstance(directory_signing_key, Ed25519PrivateKey):
            raise TypeError("A directory Ed25519 private signing key is required.")
        if (
            not isinstance(directory_id, str) or not directory_id.strip()
            or len(directory_id) > 128
        ):
            raise ValueError("Directory ID must contain 1–128 characters.")
        if (
            not isinstance(agent_ids, list) or not 1 <= len(agent_ids) <= MAX_DIRECTORY_AGENTS
            or len(set(agent_ids)) != len(agent_ids)
        ):
            raise ValueError("A unique list of 1–500 registered agent IDs is required.")

        entries = []
        for agent_id in agent_ids:
            signing, encryption = self._active_identity(agent_id)
            # Directory snapshots publish identity only. Prekeys are issued
            # separately through authenticated, replay-protected claims.
            entries.append({
                "agent_id": agent_id,
                "identity_state": "discovered_untrusted",
                "signing_key_id": signing["key_id"],
                "signing_public_key": signing["public_key"],
                "encryption_key_id": encryption["key_id"],
                "encryption_public_key": encryption["public_key"],
                "one_time_prekeys": [],
                "capabilities": [],
                "execution_authorized": False,
            })

        body = {
            "format": DIRECTORY_FORMAT,
            "directory_id": directory_id.strip(),
            "created_at": datetime.now(timezone.utc).isoformat(),
            "entries": entries,
        }
        signature = directory_signing_key.sign(_canonical(body))
        public = directory_signing_key.public_key().public_bytes_raw()
        snapshot = {
            **body,
            "authentication": {
                "algorithm": "Ed25519",
                "key_id": hashlib.sha256(public).hexdigest()[:24],
                "public_key": _b64(public),
                "signature": _b64(signature),
            },
        }
        if len(_canonical(snapshot)) > MAX_DIRECTORY_BYTES:
            raise ValueError("Agent directory snapshot exceeds its size limit.")
        return snapshot

    @staticmethod
    def verify_snapshot(
        snapshot: dict[str, Any],
        *,
        pinned_directory_key: Ed25519PublicKey,
        expected_directory_id: str,
    ) -> list[dict[str, Any]]:
        if not isinstance(pinned_directory_key, Ed25519PublicKey):
            raise TypeError("A pinned Ed25519 directory public key is required.")
        if not isinstance(snapshot, dict) or len(_canonical(snapshot)) > MAX_DIRECTORY_BYTES:
            raise ValueError("Agent directory snapshot is malformed or oversized.")
        auth = snapshot.get("authentication")
        if (
            set(snapshot) != {"format", "directory_id", "created_at", "entries", "authentication"}
            or snapshot.get("format") != DIRECTORY_FORMAT
            or snapshot.get("directory_id") != expected_directory_id
            or not isinstance(snapshot.get("entries"), list)
            or not 1 <= len(snapshot["entries"]) <= MAX_DIRECTORY_AGENTS
            or not isinstance(auth, dict)
            or set(auth) != {"algorithm", "key_id", "public_key", "signature"}
            or auth.get("algorithm") != "Ed25519"
        ):
            raise ValueError("Agent directory snapshot has invalid metadata.")
        created_at = snapshot.get("created_at")
        if not isinstance(created_at, str):
            raise ValueError("Agent directory creation time is missing.")
        try:
            created = datetime.fromisoformat(created_at)
        except ValueError as exc:
            raise ValueError("Agent directory creation time is invalid.") from exc
        if created.tzinfo is None:
            raise ValueError("Agent directory creation time must include a timezone.")
        age = datetime.now(timezone.utc) - created.astimezone(timezone.utc)
        if age > MAX_DIRECTORY_AGE or age < -MAX_DIRECTORY_FUTURE_SKEW:
            raise PermissionError("Agent directory snapshot is expired or not yet valid.")

        pinned = pinned_directory_key.public_bytes_raw()
        if (
            _decode(auth.get("public_key"), 32, "Directory public key") != pinned
            or hashlib.sha256(pinned).hexdigest()[:24] != auth.get("key_id")
        ):
            raise PermissionError("Agent directory signing key does not match the pinned key.")
        body = {key: value for key, value in snapshot.items() if key != "authentication"}
        try:
            pinned_directory_key.verify(
                _decode(auth.get("signature"), 64, "Directory signature"),
                _canonical(body),
            )
        except InvalidSignature as exc:
            raise PermissionError("Agent directory signature verification failed.") from exc

        seen: set[str] = set()
        safe_entries = []
        for entry in snapshot["entries"]:
            if (
                not isinstance(entry, dict)
                or set(entry) != {
                    "agent_id", "identity_state", "signing_key_id", "signing_public_key",
                    "encryption_key_id", "encryption_public_key", "one_time_prekeys",
                    "capabilities", "execution_authorized",
                }
                or entry.get("identity_state") != "discovered_untrusted"
                or entry.get("execution_authorized") is not False
                or entry.get("capabilities") != []
                or not isinstance(entry.get("agent_id"), str)
                or not entry["agent_id"].strip()
                or len(entry["agent_id"]) > 128
                or entry["agent_id"] != entry["agent_id"].strip()
                or entry["agent_id"] in seen
                or not isinstance(entry.get("one_time_prekeys"), list)
                or len(entry["one_time_prekeys"]) > 100
            ):
                raise ValueError("Agent directory entry violates the trust-neutral schema.")
            seen.add(entry["agent_id"])
            signing = _decode(entry.get("signing_public_key"), 32, "Agent signing key")
            encryption = _decode(entry.get("encryption_public_key"), 32, "Agent encryption key")
            if hashlib.sha256(signing).hexdigest()[:24] != entry.get("signing_key_id"):
                raise ValueError("Agent signing key fingerprint does not match.")
            if hashlib.sha256(encryption).hexdigest()[:24] != entry.get("encryption_key_id"):
                raise ValueError("Agent encryption key fingerprint does not match.")
            prekey_ids: set[str] = set()
            for bundle in entry["one_time_prekeys"]:
                if (
                    not isinstance(bundle, dict)
                    or set(bundle) != {"agent_id", "key_id", "public_key"}
                    or bundle.get("agent_id") != entry["agent_id"]
                ):
                    raise ValueError("Agent prekey bundle has invalid ownership or fields.")
                raw = _decode(bundle.get("public_key"), 32, "Agent prekey")
                if (
                    hashlib.sha256(raw).hexdigest()[:24] != bundle.get("key_id")
                    or bundle["key_id"] in prekey_ids
                ):
                    raise ValueError("Agent prekey fingerprint is invalid or duplicated.")
                prekey_ids.add(bundle["key_id"])
            # Return only the explicitly public discovery record. Trust remains unchanged.
            safe_entries.append(dict(entry))
        return safe_entries
