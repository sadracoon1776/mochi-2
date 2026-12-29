"""Atomic replay claims for single-host and externally shared agent transports.

SQLiteReplayStore supports multiple MOCHI processes sharing one local database.
For multi-host deployments, inject a backend whose claim() operation is atomic
and globally shared (for example, a transactional database or Redis SET NX).
"""
from __future__ import annotations

import sqlite3
import threading
from contextlib import closing
from pathlib import Path
from typing import Protocol, runtime_checkable

MAX_REPLAYS = 10_000


@runtime_checkable
class ReplayStore(Protocol):
    def claim(self, message_id: str) -> bool:
        """Atomically reserve a message ID; return False if it already exists."""
        ...


class SQLiteReplayStore:
    """Cross-process atomic replay ledger backed by SQLite transactions."""

    def __init__(self, path: Path, *, maximum: int = MAX_REPLAYS) -> None:
        if isinstance(maximum, bool) or not isinstance(maximum, int) or not 1 <= maximum <= MAX_REPLAYS:
            raise ValueError("Replay capacity must be between 1 and 10000.")
        self.path = Path(path)
        self.maximum = maximum
        self._lock = threading.RLock()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path, timeout=15)) as connection:
            connection.execute("PRAGMA journal_mode = WAL")
            connection.execute(
                "CREATE TABLE IF NOT EXISTS replay_ids ("
                "message_id TEXT PRIMARY KEY, claimed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)"
            )

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.path, timeout=15, isolation_level=None)
        connection.execute("PRAGMA busy_timeout = 15000")
        return connection

    def seed(self, message_ids: list[str]) -> None:
        """Import legacy replay IDs without weakening uniqueness guarantees."""
        if not isinstance(message_ids, list) or len(message_ids) > self.maximum:
            raise ValueError("Legacy replay IDs exceed the configured ledger limit.")
        if any(not isinstance(item, str) or not item or len(item) > 256 for item in message_ids):
            raise ValueError("Legacy replay IDs are malformed.")
        with self._lock, closing(self._connect()) as connection:
            try:
                connection.execute("BEGIN IMMEDIATE")
                present = {
                    row[0] for row in connection.execute("SELECT message_id FROM replay_ids")
                }
                new_ids = set(message_ids) - present
                if len(present) + len(new_ids) > self.maximum:
                    raise ValueError("Legacy replay IDs exceed the configured ledger limit.")
                connection.executemany(
                    "INSERT OR IGNORE INTO replay_ids(message_id) VALUES (?)",
                    [(item,) for item in new_ids],
                )
                connection.execute("COMMIT")
            except Exception:
                if connection.in_transaction:
                    connection.execute("ROLLBACK")
                raise

    def claim(self, message_id: str) -> bool:
        if not isinstance(message_id, str) or not message_id or len(message_id) > 256:
            raise ValueError("Replay message ID must contain 1–256 characters.")
        with self._lock, closing(self._connect()) as connection:
            try:
                connection.execute("BEGIN IMMEDIATE")
                existing = connection.execute(
                    "SELECT 1 FROM replay_ids WHERE message_id = ?", (message_id,)
                ).fetchone()
                if existing is not None:
                    connection.execute("ROLLBACK")
                    return False
                count = connection.execute("SELECT COUNT(*) FROM replay_ids").fetchone()[0]
                if count >= self.maximum:
                    connection.execute("ROLLBACK")
                    raise ValueError("Replay ledger is full; operator maintenance is required.")
                connection.execute(
                    "INSERT INTO replay_ids(message_id) VALUES (?)", (message_id,)
                )
                connection.execute("COMMIT")
                return True
            except Exception:
                if connection.in_transaction:
                    connection.execute("ROLLBACK")
                raise


class CallbackReplayStore:
    """Adapter for a host-provided globally shared atomic replay service.

    The callback must perform an atomic insert-if-absent operation and return
    True only to the single caller that successfully reserves the ID.
    """

    def __init__(self, claim_callback) -> None:
        if not callable(claim_callback):
            raise TypeError("A callable atomic replay claim is required.")
        self._claim = claim_callback

    def claim(self, message_id: str) -> bool:
        if not isinstance(message_id, str) or not message_id or len(message_id) > 256:
            raise ValueError("Replay message ID must contain 1–256 characters.")
        result = self._claim(message_id)
        if not isinstance(result, bool):
            raise TypeError("Replay claim backend must return a boolean.")
        return result
