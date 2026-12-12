import os
import logging
from datetime import datetime, timezone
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
        r = _sb().table("users").select("plan,scans_used,scans_limit,subscription_end_date").eq("id", user_id).limit(1).execute()
        row = (r.data or [{}])[0]
        used = int(row.get("scans_used") or 0)
        limit = int(row.get("scans_limit") or FREE_LIFETIME_SCANS)
        plan = row.get("plan") or "free"
        end_raw = row.get("subscription_end_date")
        expired = False
        if plan != "free" and end_raw:
            try:
                end_dt = datetime.fromisoformat(str(end_raw).replace("Z", "+00:00"))
                if end_dt.tzinfo is None:
                    end_dt = end_dt.replace(tzinfo=timezone.utc)
                expired = end_dt <= datetime.now(timezone.utc)
            except Exception:
                expired = False
        if expired:
            return {"plan": plan, "scans_used": used, "scans_limit": limit,
                    "remaining": 0, "expired": True,
                    "subscription_end_date": str(end_raw)}
        return {"plan": plan, "scans_used": used, "scans_limit": limit,
                "remaining": max(limit - used, 0), "expired": False,
                "subscription_end_date": str(end_raw) if end_raw else None}
    except Exception as e:
        logger.error(f"usage read failed: {e}")
        return {"plan": "free", "scans_used": 0, "scans_limit": FREE_LIFETIME_SCANS,
                "remaining": 0, "expired": False, "subscription_end_date": None,
                "error": True}

def consume_scan(user_id: str, analysis_id: str) -> dict:
    r = _sb().rpc("consume_scan", {"p_user_id": user_id, "p_analysis_id": analysis_id}).execute()
    return r.data or {}