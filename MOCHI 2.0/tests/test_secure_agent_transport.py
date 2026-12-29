"""Tests for recipient-confidential transport and atomic replay claims."""
from __future__ import annotations

import base64
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey

from mochi.agent_security import AgentMessageKeyRegistry, SignedAgentMessageGateway
from mochi.core import MachineProtocol
from mochi.replay_store import CallbackReplayStore, SQLiteReplayStore
from mochi.secure_agent_transport import (
    AgentEncryptionKeyRegistry,
    EncryptedAgentMessageTransport,
    OneTimePreKeyBundleDirectory,
    OneTimePreKeyVault,
    encryption_key_id,
)


class EncryptedAgentTransportTests(unittest.TestCase):
    def setUp(self):
        self.sender_signing_key = Ed25519PrivateKey.generate()
        self.recipient_encryption_key = X25519PrivateKey.generate()
        self.other_encryption_key = X25519PrivateKey.generate()
        self.transport = EncryptedAgentMessageTransport(
            lambda agent, state: {
                ("mochi-local", "active"): self.recipient_encryption_key.public_key(),
                ("other-host", "active"): self.other_encryption_key.public_key(),
            }[(agent, state)],
            lambda agent, key_id: self.recipient_encryption_key
            if agent == "mochi-local" and key_id == encryption_key_id(self.recipient_encryption_key.public_key())
            else (_ for _ in ()).throw(PermissionError("Unknown recipient key.")),
        )
        self.message = {
            "sender": "agent-a",
            "recipient": "mochi-local",
            "message_id": "message-123",
            "payload": {"claim": "confidential research finding"},
            "authentication": {"algorithm": "Ed25519", "key_id": "fixture", "signature": "fixture"},
        }

    def test_encryption_key_registry_is_operator_gated_and_revocable(self):
        with tempfile.TemporaryDirectory() as directory:
            registry = AgentEncryptionKeyRegistry(Path(directory) / "encryption-keys.json")
            key = X25519PrivateKey.generate()
            with self.assertRaises(PermissionError):
                registry.enroll("mochi-local", key.public_key(), operator_authorized=False)
            enrolled = registry.enroll(
                "mochi-local", key.public_key(), operator_authorized=True,
            )
            self.assertEqual(
                encryption_key_id(registry.resolve_public("mochi-local")),
                enrolled["key_id"],
            )
            with self.assertRaises(PermissionError):
                registry.revoke(
                    "mochi-local", enrolled["key_id"],
                    operator_authorized=False, reason="No approval",
                )
            registry.revoke(
                "mochi-local", enrolled["key_id"],
                operator_authorized=True, reason="Key rotation",
            )
            with self.assertRaises(PermissionError):
                registry.resolve_public("mochi-local")
            with self.assertRaises(PermissionError):
                registry.enroll(
                    "mochi-local", key.public_key(), operator_authorized=True,
                )

    def test_sealed_packet_hides_plaintext_and_recipient_can_open(self):
        packet = self.transport.seal(self.message)
        self.assertNotIn("confidential research finding", str(packet))
        self.assertEqual(packet["recipient"], "mochi-local")
        self.assertEqual(self.transport.open(packet), self.message)

    def test_one_time_prekey_is_consumed_only_after_successful_decryption(self):
        vault = OneTimePreKeyVault()
        published = vault.replenish("mochi-local", count=2)
        transport = EncryptedAgentMessageTransport(
            vault.resolve_public,
            vault,
        )
        packet = transport.seal(self.message)
        self.assertEqual(packet["recipient_key_id"], published[0]["key_id"])
        self.assertEqual(vault.available_count("mochi-local"), 1)
        tampered = dict(packet)
        tampered["ciphertext"] = base64.urlsafe_b64encode(b"x" * 64).decode("ascii")
        with self.assertRaises(PermissionError):
            transport.open(tampered)
        self.assertEqual(vault.available_count("mochi-local"), 1)

        self.assertEqual(transport.open(packet), self.message)
        self.assertEqual(vault.available_count("mochi-local"), 1)
        with self.assertRaises(PermissionError):
            transport.open(packet)

    def test_sender_uses_public_bundle_without_access_to_recipient_private_key(self):
        recipient_vault = OneTimePreKeyVault()
        recipient_vault.replenish("mochi-local", count=2)
        bundles = recipient_vault.public_bundles("mochi-local")
        sender_directory = OneTimePreKeyBundleDirectory()
        self.assertEqual(sender_directory.import_bundles("mochi-local", bundles), 2)
        sender_transport = EncryptedAgentMessageTransport(sender_directory.resolve_public)
        recipient_transport = EncryptedAgentMessageTransport(
            lambda _agent, _key_id: (_ for _ in ()).throw(AssertionError("not used")),
            recipient_vault,
        )
        packet = sender_transport.seal(self.message)
        self.assertEqual(sender_directory.available_count("mochi-local"), 1)
        self.assertEqual(recipient_transport.open(packet), self.message)
        self.assertEqual(recipient_vault.available_count("mochi-local"), 0)

    def test_prekey_directory_rejects_tampered_bundle_and_does_not_reuse_reservations(self):
        vault = OneTimePreKeyVault()
        vault.replenish("mochi-local", count=1)
        bundles = vault.public_bundles("mochi-local")
        directory = OneTimePreKeyBundleDirectory()
        bad = dict(bundles[0])
        bad["key_id"] = "0" * 24
        with self.assertRaises(ValueError):
            directory.import_bundles("mochi-local", [bad])
        directory.import_bundles("mochi-local", bundles)
        directory.resolve_public("mochi-local")
        with self.assertRaises(PermissionError):
            directory.resolve_public("mochi-local")
        self.assertEqual(directory.available_count("mochi-local"), 0)

    def test_one_time_prekey_allocation_is_single_use_for_outbound_messages(self):
        vault = OneTimePreKeyVault()
        vault.replenish("mochi-local", count=2)
        transport = EncryptedAgentMessageTransport(vault.resolve_public, vault)
        first = transport.seal(self.message)
        second = transport.seal(self.message)
        self.assertNotEqual(first["recipient_key_id"], second["recipient_key_id"])
        self.assertEqual(len(vault.public_bundles("mochi-local")), 0)
        with self.assertRaises(PermissionError):
            transport.seal(self.message)

    def test_one_time_prekey_decryption_allows_only_one_concurrent_winner(self):
        vault = OneTimePreKeyVault()
        vault.replenish("mochi-local", count=1)
        transport = EncryptedAgentMessageTransport(vault.resolve_public, vault)
        packet = transport.seal(self.message)

        def open_packet():
            try:
                transport.open(packet)
                return "accepted"
            except PermissionError:
                return "rejected"

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _n: open_packet(), range(2)))
        self.assertEqual(results.count("accepted"), 1)
        self.assertEqual(results.count("rejected"), 1)

    def test_one_time_prekey_pool_enforces_capacity_and_lifetime(self):
        with self.assertRaises(ValueError):
            OneTimePreKeyVault(maximum_per_agent=0)
        with self.assertRaises(ValueError):
            OneTimePreKeyVault(lifetime=__import__("datetime").timedelta(days=31))
        vault = OneTimePreKeyVault(maximum_per_agent=1)
        vault.replenish("mochi-local", count=1)
        with self.assertRaises(ValueError):
            vault.replenish("mochi-local", count=1)

    def test_packet_tampering_and_wrong_recipient_key_are_rejected(self):
        packet = self.transport.seal(self.message)
        tampered = dict(packet)
        tampered["sender"] = "attacker"
        with self.assertRaises(PermissionError):
            self.transport.open(tampered)

        tampered = dict(packet)
        tampered["ciphertext"] = base64.urlsafe_b64encode(b"x" * 64).decode("ascii")
        with self.assertRaises(PermissionError):
            self.transport.open(tampered)

    def test_packet_cannot_be_opened_without_recipient_private_key(self):
        sender_only = EncryptedAgentMessageTransport(
            lambda agent, state: self.recipient_encryption_key.public_key()
        )
        packet = sender_only.seal(self.message)
        with self.assertRaises(PermissionError):
            sender_only.open(packet)

    def test_inner_message_routing_must_match_encrypted_header(self):
        bad = dict(self.message)
        bad["recipient"] = "other-host"
        packet = self.transport.seal(bad)
        packet["recipient"] = "mochi-local"
        with self.assertRaises(PermissionError):
            self.transport.open(packet)

    def test_encrypted_transport_still_requires_inner_signature_verification(self):
        with tempfile.TemporaryDirectory() as directory:
            signing_registry = AgentMessageKeyRegistry(Path(directory) / "signing-keys.json")
            signing_registry.enroll(
                "agent-a",
                base64.urlsafe_b64encode(
                    self.sender_signing_key.public_key().public_bytes_raw()
                ).decode("ascii"),
                operator_authorized=True,
            )
            gateway = SignedAgentMessageGateway(
                signing_registry, Path(directory) / "replays.json",
            )
            unsigned = MachineProtocol.create(
                "KNOWLEDGE_PROPOSAL", sender="agent-a", recipient="mochi-local",
                payload={"claim": "verified only after signature check"},
            )
            signed = gateway.sign(unsigned, self.sender_signing_key)
            packet = self.transport.seal(signed)
            decrypted = self.transport.open(packet)
            verified = gateway.verify(decrypted)
            self.assertEqual(verified["trust"], "authenticated_untrusted")
            self.assertFalse(verified["execution_authorized"])


    def test_encrypted_sqlite_prekeys_survive_vault_recreation_and_consume_once(self):
        from mochi.secure_agent_transport_persistent import SQLiteEncryptedPreKeyVault
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "private-prekeys.sqlite3"
            host_key = b"K" * 32
            first = SQLiteEncryptedPreKeyVault(path, encryption_key=host_key)
            first.replenish("mochi-local", count=2)
            published = first.claim_public_bundles("mochi-local", count=1)
            sender = EncryptedAgentMessageTransport(
                lambda _agent, _state: X25519PublicKey.from_public_bytes(
                    base64.urlsafe_b64decode(published[0]["public_key"].encode("ascii"))
                )
            )
            packet = sender.seal(self.message)
            restarted = SQLiteEncryptedPreKeyVault(path, encryption_key=host_key)
            receiver = EncryptedAgentMessageTransport(lambda *_args: None, restarted)
            self.assertEqual(receiver.open(packet), self.message)
            with self.assertRaises(PermissionError):
                receiver.open(packet)
            self.assertEqual(restarted.available_count("mochi-local"), 1)
            self.assertNotIn(
                published[0]["public_key"].encode("ascii"),
                path.read_bytes(),
            )

    def test_encrypted_sqlite_prekeys_fail_closed_with_wrong_host_key(self):
        from mochi.secure_agent_transport_persistent import SQLiteEncryptedPreKeyVault
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "private-prekeys.sqlite3"
            SQLiteEncryptedPreKeyVault(path, encryption_key=b"A" * 32).replenish(
                "mochi-local", count=1,
            )
            wrong = SQLiteEncryptedPreKeyVault(path, encryption_key=b"B" * 32)
            published = wrong.claim_public_bundles("mochi-local", count=1)
            with self.assertRaises(Exception):
                wrong.decrypt_once("mochi-local", published[0]["key_id"], lambda _key: b"bad")

    def test_encrypted_sqlite_prekey_claims_are_atomic_across_vault_instances(self):
        from mochi.secure_agent_transport_persistent import SQLiteEncryptedPreKeyVault
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "private-prekeys.sqlite3"
            key = b"C" * 32
            SQLiteEncryptedPreKeyVault(path, encryption_key=key).replenish(
                "mochi-local", count=8,
            )
            vaults = [SQLiteEncryptedPreKeyVault(path, encryption_key=key) for _ in range(8)]
            barrier = threading.Barrier(len(vaults))
            def claim(vault):
                barrier.wait()
                return vault.claim_public_bundles("mochi-local", count=1)[0]["key_id"]
            with ThreadPoolExecutor(max_workers=8) as pool:
                ids = list(pool.map(claim, vaults))
            self.assertEqual(len(set(ids)), 8)

    def test_encrypted_sqlite_prekey_requires_host_key_and_enforces_capacity(self):
        from mochi.secure_agent_transport_persistent import SQLiteEncryptedPreKeyVault
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "vault.sqlite3"
            with self.assertRaises(ValueError):
                SQLiteEncryptedPreKeyVault(path, encryption_key=b"short")
            vault = SQLiteEncryptedPreKeyVault(
                path, encryption_key=b"D" * 32, maximum_per_agent=1,
            )
            vault.replenish("mochi-local", count=1)
            with self.assertRaises(ValueError):
                vault.replenish("mochi-local", count=1)


