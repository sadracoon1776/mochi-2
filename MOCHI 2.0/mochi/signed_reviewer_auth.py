"""Ed25519-backed reviewer authentication using MOCHI's signed operator registry."""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timedelta, timezone
from typing import Any, Callable
from threading import Lock

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from .private_state_approval import _decode_b64

NONCES_PATH = "verification/reviewer_nonces.json"
MAX_NONCES = 2000
MAX_CLOCK_SKEW = timedelta(minutes=5)
PURPOSE = "task_result_review"
_NONCE_LOCK = Lock()


def canonical_reviewer_attestation(payload: dict[str, str]) -> bytes:
    required = {"reviewer_id", "purpose", "nonce", "issued_at"}
    if not isinstance(payload, dict) or set(payload) != required:
        raise ValueError("Reviewer attestation has an invalid shape.")
    if any(not isinstance(value, str) for value in payload.values()):
        raise ValueError("Reviewer attestation fields must be text.")
    if payload["purpose"] != PURPOSE:
        raise ValueError("Reviewer attestation purpose is invalid.")
    encoded = json.dumps(
        payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
    ).encode("utf-8")
    if len(encoded) > 4096:
        raise ValueError("Reviewer attestation exceeds its size limit.")
    return encoded


class SignedReviewerAuthenticator:
    """Authenticate a human reviewer using a verified registry and one-use signature.

    The registry argument must be the result of OperatorKeyRegistry.verify()
    over the externally root-signed operator registry snapshot. Attestations
    contain the current reviewer's signed, short-lived challenge response.
    """

    def __init__(
        self,
        workspace: Any,
        *,
        registry: dict[str, Any],
        attestations: dict[str, dict[str, str]],
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        if not isinstance(registry, dict):
            raise TypeError("A verified operator registry result is required.")
        keys = registry.get("reviewer_public_keys")
        permissions = registry.get("reviewer_permissions")
        if not isinstance(keys, dict) or not isinstance(permissions, dict):
            raise ValueError("Verified operator registry result is malformed.")
        if not isinstance(attestations, dict):
            raise TypeError("Reviewer attestations must be mapped by reviewer ID.")
        revision = registry.get("revision")
        if isinstance(revision, bool) or not isinstance(revision, int) or revision < 1:
            raise ValueError("Verified operator registry revision is invalid.")
        self.workspace = workspace
        self.registry_revision = revision
        self.public_keys = dict(keys)
        self.permissions = {key: list(value) for key, value in permissions.items()}
        self.attestations = dict(attestations)
        self.clock = clock or (lambda: datetime.now(timezone.utc))

    def _load_nonces(self) -> dict[str, Any]:
        try:
            data = json.loads(self.workspace.read_file(NONCES_PATH)["content"])
        except KeyError:
            return {"nonces": []}
        except (TypeError, ValueError) as exc:
            raise ValueError("Reviewer nonce ledger is invalid JSON.") from exc
        if (
            not isinstance(data, dict)
            or not isinstance(data.get("nonces"), list)
            or len(data["nonces"]) > MAX_NONCES
            or not all(isinstance(item, dict) for item in data["nonces"])
        ):
            raise ValueError("Reviewer nonce ledger has an invalid structure.")
        return data

    def authenticate_reviewer(self, reviewer_id: str, reviewer_type: str) -> dict[str, Any]:
        if reviewer_type != "human":
            raise PermissionError("This authenticator supports human reviewers only.")
        if not isinstance(reviewer_id, str) or not reviewer_id.strip() or len(reviewer_id) > 128:
            raise PermissionError("Reviewer identity is invalid.")
        if "task.result.review" not in self.permissions.get(reviewer_id, []):
            raise PermissionError("Reviewer lacks the signed task-review permission.")
        public_key = self.public_keys.get(reviewer_id)
        attestation = self.attestations.get(reviewer_id)
        if not isinstance(public_key, str) or not isinstance(attestation, dict):
            raise PermissionError("No active signed reviewer identity or attestation is available.")
        nonce = attestation.get("nonce")
        issued_at = attestation.get("issued_at")
        signature = attestation.get("signature")
        if not isinstance(nonce, str) or not 16 <= len(nonce) <= 128:
            raise ValueError("Reviewer attestation nonce is invalid.")
        if not isinstance(issued_at, str) or not isinstance(signature, str):
            raise ValueError("Reviewer attestation is incomplete.")
        try:
            issued = datetime.fromisoformat(issued_at.replace("Z", "+00:00"))
        except ValueError as exc:
            raise ValueError("Reviewer attestation timestamp is invalid.") from exc
        current = self.clock()
        if current.tzinfo is None or issued.tzinfo is None:
            raise ValueError("Reviewer attestation times must include timezones.")
        if abs(current - issued) > MAX_CLOCK_SKEW:
            raise PermissionError("Reviewer attestation is expired or outside the allowed clock window.")
        payload = {
            "reviewer_id": reviewer_id,
            "purpose": PURPOSE,
            "nonce": nonce,
            "issued_at": issued_at,
        }
        canonical = canonical_reviewer_attestation(payload)
        key_bytes = _decode_b64(public_key, expected_length=32)
        signature_bytes = _decode_b64(signature, expected_length=64)
        try:
            Ed25519PublicKey.from_public_bytes(key_bytes).verify(signature_bytes, canonical)
        except (InvalidSignature, ValueError) as exc:
            raise PermissionError("Reviewer attestation signature verification failed.") from exc

        attestation_id = hashlib.sha256(canonical + signature_bytes).hexdigest()
        with _NONCE_LOCK:
            data = self._load_nonces()
            if any(
                item.get("reviewer_id") == reviewer_id and item.get("nonce") == nonce
                for item in data["nonces"]
            ):
                raise PermissionError("Reviewer attestation nonce has already been used.")
            if len(data["nonces"]) >= MAX_NONCES:
                raise ValueError("Reviewer nonce ledger has reached its record limit.")
            data["nonces"].append({
                "reviewer_id": reviewer_id,
                "nonce": nonce,
                "attestation_id": attestation_id,
                "used_at": current.astimezone(timezone.utc).isoformat(),
            })
            self.workspace.write_file(
                NONCES_PATH, json.dumps(data, ensure_ascii=False, indent=2), overwrite=True,
            )
        return {
            "authenticated": True,
            "subject_id": reviewer_id,
            "auth_method": "ed25519_signed_operator_registry",
            "attestation_id": attestation_id,
            "registry_revision": self.registry_revision,
            "reviewer_key_sha256": hashlib.sha256(key_bytes).hexdigest(),
        }
