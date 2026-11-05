# File: backend/services/backup_service.py
# Purpose: Backup metadata + integrity verification
# Version: 1.0.0

import os
import io
import json
import hashlib
import logging
import zipfile
from datetime import datetime, timezone

logger = logging.getLogger(__name__)

BACKUP_TABLES = [
    "users", "transactions", "escrows", "contracts", "audit",
    "document_uploads", "document_analysis", "compliance_checks",
    "compliance_results", "sanctions_results", "aml_patterns",
    "dual_use_matches", "ai_audit_log", "legal_acceptances",
    "esignatures", "ots_anchors", "invoices", "security_log",
    "login_attempts", "trust_score_events", "ubo_records",
]

RETENTION_DAYS = int(os.getenv("BACKUP_RETENTION_DAYS", "90"))
BACKUP_BUCKET = os.getenv("BACKUP_BUCKET", "orbit-backups")


def _utc_iso():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _get_client():
    try:
        from backend.db.supabase_client import get_supabase
        return get_supabase()
    except Exception as exc:
        logger.warning("supabase unavailable: %s", exc)
        return None


def compute_sha256(data):
    if isinstance(data, str):
        data = data.encode("utf-8")
    return hashlib.sha256(data).hexdigest()


def _safe_select_all(client, table, limit=100000):
    try:
        res = client.table(table).select("*").limit(limit).execute()
        return getattr(res, "data", []) or []
    except Exception as exc:
        logger.warning("backup select %s failed: %s", table, exc)
        return []


def create_backup(client=None, tables=None):
    if client is None:
        client = _get_client()
    if client is None:
        return {"ok": False, "error": "supabase_not_configured"}

    scope = tables or BACKUP_TABLES
    data = {}
    for t in scope:
        rows = _safe_select_all(client, t)
        data[t] = rows

    meta = {
        "created_at": _utc_iso(),
        "tables": list(data.keys()),
        "row_counts": {t: len(rows) for t, rows in data.items()},
        "total_rows": sum(len(r) for r in data.values()),
        "retention_days": RETENTION_DAYS,
        "backup_version": "1.0.0",
    }

    payload = {"meta": meta, "data": data}
    json_bytes = json.dumps(payload, indent=2, default=str).encode("utf-8")
    sha = compute_sha256(json_bytes)

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("orbit_backup.json", json_bytes)
        z.writestr("MANIFEST.txt",
                   "ORBIT Trust Core - Backup\n"
                   "Created: " + meta["created_at"] + "\n"
                   "SHA-256: " + sha + "\n"
                   "Total rows: " + str(meta["total_rows"]) + "\n")
    archive = buf.getvalue()

    return {
        "ok": True,
        "archive_bytes": archive,
        "archive_sha256": compute_sha256(archive),
        "json_sha256": sha,
        "size_bytes": len(archive),
        "meta": meta,
    }


def verify_backup(archive_bytes):
    if not archive_bytes:
        return {"ok": False, "error": "empty_archive"}
    try:
        buf = io.BytesIO(archive_bytes)
        with zipfile.ZipFile(buf, "r") as z:
            names = z.namelist()
            if "orbit_backup.json" not in names:
                return {"ok": False, "error": "missing_backup_json"}
            manifest = z.read("MANIFEST.txt").decode("utf-8") if "MANIFEST.txt" in names else ""
            json_bytes = z.read("orbit_backup.json")
        sha = compute_sha256(json_bytes)
        import re
        m = re.search(r"SHA-256: ([0-9a-f]{64})", manifest)
        manifest_sha = m.group(1) if m else None
        hash_ok = (manifest_sha == sha) if manifest_sha else False
        parsed = json.loads(json_bytes.decode("utf-8"))
        meta = parsed.get("meta", {})
        return {
            "ok": hash_ok,
            "json_sha256": sha,
            "manifest_sha256": manifest_sha,
            "hash_match": hash_ok,
            "meta": meta,
            "tables_count": len(meta.get("tables", [])),
            "total_rows": meta.get("total_rows", 0),
        }
    except Exception as exc:
        return {"ok": False, "error": str(exc)[:200]}


def list_backups(client=None):
    if client is None:
        client = _get_client()
    if client is None:
        return {"ok": False, "error": "supabase_not_configured"}
    try:
        files = client.storage.from_(BACKUP_BUCKET).list()
        return {"ok": True, "bucket": BACKUP_BUCKET, "files": files or []}
    except Exception as exc:
        return {"ok": False, "error": str(exc)[:200], "bucket": BACKUP_BUCKET}


def backup_summary():
    return {
        "tables_in_scope": len(BACKUP_TABLES),
        "tables": BACKUP_TABLES,
        "retention_days": RETENTION_DAYS,
        "bucket": BACKUP_BUCKET,
        "recommended_schedule": "Daily at 02:00 UTC (Render cron)",
        "verification": "SHA-256 of JSON payload + manifest comparison",
    }