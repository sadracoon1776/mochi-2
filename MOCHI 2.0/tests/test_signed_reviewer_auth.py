"""Tests for Ed25519-backed task reviewer identity authentication."""
from __future__ import annotations

import base64
import tempfile
import unittest
from datetime import datetime, timezone, timedelta
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from mochi.operator_key_registry import OperatorKeyRegistry, canonical_registry_payload
from mochi.signed_reviewer_auth import (
    PURPOSE, SignedReviewerAuthenticator, canonical_reviewer_attestation,
)
from mochi.workspace import AgentWorkspace, AgentWorkspaceStore


def public_b64(private_key):
    raw = private_key.public_key().public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )
    return base64.b64encode(raw).decode("ascii")


class SignedReviewerAuthenticatorTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.workspace = AgentWorkspace(
            AgentWorkspaceStore(Path(self.temp.name) / "workspace.json"), "review-agent",
        )
        self.now = datetime.now(timezone.utc)
        self.private = Ed25519PrivateKey.generate()
        self.root = Ed25519PrivateKey.generate()
        registry_payload = {
            "version": 1,
            "revision": 1,
            "operators": [{
                "reviewer_id": "reviewer-1",
                "public_key": public_b64(self.private),
                "permissions": ["task.result.review"],
                "status": "active",
            }],
        }
        registry_signature = base64.b64encode(
            self.root.sign(canonical_registry_payload(registry_payload))
        ).decode("ascii")
        self.registry = OperatorKeyRegistry(
            root_public_key=public_b64(self.root),
        ).verify(registry_payload, registry_signature)

    def tearDown(self):
        self.temp.cleanup()

    def make_attestation(self, *, nonce="review-nonce-00000001", issued_at=None, signer=None):
        timestamp = (issued_at or self.now).isoformat()
        payload = {
            "reviewer_id": "reviewer-1",
            "purpose": PURPOSE,
            "nonce": nonce,
            "issued_at": timestamp,
        }
        signature = (signer or self.private).sign(canonical_reviewer_attestation(payload))
        return {
            "reviewer-1": {
                "nonce": nonce,
                "issued_at": timestamp,
                "signature": base64.b64encode(signature).decode("ascii"),
            }
        }

    def test_valid_signature_authenticates_reviewer_and_consumes_nonce(self):
        authenticator = SignedReviewerAuthenticator(
            self.workspace, registry=self.registry,
            attestations=self.make_attestation(), clock=lambda: self.now,
        )
        result = authenticator.authenticate_reviewer("reviewer-1", "human")
        self.assertTrue(result["authenticated"])
        self.assertEqual(result["subject_id"], "reviewer-1")
        self.assertEqual(result["auth_method"], "ed25519_signed_operator_registry")
        self.assertEqual(result["registry_revision"], 1)
        self.assertEqual(len(result["reviewer_key_sha256"]), 64)
        with self.assertRaises(PermissionError):
            authenticator.authenticate_reviewer("reviewer-1", "human")

    def test_permission_and_signature_are_required(self):
        no_permission = SignedReviewerAuthenticator(
            self.workspace,
            registry={"revision": 1,
                      "reviewer_public_keys": self.registry["reviewer_public_keys"],
                      "reviewer_permissions": {"reviewer-1": []}},
            attestations=self.make_attestation(), clock=lambda: self.now,
        )
        with self.assertRaises(PermissionError):
            no_permission.authenticate_reviewer("reviewer-1", "human")
        wrong_signer = Ed25519PrivateKey.generate()
        invalid = SignedReviewerAuthenticator(
            self.workspace, registry=self.registry,
            attestations=self.make_attestation(signer=wrong_signer),
            clock=lambda: self.now,
        )
        with self.assertRaises(PermissionError):
            invalid.authenticate_reviewer("reviewer-1", "human")

    def test_expired_attestation_and_non_human_identity_are_rejected(self):
        expired = SignedReviewerAuthenticator(
            self.workspace, registry=self.registry,
            attestations=self.make_attestation(issued_at=self.now - timedelta(minutes=6)),
            clock=lambda: self.now,
        )
        with self.assertRaises(PermissionError):
            expired.authenticate_reviewer("reviewer-1", "human")
        current = SignedReviewerAuthenticator(
            self.workspace, registry=self.registry,
            attestations=self.make_attestation(nonce="review-nonce-00000002"),
            clock=lambda: self.now,
        )
        with self.assertRaises(PermissionError):
            current.authenticate_reviewer("reviewer-1", "independent_system")


if __name__ == "__main__":
    unittest.main()