class AtomicReplayStoreTests(unittest.TestCase):
    def test_replay_claim_survives_store_recreation(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "replays.sqlite3"
            first = SQLiteReplayStore(path)
            self.assertTrue(first.claim("message-a"))
            second = SQLiteReplayStore(path)
            self.assertFalse(second.claim("message-a"))
            self.assertTrue(second.claim("message-b"))

    def test_only_one_concurrent_process_style_claim_wins(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "shared.sqlite3"
            stores = [SQLiteReplayStore(path) for _ in range(8)]
            barrier = threading.Barrier(len(stores))

            def claim(store):
                barrier.wait()
                return store.claim("same-message")

            with ThreadPoolExecutor(max_workers=len(stores)) as pool:
                results = list(pool.map(claim, stores))
            self.assertEqual(results.count(True), 1)
            self.assertEqual(results.count(False), len(stores) - 1)

    def test_shared_backend_adapter_requires_atomic_boolean_result(self):
        seen = set()
        lock = threading.Lock()

        def claim(message_id):
            with lock:
                if message_id in seen:
                    return False
                seen.add(message_id)
                return True

        store = CallbackReplayStore(claim)
        self.assertTrue(store.claim("global-message"))
        self.assertFalse(store.claim("global-message"))

    def test_replay_capacity_fails_closed(self):
        with tempfile.TemporaryDirectory() as directory:
            store = SQLiteReplayStore(Path(directory) / "limited.sqlite3", maximum=1)
            self.assertTrue(store.claim("first"))
            with self.assertRaises(ValueError):
                store.claim("second")


if __name__ == "__main__":
    unittest.main()
