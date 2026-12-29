"""Tests for signed, short-lived, permission-scoped operator sessions."""
import base64
import copy
import unittest
import tempfile
from pathlib import Path
from datetime import datetime, timedelta, timezone

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from cryptography.fernet import Fernet

from mochi.consent import ConsentLedger, GovernancePolicy
from mochi.core import MochiRuntime
from mochi.encrypted_state import EncryptedStateStore
from mochi.identity_substrate import IdentitySubstrate
from mochi.supervisor import MochiSupervisor
from mochi.operator_key_registry import OperatorKeyRegistry, canonical_registry_payload
from mochi.operator_sessions import (
    OperatorSession,
    OperatorSessionAuthenticator,
    canonical_operator_attestation,
)


def public_b64(private_key):
    raw = private_key.public_key().public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )
    return base64.b64encode(raw).decode()


class MemoryNonceStore:
    def __init__(self):
        self.value = {"nonces": []}

    def load(self, default=None):
        return copy.deepcopy(self.value if self.value is not None else default)

    def save(self, value):
        self.value = copy.deepcopy(value)


class OperatorSessionTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 29, 12, 0, tzinfo=timezone.utc)
        self.root = Ed25519PrivateKey.generate()
        self.operator = Ed25519PrivateKey.generate()
        self.payload = {
            "version": 1,
            "revision": 3,
            "operators": [{
                "reviewer_id": "operator-1",
                "public_key": public_b64(self.operator),
                "permissions": ["identity.review", "consent.manage", "runtime.start"],
                "status": "active",
            }],
        }
        signature = base64.b64encode(
            self.root.sign(canonical_registry_payload(self.payload))
        ).decode()
        registry = OperatorKeyRegistry(root_public_key=public_b64(self.root)).verify(
            self.payload, signature,
        )
        self.nonces = MemoryNonceStore()
        self.auth = OperatorSessionAuthenticator(
            registry=registry, nonce_store=self.nonces, clock=lambda: self.now,
        )

    def attestation(self, *, permission="identity.review", nonce="0123456789abcdef"):
        payload = {
            "operator_id": "operator-1",
            "permission": permission,
            "nonce": nonce,
            "issued_at": self.now.isoformat(),
        }
        signature = base64.b64encode(
            self.operator.sign(canonical_operator_attestation(payload))
        ).decode()
        return {**payload, "signature": signature}

    def test_valid_session_is_scoped_and_signature_verified(self):
        session = self.auth.authenticate(self.attestation())
        result = self.auth.authorize(session, "identity.review")
        self.assertTrue(result["authenticated"])
        self.assertEqual(result["operator_id"], "operator-1")
        with self.assertRaises(PermissionError):
            self.auth.authorize(session, "consent.manage")

    def test_nonce_cannot_be_replayed(self):
        attestation = self.attestation()
        self.auth.authenticate(attestation)
        with self.assertRaises(PermissionError):
            self.auth.authenticate(attestation)

    def test_modified_permission_or_signature_is_rejected(self):
        attestation = self.attestation()
        attestation["permission"] = "consent.manage"
        with self.assertRaises(PermissionError):
            self.auth.authenticate(attestation)
        attestation = self.attestation()
        attestation["signature"] = base64.b64encode(b"x" * 64).decode()
        with self.assertRaises(PermissionError):
            self.auth.authenticate(attestation)

    def test_expired_and_future_attestations_are_rejected(self):
        old = self.now - timedelta(minutes=6)
        future = self.now + timedelta(minutes=6)
        for stamp in (old, future):
            payload = {
                "operator_id": "operator-1", "permission": "identity.review",
                "nonce": "abcdef0123456789", "issued_at": stamp.isoformat(),
            }
            signature = base64.b64encode(
                self.operator.sign(canonical_operator_attestation(payload))
            ).decode()
            with self.assertRaises(PermissionError):
                self.auth.authenticate({**payload, "signature": signature})

    def test_plain_boolean_and_forged_session_are_not_credentials(self):
        with self.assertRaises(PermissionError):
            self.auth.authorize(True, "identity.review")
        session = self.auth.authenticate(self.attestation())
        forged = OperatorSession(
            operator_id=session.operator_id, permission=session.permission,
            nonce=session.nonce, issued_at=session.issued_at,
            signature=session.signature, registry_revision=session.registry_revision,
            session_id="0" * 64,
        )
        with self.assertRaises(PermissionError):
            self.auth.authorize(forged, "identity.review")

    def test_supervisor_start_rejects_boolean_and_accepts_scoped_session(self):
        session = self.auth.authenticate(self.attestation(permission="runtime.start"))
        with tempfile.TemporaryDirectory() as temporary:
            runtime = MochiRuntime(
                operator_session_authenticator=self.auth,
                operator_session=session,
                require_operator_sessions=True,
                audit_path=Path(temporary) / "audit.json",
                registry_path=Path(temporary) / "agents.json",
            )
            runtime.enable_strict_operator_sessions()
            supervisor = MochiSupervisor(runtime)
            with self.assertRaises(PermissionError):
                supervisor.start(
                    host_start_authorized=True, operator_session=True,
                )
            supervisor.start(host_start_authorized=True)
            self.assertTrue(supervisor.started)

    def test_identity_substrate_requires_signed_session_in_strict_mode(self):
        session = self.auth.authenticate(self.attestation(permission="identity.review"))
        with tempfile.TemporaryDirectory() as temporary:
            identity = IdentitySubstrate(
                EncryptedStateStore(Path(temporary) / "identity.enc", Fernet.generate_key()),
                "mochi",
                operator_session_authenticator=self.auth,
                require_operator_sessions=True,
            )
            identity.initialize(
                {"name": "Mochi", "personality": ["curious", "warm"]},
                operator_authorized=True, operator_session=session,
            )
            with self.assertRaises(PermissionError):
                identity.update(
                    {"name": "Mochi", "personality": ["curious", "steady"]},
                    reason="must require signed identity review",
                    operator_authorized=True,
                )
            updated = identity.update(
                {"name": "Mochi", "personality": ["curious", "steady"]},
                reason="signed identity review",
                operator_authorized=True, operator_session=session,
            )
            self.assertEqual(updated["version"], 2)

    def test_secure_runtime_rejects_boolean_consent_authorization(self):
        attestation = self.attestation(permission="consent.manage")
        session = self.auth.authenticate(attestation)
        with tempfile.TemporaryDirectory() as temporary:
            ledger = ConsentLedger(
                EncryptedStateStore(Path(temporary) / "consent.enc", Fernet.generate_key()),
                GovernancePolicy(),
            )
            runtime = MochiRuntime(
                consent_ledger=ledger,
                operator_session_authenticator=self.auth,
                operator_session=session,
                require_operator_sessions=True,
                audit_path=Path(temporary) / "audit.json",
                registry_path=Path(temporary) / "agents.json",
            )
            runtime.enable_strict_operator_sessions()
            with self.assertRaises(PermissionError):
                ledger.grant(
                    subject="mochi", action="memory.read", purpose="direct",
                    subject_consented=True, operator_authorized=True,
                )
            with self.assertRaises(PermissionError):
                runtime.grant_consent(
                    subject="mochi", action="memory.read", purpose="test",
                    subject_consented=True, operator_authorized=True,
                    operator_session=True,
                )
            grant = runtime.grant_consent(
                subject="mochi", action="memory.read", purpose="test",
                subject_consented=True, operator_authorized=True,
            )
            self.assertEqual(grant["subject"], "mochi")
            self.assertTrue(runtime.verify_audit_log()["valid"])


    def test_registry_permission_revocation_is_enforced(self):
        session = self.auth.authenticate(self.attestation())
        self.auth.permissions["operator-1"] = []
        with self.assertRaises(PermissionError):
            self.auth.authorize(session, "identity.review")


if __name__ == "__main__":
    unittest.main()
