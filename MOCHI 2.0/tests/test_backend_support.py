"""Exercise the actual serialized HTTP backend, not a mock request parser."""
import http.client
import json
import socket
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import HTTPServer
from pathlib import Path
from unittest.mock import patch

from mochi.application import MochiApplication
from mochi_model import documents, interface, server
from mochi_model.runtime_guard import installation_lease, INCOMPLETE_UPDATE_NAME
import update
from run import build_runtime


class Echo:
    def generate(self, *, system_prompt, message):
        return "ok"


class BackendSupportTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.data = Path(folder.name)
        self.app = MochiApplication(build_runtime(self.data))
        self.app.connect_agent(agent_id=server.AGENT_ID, identity={"name": "Mochi"},
                               adapter=Echo(), consent=True, operator_authorized=True,
                               declared_capabilities=["text_generation"])
        self.app.model_info = {"provider": "local", "model": "test"}
        handler = type("Handler", (interface.InterfaceHandler,),
                       {"application": self.app, "extension_id": "a" * 32})
        self.web = HTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=self.web.serve_forever, daemon=True).start()
        self.addCleanup(self.web.server_close)
        self.addCleanup(self.web.shutdown)
        self.host = f"127.0.0.1:{self.web.server_port}"

    def request(self, path, body=b"", headers=None, *, method="POST", eof=False):
        if headers is None:
            headers = [("Content-Length", str(len(body)))]
        head = f"{method} {path} HTTP/1.1\r\nHost: {self.host}\r\nContent-Type: application/json\r\n"
        head += "".join(f"{key}: {value}\r\n" for key, value in headers) + "\r\n"
        with socket.create_connection(("127.0.0.1", self.web.server_port), timeout=3) as conn:
            conn.sendall(head.encode("ascii") + body)
            if eof:
                conn.shutdown(socket.SHUT_WR)
            response = http.client.HTTPResponse(conn)
            response.begin()
            result = response.status, json.loads(response.read())
            response.close()
            return result

    def test_every_json_route_rejects_ambiguous_or_malformed_payload(self):
        for route in ("/chat", "/memory", "/plans", "/objectives", "/actions", "/speak",
                      "/panel", "/pat", "/clock", "/temperament", "/connectors"):
            for payload in (b'{"prompt":"hello","prompt":"remember False"}',
                            b'{"prompt":"\\ud800"}', b'{"n":NaN}', b'{"n":1e999}',
                            b'{"n":' + b'[' * 40 + b']' * 40 + b'}'):
                with self.subTest(route=route, payload=payload[:40]):
                    status, value = self.request(route, payload, [
                        ("Content-Length", str(len(payload))), ("Origin", "http://" + self.host)])
                    self.assertEqual((status, value["error"]), (400, "invalid_json"))

    def test_ambiguous_framing_is_never_dispatched(self):
        payload = b'{"prompt":"hello"}'
        for path in ("/chat", "/panel", "/connectors"):
            for framing in ([("Content-Length", str(len(payload))), ("Content-Length", str(len(payload)))],
                            [("Content-Length", str(len(payload))), ("Transfer-Encoding", "chunked")],
                            [("Content-Length", "+" + str(len(payload)))], []):
                with self.subTest(path=path, framing=framing):
                    status, value = self.request(path, payload, framing + [("Origin", "http://" + self.host)], eof=True)
                    self.assertEqual((status, value["error"]), (400, "invalid_content_length"))
        self.assertEqual(self.request("/health", method="GET")[0], 200)

    def test_incomplete_document_is_not_saved(self):
        with socket.create_connection(("127.0.0.1", self.web.server_port), timeout=3) as conn:
            conn.sendall((f"POST /document HTTP/1.1\r\nHost: {self.host}\r\n"
                          "Content-Type: application/octet-stream\r\nContent-Length: 100\r\n"
                          "X-Filename: x.txt\r\n\r\npartial").encode())
            conn.shutdown(socket.SHUT_WR)
            response = http.client.HTTPResponse(conn)
            response.begin()
            self.assertEqual(response.status, 400)
            self.assertEqual(json.loads(response.read())["error"], "incomplete_request_body")
            response.close()
        self.assertEqual(documents.saved(self.app), [])

    def test_stalled_body_releases_serial_dispatch(self):
        with patch.object(server, "BODY_READ_SECONDS", .15):
            result = self.request("/chat", b"{", [("Content-Length", "100")])
            self.assertEqual(result, (408, {"error": "request_body_timeout"}))
        self.assertEqual(self.request("/health", method="GET")[0], 200)

    def test_duplicate_origin_host_and_content_type_rejected(self):
        body = b'{"prompt":"hello"}'
        for entries, expected in (
            ([("Host", self.host)], "invalid_host"),
            ([("Origin", "http://" + self.host), ("Origin", "https://other.invalid")], "origin_not_allowed"),
            ([("Content-Type", "application/json")], "content_type_must_be_application_json"),
        ):
            with self.subTest(entries=entries):
                result = self.request("/chat", body, [("Content-Length", str(len(body))), *entries])
                self.assertEqual(result[1]["error"], expected)

    def test_document_upload_is_local_page_only(self):
        with socket.create_connection(("127.0.0.1", self.web.server_port), timeout=3) as conn:
            conn.sendall((f"POST /document HTTP/1.1\r\nHost: {self.host}\r\n"
                          f"Origin: chrome-extension://{'a'*32}\r\n"
                          "Content-Type: application/octet-stream\r\nContent-Length: 5\r\n"
                          "X-Filename: x.txt\r\n\r\nhello").encode())
            response = http.client.HTTPResponse(conn)
            response.begin()
            self.assertEqual(response.status, 403)
            response.read()
            response.close()
        self.assertEqual(documents.saved(self.app), [])

    def test_unavailable_store_returns_structured_error_and_recovers(self):
        with patch.object(self.app, "list_plans", side_effect=OSError("private failure")):
            self.assertEqual(self.request("/plans", method="GET"),
                             (503, {"error": "application_request_failed"}))
        self.assertEqual(self.request("/plans", method="GET")[0], 200)

    def test_running_installation_refuses_second_backend_and_updater(self):
        with installation_lease(self.data):
            with patch.object(server, "REPO_ROOT", self.data), patch.object(server, "build_application") as build:
                self.assertEqual(server.main(), 2)
                build.assert_not_called()
            with patch.object(update, "HERE", self.data), patch.object(update, "_download") as download:
                self.assertEqual(update.main(["--yes"]), 2)
                download.assert_not_called()
            code = ("from mochi_model.runtime_guard import installation_lease, RuntimeBusyError; "
                    "import sys; "
                    "exec('try:\\n with installation_lease(sys.argv[1]): pass\\nexcept RuntimeBusyError: sys.exit(2)')")
            result = subprocess.run([sys.executable, "-c", code, str(self.data)], timeout=10)
            self.assertEqual(result.returncode, 2)
        self.assertEqual(subprocess.run([sys.executable, "-c", code, str(self.data)], timeout=10).returncode, 0)

    def test_incomplete_update_blocks_backend_before_build(self):
        (self.data / INCOMPLETE_UPDATE_NAME).write_text("previous update stopped", encoding="utf-8")
        with patch.object(server, "REPO_ROOT", self.data), patch.object(server, "build_application") as build:
            self.assertEqual(server.main(), 2)
            build.assert_not_called()

    def test_port_conflict_does_not_build_or_mutate_runtime(self):
        with patch.object(server, "REPO_ROOT", self.data), patch.object(server, "DATA_DIR", self.data), \
             patch.dict("os.environ", {"MOCHI_LOCAL_PORT": str(self.web.server_port)}), \
             patch.object(server, "build_application") as build:
            self.assertEqual(server.main(), 2)
            build.assert_not_called()

    def test_document_failed_replace_preserves_last_complete_copy(self):
        documents.add(self.app, "notes.txt", b"Original")
        path = documents.saved(self.app)[0]
        with patch.object(Path, "replace", side_effect=OSError("disk failure")):
            with self.assertRaises(OSError):
                documents.add(self.app, "notes.txt", b"Replacement")
        self.assertEqual(path.read_bytes(), b"Original")
        self.assertEqual(list(path.parent.iterdir()), [path])
        documents.add(self.app, "notes.txt", b"Replacement")
        self.assertEqual(path.read_bytes(), b"Replacement")


if __name__ == "__main__":
    unittest.main()
