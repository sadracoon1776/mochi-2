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
    PREKEY_CLAIM_PATH,
    claim_authenticated_prekeys,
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
        self.sender_key = Ed25519PrivateKey.generate()
        signing.enroll(
            "local-sender", __import__("base64").urlsafe_b64encode(
                self.sender_key.public_key().public_bytes_raw(),
            ).decode("ascii"),
            operator_authorized=True,
        )
        encryption.enroll(
            "local-sender", X25519PrivateKey.generate().public_key(),
            operator_authorized=True,
        )
        self.vault = OneTimePreKeyVault()
        self.vault.replenish("local-research", count=2)
        self.directory = AuthenticatedAgentDirectory(signing, encryption, self.vault)
        self.directory_key = Ed25519PrivateKey.generate()
        self.audit_events = []
        self.server = create_agent_directory_http_server(
            self.directory, ["local-research"],
            directory_id="local-lan", directory_signing_key=self.directory_key,
            audit_callback=lambda event, payload: self.audit_events.append((event, payload)),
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
        self.assertEqual(entries[0]["one_time_prekeys"], [])
        self.assertEqual(self.vault.available_count("local-research"), 2)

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
        self.assertEqual(error.exception.code, 404)

    def test_rejected_directory_post_drains_delayed_small_body_without_claim(self):
        import socket, time
        before = self.vault.available_count("local-research")
        with socket.create_connection(("127.0.0.1", self.server.server_port), timeout=3) as conn:
            conn.sendall((f"POST {DIRECTORY_PATH} HTTP/1.0\r\n"
                          f"Host: 127.0.0.1:{self.server.server_port}\r\n"
                          "Content-Type: application/json\r\nContent-Length: 2\r\n\r\n").encode("ascii"))
            time.sleep(0.03)
            conn.sendall(b"{}")
            with conn.makefile("rb") as reply:
                self.assertIn(b"404", reply.readline())
                response = reply.read()
                self.assertIn(b'{"error":"not_found"}', response)
        self.assertEqual(self.vault.available_count("local-research"),before)
        self.assertEqual(self.audit_events,[])
        from urllib.request import urlopen
        with urlopen(self.url.replace(DIRECTORY_PATH,"/health"),timeout=3) as reply:
            self.assertEqual(reply.status,200)

    def test_signed_prekey_claim_returns_unique_pinned_bundles(self):
        url = f"http://127.0.0.1:{self.server.server_port}{PREKEY_CLAIM_PATH}"
        first = claim_authenticated_prekeys(
            url,
            sender_id="local-sender",
            recipient_id="local-research",
            sender_private_key=self.sender_key,
            pinned_directory_key=self.directory_key.public_key(),
            expected_directory_id="local-lan",
            count=1,
            request_id="http-claim-1",
        )
        second = claim_authenticated_prekeys(
            url,
            sender_id="local-sender",
            recipient_id="local-research",
            sender_private_key=self.sender_key,
            pinned_directory_key=self.directory_key.public_key(),
            expected_directory_id="local-lan",
            count=1,
            request_id="http-claim-2",
        )
        self.assertEqual(len(first), 1)
        self.assertEqual(len(second), 1)
        self.assertNotEqual(first[0]["key_id"], second[0]["key_id"])
        self.assertEqual(self.vault.available_count("local-research"), 0)
        self.assertEqual(
            [event for event, _payload in self.audit_events],
            ["secure_agent_prekeys_claimed", "secure_agent_prekeys_claimed"],
        )
        self.assertEqual(self.audit_events[0][1]["sender_id"], "local-sender")

    def test_prekey_claim_retries_return_same_signed_result(self):
        from urllib.error import HTTPError
        from urllib.request import Request, urlopen
        import base64
        import hashlib
        import json
        from datetime import datetime, timezone

        body = {
            "format": "mochi-prekey-claim/1",
            "request_id": "replay-me",
            "sender_id": "local-sender",
            "recipient_id": "local-research",
            "created_at": datetime.now(timezone.utc).isoformat(),
            "count": 1,
        }
        public = self.sender_key.public_key().public_bytes_raw()
        body["authentication"] = {
            "algorithm": "Ed25519",
            "key_id": hashlib.sha256(public).hexdigest()[:24],
            "signature": base64.urlsafe_b64encode(
                self.sender_key.sign(json.dumps(
                    body, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                ).encode("utf-8"))
            ).decode("ascii"),
        }
        url = f"http://127.0.0.1:{self.server.server_port}{PREKEY_CLAIM_PATH}"
        payload = json.dumps(body).encode("utf-8")
        responses = []
        for _ in range(2):
            request = Request(
                url, data=payload, headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urlopen(request, timeout=2) as response:
                self.assertEqual(response.status, 200)
                responses.append(response.read())
        self.assertEqual(responses[0], responses[1])
        self.assertEqual(self.vault.available_count("local-research"), 1)

    def test_non_loopback_listener_requires_tls(self):
        with self.assertRaisesRegex(ValueError, "TLS"):
            create_agent_directory_http_server(
                self.directory, ["local-research"],
                directory_id="local-lan", directory_signing_key=self.directory_key,
                host="192.0.2.10",
            )


if __name__ == "__main__":
    unittest.main()
