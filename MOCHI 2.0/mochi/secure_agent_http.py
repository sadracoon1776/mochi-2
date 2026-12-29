"""TLS-bound HTTP ingress for encrypted MOCHI agent messages.

The listener is created but never started here. The host owns its lifecycle.
Only encrypted packets are accepted, and the application must route them into
signature verification and untrusted quarantine.
"""
from __future__ import annotations

import ipaddress
import json
import ssl
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import urlsplit

MAX_HTTP_BODY_BYTES = 96_000
MESSAGE_PATH = "/v1/agent-messages"


def _is_loopback_bind(host: str) -> bool:
    if host.lower() == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        # Hostnames other than the explicit localhost alias are not assumed
        # to resolve exclusively to loopback addresses.
        return False


class _AgentMessageHandler(BaseHTTPRequestHandler):
    server_version = "MOCHI-Agent-Intake"
    sys_version = ""

    def setup(self) -> None:
        super().setup()
        # Bound slow clients so idle sockets cannot pin worker threads forever.
        self.connection.settimeout(10.0)

    def log_message(self, format: str, *args: Any) -> None:
        # Avoid writing sender metadata or request paths to stdout by default.
        return

    def _reply(self, status: int, body: dict[str, Any]) -> None:
        encoded = json.dumps(body, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(encoded)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(encoded)

    def do_GET(self) -> None:
        if urlsplit(self.path).path == "/health":
            self._reply(200, {"status": "ready", "message_intake": "encrypted_quarantine_only"})
        else:
            self._reply(404, {"error": "not_found"})

    def do_POST(self) -> None:
        if urlsplit(self.path).path != MESSAGE_PATH:
            self._reply(404, {"error": "not_found"})
            return
        if self.headers.get("Transfer-Encoding"):
            self._reply(400, {"error": "transfer_encoding_not_supported"})
            return
        if self.headers.get_content_type() != "application/json":
            self._reply(415, {"error": "application_json_required"})
            return
        raw_length = self.headers.get("Content-Length")
        try:
            length = int(raw_length) if raw_length is not None else -1
        except ValueError:
            length = -1
        if length < 1:
            self._reply(411, {"error": "content_length_required"})
            return
        if length > self.server.max_request_bytes:
            self._reply(413, {"error": "request_too_large"})
            return
        try:
            raw = self.rfile.read(length)
            if len(raw) != length:
                self._reply(400, {"error": "incomplete_request"})
                return
            packet = json.loads(raw.decode("utf-8"))
            if not isinstance(packet, dict):
                raise ValueError("Encrypted packet must be a JSON object.")
            record = self.server.application.receive_encrypted_secure_agent_message(packet)
            self._reply(202, {
                "status": "quarantined",
                "inbox_id": record["inbox_id"],
                "trust": record["trust"],
                "execution_authorized": False,
            })
        except PermissionError:
            self._reply(403, {"error": "message_authentication_or_authorization_failed"})
        except RuntimeError:
            self._reply(503, {"error": "secure_message_intake_not_configured"})
        except (UnicodeDecodeError, json.JSONDecodeError, ValueError, TypeError, KeyError):
            self._reply(400, {"error": "invalid_encrypted_message"})


def create_secure_agent_http_server(
    application: Any,
    *,
    host: str = "127.0.0.1",
    port: int = 0,
    tls_certfile: str | None = None,
    tls_keyfile: str | None = None,
    max_request_bytes: int = MAX_HTTP_BODY_BYTES,
) -> ThreadingHTTPServer:
    """Build a bounded HTTPS listener; plaintext is permitted only on loopback.

    The returned server is not started. The host must explicitly call
    serve_forever() and later shutdown()/server_close().
    """
    if not callable(getattr(application, "receive_encrypted_secure_agent_message", None)):
        raise TypeError("An application with encrypted secure-message intake is required.")
    if not isinstance(host, str) or not host.strip() or len(host) > 255:
        raise ValueError("A valid bind host is required.")
    if not isinstance(port, int) or isinstance(port, bool) or not 0 <= port <= 65535:
        raise ValueError("Port must be between 0 and 65535.")
    if not isinstance(max_request_bytes, int) or isinstance(max_request_bytes, bool) or not 1 <= max_request_bytes <= MAX_HTTP_BODY_BYTES:
        raise ValueError(f"max_request_bytes must be between 1 and {MAX_HTTP_BODY_BYTES}.")
    if bool(tls_certfile) != bool(tls_keyfile):
        raise ValueError("Both TLS certificate and private-key files must be provided.")

    loopback = _is_loopback_bind(host.strip())
    if not loopback and not (tls_certfile and tls_keyfile):
        raise ValueError("TLS certificate and key are mandatory for non-loopback binds.")
    if not loopback and host.strip() in {"0.0.0.0", "::"} and not tls_certfile:
        raise ValueError("Wildcard network binds require TLS.")

    server = ThreadingHTTPServer((host.strip(), port), _AgentMessageHandler)
    server.daemon_threads = True
    server.application = application
    server.max_request_bytes = max_request_bytes
    server.protocol = "https" if tls_certfile else "http"
    if tls_certfile and tls_keyfile:
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        context.load_cert_chain(certfile=tls_certfile, keyfile=tls_keyfile)
        server.socket = context.wrap_socket(server.socket, server_side=True)
    return server
