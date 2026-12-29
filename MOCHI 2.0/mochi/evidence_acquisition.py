"""Approved host-resolver boundary for acquiring task evidence.

Mochi does not fetch arbitrary URLs itself. The host explicitly injects named,
approved source resolvers. Acquisition is operator-gated, bounded, and stored
as a content-addressed snapshot before it can be cited by a task review.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Callable

from .evidence_store import EvidenceStore

MAX_RESOLVERS = 20
MAX_URI_CHARS = 2_000
MAX_TITLE_CHARS = 300


class EvidenceAcquirer:
    """Acquire source material through an explicitly configured host resolver."""

    def __init__(
        self,
        workspace: Any,
        resolvers: dict[str, Callable[[str], dict[str, Any]]],
    ) -> None:
        if not isinstance(resolvers, dict) or len(resolvers) > MAX_RESOLVERS:
            raise ValueError(f"Resolvers must be a mapping of at most {MAX_RESOLVERS} entries.")
        clean = {}
        for resolver_id, resolver in resolvers.items():
            if (
                not isinstance(resolver_id, str) or not resolver_id.strip()
                or len(resolver_id.strip()) > 128
                or not callable(resolver)
            ):
                raise ValueError("Each configured resolver needs a bounded identity and callable.")
            clean[resolver_id.strip()] = resolver
        self.workspace = workspace
        self.resolvers = clean
        self.store = EvidenceStore(workspace)

    def acquire(
        self,
        resolver_id: str,
        source_uri: str,
        *,
        operator_authorized: bool,
    ) -> dict[str, Any]:
        """Invoke one configured resolver and persist its returned source snapshot."""
        if operator_authorized is not True:
            raise PermissionError("Operator authorization is required before evidence acquisition.")
        if not isinstance(resolver_id, str) or resolver_id not in self.resolvers:
            raise PermissionError("The requested evidence resolver is not configured.")
        if (
            not isinstance(source_uri, str) or not source_uri.strip()
            or len(source_uri.strip()) > MAX_URI_CHARS
        ):
            raise ValueError(f"Source URI must contain 1–{MAX_URI_CHARS} characters.")
        requested_uri = source_uri.strip()
        retrieved = self.resolvers[resolver_id](requested_uri)
        if not isinstance(retrieved, dict):
            raise ValueError("Evidence resolver must return a structured source record.")
        content = retrieved.get("content")
        canonical_uri = retrieved.get("canonical_uri", requested_uri)
        source_type = retrieved.get("source_type")
        title = retrieved.get("title", "")
        if not isinstance(content, str) or not content.strip():
            raise ValueError("Evidence resolver returned no source content.")
        if not isinstance(canonical_uri, str) or not canonical_uri.strip() or len(canonical_uri) > MAX_URI_CHARS:
            raise ValueError("Evidence resolver returned an invalid canonical URI.")
        if not isinstance(source_type, str) or not source_type.strip() or len(source_type) > 80:
            raise ValueError("Evidence resolver returned an invalid source type.")
        if not isinstance(title, str) or len(title) > MAX_TITLE_CHARS:
            raise ValueError("Evidence resolver returned an invalid source title.")
        snapshot = self.store.capture(
            content,
            source_uri=canonical_uri.strip(),
            source_type=source_type.strip(),
            captured_by=resolver_id,
            operator_authorized=True,
        )
        return {
            **snapshot,
            "requested_uri": requested_uri,
            "title": title.strip(),
            "resolver_id": resolver_id,
            "acquired_at": datetime.now(timezone.utc).isoformat(),
            "source_trust": "unverified",
        }



def public_https_resolver(fetcher: Callable[[str], tuple[str, str]] | None = None) -> Callable[[str], dict[str, Any]]:
    """Adapt Mochi's SSRF-hardened public HTTPS fetcher to the evidence interface.

    The existing ingestion fetcher enforces HTTPS, public-address validation,
    redirect validation, response-size limits, and text-only extraction.
    A custom fetcher is intended for tests or a host-approved equivalent.
    """
    if fetcher is None:
        from .ingestion import fetch_public_page
        fetcher = fetch_public_page
    if not callable(fetcher):
        raise TypeError("Public HTTPS fetcher must be callable.")

    def resolve(source_uri: str) -> dict[str, Any]:
        canonical_uri, content = fetcher(source_uri)
        return {
            "content": content,
            "canonical_uri": canonical_uri,
            "source_type": "public_https",
            "title": "",
        }

    return resolve
