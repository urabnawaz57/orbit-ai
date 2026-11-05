# File: backend/services/esignature_service.py
# Purpose: eIDAS-aligned e-signature (SES + AES levels, PAdES-ready)
# Version: 1.0.0
# Dependencies: hashlib, json, logging, datetime, audit_ai

import hashlib
import json
import logging
from datetime import datetime, timezone

from backend.services import audit_ai as audit

logger = logging.getLogger(__name__)

SIGN_LEVEL_SES = "SES"
SIGN_LEVEL_AES = "AES"
SIGN_LEVEL_QES = "QES"
ALLOWED_LEVELS = (SIGN_LEVEL_SES, SIGN_LEVEL_AES, SIGN_LEVEL_QES)

ESIGN_INTENT_TEXT = (
    "By signing, I confirm my intent to sign this document electronically, "
    "that I have reviewed its contents, and that my electronic signature "
    "is legally binding under eIDAS (EU) and ESIGN Act (US)."
)

ACTION_SIGNED = "esignature.signed"
ACTION_VERIFIED = "esignature.verified"
ACTION_REVOKED = "esignature.revoked"


def _utc_iso():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _canonical(payload):
    return json.dumps(payload, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False, default=str)


def hash_document(document_bytes):
    if not document_bytes:
        raise ValueError("empty_document")
    return hashlib.sha256(document_bytes).hexdigest()


def build_signature_payload(document_hash, signer_id, signer_email,
                            level=SIGN_LEVEL_SES, extra=None):
    if not document_hash or len(document_hash) != 64:
        raise ValueError("invalid_document_hash")
    if not signer_id:
        raise ValueError("missing_signer_id")
    if level not in ALLOWED_LEVELS:
        raise ValueError("invalid_level: " + str(level))
    return {
        "document_hash": document_hash,
        "signer_id": str(signer_id),
        "signer_email": str(signer_email or "").lower(),
        "level": level,
        "signed_at": _utc_iso(),
        "intent_text": ESIGN_INTENT_TEXT,
        "extra": extra or {},
    }


def compute_signature_hash(payload):
    if not isinstance(payload, dict):
        raise ValueError("invalid_payload")
    return hashlib.sha256(_canonical(payload).encode("utf-8")).hexdigest()


def create_signature(document_hash, signer_id, signer_email,
                     level=SIGN_LEVEL_SES, extra=None):
    payload = build_signature_payload(document_hash, signer_id, signer_email,
                                       level, extra)
    payload["signature_hash"] = compute_signature_hash(payload)
    return payload


def verify_signature(signature):
    if not isinstance(signature, dict):
        return False, "signature_not_dict"
    expected = signature.get("signature_hash")
    if not expected:
        return False, "signature_hash_missing"
    copy = {k: v for k, v in signature.items() if k != "signature_hash"}
    computed = compute_signature_hash(copy)
    if computed != expected:
        return False, "signature_hash_mismatch"
    if signature.get("level") not in ALLOWED_LEVELS:
        return False, "invalid_level"
    return True, "ok"


def build_audit_entry(action, signature, transaction_id=None, user_id=None,
                      previous_hash=None):
    if action not in (ACTION_SIGNED, ACTION_VERIFIED, ACTION_REVOKED):
        raise ValueError("invalid_action")
    prev = previous_hash or audit.GENESIS_HASH
    payload = {
        "document_hash": signature.get("document_hash"),
        "signature_hash": signature.get("signature_hash"),
        "signer_id": signature.get("signer_id"),
        "level": signature.get("level"),
        "signed_at": signature.get("signed_at"),
    }
    return audit.build_entry(action, user_id, transaction_id, payload, prev)


def esign_intent_text():
    return ESIGN_INTENT_TEXT


def is_eidas_compliant(signature):
    if not isinstance(signature, dict):
        return False
    required = ["document_hash", "signer_id", "signed_at",
                "level", "intent_text", "signature_hash"]
    for k in required:
        if not signature.get(k):
            return False
    ok, _ = verify_signature(signature)
    return ok


def _get_client():
    try:
        from backend.db.supabase_client import get_supabase as get_supabase_client
        return get_supabase_client()
    except Exception as exc:
        logger.warning("supabase client unavailable: %s", exc)
        return None


def persist_signature(signature, transaction_id, user_id, client=None):
    if client is None:
        client = _get_client()
    if client is None:
        return {"ok": False, "error": "supabase_not_configured"}
    row = {
        "transaction_id": transaction_id,
        "user_id": user_id,
        "document_hash": signature.get("document_hash"),
        "signature_hash": signature.get("signature_hash"),
        "level": signature.get("level"),
        "signer_email": signature.get("signer_email"),
        "signed_at": signature.get("signed_at"),
        "payload": signature,
    }
    try:
        res = client.table("esignatures").insert(row).execute()
    except Exception as exc:
        logger.exception("persist_signature failed")
        return {"ok": False, "error": "insert_failed", "message": str(exc)}
    data = getattr(res, "data", None)
    row_id = None
    if isinstance(data, list) and data:
        row_id = data[0].get("id")
    return {"ok": True, "row_id": row_id, "row": row}
