# File: backend/services/legal_service.py
# Purpose: Legal layer — terms acceptance + AI liability disclaimer
# Version: 1.0.0
# Dependencies: hashlib, json, logging, audit_ai

import hashlib
import json
import logging
from datetime import datetime, timezone

from backend.services import audit_ai as audit

logger = logging.getLogger(__name__)

# Current versions of each legal document (bump when text changes)
DOCUMENT_VERSIONS = {
    "terms": "1.0.0",
    "privacy": "1.0.0",
    "ai_disclaimer": "1.0.0",
    "escrow_agreement": "1.0.0",
    "data_processing": "1.0.0",
}

ALLOWED_DOC_TYPES = tuple(DOCUMENT_VERSIONS.keys())

# Bilingual legal text (EN + UR summary)
AI_LIABILITY_TEXT_EN = (
    "ORBIT is an AI-assisted trade platform. AI-generated suggestions "
    "(including extracted fields, HS codes, compliance checks, and "
    "recommendations) are provided as guidance only. The user is solely "
    "responsible for verifying all information before submitting documents "
    "to customs, banks, or any regulatory authority. ORBIT is not liable "
    "for any penalty, fine, or loss arising from reliance on AI output "
    "without independent human verification."
)

AI_LIABILITY_TEXT_UR = (
    "ORBIT ایک AI-assisted تجارتی پلیٹ فارم ہے۔ AI کی تجاویز (fields، HS codes، "
    "compliance checks وغیرہ) صرف رہنمائی کے لیے ہیں۔ کسٹم، بینک یا کسی "
    "ریگولیٹری ادارے کو دستاویز جمع کرنے سے پہلے تمام معلومات کی تصدیق کرنا "
    "صارف کی ذمہ داری ہے۔ AI کی تجاویز پر بغیر انسانی تصدیق کے بھروسا کرنے سے "
    "ہونے والے نقصان یا جرمانے کی ذمہ داری ORBIT پر نہیں ہے۔"
)

PAKISTAN_CUSTOMS_NOTICE = (
    "Under Pakistan Customs Act 1969 (Sections 32, 32A), submitting false "
    "or misleading statements to customs is a criminal offense. ORBIT "
    "strongly recommends independent verification of all trade documents "
    "with a licensed customs agent before submission."
)


def _utc_iso():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _hash_acceptance(user_id, document_type, version, accepted_at):
    payload = {
        "user_id": str(user_id),
        "document_type": document_type,
        "version": version,
        "accepted_at": accepted_at,
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def build_acceptance_row(user_id, document_type, ip_address=None,
                         user_agent=None):
    """Build a legal_acceptances row dict."""
    if not user_id:
        raise ValueError("missing_user_id")
    if document_type not in ALLOWED_DOC_TYPES:
        raise ValueError("invalid_document_type: " + str(document_type))

    version = DOCUMENT_VERSIONS[document_type]
    accepted_at = _utc_iso()
    accepted_hash = _hash_acceptance(user_id, document_type, version, accepted_at)

    return {
        "user_id": user_id,
        "document_type": document_type,
        "version": version,
        "accepted_at": accepted_at,
        "ip_address": ip_address,
        "user_agent": (user_agent or "")[:500],
        "accepted_hash": accepted_hash,
    }


def ai_liability_payload():
    """Return the AI liability text payload (for API responses)."""
    return {
        "en": AI_LIABILITY_TEXT_EN,
        "ur": AI_LIABILITY_TEXT_UR,
        "pakistan_customs_notice": PAKISTAN_CUSTOMS_NOTICE,
        "version": DOCUMENT_VERSIONS["ai_disclaimer"],
    }


def get_version(document_type):
    if document_type not in ALLOWED_DOC_TYPES:
        raise ValueError("invalid_document_type")
    return DOCUMENT_VERSIONS[document_type]


def _get_client():
    try:
        from backend.db.supabase_client import get_supabase as get_supabase_client
        return get_supabase_client()
    except Exception as exc:
        logger.warning("supabase client unavailable: %s", exc)
        return None


def record_acceptance(user_id, document_type, ip_address=None,
                      user_agent=None, client=None):
    """Insert legal acceptance row. Returns { ok, row_id, row, error? }."""
    try:
        row = build_acceptance_row(user_id, document_type, ip_address,
                                    user_agent)
    except ValueError as exc:
        return {"ok": False, "error": str(exc)}

    if client is None:
        client = _get_client()
    if client is None:
        return {"ok": False, "error": "supabase_not_configured"}

    try:
        res = client.table("legal_acceptances").insert(row).execute()
    except Exception as exc:
        logger.exception("record_acceptance insert failed")
        return {"ok": False, "error": "insert_failed", "message": str(exc)}

    data = getattr(res, "data", None)
    row_id = None
    if isinstance(data, list) and data:
        row_id = data[0].get("id")
    return {"ok": True, "row_id": row_id, "row": row}


def get_user_acceptances(user_id, client=None):
    """Return all legal_acceptances for a user (latest per doc type)."""
    if not user_id:
        raise ValueError("missing_user_id")
    if client is None:
        client = _get_client()
    if client is None:
        return []
    try:
        res = (client.table("legal_acceptances")
               .select("*")
               .eq("user_id", user_id)
               .order("accepted_at", desc=True)
               .execute())
    except Exception as exc:
        logger.warning("get_user_acceptances failed: %s", exc)
        return []
    return getattr(res, "data", None) or []


def user_has_accepted_all(user_id, client=None):
    """Check if user has accepted all required documents (latest version)."""
    rows = get_user_acceptances(user_id, client=client)
    accepted = {}
    for r in rows:
        dt = r.get("document_type")
        ver = r.get("version")
        if dt and dt not in accepted:
            accepted[dt] = ver
    missing = []
    for dt, required_ver in DOCUMENT_VERSIONS.items():
        if accepted.get(dt) != required_ver:
            missing.append(dt)
    return {"ok": len(missing) == 0, "missing": missing,
            "accepted": accepted}
