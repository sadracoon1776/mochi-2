"""Tests for operator-pinned, signed agent-message transport."""
from __future__ import annotations

import base64
import json
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from mochi.agent_security import AgentMessageKeyRegistry, SignedAgentMessageGateway
from mochi.core import MachineProtocol


def public_key_text(key: Ed25519PrivateKey) -> str:
    return base64.urlsafe_b64encode(key.public_key().public_bytes_raw()).decode("ascii")


class SignedAgentMessageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        self.sender_key = Ed25519PrivateKey.generate()
        self.registry = AgentMessageKeyRegistry(root / "keys.json")
        self.registry.enroll("agent-a", public_key_text(self.sender_key), operator_authorized=True)
        self.gateway = SignedAgentMessageGateway(self.registry, root / "replays.json")

    def message(self):
        return MachineProtocol.create(
            "KNOWLEDGE_PROPOSAL",
            sender="agent-a",
            recipient="mochi-local",
            payload={"claim": "A proposed claim", "source": "test-fixture"},
        )

    def test_valid_signature_authenticates_sender_but_keeps_payload_untrusted(self):
        signed = self.gateway.sign(self.message(), self.sender_key)
        verified = self.gateway.verify(signed)
        self.assertEqual(verified["sender"], "agent-a")
        self.assertEqual(verified["trust"], "authenticated_untrusted")
        self.assertTrue(verified["signature_verified"])
        self.assertFalse(verified["execution_authorized"])
        self.assertEqual(verified["capabilities_granted"], [])
        self.assertEqual(verified["payload"]["claim"], "A proposed claim")

    def test_payload_tampering_is_rejected(self):
        signed = self.gateway.sign(self.message(), self.sender_key)
        signed["payload"]["claim"] = "Changed after signing"
        with self.assertRaises(PermissionError):
            self.gateway.verify(signed)

    def test_replay_is_rejected(self):
        signed = self.gateway.sign(self.message(), self.sender_key)
        self.gateway.verify(signed)
        with self.assertRaises(PermissionError):
            self.gateway.verify(signed)

    def test_legacy_json_replay_ids_are_migrated_before_acceptance(self):
        replay_path = Path(self.temp.name) / "legacy-replays.json"
        signed = self.gateway.sign(self.message(), self.sender_key)
        replay_path.write_text(json.dumps({
            "format": "mochi-agent-replays/1",
            "message_ids": [signed["message_id"]],
        }), encoding="utf-8")
        upgraded = SignedAgentMessageGateway(self.registry, replay_path)
        with self.assertRaises(PermissionError):
            upgraded.verify(signed)

    def test_two_gateways_share_atomic_replay_protection(self):
        shared_path = Path(self.temp.name) / "shared-replay.json"
        first = SignedAgentMessageGateway(self.registry, shared_path)
        second = SignedAgentMessageGateway(self.registry, shared_path)
        signed = first.sign(self.message(), self.sender_key)

        def verify(gateway):
            try:
                gateway.verify(signed)
                return "accepted"
            except PermissionError:
                return "rejected"

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(verify, (first, second)))
        self.assertEqual(results.count("accepted"), 1)
        self.assertEqual(results.count("rejected"), 1)

    def test_unknown_sender_key_is_rejected(self):
        other = Ed25519PrivateKey.generate()
        signed = SignedAgentMessageGateway(
            self.registry, Path(self.temp.name) / "other-replays.json",
        ).sign(self.message(), other)
        with self.assertRaises(PermissionError):
            self.gateway.verify(signed)

    def test_revoked_key_is_rejected(self):
        signed = self.gateway.sign(self.message(), self.sender_key)
        key_id = signed["authentication"]["key_id"]
        self.registry.revoke("agent-a", key_id, operator_authorized=True, reason="Compromised key")
        with self.assertRaises(PermissionError):
            self.gateway.verify(signed)

    def test_one_public_key_cannot_impersonate_multiple_agent_ids(self):
        with self.assertRaises(ValueError):
            self.registry.enroll(
                "agent-b", public_key_text(self.sender_key), operator_authorized=True,
            )

    def test_key_enrollment_and_revocation_require_operator(self):
        other = Ed25519PrivateKey.generate()
        with self.assertRaises(PermissionError):
            self.registry.enroll("agent-b", public_key_text(other), operator_authorized=False)
        key_id = self.registry.enroll(
            "agent-b", public_key_text(other), operator_authorized=True,
        )["key_id"]
        with self.assertRaises(PermissionError):
            self.registry.revoke("agent-b", key_id, operator_authorized=False, reason="No")
    
    def test_expired_message_is_rejected(self):
        now = datetime.now(timezone.utc)
        gateway = SignedAgentMessageGateway(
            self.registry, Path(self.temp.name) / "expired.json",
            clock=lambda: now + timedelta(minutes=10),
        )
        signed = gateway.sign(self.message(), self.sender_key)
        with self.assertRaises(PermissionError):
            gateway.verify(signed)

    def test_verified_exchange_emits_payload_free_audit_metadata(self):
        events = []
        gateway = SignedAgentMessageGateway(
            self.registry,
            Path(self.temp.name) / "audited-replays.json",
            audit_callback=lambda event, details: events.append((event, details)),
        )
        signed = gateway.sign(self.message(), self.sender_key)
        gateway.verify(signed)
        self.assertEqual(len(events), 1)
        event, details = events[0]
        self.assertEqual(event, "agent_message_authenticated")
        self.assertEqual(details["sender"], "agent-a")
        self.assertEqual(details["trust"], "authenticated_untrusted")
        self.assertFalse(details["execution_authorized"])
        self.assertIn("payload_sha256", details)
        self.assertNotIn("payload", details)
        with self.assertRaises(PermissionError):
            gateway.verify(signed)
        self.assertEqual(len(events), 1)

    def test_signature_metadata_cannot_be_replaced(self):
        signed = self.gateway.sign(self.message(), self.sender_key)
        signed["authentication"]["key_id"] = "0" * 24
        with self.assertRaises(PermissionError):
            self.gateway.verify(signed)

    def test_signing_rejects_non_ed25519_keys_and_double_signing(self):
        with self.assertRaises(TypeError):
            self.gateway.sign(self.message(), object())
        signed = self.gateway.sign(self.message(), self.sender_key)
        with self.assertRaises(ValueError):
            self.gateway.sign(signed, self.sender_key)


if __name__ == "__main__":
    unittest.main()
