"""Tests for the host-controlled encrypted agent HTTP ingress."""
from __future__ import annotations

import json
import tempfile
import threading
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from mochi.secure_agent_http import (
    MAX_HTTP_BODY_BYTES,
    MESSAGE_PATH,
    create_secure_agent_http_server,
)


class _Application:
    def __init__(self):
        self.packets = []

    def receive_encrypted_secure_agent_message(self, packet):
        self.packets.append(packet)
        return {
            "inbox_id": "inbox-test",
            "trust": "authenticated_untrusted",
            "execution_authorized": False,
        }


class SecureAgentHttpTests(unittest.TestCase):
    def setUp(self):
        self.app = _Application()
        self.server = create_secure_agent_http_server(self.app, max_request_bytes=2048)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self._close)
        self.base = f"http://127.0.0.1:{self.server.server_port}"

    def _close(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)

    def _post(self, body, content_type="application/json"):
        request = Request(
            self.base + MESSAGE_PATH,
            data=body,
            headers={"Content-Type": content_type},
            method="POST",
        )
        return urlopen(request, timeout=2)

    def test_valid_encrypted_packet_is_forwarded_only_to_quarantine_facade(self):
        packet = {"format": "test-encrypted-packet", "ciphertext": "opaque"}
        with self._post(json.dumps(packet).encode("utf-8")) as response:
            result = json.loads(response.read())
        self.assertEqual(response.status, 202)
        self.assertEqual(result["status"], "quarantined")
        self.assertEqual(result["trust"], "authenticated_untrusted")
        self.assertFalse(result["execution_authorized"])
        self.assertEqual(self.app.packets, [packet])

    def test_non_json_request_is_rejected_before_application_call(self):
        with self.assertRaises(HTTPError) as error:
            self._post(b"{}", "text/plain")
        self.assertEqual(error.exception.code, 415)
        self.assertEqual(self.app.packets, [])

    def test_oversized_request_is_rejected_before_body_read(self):
        with self.assertRaises(HTTPError) as error:
            self._post(b"x" * 2049)
        self.assertEqual(error.exception.code, 413)
        self.assertEqual(self.app.packets, [])

    def test_wrong_route_is_not_forwarded(self):
        request = Request(self.base + "/execute", data=b"{}", method="POST")
        with self.assertRaises(HTTPError) as error:
            urlopen(request, timeout=2)
        self.assertEqual(error.exception.code, 404)
        self.assertEqual(self.app.packets, [])

    def test_health_endpoint_exposes_no_agent_or_memory_data(self):
        with urlopen(self.base + "/health", timeout=2) as response:
            result = json.loads(response.read())
        self.assertEqual(result, {
            "status": "ready",
            "message_intake": "encrypted_quarantine_only",
        })

    def test_plaintext_non_loopback_bind_is_refused(self):
        with self.assertRaisesRegex(ValueError, "TLS"):
            create_secure_agent_http_server(self.app, host="192.0.2.10", port=0)

    def test_unknown_hostname_is_not_treated_as_loopback(self):
        with self.assertRaisesRegex(ValueError, "TLS"):
            create_secure_agent_http_server(self.app, host="mochi-lan", port=0)

    def test_request_limit_is_hard_bounded(self):
        with self.assertRaisesRegex(ValueError, "max_request_bytes"):
            create_secure_agent_http_server(
                self.app, max_request_bytes=MAX_HTTP_BODY_BYTES + 1,
            )


if __name__ == "__main__":
    unittest.main()
