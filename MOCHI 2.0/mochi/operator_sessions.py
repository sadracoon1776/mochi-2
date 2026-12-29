"""Short-lived, signed operator sessions for privileged MOCHI operations.

The host supplies a root-verified operator registry and an encrypted nonce store.
Mochi verifies operator signatures; it never issues operator credentials.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from threading import Lock
from typing import Any, Callable

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from .private_state_approval import _decode_b64

MAX_CLOCK_SKEW = timedelta(minutes=5)
MAX_NONCES = 5000
_ALLOWED_SESSION_PERMISSIONS = frozenset({
    "agent.manage",
    "identity.review",
    "consent.manage",
    "action.review",
    "runtime.start",
    "task.result.review",
    "lesson.review",
})
_NONCE_LOCK = Lock()


def canonical_operator_attestation(payload: dict[str, str]) -> bytes:
    required = {"operator_id", "permission", "nonce", "issued_at"}
    if not isinstance(payload, dict) or set(payload) != required:
        raise ValueError("Operator attestation has an invalid shape.")
    if any(not isinstance(value, str) for value in payload.values()):
        raise ValueError("Operator attestation fields must be text.")
    if not payload["operator_id"].strip() or len(payload["operator_id"]) > 128:
        raise ValueError("Operator identity is invalid.")
    if payload["permission"] not in _ALLOWED_SESSION_PERMISSIONS:
        raise ValueError("Operator permission is not supported.")
    if not 16 <= len(payload["nonce"]) <= 128:
        raise ValueError("Operator nonce must contain 16–128 characters.")
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    if len(encoded) > 4096:
        raise ValueError("Operator attestation exceeds its size limit.")
    return encoded


@dataclass(frozen=True)
class OperatorSession:
    """A verified, permission-specific bearer session; never a caller-supplied boolean."""

    operator_id: str
    permission: str
    nonce: str
    issued_at: str
    signature: str
    registry_revision: int
    session_id: str


class OperatorSessionAuthenticator:
    """Verify signed one-use challenges against an offline-root-signed registry."""

    def __init__(
        self,
        *,
        registry: dict[str, Any],
        nonce_store: Any,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        if not isinstance(registry, dict):
            raise TypeError("A root-verified operator registry is required.")
        keys = registry.get("reviewer_public_keys")
        permissions = registry.get("reviewer_permissions")
        revision = registry.get("revision")
        if not isinstance(keys, dict) or not isinstance(permissions, dict):
            raise ValueError("Verified operator registry is malformed.")
        if isinstance(revision, bool) or not isinstance(revision, int) or revision < 1:
            raise ValueError("Verified operator registry revision is invalid.")
        if not callable(getattr(nonce_store, "load", None)) or not callable(getattr(nonce_store, "save", None)):
            raise TypeError("Nonce storage must provide load() and save().")
        self.registry_revision = revision
        self.public_keys = dict(keys)
        self.permissions = {key: list(value) for key, value in permissions.items()}
        self.nonce_store = nonce_store
        self.clock = clock or (lambda: datetime.now(timezone.utc))

    def authenticate(self, attestation: dict[str, str]) -> OperatorSession:
        if not isinstance(attestation, dict) or set(attestation) != {
            "operator_id", "permission", "nonce", "issued_at", "signature"
        }:
            raise PermissionError("A complete signed operator attestation is required.")
        if any(not isinstance(attestation[field], str) for field in (
            "operator_id", "permission", "nonce", "issued_at", "signature",
        )):
            raise PermissionError("Operator attestation fields must be text.")
        operator_id = attestation["operator_id"]
        permission = attestation["permission"]
        if permission not in _ALLOWED_SESSION_PERMISSIONS:
            raise PermissionError("Requested operator permission is not supported.")
        if permission not in self.permissions.get(operator_id, []):
            raise PermissionError("Operator registry does not grant the requested permission.")
        public_key = self.public_keys.get(operator_id)
        if not isinstance(public_key, str):
            raise PermissionError("Operator is not active in the verified registry.")
        payload = {key: attestation[key] for key in ("operator_id", "permission", "nonce", "issued_at")}
        canonical = canonical_operator_attestation(payload)
        issued_at = payload["issued_at"]
        try:
            issued = datetime.fromisoformat(issued_at.replace("Z", "+00:00"))
        except (AttributeError, ValueError) as exc:
            raise PermissionError("Operator attestation timestamp is invalid.") from exc
        now = self.clock()
        if now.tzinfo is None or issued.tzinfo is None or abs(now - issued) > MAX_CLOCK_SKEW:
            raise PermissionError("Operator attestation is expired or outside the allowed clock window.")
        key_bytes = _decode_b64(public_key, expected_length=32)
        signature_bytes = _decode_b64(attestation["signature"], expected_length=64)
        try:
            Ed25519PublicKey.from_public_bytes(key_bytes).verify(signature_bytes, canonical)
        except (InvalidSignature, ValueError) as exc:
            raise PermissionError("Operator attestation signature verification failed.") from exc
        with _NONCE_LOCK:
            state = self.nonce_store.load({"nonces": []})
            if not isinstance(state, dict) or not isinstance(state.get("nonces"), list):
                raise ValueError("Operator nonce ledger is malformed.")
            nonces = state["nonces"]
            cutoff = now - timedelta(days=1)
            retained = []
            for item in nonces:
                if not isinstance(item, dict):
                    raise ValueError("Operator nonce ledger contains a malformed record.")
                try:
                    used_at = datetime.fromisoformat(str(item.get("used_at", "")).replace("Z", "+00:00"))
                except ValueError:
                    raise ValueError("Operator nonce ledger contains an invalid timestamp.") from None
                if used_at.tzinfo is None:
                    raise ValueError("Operator nonce ledger timestamps must include a timezone.")
                if used_at >= cutoff:
                    retained.append(item)
            state["nonces"] = nonces = retained
            if len(nonces) >= MAX_NONCES:
                raise ValueError("Operator nonce ledger reached its active-record limit.")
            if any(item.get("operator_id") == operator_id and item.get("nonce") == payload["nonce"]
                   for item in nonces):
                raise PermissionError("Operator attestation nonce has already been used.")
            nonces.append({
                "operator_id": operator_id,
                "permission": permission,
                "nonce": payload["nonce"],
                "used_at": now.astimezone(timezone.utc).isoformat(),
            })
            self.nonce_store.save(state)
        session_id = hashlib.sha256(canonical + signature_bytes).hexdigest()
        return OperatorSession(
            operator_id=operator_id, permission=permission, nonce=payload["nonce"],
            issued_at=issued_at, signature=attestation["signature"],
            registry_revision=self.registry_revision, session_id=session_id,
        )

    def authorize(self, session: OperatorSession, permission: str) -> dict[str, Any]:
        if not isinstance(session, OperatorSession):
            raise PermissionError("A verified operator session is required; booleans are not credentials.")
        if permission != session.permission or permission not in self.permissions.get(session.operator_id, []):
            raise PermissionError("Operator session does not grant this operation.")
        if session.registry_revision != self.registry_revision:
            raise PermissionError("Operator session was issued under a different registry revision.")
        payload = {
            "operator_id": session.operator_id,
            "permission": session.permission,
            "nonce": session.nonce,
            "issued_at": session.issued_at,
        }
        canonical = canonical_operator_attestation(payload)
        try:
            issued = datetime.fromisoformat(session.issued_at.replace("Z", "+00:00"))
        except ValueError as exc:
            raise PermissionError("Operator session timestamp is invalid.") from exc
        now = self.clock()
        if now.tzinfo is None or issued.tzinfo is None or abs(now - issued) > MAX_CLOCK_SKEW:
            raise PermissionError("Operator session has expired.")
        public_key = self.public_keys.get(session.operator_id)
        if not isinstance(public_key, str):
            raise PermissionError("Operator is no longer active in the verified registry.")
        try:
            key_bytes = _decode_b64(public_key, expected_length=32)
            signature_bytes = _decode_b64(session.signature, expected_length=64)
            Ed25519PublicKey.from_public_bytes(key_bytes).verify(signature_bytes, canonical)
        except (InvalidSignature, ValueError) as exc:
            raise PermissionError("Operator session signature is invalid.") from exc
        expected_id = hashlib.sha256(canonical + signature_bytes).hexdigest()
        if expected_id != session.session_id:
            raise PermissionError("Operator session integrity check failed.")
        return {
            "authenticated": True,
            "operator_id": session.operator_id,
            "permission": permission,
            "session_id": session.session_id,
            "registry_revision": self.registry_revision,
        }
