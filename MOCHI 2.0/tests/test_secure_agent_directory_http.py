"""Tests for network delivery of pinned, signed agent-directory snapshots."""
from __future__ import annotations

import tempfile
import threading
import unittest
from pathlib import Path
from urllib.error import HTTPError

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey

from mochi.agent_security import AgentMessageKeyRegistry
from mochi.secure_agent_discovery import AuthenticatedAgentDirectory
from mochi.secure_agent_directory_http import (
    DIRECTORY_PATH,
    create_agent_directory_http_server,
    fetch_authenticated_agent_directory,
)
from mochi.secure_agent_transport import AgentEncryptionKeyRegistry, OneTimePreKeyVault


class AgentDirectoryHttpTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        signing = AgentMessageKeyRegistry(root / "signing.json")
        encryption = AgentEncryptionKeyRegistry(root / "encryption.json")
        self.agent_key = Ed25519PrivateKey.generate()
        signing.enroll(
            "local-research", __import__("base64").urlsafe_b64encode(
                self.agent_key.public_key().public_bytes_raw(),
            ).decode("ascii"),
            operator_authorized=True,
        )
        encryption.enroll(
            "local-research", X25519PrivateKey.generate().public_key(),
            operator_authorized=True,
        )
        self.vault = OneTimePreKeyVault()
        self.vault.replenish("local-research", count=2)
        self.directory = AuthenticatedAgentDirectory(signing, encryption, self.vault)
        self.directory_key = Ed25519PrivateKey.generate()
        self.server = create_agent_directory_http_server(
            self.directory, ["local-research"],
            directory_id="local-lan", directory_signing_key=self.directory_key,
        )
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self._close)
        self.url = f"http://127.0.0.1:{self.server.server_port}{DIRECTORY_PATH}"

    def _close(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)

    def test_fetch_verifies_pinned_directory_and_returns_untrusted_public_entry(self):
        entries = fetch_authenticated_agent_directory(
            self.url,
            pinned_directory_key=self.directory_key.public_key(),
            expected_directory_id="local-lan",
        )
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["agent_id"], "local-research")
        self.assertEqual(entries[0]["identity_state"], "discovered_untrusted")
        self.assertFalse(entries[0]["execution_authorized"])
        self.assertEqual(entries[0]["capabilities"], [])
        self.assertEqual(len(entries[0]["one_time_prekeys"]), 2)

    def test_wrong_directory_pin_is_rejected(self):
        with self.assertRaises(PermissionError):
            fetch_authenticated_agent_directory(
                self.url,
                pinned_directory_key=Ed25519PrivateKey.generate().public_key(),
                expected_directory_id="local-lan",
            )

    def test_wrong_path_and_non_loopback_plain_http_are_rejected(self):
        with self.assertRaises(ValueError):
            fetch_authenticated_agent_directory(
                self.url.replace(DIRECTORY_PATH, "/other"),
                pinned_directory_key=self.directory_key.public_key(),
                expected_directory_id="local-lan",
            )
        with self.assertRaises(ValueError):
            fetch_authenticated_agent_directory(
                "http://mochi-lan:9000" + DIRECTORY_PATH,
                pinned_directory_key=self.directory_key.public_key(),
                expected_directory_id="local-lan",
            )

    def test_directory_endpoint_is_read_only(self):
        from urllib.request import Request, urlopen
        request = Request(self.url, data=b"{}", method="POST")
        with self.assertRaises(HTTPError) as error:
            urlopen(request, timeout=2)
        self.assertEqual(error.exception.code, 405)

    def test_non_loopback_listener_requires_tls(self):
        with self.assertRaisesRegex(ValueError, "TLS"):
            create_agent_directory_http_server(
                self.directory, ["local-research"],
                directory_id="local-lan", directory_signing_key=self.directory_key,
                host="192.0.2.10",
            )


if __name__ == "__main__":
    unittest.main()
