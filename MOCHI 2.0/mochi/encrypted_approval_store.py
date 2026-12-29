"""Encrypted in-memory SQLite persistence for the approval ledger."""
from __future__ import annotations

import sqlite3
import threading
from pathlib import Path
from typing import Any

from cryptography.fernet import Fernet, InvalidToken

from .core import atomic_json_write, read_json
from .transactional_approval_store import TransactionalApprovalStore, _ClosingConnection


class EncryptedTransactionalApprovalStore(TransactionalApprovalStore):
    """Keep SQLite pages in memory and persist only authenticated ciphertext."""

    def __init__(
        self, path: Path, key: bytes | str, *, recovery_key: bytes | str | None = None,
    ) -> None:
        self._cipher = Fernet(key.encode("ascii") if isinstance(key, str) else key)
        self._recovery_cipher = (
            Fernet(recovery_key.encode("ascii") if isinstance(recovery_key, str) else recovery_key)
            if recovery_key is not None else None
        )
        self._database_lock = threading.RLock()
        super().__init__(path)

    def _load_database(self) -> bytes | None:
        if not self.path.exists():
            return None
        envelope = read_json(self.path, None)
        if (
            not isinstance(envelope, dict)
            or envelope.get("schema") != "mochi-encrypted-sqlite-v1"
            or envelope.get("algorithm") != "fernet"
            or not isinstance(envelope.get("ciphertext"), str)
        ):
            raise ValueError("Encrypted approval database envelope is malformed.")
        try:
            return self._cipher.decrypt(envelope["ciphertext"].encode("ascii"))
        except InvalidToken as primary_error:
            recovery_token = envelope.get("recovery_ciphertext")
            if self._recovery_cipher is None or not isinstance(recovery_token, str):
                raise ValueError("Approval database authentication failed.") from primary_error
            try:
                return self._recovery_cipher.decrypt(recovery_token.encode("ascii"))
            except InvalidToken as recovery_error:
                raise ValueError("Approval database could not be authenticated by either key.") from recovery_error

    def _persist_database(self, payload: bytes) -> None:
        envelope = {
            "schema": "mochi-encrypted-sqlite-v1",
            "algorithm": "fernet",
            "ciphertext": self._cipher.encrypt(payload).decode("ascii"),
        }
        if self._recovery_cipher is not None:
            envelope["recovery_ciphertext"] = self._recovery_cipher.encrypt(payload).decode("ascii")
        atomic_json_write(self.path, envelope)

    def _connect(self):
        self._database_lock.acquire()
        database = None
        try:
            payload = self._load_database()
            store = self

            class EncryptedConnection(_ClosingConnection):
                def close(self):
                    try:
                        if not getattr(self, "_mochi_persisted", False):
                            store._persist_database(self.serialize())
                            self._mochi_persisted = True
                    finally:
                        try:
                            super().close()
                        finally:
                            store._database_lock.release()

            database = sqlite3.connect(
                ":memory:", timeout=15, isolation_level=None,
                factory=EncryptedConnection,
            )
            if payload is not None:
                database.deserialize(payload)
            database.row_factory = sqlite3.Row
            database.execute("PRAGMA foreign_keys = ON")
            return database
        except Exception:
            if database is not None:
                # The connection has not been returned to a caller. Avoid
                # persisting a partially loaded database on this failure path.
                try:
                    sqlite3.Connection.close(database)
                except Exception:
                    pass
            self._database_lock.release()
            raise
