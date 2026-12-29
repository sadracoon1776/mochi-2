"""Tests for signed, trust-neutral agent discovery and public prekey exchange."""
from __future__ import annotations

import base64
import copy
import hashlib
import json
import tempfile
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import unittest
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey

from mochi.agent_security import AgentMessageKeyRegistry
from mochi.secure_agent_discovery import AuthenticatedAgentDirectory
from mochi.secure_agent_transport import AgentEncryptionKeyRegistry, OneTimePreKeyVault


class AuthenticatedAgentDirectoryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        self.signing_registry = AgentMessageKeyRegistry(root / "signing.json")
        self.encryption_registry = AgentEncryptionKeyRegistry(root / "encryption.json")
        self.vault = OneTimePreKeyVault(maximum_per_agent=20)
        self.directory = AuthenticatedAgentDirectory(
            self.signing_registry, self.encryption_registry, self.vault,
        )
        self.agent_signing_key = Ed25519PrivateKey.generate()
        self.agent_encryption_key = X25519PrivateKey.generate()
        self.directory_key = Ed25519PrivateKey.generate()
        self.signing_registry.enroll(
            "researcher", base64.urlsafe_b64encode(
                self.agent_signing_key.public_key().public_bytes_raw()
            ).decode("ascii"), operator_authorized=True,
        )
        self.encryption_registry.enroll(
            "researcher", self.agent_encryption_key.public_key(),
            operator_authorized=True,
        )
        self.vault.replenish("researcher", count=3)

    def _snapshot(self):
        return self.directory.create_snapshot(
            ["researcher"], directory_id="trusted-directory",
            directory_signing_key=self.directory_key,
        )

    def test_snapshot_is_signed_and_discovery_does_not_promote_trust(self):
        snapshot = self._snapshot()
        entries = self.directory.verify_snapshot(
            snapshot, pinned_directory_key=self.directory_key.public_key(),
            expected_directory_id="trusted-directory",
        )
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["identity_state"], "discovered_untrusted")
        self.assertEqual(entries[0]["capabilities"], [])
        self.assertFalse(entries[0]["execution_authorized"])
        self.assertEqual(entries[0]["one_time_prekeys"], [])
        self.assertEqual(self.vault.available_count("researcher"), 3)
        self.assertNotIn("private_key", str(entries))

    def test_unregistered_or_partially_enrolled_agents_are_not_discoverable(self):
        with self.assertRaises(PermissionError):
            self.directory.create_snapshot(
                ["unknown"], directory_id="trusted-directory",
                directory_signing_key=self.directory_key,
            )
        self.encryption_registry.revoke(
            "researcher",
            self.encryption_registry._load()["keys"][0]["key_id"],
            operator_authorized=True, reason="test revocation",
        )
        with self.assertRaises(PermissionError):
            self._snapshot()

    def test_snapshot_requires_pinned_directory_signer_and_valid_signature(self):
        snapshot = self._snapshot()
        with self.assertRaises(PermissionError):
            self.directory.verify_snapshot(
                snapshot, pinned_directory_key=Ed25519PrivateKey.generate().public_key(),
                expected_directory_id="trusted-directory",
            )
        changed = copy.deepcopy(snapshot)
        changed["entries"][0]["agent_id"] = "attacker"
        with self.assertRaises(PermissionError):
            self.directory.verify_snapshot(
                changed, pinned_directory_key=self.directory_key.public_key(),
                expected_directory_id="trusted-directory",
            )

    def test_expired_directory_snapshot_is_rejected_even_with_valid_signature(self):
        snapshot = self._snapshot()
        body = {key: value for key, value in snapshot.items() if key != "authentication"}
        body["created_at"] = (datetime.now(timezone.utc) - timedelta(minutes=6)).isoformat()
        public = self.directory_key.public_key().public_bytes_raw()
        body["authentication"] = {
            "algorithm": "Ed25519",
            "key_id": hashlib.sha256(public).hexdigest()[:24],
            "public_key": base64.urlsafe_b64encode(public).decode("ascii"),
            "signature": base64.urlsafe_b64encode(
                self.directory_key.sign(json.dumps(
                    body, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                ).encode("utf-8"))
            ).decode("ascii"),
        }
        with self.assertRaises(PermissionError):
            self.directory.verify_snapshot(
                body, pinned_directory_key=self.directory_key.public_key(),
                expected_directory_id="trusted-directory",
            )

    def test_snapshot_rejects_empty_directory(self):
        snapshot = self._snapshot()
        snapshot["entries"] = []
        with self.assertRaises(ValueError):
            self.directory.verify_snapshot(
                snapshot, pinned_directory_key=self.directory_key.public_key(),
                expected_directory_id="trusted-directory",
            )

    def test_snapshot_rejects_oversized_or_noncanonical_agent_ids(self):
        for agent_id in ("x" * 129, " researcher"):
            with self.subTest(agent_id=agent_id):
                snapshot = self._snapshot()
                body = {key: value for key, value in snapshot.items() if key != "authentication"}
                body["entries"][0]["agent_id"] = agent_id
                public = self.directory_key.public_key().public_bytes_raw()
                body["authentication"] = {
                    "algorithm": "Ed25519",
                    "key_id": hashlib.sha256(public).hexdigest()[:24],
                    "public_key": base64.urlsafe_b64encode(public).decode("ascii"),
                    "signature": base64.urlsafe_b64encode(
                        self.directory_key.sign(json.dumps(
                            body, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                        ).encode("utf-8"))
                    ).decode("ascii"),
                }
                with self.assertRaises(ValueError):
                    self.directory.verify_snapshot(
                        body, pinned_directory_key=self.directory_key.public_key(),
                        expected_directory_id="trusted-directory",
                    )

    def test_directory_id_is_pinned(self):
        with self.assertRaises(ValueError):
            self.directory.verify_snapshot(
                self._snapshot(), pinned_directory_key=self.directory_key.public_key(),
                expected_directory_id="different-directory",
            )

    def _claim_request(self, request_id="claim-1", count=2):
        body = {
            "format": "mochi-prekey-claim/1",
            "request_id": request_id,
            "sender_id": "researcher",
            "recipient_id": "researcher",
            "created_at": datetime.now(timezone.utc).isoformat(),
            "count": count,
        }
        body["authentication"] = {
            "algorithm": "Ed25519",
            "key_id": hashlib.sha256(
                self.agent_signing_key.public_key().public_bytes_raw()
            ).hexdigest()[:24],
            "signature": base64.urlsafe_b64encode(
                self.agent_signing_key.sign(json.dumps(
                    body, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                ).encode("utf-8"))
            ).decode("ascii"),
        }
        return body

    def test_prekey_claim_is_authenticated_atomic_and_replay_protected(self):
        first = self.directory.claim_prekeys(
            self._claim_request(),
            directory_id="trusted-directory",
            directory_signing_key=self.directory_key,
        )
        self.assertEqual(len(first["bundles"]), 2)
        self.assertEqual(first["request_id"], "claim-1")
        self.assertEqual(self.vault.available_count("researcher"), 1)
        retry = self.directory.claim_prekeys(
            self._claim_request(),
            directory_id="trusted-directory",
            directory_signing_key=self.directory_key,
        )
        self.assertEqual(retry, first)
        self.assertEqual(self.vault.available_count("researcher"), 1)
        second = self.directory.claim_prekeys(
            self._claim_request("claim-2", count=1),
            directory_id="trusted-directory",
            directory_signing_key=self.directory_key,
        )
        self.assertEqual(len(second["bundles"]), 1)
        self.assertNotEqual(
            {item["key_id"] for item in first["bundles"]},
            {item["key_id"] for item in second["bundles"]},
        )
        self.assertEqual(self.vault.available_count("researcher"), 0)

    def test_concurrent_prekey_claims_never_issue_the_same_key_twice(self):
        def claim(index):
            return self.directory.claim_prekeys(
                self._claim_request(f"parallel-{index}", count=1),
                directory_id="trusted-directory",
                directory_signing_key=self.directory_key,
            )["bundles"][0]["key_id"]

        with ThreadPoolExecutor(max_workers=3) as pool:
            key_ids = list(pool.map(claim, range(3)))
        self.assertEqual(len(set(key_ids)), 3)
        self.assertEqual(self.vault.available_count("researcher"), 0)

    def test_prekey_claim_id_cannot_be_reused_with_different_parameters(self):
        self.directory.claim_prekeys(
            self._claim_request("fixed-id", count=1),
            directory_id="trusted-directory",
            directory_signing_key=self.directory_key,
        )
        with self.assertRaises(PermissionError):
            self.directory.claim_prekeys(
                self._claim_request("fixed-id", count=2),
                directory_id="trusted-directory",
                directory_signing_key=self.directory_key,
            )
        self.assertEqual(self.vault.available_count("researcher"), 2)

    def test_invalid_prekey_claim_does_not_consume_a_bundle(self):
        request = self._claim_request()
        request["recipient_id"] = "attacker"
        with self.assertRaises(PermissionError):
            self.directory.claim_prekeys(
                request,
                directory_id="trusted-directory",
                directory_signing_key=self.directory_key,
            )
        self.assertEqual(self.vault.available_count("researcher"), 3)

    def test_prekey_replenishment_requires_operator_and_active_enrollment(self):
        with self.assertRaises(PermissionError):
            self.directory.replenish_prekeys(
                "researcher", count=2, operator_authorized=False,
            )
        before = self.vault.available_count("researcher")
        self.assertEqual(self.directory.replenish_prekeys(
            "researcher", count=2, operator_authorized=True,
        ), 2)
        self.assertEqual(self.vault.available_count("researcher"), before + 2)

    def test_snapshot_rejects_forged_trust_or_capability_fields(self):
        snapshot = self._snapshot()
        # Re-sign a malicious entry to prove schema validation is independent
        # of the signature check and never accepts trust/capability escalation.
        body = {key: value for key, value in snapshot.items() if key != "authentication"}
        body["entries"][0]["identity_state"] = "trusted"
        public = self.directory_key.public_key().public_bytes_raw()
        import hashlib
        body["authentication"] = {
            "algorithm": "Ed25519",
            "key_id": hashlib.sha256(public).hexdigest()[:24],
            "public_key": base64.urlsafe_b64encode(public).decode("ascii"),
            "signature": base64.urlsafe_b64encode(
                self.directory_key.sign(__import__("json").dumps(
                    {key: value for key, value in body.items() if key != "authentication"},
                    sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                ).encode("utf-8"))
            ).decode("ascii"),
        }
        with self.assertRaises(ValueError):
            self.directory.verify_snapshot(
                body, pinned_directory_key=self.directory_key.public_key(),
                expected_directory_id="trusted-directory",
            )


if __name__ == "__main__":
    unittest.main()
