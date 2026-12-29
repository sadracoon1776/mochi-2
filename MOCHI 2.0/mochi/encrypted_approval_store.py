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
        initial_database_bytes: bytes | None = None,
    ) -> None:
        self._cipher = Fernet(key.encode("ascii") if isinstance(key, str) else key)
        self._recovery_cipher = (
            Fernet(recovery_key.encode("ascii") if isinstance(recovery_key, str) else recovery_key)
            if recovery_key is not None else None
        )
        self._database_lock = threading.RLock()
        self._initial_database_bytes = initial_database_bytes
        super().__init__(path)
        self._initial_database_bytes = None

    def _load_database(self) -> bytes | None:
        if not self.path.exists():
            return self._initial_database_bytes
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
                try:
                    sqlite3.Connection.close(database)
                except Exception:
                    pass
            self._database_lock.release()
            raise

    def database_counts(self) -> dict[str, int]:
        """Return row counts for the complete approval database during migration checks."""
        with self._connect() as db:
            return {
                table: int(db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])
                for table in ("consumed_approvals", "pending_lessons", "lesson_decisions")
            }


def migrate_legacy_approval_database(
    legacy_path: Path, encrypted_path: Path, key: bytes | str, *,
    recovery_key: bytes | str | None = None,
) -> EncryptedTransactionalApprovalStore:
    """Encrypt an existing approval database, verify its records, then remove plaintext."""
    legacy_path = Path(legacy_path)
    encrypted_path = Path(encrypted_path)
    if not legacy_path.is_file():
        raise FileNotFoundError(legacy_path)
    if encrypted_path.exists():
        raise FileExistsError("Both plaintext and encrypted approval databases exist; reconcile manually.")
    legacy = sqlite3.connect(str(legacy_path), timeout=15)
    try:
        legacy.row_factory = sqlite3.Row
        tables = {
            row["name"] for row in legacy.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }
        required_tables = {"consumed_approvals", "pending_lessons", "lesson_decisions"}
        if not required_tables.issubset(tables):
            raise ValueError("Legacy approval database schema is incomplete.")
        counts_before = {
            table: int(legacy.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])
            for table in sorted(required_tables)
        }
        legacy.execute("PRAGMA wal_checkpoint(FULL)")
        payload = legacy.serialize()
    finally:
        legacy.close()

    encrypted = EncryptedTransactionalApprovalStore(
        encrypted_path, key, recovery_key=recovery_key,
        initial_database_bytes=payload,
    )
    counts_after = encrypted.database_counts()
    if counts_after != counts_before:
        raise ValueError("Encrypted approval database migration did not preserve all records.")
    # Validate every persisted lesson and proposal before deleting the old file.
    encrypted.list()
    encrypted.export_pending_proposals()
    encrypted.accepted_lessons()

    for suffix in ("", "-wal", "-shm", "-journal"):
        candidate = Path(str(legacy_path) + suffix)
        if candidate.exists():
            candidate.unlink()
    return encrypted
