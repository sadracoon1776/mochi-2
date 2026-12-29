"""Authenticated encrypted storage for private MOCHI state.

Encryption keys are supplied by the host and are never written beside the
ciphertext. This module does not provide OS keychain integration or key
recovery; hosts must provision and back up keys securely.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from cryptography.fernet import Fernet, InvalidToken

from .core import atomic_json_write, read_json


ENCRYPTED_STATE_SCHEMA = 1
ENCRYPTION_ALGORITHM = "fernet"


class EncryptedStateStore:
    """Store one JSON object as authenticated ciphertext using a host-held key."""

    def __init__(self, path: Path, key: bytes | str) -> None:
        self.path = Path(path)
        if isinstance(key, str):
            key = key.encode("ascii")
        if not isinstance(key, bytes):
            raise TypeError("Encryption key must be bytes or an ASCII Fernet key.")
        try:
            self._cipher = Fernet(key)
        except (TypeError, ValueError) as exc:
            raise ValueError("A valid Fernet key supplied by the host is required.") from exc

    @staticmethod
    def generate_key() -> bytes:
        """Generate a key for the host to store in a protected key manager."""
        return Fernet.generate_key()

    def exists(self) -> bool:
        return self.path.exists()

    def load(self, default: Any = None) -> Any:
        if not self.path.exists():
            return default
        envelope = read_json(self.path, None)
        if not isinstance(envelope, dict):
            raise ValueError("Encrypted state envelope is malformed.")
        if envelope.get("schema_version") != ENCRYPTED_STATE_SCHEMA:
            raise ValueError("Unsupported encrypted state schema.")
        if envelope.get("algorithm") != ENCRYPTION_ALGORITHM:
            raise ValueError("Unsupported encrypted state algorithm.")
        token = envelope.get("ciphertext")
        if not isinstance(token, str) or not token:
            raise ValueError("Encrypted state ciphertext is missing.")
        try:
            plaintext = self._cipher.decrypt(token.encode("ascii"))
            value = json.loads(plaintext.decode("utf-8"))
        except (InvalidToken, UnicodeError, ValueError, TypeError) as exc:
            raise ValueError("Private state authentication/decryption failed; refusing to load it.") from exc
        if not isinstance(value, dict):
            raise ValueError("Decrypted private state must be a JSON object.")
        return value

    def save(self, value: dict[str, Any]) -> None:
        if not isinstance(value, dict):
            raise TypeError("Private state must be a JSON object.")
        try:
            plaintext = json.dumps(
                value, ensure_ascii=False, sort_keys=True, separators=(",", ":")
            ).encode("utf-8")
        except (TypeError, ValueError) as exc:
            raise TypeError("Private state must contain JSON-compatible values only.") from exc
        token = self._cipher.encrypt(plaintext).decode("ascii")
        atomic_json_write(self.path, {
            "schema_version": ENCRYPTED_STATE_SCHEMA,
            "algorithm": ENCRYPTION_ALGORITHM,
            "ciphertext": token,
        })
