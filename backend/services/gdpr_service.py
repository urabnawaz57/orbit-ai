# File: backend/services/gdpr_service.py
# Purpose: GDPR / PECA data rights (export, delete, portability)
# Version: 1.0.0

import io
import json
import base64
import logging
import zipfile
from datetime import datetime, timezone

logger = logging.getLogger(__name__)

USER_DATA_TABLES = [
    ("users", "id"),
    ("document_uploads", "user_id"),
    ("document_analysis", "user_id"),
    ("compliance_checks", "checked_by"),
    ("compliance_results", "checked_by"),
    ("legal_acceptances", "user_id"),
    ("esignatures", "user_id"),
    ("ots_anchors", "user_id"),
    ("invoices", "user_id"),
    ("security_log", "user_id"),
    ("login_attempts", "user_id"),
    ("trust_score_events", "user_id"),
]

RETAINED_TABLES = {
    "invoices": "Pakistan Customs Act 1969 - 7 year retention",
    "ai_audit_log": "UNCITRAL MLETR - immutable audit chain",
    "audit": "SafePay audit trail - 7 year retention",
}

MASK_FIELDS = {
    "email": "deleted-{uid}@removed.local",
    "full_name": "[DELETED]",
    "company_name": None,
    "phone": None,
    "bank_name": None,
    "bank_account_holder": None,
    "bank_account_number": None,
    "bank_iban": None,
}


def _utc_iso():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _get_client():
    try:
        from backend.db.supabase_client import get_supabase
        return get_supabase()
    except Exception as exc:
        logger.warning("supabase unavailable: %s", exc)
        return None


def _safe_select(client, table, column, uid, limit=10000):
    try:
        res = client.table(table).select("*").eq(column, uid).limit(limit).execute()
        return getattr(res, "data", []) or []
    except Exception as exc:
        logger.warning("select %s failed: %s", table, exc)
        return []


def export_user_data(user_id, client=None):
    if not user_id:
        raise ValueError("missing_user_id")
    if client is None:
        client = _get_client()
    if client is None:
        return {"ok": False, "error": "supabase_not_configured"}

    tables_data = {}
    for table, col in USER_DATA_TABLES:
        rows = _safe_select(client, table, col, user_id)
        if rows:
            tables_data[table] = rows

    meta = {
        "user_id": user_id,
        "exported_at": _utc_iso(),
        "regulation": "GDPR Art 15 (Access) + Art 20 (Portability)",
        "retention_notice": RETAINED_TABLES,
        "tables_exported": list(tables_data.keys()),
    }

    payload = {"meta": meta, "data": tables_data}
    json_bytes = json.dumps(payload, indent=2, default=str).encode("utf-8")

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("orbit_data_export.json", json_bytes)
        z.writestr("README.txt",
                   "ORBIT Trust Core - GDPR Data Export\n"
                   "User: " + str(user_id) + "\n"
                   "Exported: " + meta["exported_at"] + "\n"
                   "Regulation: GDPR Art 15 + Art 20\n")
    archive_bytes = buf.getvalue()

    return {
        "ok": True,
        "user_id": user_id,
        "archive_b64": base64.b64encode(archive_bytes).decode("ascii"),
        "filename": "orbit_data_export_" + str(user_id)[:8] + ".zip",
        "size_bytes": len(archive_bytes),
        "tables_count": len(tables_data),
        "meta": meta,
    }


def delete_user_data(user_id, client=None, confirm=False):
    if not user_id:
        raise ValueError("missing_user_id")
    if not confirm:
        raise ValueError("confirm_flag_required")
    if client is None:
        client = _get_client()
    if client is None:
        return {"ok": False, "error": "supabase_not_configured"}

    try:
        row = dict(MASK_FIELDS)
        for k, v in list(row.items()):
            if isinstance(v, str) and "{uid}" in v:
                row[k] = v.replace("{uid}", str(user_id)[:8])
        row["is_blocked"] = True
        row["blocked_reason"] = "GDPR Article 17 - user data erased"
        row["blocked_at"] = _utc_iso()
        client.table("users").update(row).eq("id", user_id).execute()
        logger.info("gdpr: anonymized user %s", user_id)
    except Exception as exc:
        logger.exception("anonymize failed")
        return {"ok": False, "error": "anonymize_failed", "message": str(exc)}

    deleted_counts = {}
    delete_tables = [
        ("document_uploads", "user_id"),
        ("document_analysis", "user_id"),
        ("legal_acceptances", "user_id"),
        ("esignatures", "user_id"),
        ("ots_anchors", "user_id"),
        ("security_log", "user_id"),
        ("login_attempts", "user_id"),
    ]
    for table, col in delete_tables:
        try:
            res = client.table(table).delete().eq(col, user_id).execute()
            deleted_counts[table] = len(getattr(res, "data", []) or [])
        except Exception as exc:
            logger.warning("delete %s failed: %s", table, exc)
            deleted_counts[table] = -1

    return {
        "ok": True,
        "user_id": user_id,
        "deleted_counts": deleted_counts,
        "retained_for_legal": RETAINED_TABLES,
        "anonymized_at": _utc_iso(),
        "note": "Invoices, audit chain retained per Pakistan Customs Act + FATF.",
    }


def gdpr_summary():
    return {
        "articles_supported": {
            "Art 15": "Right of access - /api/gdpr/export",
            "Art 17": "Right to erasure - /api/gdpr/delete",
            "Art 20": "Right to portability - ZIP archive",
        },
        "user_tables": [t[0] for t in USER_DATA_TABLES],
        "retained_for_legal": RETAINED_TABLES,
        "framework": "GDPR (EU) + PECA 2016 (Pakistan)",
    }