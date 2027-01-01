"""HTTPS distribution for signed agent directories and authenticated prekey claims.

The host owns listener lifecycle and TLS configuration. Discovery is read-only;
the sole POST route releases prekeys only to an enrolled sender with a valid
Ed25519 signature. Enrollment, key rotation, and replenishment remain local
operator-controlled operations.
"""
from __future__ import annotations

import base64
import hashlib
import ipaddress
import json
import ssl
import time
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable
from urllib.error import URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)

from .secure_agent_discovery import AuthenticatedAgentDirectory, MAX_DIRECTORY_BYTES

DIRECTORY_PATH = "/v1/agent-directory"
PREKEY_CLAIM_PATH = "/v1/prekeys/claim"
MAX_PREKEY_CLAIM_BYTES = 16_384
REJECT_DRAIN_SECONDS = 0.25


def _canonical(value: dict[str, Any]) -> bytes:
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
    ).encode("utf-8")


def _b64(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).decode("ascii")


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

    def _reply(self, status: int, body: dict[str, Any], *, close: bool = False) -> None:
        encoded = json.dumps(
            body, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
        ).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(encoded)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        if close:
            self.close_connection = True
            self.send_header("Connection", "close")
        try:
            self.end_headers()
            self.wfile.write(encoded)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass  # Rejected/cancelled peer request must not crash the listener.

    def _reject_unread(self, status: int, reason: str) -> None:
        """Discard only a normally framed, bounded body; never parse or dispatch it.

        A Windows socket can abort the response if it closes while a normal
        rejected POST's bytes are still arriving. Do not wait indefinitely
        for an incomplete or ambiguously framed body.
        """
        self.close_connection = True
        lengths = self.headers.get_all("Content-Length", [])
        if (len(lengths) == 1 and not self.headers.get_all("Transfer-Encoding")
                and 0 < len(lengths[0]) <= 8 and lengths[0].isascii() and lengths[0].isdigit()):
            remaining = int(lengths[0])
            if 0 < remaining <= MAX_PREKEY_CLAIM_BYTES:
                previous_timeout = self.connection.gettimeout()
                deadline = time.monotonic() + REJECT_DRAIN_SECONDS
                try:
                    while remaining:
                        available = deadline - time.monotonic()
                        if available <= 0:
                            break
                        self.connection.settimeout(available)
                        chunk = self.rfile.read1(min(4096, remaining))
                        if not chunk:
                            break
                        remaining -= len(chunk)
                except OSError:
                    pass
                finally:
                    self.connection.settimeout(previous_timeout)
        self._reply(status, {"error": reason}, close=True)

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
        if urlsplit(self.path).path != PREKEY_CLAIM_PATH:
            self._reject_unread(404, "not_found")
            return
        if self.headers.get_all("Transfer-Encoding"):
            self._reject_unread(400, "transfer_encoding_not_supported")
            return
        if len(self.headers.get_all("Content-Type", [])) != 1 or self.headers.get_content_type() != "application/json":
            self._reject_unread(415, "application_json_required")
            return
        lengths = self.headers.get_all("Content-Length", [])
        length = (int(lengths[0]) if len(lengths) == 1 and 0 < len(lengths[0]) <= 8
                  and lengths[0].isascii() and lengths[0].isdigit() else -1)
        if not 1 <= length <= MAX_PREKEY_CLAIM_BYTES:
            self._reject_unread(413 if length > MAX_PREKEY_CLAIM_BYTES else 400, "invalid_content_length")
            return
        try:
            request = json.loads(self.rfile.read(length).decode("utf-8"))
            response = self.server.directory.claim_prekeys(
                request,
                directory_id=self.server.directory_id,
                directory_signing_key=self.server.directory_signing_key,
            )
            audit_callback = self.server.audit_callback
            if audit_callback is not None:
                audit_callback("secure_agent_prekeys_claimed", {
                    "request_id": response["request_id"],
                    "sender_id": request["sender_id"],
                    "recipient_id": response["recipient_id"],
                    "bundle_count": len(response["bundles"]),
                    "directory_id": response["directory_id"],
                })
            self._reply(200, response)
        except PermissionError:
            self._reply(403, {"error": "claim_not_authorized"})
        except (ValueError, TypeError, UnicodeDecodeError, json.JSONDecodeError):
            self._reply(400, {"error": "invalid_claim_request"})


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
    audit_callback: Callable[[str, dict[str, Any]], None] | None = None,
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
    if audit_callback is not None and not callable(audit_callback):
        raise TypeError("audit_callback must be callable.")
    loopback = _loopback_url(host.strip())
    if not loopback and not (tls_certfile and tls_keyfile):
        raise ValueError("TLS certificate and key are mandatory for non-loopback binds.")

    server = ThreadingHTTPServer((host.strip(), port), _DirectoryHandler)
    server.daemon_threads = True
    server.directory = directory
    server.agent_ids = list(agent_ids)
    server.directory_id = directory_id
    server.directory_signing_key = directory_signing_key
    server.audit_callback = audit_callback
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


