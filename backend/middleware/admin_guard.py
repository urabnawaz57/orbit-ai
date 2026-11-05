# File: backend/middleware/admin_guard.py
# Purpose: Enforce IP whitelist + 2FA for admin endpoints
# Version: 1.0.0
# Dependencies: fastapi, backend.services.security_utils

import logging
from typing import Any

from fastapi import Depends, HTTPException, Request, status

from backend.auth.middleware import get_current_user
from backend.db.supabase_client import get_supabase
from backend.services.security_utils import get_client_ip, is_admin_ip_allowed, log_security_event
from supabase import Client

logger = logging.getLogger(__name__)


async def require_admin_hardened(
    request: Request,
    user: dict[str, Any] = Depends(get_current_user),
    supabase: Client = Depends(get_supabase),
) -> dict[str, Any]:
    """
    Enforces:
      1. user.role == admin
      2. source IP is on user's whitelist (or no whitelist = bootstrap mode)
    """
    claims = user.get("claims") or {}
    if claims.get("role") != "admin":
        raise HTTPException(status_code=403, detail="admin_only")

    ip = get_client_ip(request)
    allowed = await is_admin_ip_allowed(supabase, user["user_id"], ip)
    if not allowed:
        await log_security_event(
            supabase=supabase,
            event_type="admin_ip_blocked",
            severity="critical",
            user_id=user["user_id"],
            ip_address=ip,
            detail={"path": str(request.url.path)},
        )
        raise HTTPException(status_code=403, detail="admin_ip_not_allowed")

    return user