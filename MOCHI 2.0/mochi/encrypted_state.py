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


ENCRYPTED_STATE_SCHEMA = 2
ENCRYPTION_ALGORITHM = "fernet"


class EncryptedStateStore:
    """Store one JSON object as authenticated ciphertext using a host-held key."""

    def __init__(self, path: Path, key: bytes | str, *, recovery_key: bytes | str | None = None) -> None:
        self.path = Path(path)
        if isinstance(key, str):
            key = key.encode("ascii")
        if not isinstance(key, bytes):
            raise TypeError("Encryption key must be bytes or an ASCII Fernet key.")
        if isinstance(recovery_key, str):
            recovery_key = recovery_key.encode("ascii")
        if recovery_key is not None and not isinstance(recovery_key, bytes):
            raise TypeError("Recovery key must be bytes or an ASCII Fernet key.")
        try:
            self._cipher = Fernet(key)
            self._recovery_cipher = Fernet(recovery_key) if recovery_key is not None else None
            self._recovery_key = recovery_key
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
        if envelope.get("schema_version") not in {1, ENCRYPTED_STATE_SCHEMA}:
            raise ValueError("Unsupported encrypted state schema.")
        if envelope.get("algorithm") != ENCRYPTION_ALGORITHM:
            raise ValueError("Unsupported encrypted state algorithm.")
        token = envelope.get("ciphertext")
        if not isinstance(token, str) or not token:
            raise ValueError("Encrypted state ciphertext is missing.")
        try:
            plaintext = self._cipher.decrypt(token.encode("ascii"))
        except InvalidToken as primary_error:
            recovery_token = envelope.get("recovery_ciphertext")
            if not isinstance(recovery_token, str) or self._recovery_cipher is None:
                raise ValueError("Private state authentication/decryption failed; refusing to load it.") from primary_error
            try:
                plaintext = self._recovery_cipher.decrypt(recovery_token.encode("ascii"))
            except InvalidToken as recovery_error:
                raise ValueError("Primary and recovery keys could not authenticate private state.") from recovery_error
        try:
            value = json.loads(plaintext.decode("utf-8"))
        except (UnicodeError, ValueError, TypeError) as exc:
            raise ValueError("Decrypted private state is not valid JSON.") from exc
        if not isinstance(value, dict):
            raise ValueError("Decrypted private state must be a JSON object.")
        return value

    def rekey(self, new_key: bytes | str) -> None:
        """Re-encrypt existing state under a new primary key without plaintext export.

        Keep the old/recovery key in a separate protected backup until the host
        has verified that the new key can reopen the file.
        """
        if isinstance(new_key, str):
            new_key = new_key.encode("ascii")
        if not isinstance(new_key, bytes):
            raise TypeError("New encryption key must be bytes or an ASCII Fernet key.")
        try:
            new_primary = Fernet(new_key)
        except (TypeError, ValueError) as exc:
            raise ValueError("A valid new Fernet key is required.") from exc
        value = self.load()
        previous_cipher = self._cipher
        self._cipher = new_primary
        try:
            self.save(value)
        except Exception:
            self._cipher = previous_cipher
            raise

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
        envelope = {
            "schema_version": ENCRYPTED_STATE_SCHEMA,
            "algorithm": ENCRYPTION_ALGORITHM,
            "ciphertext": token,
        }
        if self._recovery_cipher is not None:
            envelope["recovery_ciphertext"] = self._recovery_cipher.encrypt(plaintext).decode("ascii")
        atomic_json_write(self.path, envelope)
