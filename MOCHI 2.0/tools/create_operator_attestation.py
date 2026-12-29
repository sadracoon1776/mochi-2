"""Create a fresh, narrowly scoped signed attestation for one scheduled wake."""
from __future__ import annotations

import base64
import json
import os
import secrets
import sys
from datetime import datetime, timezone
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mochi.operator_sessions import canonical_operator_attestation


def main() -> int:
    operator_id = os.environ.get("MOCHI_OPERATOR_ID", "").strip()
    encoded_key = os.environ.get("MOCHI_OPERATOR_SIGNING_PRIVATE_KEY", "").strip()
    github_env = os.environ.get("GITHUB_ENV", "").strip()
    if not operator_id or not encoded_key or not github_env:
        raise SystemExit("Signed wake attestation configuration is incomplete.")
    try:
        private_bytes = base64.b64decode(encoded_key, validate=True)
        if len(private_bytes) != 32:
            raise ValueError("wrong private key size")
        private_key = Ed25519PrivateKey.from_private_bytes(private_bytes)
    except (ValueError, base64.binascii.Error):
        raise SystemExit("Operator signing key must be a base64-encoded 32-byte Ed25519 seed.") from None
    permission = os.environ.get("MOCHI_OPERATOR_PERMISSION", "agent.manage").strip()
    payload = {
        "operator_id": operator_id,
        "permission": permission,
        "nonce": secrets.token_urlsafe(24),
        "issued_at": datetime.now(timezone.utc).isoformat(),
    }
    signature = base64.b64encode(
        private_key.sign(canonical_operator_attestation(payload))
    ).decode("ascii")
    attestation = json.dumps(
        {**payload, "signature": signature},
        ensure_ascii=False, sort_keys=True, separators=(",", ":"),
    )
    with Path(github_env).open("a", encoding="utf-8") as handle:
        handle.write("MOCHI_OPERATOR_ATTESTATION_JSON=" + attestation + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
