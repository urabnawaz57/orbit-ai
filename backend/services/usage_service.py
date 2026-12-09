import os
import logging
from supabase import create_client

logger = logging.getLogger(__name__)
FREE_LIFETIME_SCANS = 50
_client = None

def _sb():
    global _client
    if _client is None:
        _client = create_client(os.getenv("SUPABASE_URL"), os.getenv("SUPABASE_SERVICE_ROLE_KEY"))
    return _client

def get_usage(user_id: str) -> dict:
    try:
        r = _sb().table("users").select("plan,scans_used,scans_limit").eq("id", user_id).limit(1).execute()
        row = (r.data or [{}])[0]
        used = int(row.get("scans_used") or 0)
        limit = int(row.get("scans_limit") or FREE_LIFETIME_SCANS)
        return {"plan": row.get("plan") or "free", "scans_used": used,
                "scans_limit": limit, "remaining": max(limit - used, 0)}
    except Exception as e:
        logger.error(f"usage read failed: {e}")
        return {"plan": "free", "scans_used": 0, "scans_limit": FREE_LIFETIME_SCANS,
                "remaining": FREE_LIFETIME_SCANS, "error": True}

def consume_scan(user_id: str, analysis_id: str) -> dict:
    r = _sb().rpc("consume_scan", {"p_user_id": user_id, "p_analysis_id": analysis_id}).execute()
    return r.data or {}