# File: backend/services/pii_encryption.py
# Purpose: Field-level PII encryption (AES-256-GCM, key from env)
# Version: 1.0.0
# Dependencies: cryptography, base64, os, logging

import os
import base64
import logging
import hashlib

logger = logging.getLogger(__name__)

# FIPS 197 — AES-256-GCM with 12-byte nonce, 16-byte tag
NONCE_SIZE = 12
TAG_SIZE = 16
KEY_SIZE = 32  # 256-bit

# Which user fields to encrypt (PII / financial)
ENCRYPTED_USER_FIELDS = [
    "phone",
    "bank_account_number",
    "bank_iban",
    "bank_account_holder",
    "tax_id",
    "national_id",
]

# Prefix to mark encrypted values (distinguishable from plaintext)
ENC_PREFIX = "enc:v1:"

_KEY_CACHE = None


def _derive_key():
    """Derive AES-256 key from PII_ENCRYPTION_KEY env var (SHA-256)."""
    global _KEY_CACHE
    if _KEY_CACHE is not None:
        return _KEY_CACHE
    raw = os.getenv("PII_ENCRYPTION_KEY", "").strip()
    if not raw:
        raise RuntimeError("PII_ENCRYPTION_KEY not set in environment")
    # SHA-256 → exactly 32 bytes
    _KEY_CACHE = hashlib.sha256(raw.encode("utf-8")).digest()
    return _KEY_CACHE


def reset_key_cache():
    global _KEY_CACHE
    _KEY_CACHE = None


def is_encrypted(value):
    if not isinstance(value, str):
        return False
    return value.startswith(ENC_PREFIX)


def encrypt_pii(plaintext):
    """
    Encrypt a single string with AES-256-GCM.
    Returns 'enc:v1:<base64(nonce + ciphertext + tag)>'.
    Idempotent: if already encrypted, returns as-is.
    """
    if plaintext is None:
        return None
    if not isinstance(plaintext, str):
        plaintext = str(plaintext)
    if plaintext == "":
        return ""
    if is_encrypted(plaintext):
        return plaintext

    try:
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    except ImportError as exc:
        logger.error("cryptography not installed: %s", exc)
        raise RuntimeError("cryptography_required")

    key = _derive_key()
    aes = AESGCM(key)
    nonce = os.urandom(NONCE_SIZE)
    ct = aes.encrypt(nonce, plaintext.encode("utf-8"), None)
    # ct already includes tag
    packed = nonce + ct
    return ENC_PREFIX + base64.b64encode(packed).decode("ascii")


def decrypt_pii(ciphertext):
    """
    Decrypt 'enc:v1:<b64>'.
    Returns plaintext or None if not encrypted/invalid.
    """
    if not ciphertext or not isinstance(ciphertext, str):
        return ciphertext
    if not is_encrypted(ciphertext):
        return ciphertext  # already plaintext

    try:
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    except ImportError:
        raise RuntimeError("cryptography_required")

    raw = ciphertext[len(ENC_PREFIX):]
    try:
        packed = base64.b64decode(raw)
    except Exception as exc:
        logger.warning("bad base64: %s", exc)
        return None

    if len(packed) < NONCE_SIZE + TAG_SIZE:
        logger.warning("packed too short")
        return None

    nonce = packed[:NONCE_SIZE]
    ct = packed[NONCE_SIZE:]

    try:
        aes = AESGCM(_derive_key())
        pt = aes.decrypt(nonce, ct, None)
        return pt.decode("utf-8")
    except Exception as exc:
        logger.warning("decrypt failed: %s", exc)
        return None


def encrypt_user_fields(user_dict):
    """Encrypt sensitive fields in a user record dict (returns copy)."""
    if not isinstance(user_dict, dict):
        return user_dict
    out = dict(user_dict)
    for field in ENCRYPTED_USER_FIELDS:
        v = out.get(field)
        if v is not None and v != "":
            out[field] = encrypt_pii(str(v))
    return out


def decrypt_user_fields(user_dict):
    """Decrypt sensitive fields in a user record dict (returns copy)."""
    if not isinstance(user_dict, dict):
        return user_dict
    out = dict(user_dict)
    for field in ENCRYPTED_USER_FIELDS:
        v = out.get(field)
        if v is not None and v != "":
            out[field] = decrypt_pii(str(v))
    return out


def mask_pii(value, visible=4):
    """Mask a PII value for display: '1234567890' -> '••••••7890'."""
    if not value:
        return None
    s = str(value)
    if len(s) <= visible:
        return "•" * len(s)
    return "•" * (len(s) - visible) + s[-visible:]


def mask_user_fields(user_dict):
    """Return user dict with PII masked (decrypt first, then mask)."""
    if not isinstance(user_dict, dict):
        return user_dict
    out = decrypt_user_fields(user_dict)
    for field in ENCRYPTED_USER_FIELDS:
        if field in out and out[field]:
            out[field] = mask_pii(out[field], visible=4)
    return out


def encryption_summary():
    key_set = bool(os.getenv("PII_ENCRYPTION_KEY", "").strip())
    return {
        "algorithm": "AES-256-GCM (FIPS 197)",
        "key_derivation": "SHA-256 of PII_ENCRYPTION_KEY",
        "nonce_size": NONCE_SIZE,
        "tag_size": TAG_SIZE,
        "encrypted_fields": ENCRYPTED_USER_FIELDS,
        "key_configured": key_set,
        "prefix": ENC_PREFIX,
    }