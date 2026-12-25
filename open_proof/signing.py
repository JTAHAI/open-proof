"""Optional ed25519 signing of the canonical payload hash.

The schema has no field for a public key. A copy is written beside the bundle
as ``<bundle>.pub`` for convenience, but validators never trust it: anyone who
can edit a bundle can replace that file too. Obtain signer keys out of band and
pass them to ``open-proof validate --trusted-keys``. A signature proves the bundle was not edited after signing.
It does not prove the machine that produced it was honest: only independent
reproduction can show that.
"""

from __future__ import annotations

import base64
from pathlib import Path


def _crypto():
    try:
        from cryptography.hazmat.primitives.asymmetric.ed25519 import (
            Ed25519PrivateKey,
            Ed25519PublicKey,
        )
        from cryptography.hazmat.primitives import serialization
    except ImportError as exc:  # pragma: no cover - exercised only without the extra
        raise RuntimeError("ed25519 signing needs the 'signing' extra: pip install open-proof[signing]") from exc
    return Ed25519PrivateKey, Ed25519PublicKey, serialization


def generate_keypair(private_path: Path) -> str:
    """Create a private key file and return the public key as hex."""
    Ed25519PrivateKey, _, serialization = _crypto()
    key = Ed25519PrivateKey.generate()
    private_path.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    return public_key_hex(private_path)


def public_key_hex(private_path: Path) -> str:
    _, _, serialization = _crypto()
    key = serialization.load_pem_private_key(private_path.read_bytes(), password=None)
    raw = key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    return raw.hex()


def sign_hash(private_path: Path, payload_sha256: str) -> str:
    _, _, serialization = _crypto()
    key = serialization.load_pem_private_key(private_path.read_bytes(), password=None)
    return base64.b64encode(key.sign(payload_sha256.encode("ascii"))).decode("ascii")


def verify_hash(public_hex: str, payload_sha256: str, signature_b64: str) -> bool:
    _, Ed25519PublicKey, _ = _crypto()
    try:
        pub = Ed25519PublicKey.from_public_bytes(bytes.fromhex(public_hex.strip()))
        pub.verify(base64.b64decode(signature_b64), payload_sha256.encode("ascii"))
        return True
    except Exception:
        return False
