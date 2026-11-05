# File: backend/services/did_service.py
# Purpose: W3C Decentralized Identifiers — did:key method (Ed25519)
# Version: 1.0.0
# Dependencies: base58, cryptography
# Reference: https://w3c-ccg.github.io/did-method-key/

import base58
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey, Ed25519PublicKey,
)
from cryptography.hazmat.primitives import serialization

ED25519_MULTICODEC_PREFIX = bytes([0xED, 0x01])


def generate_ed25519_keypair():
    """Generate (private_raw: bytes, public_raw: bytes) — both 32 bytes."""
    priv = Ed25519PrivateKey.generate()
    pub = priv.public_key()
    priv_raw = priv.private_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PrivateFormat.Raw,
        encryption_algorithm=serialization.NoEncryption(),
    )
    pub_raw = pub.public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )
    return priv_raw, pub_raw


def _multibase_b58btc(data: bytes) -> str:
    return "z" + base58.b58encode(data).decode("ascii")


def _multibase_decode_b58btc(s: str) -> bytes:
    if not s or s[0] != "z":
        raise ValueError("expected_multibase_base58btc")
    return base58.b58decode(s[1:])


def did_key_from_public(pub_raw: bytes) -> str:
    if not isinstance(pub_raw, bytes) or len(pub_raw) != 32:
        raise ValueError("ed25519_public_key_must_be_32_bytes")
    return "did:key:" + _multibase_b58btc(ED25519_MULTICODEC_PREFIX + pub_raw)


def public_from_did_key(did: str) -> bytes:
    if not isinstance(did, str) or not did.startswith("did:key:z"):
        raise ValueError("unsupported_did_method")
    encoded = did[8:]
    decoded = _multibase_decode_b58btc(encoded)
    if len(decoded) != 34:
        raise ValueError("invalid_did_key_length")
    if decoded[:2] != ED25519_MULTICODEC_PREFIX:
        raise ValueError("unsupported_multicodec")
    return decoded[2:]


def verification_method_id(did: str) -> str:
    if not did.startswith("did:key:"):
        raise ValueError("unsupported_did_method")
    fragment = did[8:]
    return did + "#" + fragment


def sign_ed25519(priv_raw: bytes, message: bytes) -> bytes:
    if not isinstance(priv_raw, bytes) or len(priv_raw) != 32:
        raise ValueError("ed25519_private_key_must_be_32_bytes")
    return Ed25519PrivateKey.from_private_bytes(priv_raw).sign(message)


def verify_ed25519(pub_raw: bytes, signature: bytes, message: bytes) -> bool:
    try:
        Ed25519PublicKey.from_public_bytes(pub_raw).verify(signature, message)
        return True
    except Exception:
        return False


def signature_to_multibase(sig: bytes) -> str:
    return _multibase_b58btc(sig)


def signature_from_multibase(s: str) -> bytes:
    return _multibase_decode_b58btc(s)