def claim_authenticated_prekeys(
    url: str,
    *,
    sender_id: str,
    recipient_id: str,
    sender_private_key: Ed25519PrivateKey,
    pinned_directory_key: Ed25519PublicKey,
    expected_directory_id: str,
    count: int = 10,
    request_id: str | None = None,
    timeout: float = 5.0,
) -> list[dict[str, str]]:
    """Claim unique recipient prekeys using an enrolled sender signature.

    The returned response is authenticated by the out-of-band pinned directory
    key. The server atomically claims each prekey before releasing its public
    bundle, and request IDs are replay-protected by its local claim ledger.
    """
    import uuid

    if not isinstance(sender_private_key, Ed25519PrivateKey):
        raise TypeError("An Ed25519 sender private key is required.")
    if not isinstance(pinned_directory_key, Ed25519PublicKey):
        raise TypeError("A pinned Ed25519 directory public key is required.")
    for label, value in (("sender", sender_id), ("recipient", recipient_id)):
        if not isinstance(value, str) or not value.strip() or len(value) > 128:
            raise ValueError(f"{label.title()} ID must contain 1–128 characters.")
    if isinstance(count, bool) or not isinstance(count, int) or not 1 <= count <= 20:
        raise ValueError("Prekey claim count must be between 1 and 20.")
    if not isinstance(timeout, (int, float)) or isinstance(timeout, bool) or not 0.1 <= timeout <= 30:
        raise ValueError("Directory request timeout must be between 0.1 and 30 seconds.")
    parsed = urlsplit(url)
    if parsed.scheme != "https" and not (
        parsed.scheme == "http" and parsed.hostname and _loopback_url(parsed.hostname)
    ):
        raise ValueError("Prekey claim URLs must use HTTPS except on loopback.")
    if parsed.path.rstrip("/") != PREKEY_CLAIM_PATH or parsed.username or parsed.password or parsed.fragment:
        raise ValueError("Prekey claim URL must target the claim endpoint without credentials or fragments.")

    body = {
        "format": "mochi-prekey-claim/1",
        "request_id": request_id or str(uuid.uuid4()),
        "sender_id": sender_id.strip(),
        "recipient_id": recipient_id.strip(),
        "created_at": datetime.now(timezone.utc).isoformat(),
        "count": count,
    }
    if not isinstance(body["request_id"], str) or not body["request_id"].strip() or len(body["request_id"]) > 128:
        raise ValueError("Prekey claim request ID must contain 1–128 characters.")
    public_bytes = sender_private_key.public_key().public_bytes_raw()
    body["authentication"] = {
        "algorithm": "Ed25519",
        "key_id": hashlib.sha256(public_bytes).hexdigest()[:24],
        "signature": _b64(sender_private_key.sign(_canonical(body))),
    }
    request = Request(
        url,
        data=_canonical(body),
        headers={"Content-Type": "application/json", "Accept": "application/json"},
        method="POST",
    )
    with urlopen(request, timeout=timeout) as response:
        if response.status != 200:
            raise URLError(f"Prekey directory returned HTTP {response.status}.")
        raw = response.read(MAX_PREKEY_CLAIM_BYTES + 1)
    if len(raw) > MAX_PREKEY_CLAIM_BYTES:
        raise ValueError("Prekey claim response exceeds its size limit.")
    try:
        result = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("Prekey claim response is not valid UTF-8 JSON.") from exc
    if not isinstance(result, dict) or set(result) != {
        "format", "request_id", "directory_id", "recipient_id", "issued_at",
        "bundles", "authentication",
    }:
        raise ValueError("Prekey claim response has an invalid schema.")
    auth = result["authentication"]
    pinned = pinned_directory_key.public_bytes_raw()
    if (
        result["format"] != "mochi-prekey-claim-response/1"
        or result["request_id"] != body["request_id"]
        or result["directory_id"] != expected_directory_id
        or result["recipient_id"] != recipient_id.strip()
        or not isinstance(auth, dict)
        or set(auth) != {"algorithm", "key_id", "signature"}
        or auth.get("algorithm") != "Ed25519"
        or auth.get("key_id") != hashlib.sha256(pinned).hexdigest()[:24]
    ):
        raise PermissionError("Prekey claim response does not match the pinned directory request.")
    response_body = {key: value for key, value in result.items() if key != "authentication"}
    try:
        signature = base64.b64decode(auth["signature"].encode("ascii"), altchars=b"-_", validate=True)
        pinned_directory_key.verify(signature, _canonical(response_body))
    except (InvalidSignature, ValueError, KeyError, UnicodeEncodeError) as exc:
        raise PermissionError("Prekey claim response signature verification failed.") from exc
    bundles = result.get("bundles")
    if not isinstance(bundles, list) or not 1 <= len(bundles) <= count:
        raise ValueError("Prekey claim response has an invalid bundle count.")
    seen: set[str] = set()
    for bundle in bundles:
        if (
            not isinstance(bundle, dict)
            or set(bundle) != {"agent_id", "key_id", "public_key"}
            or bundle.get("agent_id") != recipient_id.strip()
            or not isinstance(bundle.get("key_id"), str)
            or len(bundle["key_id"]) != 24
        ):
            raise ValueError("Prekey claim response contains an invalid bundle.")
        try:
            public_key = base64.b64decode(
                bundle["public_key"].encode("ascii"), altchars=b"-_", validate=True,
            )
        except (ValueError, UnicodeEncodeError) as exc:
            raise ValueError("Prekey claim response contains an invalid public key.") from exc
        if (
            len(public_key) != 32
            or hashlib.sha256(public_key).hexdigest()[:24] != bundle["key_id"]
            or bundle["key_id"] in seen
        ):
            raise ValueError("Prekey claim response contains a duplicate or mismatched key.")
        seen.add(bundle["key_id"])
    return [dict(bundle) for bundle in bundles]
