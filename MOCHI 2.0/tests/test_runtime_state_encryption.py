"""Tests for encrypted runtime JSON persistence and reviewed migration."""
import json
import tempfile
import unittest
import os
from unittest.mock import patch
from pathlib import Path

from cryptography.fernet import Fernet

from mochi.encrypted_approval_store import EncryptedTransactionalApprovalStore
from mochi.transactional_approval_store import TransactionalApprovalStore

from mochi.application import MochiApplication
from mochi.core import (
    atomic_json_write,
    configure_json_state_encryption,
    migrate_json_state_directory,
    read_json,
)
from run import build_runtime


class RuntimeStateEncryptionTests(unittest.TestCase):
    def test_runtime_json_is_authenticated_and_encrypted_at_rest(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            key, recovery = Fernet.generate_key(), Fernet.generate_key()
            configure_json_state_encryption(root, key, recovery_key=recovery)
            path = root / "memory.json"
            atomic_json_write(path, [{"content": "PRIVATE_RUNTIME_SENTINEL"}])
            raw = path.read_text(encoding="utf-8")
            self.assertNotIn("PRIVATE_RUNTIME_SENTINEL", raw)
            self.assertEqual(read_json(path, []), [{"content": "PRIVATE_RUNTIME_SENTINEL"}])

    def test_wrong_primary_key_uses_separate_recovery_key(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            primary, recovery = Fernet.generate_key(), Fernet.generate_key()
            path = root / "workspace.json"
            configure_json_state_encryption(root, primary, recovery_key=recovery)
            atomic_json_write(path, {"agents": {"mochi": {"private.txt": "secret"}}})
            configure_json_state_encryption(root, Fernet.generate_key(), recovery_key=recovery)
            self.assertEqual(
                read_json(path, {}),
                {"agents": {"mochi": {"private.txt": "secret"}}},
            )

    def test_encrypted_state_fails_closed_without_key_or_with_wrong_keys(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            key = Fernet.generate_key()
            path = root / "audit.json"
            configure_json_state_encryption(root, key)
            atomic_json_write(path, [{"event": "private"}])
            raw = path.read_text(encoding="utf-8")
            # A different root has no key configured for this file.
            other = root.parent / (root.name + "-unconfigured")
            other.mkdir()
            unconfigured_path = other / "audit.json"
            unconfigured_path.write_text(raw, encoding="utf-8")
            with self.assertRaises(ValueError):
                read_json(unconfigured_path, {})
            configure_json_state_encryption(root, Fernet.generate_key())
            with self.assertRaises(ValueError):
                read_json(path, [])

    def test_plaintext_migration_requires_approval_and_encrypts_files(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            path = root / "agents.json"
            path.write_text(json.dumps([{"agent_id": "mochi", "identity": {"name": "Mochi"}}]))
            configure_json_state_encryption(root, Fernet.generate_key())
            with self.assertRaises(PermissionError):
                migrate_json_state_directory(root, operator_approved=False)
            result = migrate_json_state_directory(root, operator_approved=True)
            self.assertEqual(result["encrypted"], 1)
            self.assertNotIn('"identity"', path.read_text(encoding="utf-8"))
            self.assertEqual(read_json(path, []), [{"agent_id": "mochi", "identity": {"name": "Mochi"}}])

    def test_secure_runtime_reopens_encrypted_memory_and_approval_store(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            keys = {
                "MOCHI_IDENTITY_STATE_KEY": Fernet.generate_key().decode("ascii"),
                "MOCHI_IDENTITY_RECOVERY_KEY": Fernet.generate_key().decode("ascii"),
                "MOCHI_CONSENT_STATE_KEY": Fernet.generate_key().decode("ascii"),
                "MOCHI_CONSENT_RECOVERY_KEY": Fernet.generate_key().decode("ascii"),
                "MOCHI_RUNTIME_STATE_KEY": Fernet.generate_key().decode("ascii"),
                "MOCHI_RUNTIME_RECOVERY_KEY": Fernet.generate_key().decode("ascii"),
            }
            with patch.dict(os.environ, keys, clear=True):
                first = build_runtime(root)
                first.memory.remember(
                    "PRIVATE_RESTART_SENTINEL", agent_id="mochi",
                    source="encrypted_runtime_test",
                )
                first_app = MochiApplication(first)
                first_app.record_turn(
                    "mochi", "session-encrypted-1",
                    "PRIVATE_SESSION_USER_SENTINEL", "PRIVATE_SESSION_ASSISTANT_SENTINEL",
                )
                memory_path = root / "memory.json"
                sessions_path = root / "sessions.json"
                approval_path = root / "approved_lessons.sqlite3.enc"
                self.assertNotIn("PRIVATE_RESTART_SENTINEL", memory_path.read_text(encoding="utf-8"))
                self.assertNotIn("PRIVATE_SESSION_USER_SENTINEL", sessions_path.read_text(encoding="utf-8"))
                self.assertNotIn("PRIVATE_SESSION_ASSISTANT_SENTINEL", sessions_path.read_text(encoding="utf-8"))
                self.assertTrue(approval_path.exists())
                second = build_runtime(root)
                restored = second.memory.records_for_agent("mochi")
                self.assertEqual(restored[0]["content"], "PRIVATE_RESTART_SENTINEL")
                second_app = MochiApplication(second)
                self.assertIn("session-encrypted-1", second_app._sessions)
                self.assertEqual(
                    second_app._sessions["session-encrypted-1"]["messages"][0]["content"],
                    "PRIVATE_SESSION_USER_SENTINEL",
                )
                self.assertTrue(second.state_encryption_enabled)
                sessions_path.write_text("{malformed", encoding="utf-8")
                with self.assertRaisesRegex(ValueError, "Encrypted conversation session"):
                    MochiApplication(second)

    def test_plaintext_approval_database_requires_reviewed_encryption_migration(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            legacy_path = root / "approved_lessons.sqlite3"
            legacy = TransactionalApprovalStore(legacy_path)
            legacy.propose_lesson(
                proposal_id="legacy-proposal", proposed_by="mochi",
                lesson="LEGACY_APPROVAL_SENTINEL",
                category="migration", evidence="preserve this evidence",
            )
            keys = {
                "MOCHI_IDENTITY_STATE_KEY": Fernet.generate_key().decode("ascii"),
                "MOCHI_IDENTITY_RECOVERY_KEY": Fernet.generate_key().decode("ascii"),
                "MOCHI_CONSENT_STATE_KEY": Fernet.generate_key().decode("ascii"),
                "MOCHI_CONSENT_RECOVERY_KEY": Fernet.generate_key().decode("ascii"),
                "MOCHI_RUNTIME_STATE_KEY": Fernet.generate_key().decode("ascii"),
                "MOCHI_RUNTIME_RECOVERY_KEY": Fernet.generate_key().decode("ascii"),
            }
            with patch.dict(os.environ, keys, clear=True):
                with self.assertRaises(PermissionError):
                    build_runtime(root)
            with patch.dict(
                os.environ,
                {**keys, "MOCHI_APPROVAL_DB_BOOTSTRAP_APPROVED": "I_REVIEWED_MOCHI_APPROVAL_DB"},
                clear=True,
            ):
                runtime = build_runtime(root)
            encrypted_path = root / "approved_lessons.sqlite3.enc"
            self.assertTrue(encrypted_path.exists())
            self.assertFalse(legacy_path.exists())
            self.assertNotIn("LEGACY_APPROVAL_SENTINEL", encrypted_path.read_text(encoding="utf-8"))
            proposals = runtime.approved_lesson_store.export_pending_proposals()
            self.assertEqual(proposals[0]["lesson"], "LEGACY_APPROVAL_SENTINEL")

    def test_sqlite_approval_ledger_persists_only_ciphertext(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            path = root / "approvals.sqlite3.enc"
            key, recovery = Fernet.generate_key(), Fernet.generate_key()
            first = EncryptedTransactionalApprovalStore(path, key, recovery_key=recovery)
            first.propose_lesson(
                proposal_id="proposal-1", proposed_by="mochi",
                lesson="PRIVATE_SQLITE_LESSON_SENTINEL",
                category="test", evidence="PRIVATE_SQLITE_EVIDENCE_SENTINEL",
            )
            raw = path.read_text(encoding="utf-8")
            self.assertNotIn("PRIVATE_SQLITE_LESSON_SENTINEL", raw)
            self.assertNotIn("PRIVATE_SQLITE_EVIDENCE_SENTINEL", raw)
            reopened = EncryptedTransactionalApprovalStore(path, key, recovery_key=recovery)
            proposals = reopened.export_pending_proposals()
            self.assertEqual(len(proposals), 1)
            self.assertEqual(proposals[0]["lesson"], "PRIVATE_SQLITE_LESSON_SENTINEL")

    def test_legacy_json_is_not_silently_read_in_encrypted_mode(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            path = root / "lessons.json"
            path.write_text("[]", encoding="utf-8")
            configure_json_state_encryption(root, Fernet.generate_key())
            with self.assertRaisesRegex(ValueError, "Plaintext legacy state"):
                read_json(path, [])


if __name__ == "__main__":
    unittest.main()
