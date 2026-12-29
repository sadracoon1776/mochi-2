"""Durable single-host recipient prekey vault.

Private X25519 keys are encrypted with a host-supplied 256-bit key before
SQLite persistence. SQLite transactions coordinate processes on one host;
this is deliberately not a shared-network-filesystem or multi-host database.
"""
from __future__ import annotations

import hashlib
import os
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.x25519 import (
    X25519PrivateKey,
    X25519PublicKey,
)
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from .secure_agent_transport import _b64, _public_bytes, encryption_key_id


class SQLiteEncryptedPreKeyVault:
    """Persistent, encrypted-at-rest, single-use X25519 prekeys for one host.

    Supply a 32-byte secret from an OS key store or operator-managed secret
    source. The secret is never written to SQLite. Losing it makes stored
    prekeys unrecoverable; rotating it requires an explicit migration.
    """

    def __init__(
        self,
        path: Path,
        *,
        encryption_key: bytes,
        maximum_per_agent: int = 100,
        lifetime: timedelta = timedelta(days=7),
    ) -> None:
        if not isinstance(encryption_key, bytes) or len(encryption_key) != 32:
            raise ValueError("A host-managed 32-byte prekey encryption key is required.")
        if isinstance(maximum_per_agent, bool) or not isinstance(maximum_per_agent, int) or not 1 <= maximum_per_agent <= 1000:
            raise ValueError("Prekey capacity must be between 1 and 1000.")
        if not isinstance(lifetime, timedelta) or lifetime <= timedelta(0) or lifetime > timedelta(days=30):
            raise ValueError("Prekey lifetime must be positive and no longer than 30 days.")
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._key = bytes(encryption_key)
        self.maximum_per_agent = maximum_per_agent
        self.lifetime = lifetime
        self._lock = threading.RLock()
        with self._connection() as db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS recipient_prekeys (
                    agent_id TEXT NOT NULL,
                    key_id TEXT NOT NULL,
                    public_key BLOB NOT NULL,
                    nonce BLOB NOT NULL,
                    encrypted_private_key BLOB NOT NULL,
                    created_at TEXT NOT NULL,
                    expires_at TEXT NOT NULL,
                    claimed INTEGER NOT NULL DEFAULT 0 CHECK (claimed IN (0, 1)),
                    PRIMARY KEY (agent_id, key_id)
                )
            """)
            db.execute("CREATE INDEX IF NOT EXISTS prekey_available ON recipient_prekeys(agent_id, claimed, expires_at)")
        try:
            os.chmod(self.path, 0o600)
        except OSError:
            # Windows ACLs are managed by the host; callers must protect the
            # containing directory and supplied key through their OS facility.
            pass

    @contextmanager
    def _connection(self):
        db = sqlite3.connect(str(self.path), timeout=15, isolation_level=None)
        try:
            db.execute("PRAGMA busy_timeout=15000")
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("PRAGMA synchronous=FULL")
            yield db
        finally:
            db.close()

    @staticmethod
    def _owner(agent_id: str) -> str:
        if not isinstance(agent_id, str) or not agent_id.strip() or len(agent_id) > 128:
            raise ValueError("Agent ID must contain 1–128 characters.")
        return agent_id.strip()

    @staticmethod
    def _aad(agent_id: str, key_id: str, expires_at: str) -> bytes:
        return f"MOCHI-PREKEY/1\\0{agent_id}\\0{key_id}\\0{expires_at}".encode("utf-8")

    def _prune(self, db: sqlite3.Connection, owner: str, now: datetime) -> None:
        db.execute(
            "DELETE FROM recipient_prekeys WHERE agent_id=? AND expires_at<=?",
            (owner, now.isoformat()),
        )

    def replenish(self, agent_id: str, *, count: int = 10) -> list[dict[str, str]]:
        owner = self._owner(agent_id)
        if isinstance(count, bool) or not isinstance(count, int) or not 1 <= count <= 100:
            raise ValueError("Prekey replenishment count must be between 1 and 100.")
        now = datetime.now(timezone.utc)
        expires = (now + self.lifetime).isoformat()
        created: list[dict[str, str]] = []
        with self._lock, self._connection() as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                self._prune(db, owner, now)
                existing = db.execute(
                    "SELECT COUNT(*) FROM recipient_prekeys WHERE agent_id=?", (owner,)
                ).fetchone()[0]
                if existing + count > self.maximum_per_agent:
                    raise ValueError("Recipient prekey pool capacity would be exceeded.")
                for _ in range(count):
                    private = X25519PrivateKey.generate()
                    public_raw = _public_bytes(private.public_key())
                    key_id = hashlib.sha256(public_raw).hexdigest()[:24]
                    nonce = os.urandom(12)
                    private_raw = private.private_bytes(
                        serialization.Encoding.Raw,
                        serialization.PrivateFormat.Raw,
                        serialization.NoEncryption(),
                    )
                    ciphertext = AESGCM(self._key).encrypt(
                        nonce, private_raw, self._aad(owner, key_id, expires)
                    )
                    db.execute(
                        """INSERT INTO recipient_prekeys
                        (agent_id,key_id,public_key,nonce,encrypted_private_key,created_at,expires_at,claimed)
                        VALUES (?,?,?,?,?,?,?,0)""",
                        (owner, key_id, public_raw, nonce, ciphertext, now.isoformat(), expires),
                    )
                    created.append({
                        "agent_id": owner,
                        "key_id": key_id,
                        "public_key": _b64(public_raw),
                    })
                db.execute("COMMIT")
            except Exception:
                db.execute("ROLLBACK")
                raise
        return created

    def claim_public_bundles(self, agent_id: str, *, count: int = 10) -> list[dict[str, str]]:
        owner = self._owner(agent_id)
        if isinstance(count, bool) or not isinstance(count, int) or not 1 <= count <= 100:
            raise ValueError("Prekey claim count must be between 1 and 100.")
        now = datetime.now(timezone.utc)
        with self._lock, self._connection() as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                self._prune(db, owner, now)
                rows = db.execute(
                    """SELECT key_id,public_key FROM recipient_prekeys
                    WHERE agent_id=? AND claimed=0 ORDER BY created_at,key_id LIMIT ?""",
                    (owner, count),
                ).fetchall()
                if not rows:
                    raise PermissionError("Recipient has no unreserved one-time prekeys; replenish its pool.")
                db.executemany(
                    "UPDATE recipient_prekeys SET claimed=1 WHERE agent_id=? AND key_id=? AND claimed=0",
                    [(owner, row[0]) for row in rows],
                )
                db.execute("COMMIT")
            except Exception:
                db.execute("ROLLBACK")
                raise
        return [{"agent_id": owner, "key_id": key_id, "public_key": _b64(public)} for key_id, public in rows]

    def public_bundles(self, agent_id: str) -> list[dict[str, str]]:
        owner = self._owner(agent_id)
        return self.claim_public_bundles(owner, count=max(1, min(100, self.available_count(owner)))) if self.available_count(owner) else []

    def available_count(self, agent_id: str) -> int:
        owner = self._owner(agent_id)
        now = datetime.now(timezone.utc)
        with self._lock, self._connection() as db:
            self._prune(db, owner, now)
            return db.execute(
                "SELECT COUNT(*) FROM recipient_prekeys WHERE agent_id=? AND claimed=0",
                (owner,),
            ).fetchone()[0]

    def resolve_public(self, agent_id: str, state: str = "active") -> X25519PublicKey:
        if state != "active":
            raise ValueError("Only active one-time prekeys can be resolved.")
        bundles = self.claim_public_bundles(agent_id, count=1)
        import base64
        return X25519PublicKey.from_public_bytes(
            base64.urlsafe_b64decode(bundles[0]["public_key"].encode("ascii"))
        )

    def decrypt_once(
        self,
        agent_id: str,
        key_id: str,
        decrypt_callback: Callable[[X25519PrivateKey], bytes],
    ) -> bytes:
        owner = self._owner(agent_id)
        if not isinstance(key_id, str) or len(key_id) != 24 or not callable(decrypt_callback):
            raise ValueError("One-time prekey ID or decrypt callback is invalid.")
        now = datetime.now(timezone.utc)
        with self._lock, self._connection() as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                self._prune(db, owner, now)
                row = db.execute(
                    """SELECT public_key,nonce,encrypted_private_key,expires_at
                    FROM recipient_prekeys WHERE agent_id=? AND key_id=?""",
                    (owner, key_id),
                ).fetchone()
                if row is None:
                    raise PermissionError("One-time recipient prekey is unknown, expired, or already consumed.")
                public_raw, nonce, ciphertext, expires_at = row
                try:
                    private_raw = AESGCM(self._key).decrypt(
                        nonce, ciphertext, self._aad(owner, key_id, expires_at)
                    )
                    private = X25519PrivateKey.from_private_bytes(private_raw)
                    if _public_bytes(private.public_key()) != public_raw:
                        raise ValueError("Stored prekey public/private pair does not match.")
                    plaintext = decrypt_callback(private)
                except Exception:
                    raise
                db.execute(
                    "DELETE FROM recipient_prekeys WHERE agent_id=? AND key_id=?",
                    (owner, key_id),
                )
                db.execute("COMMIT")
                return plaintext
            except Exception:
                db.execute("ROLLBACK")
                raise
