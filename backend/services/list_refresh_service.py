# File: backend/services/list_refresh_service.py
# Purpose: Daily re-screening against updated sanctions/FATF lists (FATF R.10/R.11)
# Version: 1.0.0
# Dependencies: sanctions_service, high_risk_jurisdictions, audit_ai

import os
import json
import logging
from datetime import datetime, timezone, timedelta

from backend.services import sanctions_service as ss
from backend.services import audit_ai as audit

logger = logging.getLogger(__name__)

REFRESH_INTERVAL_DAYS = int(os.getenv("LIST_REFRESH_INTERVAL_DAYS", "1"))
ALERT_NEW_MATCH = os.getenv("ALERT_NEW_MATCH", "true").lower() in ("1", "true", "yes")
ACTION_REFRESH_STARTED = "sanctions.refresh_started"
ACTION_REFRESH_COMPLETED = "sanctions.refresh_completed"
ACTION_NEW_MATCH = "sanctions.new_match_alert"


def _utc_iso():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _get_client():
    try:
        from backend.db.supabase_client import get_supabase
        return get_supabase()
    except Exception as exc:
        logger.warning("supabase unavailable: %s", exc)
        return None


def _list_recent_users(client, days=30, limit=1000):
    """Get users who were active in the last N days."""
    try:
        cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
        res = (client.table("users")
               .select("id,email,full_name,company_name,country,kyc_status,created_at")
               .gte("created_at", cutoff)
               .limit(limit)
               .execute())
        return getattr(res, "data", []) or []
    except Exception as exc:
        logger.warning("recent users query failed: %s", exc)
        return []


def _record_match(client, user_id, party_name, match_result, source):
    """Record a new sanctions match for admin review."""
    if not user_id:
        return None
    try:
        row = {
            "user_id": user_id,
            "party_type": source,
            "party_name": party_name,
            "match_score": match_result.get("score"),
            "matched_entity": {
                "matched": match_result.get("matched"),
                "database": match_result.get("database"),
                "source": match_result.get("source"),
            },
            "status": "MATCH",
        }
        res = client.table("sanctions_results").insert(row).execute()
        data = getattr(res, "data", None) or []
        return data[0] if data else None
    except Exception as exc:
        logger.warning("record_match failed: %s", exc)
        return None


async def refresh_all_users(client=None, max_users=500):
    """
    Re-screen all recently active users against current sanctions lists.
    Returns { ok, run_id, users_checked, new_matches, errors, duration_ms, started_at }
    """
    if client is None:
        client = _get_client()
    if client is None:
        return {"ok": False, "error": "supabase_not_configured"}

    started_at = _utc_iso()
    import time
    t0 = time.perf_counter()

    run_id = "refresh-" + datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")

    start_entry = audit.build_entry(
        ACTION_REFRESH_STARTED, None, None,
        {"run_id": run_id, "max_users": max_users},
    )

    users = _list_recent_users(client, days=REFRESH_INTERVAL_DAYS * 30,
                               limit=max_users)

    users_checked = 0
    new_matches = []
    errors = []

    for u in users:
        if not isinstance(u, dict):
            continue
        users_checked += 1
        name_fields = [
            ("buyer", u.get("full_name")),
            ("seller", u.get("company_name")),
        ]
        for role, party_name in name_fields:
            if not party_name:
                continue
            try:
                r = await ss.screen_name_async(party_name)
                if r.get("status") == "MATCH":
                    row = _record_match(client, u.get("id"), party_name, r, role)
                    new_matches.append({
                        "user_id": u.get("id"),
                        "email": u.get("email"),
                        "party_name": party_name,
                        "role": role,
                        "score": r.get("score"),
                        "matched": r.get("matched"),
                        "database": r.get("database"),
                        "row_id": (row or {}).get("id"),
                    })
            except Exception as exc:
                errors.append({"user_id": u.get("id"), "name": party_name,
                               "error": str(exc)[:150]})

    duration_ms = round((time.perf_counter() - t0) * 1000, 2)

    complete_entry = audit.build_entry(
        ACTION_REFRESH_COMPLETED, None, None,
        {
            "run_id": run_id,
            "users_checked": users_checked,
            "new_matches": len(new_matches),
            "errors": len(errors),
            "duration_ms": duration_ms,
        },
        start_entry["hash"],
    )

    return {
        "ok": True,
        "run_id": run_id,
        "started_at": started_at,
        "duration_ms": duration_ms,
        "users_checked": users_checked,
        "new_matches": new_matches,
        "new_match_count": len(new_matches),
        "errors": errors[:50],
        "error_count": len(errors),
        "audit_chain": [start_entry, complete_entry],
        "list_snapshot": {
            "vett_available": ss.vett_available(),
            "builtin_count": len(ss.BUILTIN_SANCTIONS),
        },
    }


def last_refresh_summary(client=None):
    """Get the last refresh run from audit chain."""
    if client is None:
        client = _get_client()
    if client is None:
        return {"ok": False, "error": "supabase_not_configured"}
    try:
        res = (client.table("ai_audit_log")
               .select("action,payload,created_at,hash")
               .eq("action", ACTION_REFRESH_COMPLETED)
               .order("created_at", desc=True)
               .limit(1)
               .execute())
        data = getattr(res, "data", None) or []
        if data:
            return {"ok": True, "last_refresh": data[0]}
        return {"ok": True, "last_refresh": None}
    except Exception as exc:
        logger.warning("last_refresh lookup failed: %s", exc)
        return {"ok": False, "error": str(exc)[:200]}


def refresh_summary():
    return {
        "interval_days": REFRESH_INTERVAL_DAYS,
        "alert_new_match": ALERT_NEW_MATCH,
        "reference": "FATF Recommendation 10 (CDD) + Recommendation 11 (record-keeping)",
        "sanctions_lists": [
            "OFAC SDN", "OFAC SSI", "EU Consolidated", "UK OFSI",
            "UN Consolidated", "Canada SEMA", "Australia DFAT",
            "US CSL (BIS/DOS/OFAC)",
        ],
        "pep_lists": [
            "vett-sdk PEP dataset",
            "Politically Exposed Persons (offline heuristic)",
        ],
    }