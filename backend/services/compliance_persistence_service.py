# File: backend/services/compliance_persistence_service.py
# Purpose: Save/load compliance_results (Supabase) with audit chain
# Version: 1.0.0
# Dependencies: logging, audit_ai, db.supabase_client

import logging
from typing import Any, Dict, Optional

from backend.services import audit_ai as audit

logger = logging.getLogger(__name__)

STATUS_FIELDS = {
    "sanctions_status": ("sanctions", "overall"),
    "country_status": ("country", "overall"),
    "dual_use_status": ("dual_use", "overall"),
    "aml_status": ("aml", "overall"),
    "pep_status": ("pep", "overall"),
    "adverse_media_status": ("adverse_media", "overall"),
    "export_control_status": ("export_control", "status"),
}


def _extract_status(checks: Dict[str, Any], check_name: str, key: str) -> str:
    if not isinstance(checks, dict):
        return "REVIEW"
    entry = checks.get(check_name)
    if not isinstance(entry, dict):
        return "REVIEW"
    val = entry.get(key)
    if val in ("CLEAR", "MATCH", "REVIEW", "BLOCKED", "FLAGGED"):
        return val
    return "REVIEW"


def build_row(transaction_id, compliance_result, ai_docs_analysis_id=None,
              checked_by=None):
    """Map compliance_engine output -> compliance_results row dict."""
    if not transaction_id:
        raise ValueError("missing_transaction_id")
    if not isinstance(compliance_result, dict):
        raise ValueError("invalid_compliance_result")
    checks = compliance_result.get("checks", {})
    row = {
        "transaction_id": transaction_id,
        "ai_docs_analysis_id": ai_docs_analysis_id,
        "overall_status": compliance_result.get("overall", "REVIEW"),
        "confidence": float(compliance_result.get("confidence", 0.0)),
        "audit_hash": compliance_result.get("latest_hash", ""),
        "previous_hash": None,
        "checked_by": checked_by,
    }
    for col, (check_name, key) in STATUS_FIELDS.items():
        row[col] = _extract_status(checks, check_name, key)
    # Sanity check overall/audit_hash
    if not row["audit_hash"]:
        raise ValueError("missing_audit_hash")
    return row


def _get_client():
    try:
        from backend.db.supabase_client import get_supabase as get_supabase_client
        return get_supabase_client()
    except Exception as exc:
        logger.warning("supabase client unavailable: %s", exc)
        return None


def save_compliance_result(transaction_id, compliance_result,
                           ai_docs_analysis_id=None, checked_by=None,
                           client=None):
    """Insert a compliance_results row. Returns dict with ok + row_id."""
    row = build_row(transaction_id, compliance_result,
                    ai_docs_analysis_id, checked_by)
    if client is None:
        client = _get_client()
    if client is None:
        return {"ok": False, "error": "supabase_not_configured"}
    try:
        res = client.table("compliance_results").insert(row).execute()
    except Exception as exc:
        logger.exception("save_compliance_result failed")
        return {"ok": False, "error": "insert_failed", "message": str(exc)}
    data = getattr(res, "data", None)
    row_id = None
    if isinstance(data, list) and data:
        row_id = data[0].get("id")
    elif isinstance(data, dict):
        row_id = data.get("id")
    return {"ok": True, "row_id": row_id, "row": row}


def get_latest_compliance_result(transaction_id, client=None):
    """Fetch most recent compliance_results row for a transaction."""
    if not transaction_id:
        raise ValueError("missing_transaction_id")
    if client is None:
        client = _get_client()
    if client is None:
        return None
    try:
        res = (client.table("compliance_results")
               .select("*")
               .eq("transaction_id", transaction_id)
               .order("created_at", desc=True)
               .limit(1)
               .execute())
    except Exception as exc:
        logger.exception("get_latest_compliance_result failed")
        return None
    data = getattr(res, "data", None) or []
    if isinstance(data, list) and data:
        return data[0]
    return None
