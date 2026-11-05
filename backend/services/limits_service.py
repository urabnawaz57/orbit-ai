# File: backend/services/limits_service.py
# Purpose: KYC-based transaction amount limits + blocked check
# Version: 1.0.0
# Dependencies: supabase

import logging
from typing import Any

from supabase import Client

from backend.services.escrow_helpers import log_event

logger = logging.getLogger(__name__)

# Default limits in cents (overridable via platform_config)
DEFAULT_LIMITS = {
    "none": 10_000,        # $100
    "basic": 50_000,       # $500
    "full": 5_000_000,     # $50,000
}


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
        r = (supabase.table("users")
             .select("id,kyc_status,kyc_level,is_blocked,trust_score")
             .eq("id", user_id).limit(1).execute())
        rows = getattr(r, "data", None) or []
        return rows[0] if rows else None
    except Exception:
        return None


def get_limit_cents(supabase: Client, user: dict[str, Any]) -> int:
    """Return max allowed amount (cents) for this user."""
    kyc_status = user.get("kyc_status", "pending")
    kyc_level = user.get("kyc_level", "none")

    if kyc_status == "verified" or kyc_level == "full":
        return _fetch_config_int(supabase, "limit_verified_kyc_cents", DEFAULT_LIMITS["full"])
    if kyc_level == "basic" or kyc_status == "pending":
        return _fetch_config_int(supabase, "limit_pending_kyc_cents", DEFAULT_LIMITS["basic"])
    return _fetch_config_int(supabase, "limit_none_kyc_cents", DEFAULT_LIMITS["none"])


async def check_can_create_transaction(
    supabase: Client,
    user_id: str,
    amount_cents: int,
) -> dict[str, Any]:
    """
    Full check: blocked + limit.
    Returns: {ok, reason?, limit_cents?, kyc_status?, kyc_level?}
    """
    try:
        user = _fetch_user(supabase, user_id)
        if not user:
            return {"ok": False, "reason": "user_not_found"}

        if user.get("is_blocked"):
            return {
                "ok": False,
                "reason": "account_blocked",
                "trust_score": user.get("trust_score", 0),
            }

        limit = get_limit_cents(supabase, user)
        if amount_cents > limit:
            return {
                "ok": False,
                "reason": "amount_exceeds_limit",
                "limit_cents": limit,
                "kyc_status": user.get("kyc_status"),
                "kyc_level": user.get("kyc_level"),
            }

        return {
            "ok": True,
            "limit_cents": limit,
            "kyc_status": user.get("kyc_status"),
            "kyc_level": user.get("kyc_level"),
        }
    except Exception as exc:
        log_event("error", "check_can_create_transaction", f"failed: {exc}", user_id)
        return {"ok": False, "reason": "internal_error"}


async def get_user_limits(supabase: Client, user_id: str) -> dict[str, Any]:
    """Return full info about this user's limits + status for UI display."""
    try:
        user = _fetch_user(supabase, user_id)
        if not user:
            return {"ok": False, "error": "user_not_found"}
        limit = get_limit_cents(supabase, user)
        return {
            "ok": True,
            "limit_cents": limit,
            "limit_display": limit / 100.0,
            "kyc_status": user.get("kyc_status"),
            "kyc_level": user.get("kyc_level"),
            "is_blocked": bool(user.get("is_blocked")),
            "trust_score": user.get("trust_score", 50),
        }
    except Exception as exc:
        log_event("error", "get_user_limits", f"failed: {exc}", user_id)
        return {"ok": False, "error": "internal_error"}