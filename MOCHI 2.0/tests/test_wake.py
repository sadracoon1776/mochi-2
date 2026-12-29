"""Regression tests for the stateless GitHub wake command."""
import argparse
import base64
import secrets
from datetime import datetime, timezone
import io
import json
import tempfile
import os
import unittest
from pathlib import Path
from contextlib import redirect_stdout
from unittest.mock import patch

from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from mochi.operator_key_registry import canonical_registry_payload
from mochi.operator_sessions import canonical_operator_attestation

import run


class FakeModelAdapter:
    def generate(self, *, system_prompt, message):
        return "PRIVATE MODEL RESPONSE: safe next step."


class WakeCommandTests(unittest.TestCase):
    def test_wake_runs_bounded_cycles_without_printing_model_output(self):
        args = argparse.Namespace(
            cycles=2,
            task="Review the next small engineering task.",
        )
        output = io.StringIO()
        with patch(
            "run.OpenAICompatibleAdapter.from_environment",
            return_value=FakeModelAdapter(),
        ), redirect_stdout(output):
            result = run.command_wake(args)

        self.assertEqual(result, 0)
        self.assertIn('"cycles_completed": 2', output.getvalue())
        self.assertIn('"runtime_state": "temporary_and_discarded"', output.getvalue())
        self.assertNotIn("PRIVATE MODEL RESPONSE", output.getvalue())

    def test_wake_writes_privacy_minimized_report_artifact(self):
        args = argparse.Namespace(cycles=1, task="Do not include this private task.")
        output = io.StringIO()
        with tempfile.TemporaryDirectory() as temporary:
            report_path = Path(temporary) / "wake.json"
            with patch(
                "run.OpenAICompatibleAdapter.from_environment",
                return_value=FakeModelAdapter(),
            ), patch.dict(
                "os.environ",
                {
                    "MOCHI_WAKE_REPORT_PATH": str(report_path),
                    "GITHUB_EVENT_NAME": "schedule",
                    "GITHUB_RUN_ID": "123",
                },
                clear=False,
            ), redirect_stdout(output):
                result = run.command_wake(args)

            self.assertEqual(result, 0)
            report = json.loads(report_path.read_text(encoding="utf-8"))
            self.assertEqual(report["event"], "schedule")
            self.assertEqual(report["task_kind"], "scheduled_review")
            self.assertEqual(report["cycles_completed"], 1)
            self.assertNotIn("Do not include this private task.", report_path.read_text())
            self.assertNotIn("PRIVATE MODEL RESPONSE", report_path.read_text())

    def test_persistent_wake_reuses_encrypted_identity_across_restarts(self):
        args = argparse.Namespace(cycles=1, task="Review one bounded task.")
        output = io.StringIO()
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            data_dir = root / "runtime"
            root_operator = Ed25519PrivateKey.generate()
            operator = Ed25519PrivateKey.generate()
            public_key = base64.b64encode(operator.public_key().public_bytes(
                encoding=serialization.Encoding.Raw,
                format=serialization.PublicFormat.Raw,
            )).decode("ascii")
            root_public = base64.b64encode(root_operator.public_key().public_bytes(
                encoding=serialization.Encoding.Raw,
                format=serialization.PublicFormat.Raw,
            )).decode("ascii")
            registry_payload = {
                "version": 1,
                "revision": 1,
                "operators": [{
                    "reviewer_id": "wake-operator",
                    "public_key": public_key,
                    "permissions": ["agent.manage"],
                    "status": "active",
                }],
            }
            registry_signature = base64.b64encode(
                root_operator.sign(canonical_registry_payload(registry_payload))
            ).decode("ascii")
            keys = {
                "MOCHI_PRIVATE_STATE_KEY": Fernet.generate_key().decode("ascii"),
                "MOCHI_PRIVATE_STATE_KEY_ID": "wake-test-key-v1",
                "MOCHI_PRIVATE_STATE_PATH": str(data_dir / "private_state.enc"),
                "MOCHI_WAKE_DATA_DIR": str(data_dir),
                "MOCHI_IDENTITY_STATE_KEY": Fernet.generate_key().decode("ascii"),
                "MOCHI_IDENTITY_RECOVERY_KEY": Fernet.generate_key().decode("ascii"),
                "MOCHI_CONSENT_STATE_KEY": Fernet.generate_key().decode("ascii"),
                "MOCHI_CONSENT_RECOVERY_KEY": Fernet.generate_key().decode("ascii"),
                "MOCHI_RUNTIME_STATE_KEY": Fernet.generate_key().decode("ascii"),
                "MOCHI_RUNTIME_RECOVERY_KEY": Fernet.generate_key().decode("ascii"),
                "MOCHI_OPERATOR_ROOT_PUBLIC_KEY": root_public,
                "MOCHI_OPERATOR_REGISTRY_JSON": json.dumps(registry_payload),
                "MOCHI_OPERATOR_REGISTRY_SIGNATURE": registry_signature,
                "GITHUB_EVENT_NAME": "schedule",
                "MOCHI_WAKE_DEBUG_ERRORS": "1",
            }

            def fresh_environment():
                attestation = {
                    "operator_id": "wake-operator",
                    "permission": "agent.manage",
                    "nonce": secrets.token_urlsafe(24),
                    "issued_at": datetime.now(timezone.utc).isoformat(),
                }
                signature = base64.b64encode(
                    operator.sign(canonical_operator_attestation(attestation))
                ).decode("ascii")
                return {
                    **keys,
                    "MOCHI_OPERATOR_ATTESTATION_JSON": json.dumps(
                        {**attestation, "signature": signature},
                    ),
                }

            with patch(
                "run.OpenAICompatibleAdapter.from_environment",
                return_value=FakeModelAdapter(),
            ), redirect_stdout(output):
                with patch.dict("os.environ", fresh_environment(), clear=True):
                    first_result = run.command_wake(args)
                self.assertEqual(first_result, 0, output.getvalue())
                with patch.dict("os.environ", fresh_environment(), clear=True):
                    first_runtime = run.build_runtime(data_dir)
                first_identity = first_runtime.identity_substrate.snapshot()
                with patch.dict("os.environ", fresh_environment(), clear=True):
                    second_result = run.command_wake(args)
                self.assertEqual(second_result, 0)
                with patch.dict("os.environ", fresh_environment(), clear=True):
                    second_runtime = run.build_runtime(data_dir)
                second_identity = second_runtime.identity_substrate.snapshot()

            self.assertEqual(first_identity["identity"], second_identity["identity"])
            self.assertEqual(first_identity["version"], second_identity["version"])
            self.assertTrue((data_dir / "identity.enc").exists())
            self.assertTrue((data_dir / "consent.enc").exists())
            self.assertTrue((data_dir / "private_state.enc").exists())
            self.assertTrue((data_dir / "approved_lessons.sqlite3.enc").exists())
            self.assertNotIn("Mochi", (data_dir / "agents.json").read_text(encoding="utf-8"))
            self.assertNotIn("Mochi", (data_dir / "identity_seal.json").read_text(encoding="utf-8"))
            self.assertIn("encrypted_identity_consent_runtime_and_snapshot_saved", output.getvalue())

    def test_wake_reports_configuration_errors_without_leaking_details(self):
        args = argparse.Namespace(cycles=1, task="One safe cycle.")
        output = io.StringIO()
        with patch(
            "run.OpenAICompatibleAdapter.from_environment",
            side_effect=ValueError("provider secret must never be printed"),
        ), redirect_stdout(output):
            result = run.command_wake(args)

        self.assertEqual(result, 1)
        self.assertIn("MOCHI wake failed: ValueError", output.getvalue())
        self.assertNotIn("provider secret", output.getvalue())


if __name__ == "__main__":
    unittest.main()
