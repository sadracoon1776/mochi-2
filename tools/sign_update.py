"""Owner-operated release signing. Never give the private key to MOCHI clients."""
from __future__ import annotations

import argparse
import getpass
import hashlib
import os
import sys
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "MOCHI 2.0"))
from update import MAX_ARCHIVE_BYTES, signing_message


def create_file(path: Path, data: bytes, mode: int = 0o600) -> None:
    """Refuse to overwrite existing keys or release signatures."""
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode)
    with os.fdopen(descriptor, "wb") as stream:
        stream.write(data)


def generate(private_path: Path, public_path: Path) -> None:
    if private_path.resolve().is_relative_to(ROOT):
        raise ValueError("Store the private key outside the repository.")
    if private_path.resolve() == public_path.resolve() or private_path.exists() or public_path.exists():
        raise ValueError("Choose separate, new paths for the private and public keys.")
    password = getpass.getpass("New signing-key passphrase: ")
    if not password or password != getpass.getpass("Confirm signing-key passphrase: "):
        raise ValueError("Passphrases must be nonempty and match.")
    key = Ed25519PrivateKey.generate()
    private_bytes = key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
        serialization.BestAvailableEncryption(password.encode("utf-8")),
    )
    public_bytes = key.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    create_file(private_path, private_bytes)
    create_file(public_path, public_bytes, 0o644)
    print("Public key SHA-256 (PEM bytes):", hashlib.sha256(public_bytes).hexdigest())
    print("Keep the encrypted private key and its passphrase separate and backed up.")


def sign(private_path: Path, archive: Path) -> Path:
    if private_path.resolve().is_relative_to(ROOT):
        raise ValueError("Store the private key outside the repository.")
    if archive.name != "mochi-update.zip":
        raise ValueError("The release asset must be named mochi-update.zip.")
    output = archive.with_suffix(".zip.sig")
    if output.exists():
        raise ValueError("The output signature already exists.")
    with archive.open("rb") as stream:
        data = stream.read(MAX_ARCHIVE_BYTES + 1)
    message = signing_message(data)
    password = getpass.getpass("Signing-key passphrase: ").encode("utf-8")
    key = serialization.load_pem_private_key(private_path.read_bytes(), password=password)
    if not isinstance(key, Ed25519PrivateKey):
        raise ValueError("The signing key must be Ed25519.")
    signature = key.sign(message)
    key.public_key().verify(signature, message)
    create_file(output, signature, 0o644)
    return output


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    keygen = commands.add_parser("keygen")
    keygen.add_argument("private_key", type=Path)
    keygen.add_argument("public_key", type=Path)
    signer = commands.add_parser("sign")
    signer.add_argument("private_key", type=Path)
    signer.add_argument("archive", type=Path)
    args = parser.parse_args()
    try:
        if args.command == "keygen":
            generate(args.private_key, args.public_key)
        else:
            print("Signed release asset:", sign(args.private_key, args.archive))
    except (OSError, ValueError, TypeError) as error:
        print(f"Signing failed: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
