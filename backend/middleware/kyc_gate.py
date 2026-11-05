# File: backend/middleware/kyc_gate.py
# Purpose: FastAPI dependency — blocks actions if user is blocked or KYC missing
# Version: 1.0.0
# Dependencies: fastapi, backend.db

import logging
from typing import Any

from fastapi import Depends, HTTPException
from supabase import Client

from backend.auth.middleware import get_current_user
from backend.db.supabase_client import get_supabase

logger = logging.getLogger(__name__)


async def require_not_blocked(
    user: dict[str, Any] = Depends(get_current_user),
    supabase: Client = Depends(get_supabase),
) -> dict[str, Any]:
    """Reject if user's account is blocked by admin."""
    try:
        r = supabase.table("users").select("is_blocked,blocked_reason").eq("id", user["user_id"]).limit(1).execute()
        rows = getattr(r, "data", None) or []
        if rows and rows[0].get("is_blocked"):
            raise HTTPException(
                status_code=403,
                detail=f"account_blocked: {rows[0].get('blocked_reason') or 'contact support'}",
            )
    except HTTPException:
        raise
    except Exception as exc:
        logger.warning({"action": "require_not_blocked", "error": str(exc)})
    return user


async def require_kyc_basic(
    user: dict[str, Any] = Depends(get_current_user),
    supabase: Client = Depends(get_supabase),
) -> dict[str, Any]:
    """Require at least basic KYC (CNIC uploaded & pending or verified)."""
    try:
        r = supabase.table("users").select("kyc_status,kyc_level,is_blocked").eq("id", user["user_id"]).limit(1).execute()
        rows = getattr(r, "data", None) or []
        if not rows:
            raise HTTPException(status_code=404, detail="user_not_found")
        me = rows[0]
        if me.get("is_blocked"):
            raise HTTPException(status_code=403, detail="account_blocked")
        if me.get("kyc_status") == "verified" or me.get("kyc_level") in ("basic", "full"):
            return user
        raise HTTPException(status_code=403, detail="kyc_required")
    except HTTPException:
        raise
    except Exception as exc:
        logger.warning({"action": "require_kyc_basic", "error": str(exc)})
        raise HTTPException(status_code=500, detail="kyc_check_failed")


async def require_kyc_verified(
    user: dict[str, Any] = Depends(get_current_user),
    supabase: Client = Depends(get_supabase),
) -> dict[str, Any]:
    """Require fully verified KYC — for large amounts / releasing funds."""
    try:
        r = supabase.table("users").select("kyc_status,kyc_level,is_blocked").eq("id", user["user_id"]).limit(1).execute()
        rows = getattr(r, "data", None) or []
        if not rows:
            raise HTTPException(status_code=404, detail="user_not_found")
        me = rows[0]
        if me.get("is_blocked"):
            raise HTTPException(status_code=403, detail="account_blocked")
        if me.get("kyc_status") == "verified":
            return user
        raise HTTPException(status_code=403, detail="kyc_verified_required")
    except HTTPException:
        raise
    except Exception as exc:
        logger.warning({"action": "require_kyc_verified", "error": str(exc)})
        raise HTTPException(status_code=500, detail="kyc_check_failed")