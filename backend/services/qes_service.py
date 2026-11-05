# File: backend/services/qes_service.py
# Purpose: eIDAS QES (Qualified Electronic Signature) — Level 3 envelope
# Version: 1.0.0
# Dependencies: esignature_service, tsa_service, audit_ai
# Reference: eIDAS Regulation 910/2014, Article 26

import logging
from datetime import datetime, timezone

from backend.services.esignature_service import (
    SIGN_LEVEL_QES, SIGN_LEVEL_AES, hash_document,
    create_signature, verify_signature,
)
from backend.services import tsa_service
from backend.services import audit_ai as audit

logger = logging.getLogger(__name__)

ACTION_QES_SIGNED = "qes.signed"
ACTION_QES_VERIFIED = "qes.verified"

EIDAS_ARTICLE_26 = (
    "eIDAS Article 26: A qualified electronic signature shall have the "
    "equivalent legal effect of a handwritten signature. Requirements: "
    "(a) uniquely linked to signatory; (b) capable of identifying signatory; "
    "(c) created using data under signatory's sole control; (d) linked to "
    "data such that any change is detectable."
)


def _utc_iso():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


async def create_qes_signature(document_bytes, signer_id, signer_email=None,
                                extra=None):
    """
    Create QES-level signature:
      1. SHA-256(document)
      2. AES signature (with SHA-256 binding)
      3. RFC 3161 timestamp on signature_hash
      4. QES envelope
    """
    if not document_bytes:
        raise ValueError("empty_document")
    if not signer_id:
        raise ValueError("missing_signer_id")

    doc_hash = hash_document(document_bytes)
    sig = create_signature(doc_hash, signer_id, signer_email,
                            level=SIGN_LEVEL_AES, extra=extra)

    try:
        timestamp = await tsa_service.get_timestamp(sig["signature_hash"])
    except Exception as exc:
        logger.exception("TSA call raised")
        raise ValueError("tsa_call_failed: " + str(exc))

    if not timestamp.get("ok"):
        raise ValueError("timestamp_request_failed")

    return {
        "version": "1.0.0",
        "level": SIGN_LEVEL_QES,
        "document_hash": doc_hash,
        "signature": sig,
        "timestamp": timestamp,
        "created_at": _utc_iso(),
        "eidas_article": EIDAS_ARTICLE_26,
        "note": (
            "QES-ready envelope with RFC 3161 timestamp. Full QES requires "
            "a Qualified Trust Service Provider (QTSP) and Qualified Certificate."
        ),
    }


def verify_qes_signature(envelope):
    """Verify QES envelope: level + signature + timestamp + hash match."""
    errors = []
    if not isinstance(envelope, dict):
        return False, ["envelope_not_dict"]

    if envelope.get("level") != SIGN_LEVEL_QES:
        errors.append("not_qes_level")

    sig = envelope.get("signature")
    if not sig:
        errors.append("missing_signature")
    else:
        ok, err = verify_signature(sig)
        if not ok:
            errors.append("signature_invalid: " + str(err))

    ts = envelope.get("timestamp")
    if not ts:
        errors.append("missing_timestamp")
    else:
        ok, err = tsa_service.verify_timestamp_receipt(ts)
        if not ok:
            errors.append("timestamp_invalid: " + str(err))

    if sig and envelope.get("document_hash") != sig.get("document_hash"):
        errors.append("document_hash_mismatch")

    return len(errors) == 0, errors


def qes_summary(envelope):
    ts = (envelope or {}).get("timestamp") or {}
    return {
        "level": (envelope or {}).get("level"),
        "is_qes": (envelope or {}).get("level") == SIGN_LEVEL_QES,
        "is_qes_ready": (envelope or {}).get("level") == SIGN_LEVEL_QES
                        and ts.get("mode") == "real",
        "timestamp_mode": ts.get("mode"),
        "is_real_timestamp": ts.get("mode") == "real",
        "eidas_article": (envelope or {}).get("eidas_article"),
        "created_at": (envelope or {}).get("created_at"),
    }


def build_audit_entry(action, envelope, user_id=None, transaction_id=None,
                       previous_hash=None):
    if action not in (ACTION_QES_SIGNED, ACTION_QES_VERIFIED):
        raise ValueError("invalid_action")
    prev = previous_hash or audit.GENESIS_HASH
    sig = (envelope or {}).get("signature") or {}
    ts = (envelope or {}).get("timestamp") or {}
    payload = {
        "document_hash": (envelope or {}).get("document_hash"),
        "signature_hash": sig.get("signature_hash"),
        "level": (envelope or {}).get("level"),
        "timestamp_mode": ts.get("mode"),
    }
    return audit.build_entry(action, user_id, transaction_id, payload, prev)
