# File: backend/services/trust_score_service.py
# Purpose: Trust score engine — apply deltas, log events, auto-block
# Version: 1.0.0
# Dependencies: supabase, backend.config, backend.services.security_utils

import logging
from datetime import datetime, timezone
from typing import Any

from supabase import Client

from backend.services.escrow_helpers import log_event

logger = logging.getLogger(__name__)

# Trust score levels → display labels
TRUST_LEVELS = [
    (0, 30, "high_risk", "High risk — transactions blocked"),
    (31, 50, "new", "New user — limited transactions"),
    (51, 70, "trusted", "Trusted — normal transactions"),
    (71, 90, "verified", "Verified — higher limits"),
    (91, 100, "premium", "Premium — no limits"),
]

BLOCK_THRESHOLD_DEFAULT = 30


def get_level(score: int) -> dict[str, Any]:
    for lo, hi, key, label in TRUST_LEVELS:
        if lo <= score <= hi:
            return {"key": key, "label": label, "min": lo, "max": hi}
    return {"key": "unknown", "label": "Unknown", "min": 0, "max": 100}


def _fetch_config_int(supabase: Client, key: str, default: int) -> int:
    try:
        r = supabase.table("platform_config").select("value_json").eq("key", key).limit(1).execute()
        rows = getattr(r, "data", None) or []
        if not rows:
            return default
        v = rows[0].get("value_json") or {}
        val = v.get("value")
        return int(val) if isinstance(val, (int, float)) else default
    except Exception:
        return default


def _fetch_user(supabase: Client, user_id: str) -> dict[str, Any] | None:
    try:
        r = supabase.table("users").select("id,trust_score,is_blocked").eq("id", user_id).limit(1).execute()
        rows = getattr(r, "data", None) or []
        return rows[0] if rows else None
    except Exception:
        return None


async def apply_trust_delta(
    supabase: Client,
    user_id: str,
    reason: str,
    delta: int | None = None,
    transaction_id: str | None = None,
) -> dict[str, Any]:
    """
    Apply a trust delta to a user. Records event. Auto-blocks if below threshold.
    If `delta` is None, looks up default from platform_config by `reason`.
    Returns: {ok, previous, new, delta, blocked}
    """
    try:
        user = _fetch_user(supabase, user_id)
        if not user:
            return {"ok": False, "error": "user_not_found"}

        if delta is None:
            # Map reason -> config key
            reason_map = {
                "kyc_approved": ("trust_kyc_approved", 10),
                "success_tx": ("trust_success_tx", 5),
                "dispute_lose": ("trust_dispute_lose", -20),
                "refund": ("trust_refund", -10),
                "fake_receipt": ("trust_fake_receipt", -50),
            }
            cfg = reason_map.get(reason)
            delta = _fetch_config_int(supabase, cfg[0], cfg[1]) if cfg else 0

        if delta == 0:
            return {"ok": True, "previous": user["trust_score"], "new": user["trust_score"], "delta": 0, "blocked": user.get("is_blocked", False)}

        prev = int(user.get("trust_score", 50))
        new_score = max(0, min(100, prev + delta))

        block_threshold = _fetch_config_int(supabase, "trust_block_threshold", BLOCK_THRESHOLD_DEFAULT)
        should_block = new_score < block_threshold

        try:
            supabase.table("users").update({
                "trust_score": new_score,
                "is_blocked": should_block if should_block else user.get("is_blocked", False),
                "blocked_reason": (f"Trust below {block_threshold}") if should_block else user.get("blocked_reason"),
                "blocked_at": datetime.now(timezone.utc).isoformat() if should_block else user.get("blocked_at"),
            }).eq("id", user_id).execute()
        except Exception as exc:
            log_event("error", "apply_trust_delta", f"update failed: {exc}", user_id, transaction_id)
            return {"ok": False, "error": "update_failed"}

        try:
            supabase.table("trust_score_events").insert({
                "user_id": user_id,
                "transaction_id": transaction_id,
                "delta": delta,
                "previous_score": prev,
                "new_score": new_score,
                "reason": reason,
            }).execute()
        except Exception as exc:
            log_event("warning", "apply_trust_delta", f"event insert failed: {exc}", user_id, transaction_id)

        log_event("info", "apply_trust_delta",
                  f"{reason}: {prev} -> {new_score} (blocked={should_block})",
                  user_id, transaction_id)
        return {
            "ok": True,
            "previous": prev,
            "new": new_score,
            "delta": delta,
            "blocked": should_block,
            "level": get_level(new_score),
        }
    except Exception as exc:
        log_event("error", "apply_trust_delta", f"unexpected: {exc}", user_id, transaction_id)
        return {"ok": False, "error": "internal_error"}


async def list_events(
    supabase: Client,
    user_id: str,
    limit: int = 50,
    offset: int = 0,
) -> dict[str, Any]:
    try:
        if limit < 1: limit = 50
        if limit > 200: limit = 200
        r = (supabase.table("trust_score_events").select("*", count="exact")
             .eq("user_id", user_id)
             .order("created_at", desc=True)
             .range(offset, offset + limit - 1)
             .execute())
        rows = getattr(r, "data", None) or []
        total = getattr(r, "count", None) or len(rows)
        return {"ok": True, "events": rows, "count": len(rows), "total": total}
    except Exception as exc:
        log_event("error", "list_trust_events", f"failed: {exc}", user_id)
        return {"ok": False, "error": "list_failed"}