"""Read-only HTTP distribution for signed, trust-neutral agent directories.

The host owns listener lifecycle and TLS configuration. The endpoint publishes
only the signed public directory snapshot; enrollment, key rotation, and
prekey replenishment remain local operator-controlled operations.
"""
from __future__ import annotations

import ipaddress
import json
import ssl
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.error import URLError
from urllib.parse import urlsplit
from urllib.request import urlopen

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

from .secure_agent_discovery import AuthenticatedAgentDirectory, MAX_DIRECTORY_BYTES

DIRECTORY_PATH = "/v1/agent-directory"


def _loopback_url(host: str) -> bool:
    if host.lower() == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


class _DirectoryHandler(BaseHTTPRequestHandler):
    server_version = "MOCHI-Agent-Directory"
    sys_version = ""

    def log_message(self, format: str, *args: Any) -> None:
        return

    def _reply(self, status: int, body: dict[str, Any]) -> None:
        encoded = json.dumps(
            body, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
        ).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(encoded)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(encoded)

    def do_GET(self) -> None:
        path = urlsplit(self.path).path
        if path == "/health":
            self._reply(200, {"status": "ready", "directory": "signed_public_snapshot"})
            return
        if path != DIRECTORY_PATH:
            self._reply(404, {"error": "not_found"})
            return
        try:
            snapshot = self.server.directory.create_snapshot(
                self.server.agent_ids,
                directory_id=self.server.directory_id,
                directory_signing_key=self.server.directory_signing_key,
            )
            self._reply(200, snapshot)
        except (ValueError, PermissionError, TypeError):
            self._reply(503, {"error": "directory_unavailable"})

    def do_POST(self) -> None:
        self._reply(405, {"error": "method_not_allowed"})


def create_agent_directory_http_server(
    directory: AuthenticatedAgentDirectory,
    agent_ids: list[str],
    *,
    directory_id: str,
    directory_signing_key: Ed25519PrivateKey,
    host: str = "127.0.0.1",
    port: int = 0,
    tls_certfile: str | None = None,
    tls_keyfile: str | None = None,
) -> ThreadingHTTPServer:
    """Build, but do not start, a read-only directory listener."""
    if not isinstance(directory, AuthenticatedAgentDirectory):
        raise TypeError("An authenticated agent directory is required.")
    if not isinstance(directory_signing_key, Ed25519PrivateKey):
        raise TypeError("A directory Ed25519 private signing key is required.")
    if not isinstance(agent_ids, list) or not agent_ids:
        raise ValueError("At least one enrolled agent ID is required.")
    if not isinstance(host, str) or not host.strip() or len(host) > 255:
        raise ValueError("A valid bind host is required.")
    if not isinstance(port, int) or isinstance(port, bool) or not 0 <= port <= 65535:
        raise ValueError("Port must be between 0 and 65535.")
    if bool(tls_certfile) != bool(tls_keyfile):
        raise ValueError("Both TLS certificate and private-key files must be provided.")
    loopback = _loopback_url(host.strip())
    if not loopback and not (tls_certfile and tls_keyfile):
        raise ValueError("TLS certificate and key are mandatory for non-loopback binds.")

    server = ThreadingHTTPServer((host.strip(), port), _DirectoryHandler)
    server.daemon_threads = True
    server.directory = directory
    server.agent_ids = list(agent_ids)
    server.directory_id = directory_id
    server.directory_signing_key = directory_signing_key
    if tls_certfile and tls_keyfile:
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        context.load_cert_chain(certfile=tls_certfile, keyfile=tls_keyfile)
        server.socket = context.wrap_socket(server.socket, server_side=True)
    return server


def fetch_authenticated_agent_directory(
    url: str,
    *,
    pinned_directory_key: Ed25519PublicKey,
    expected_directory_id: str,
    timeout: float = 5.0,
) -> list[dict[str, Any]]:
    """Fetch and verify a signed directory using the platform TLS trust store."""
    if not isinstance(url, str) or not url.strip():
        raise ValueError("A directory URL is required.")
    parsed = urlsplit(url)
    if parsed.scheme != "https" and not (
        parsed.scheme == "http" and parsed.hostname and _loopback_url(parsed.hostname)
    ):
        raise ValueError("Agent directory URLs must use HTTPS except on loopback.")
    if parsed.path.rstrip("/") != DIRECTORY_PATH:
        raise ValueError("Agent directory URL must target the signed directory endpoint.")
    if parsed.username or parsed.password or parsed.fragment:
        raise ValueError("Directory URLs cannot contain credentials or fragments.")
    if not isinstance(timeout, (int, float)) or isinstance(timeout, bool) or not 0.1 <= timeout <= 30:
        raise ValueError("Directory request timeout must be between 0.1 and 30 seconds.")

    # urllib's default HTTPS handler validates the server certificate and host.
    with urlopen(url, timeout=timeout) as response:
        if response.status != 200:
            raise URLError(f"Directory returned HTTP {response.status}.")
        raw = response.read(MAX_DIRECTORY_BYTES + 1)
    if len(raw) > MAX_DIRECTORY_BYTES:
        raise ValueError("Agent directory response exceeds its size limit.")
    try:
        snapshot = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("Agent directory response is not valid UTF-8 JSON.") from exc
    return AuthenticatedAgentDirectory.verify_snapshot(
        snapshot,
        pinned_directory_key=pinned_directory_key,
        expected_directory_id=expected_directory_id,
    )
