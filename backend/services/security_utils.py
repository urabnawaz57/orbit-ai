# File: backend/services/security_utils.py
# Purpose: Security logging, IP extraction, brute-force detection
# Version: 1.0.0
# Dependencies: supabase, backend.config

import logging
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import Request
from supabase import Client

logger = logging.getLogger(__name__)

MAX_FAILED_LOGINS_PER_15MIN = 5
MAX_FAILED_LOGINS_PER_IP = 20


def _now() -> datetime:
    return datetime.now(timezone.utc)


def get_client_ip(request: Request) -> str:
    """Extract real client IP, respecting Cloudflare + proxies."""
    # Cloudflare
    cf = request.headers.get("cf-connecting-ip")
    if cf:
        return cf.strip()
    # Standard proxy
    xff = request.headers.get("x-forwarded-for")
    if xff:
        return xff.split(",")[0].strip()
    # Real-IP
    real = request.headers.get("x-real-ip")
    if real:
        return real.strip()
    # Fallback
    if request.client and request.client.host:
        return request.client.host
    return "0.0.0.0"


def get_user_agent(request: Request) -> str:
    ua = request.headers.get("user-agent") or ""
    return ua[:500]


async def log_security_event(
    supabase: Client,
    event_type: str,
    severity: str = "info",
    user_id: str | None = None,
    email: str | None = None,
    ip_address: str | None = None,
    user_agent: str | None = None,
    detail: dict[str, Any] | None = None,
) -> None:
    try:
        supabase.table("security_log").insert({
            "user_id": user_id,
            "email": email,
            "event_type": event_type,
            "severity": severity,
            "ip_address": ip_address,
            "user_agent": user_agent,
            "detail": detail or {},
        }).execute()
    except Exception as exc:
        logger.warning({"action": "log_security_event", "error": str(exc)})


async def record_login_attempt(
    supabase: Client,
    email: str,
    ip_address: str,
    success: bool,
    failure_reason: str | None = None,
) -> None:
    try:
        supabase.table("login_attempts").insert({
            "email": email.lower().strip(),
            "ip_address": ip_address,
            "success": success,
            "failure_reason": failure_reason,
        }).execute()
    except Exception as exc:
        logger.warning({"action": "record_login_attempt", "error": str(exc)})


async def is_brute_force(
    supabase: Client,
    email: str,
    ip_address: str,
) -> tuple[bool, str]:
    """Return (blocked, reason) if too many failed logins recently."""
    try:
        cutoff = (_now() - timedelta(minutes=15)).isoformat()

        # Per-email check
        r1 = (supabase.table("login_attempts")
              .select("id")
              .eq("email", email.lower().strip())
              .eq("success", False)
              .gte("created_at", cutoff)
              .execute())
        email_fails = len(getattr(r1, "data", None) or [])

        # Per-IP check
        r2 = (supabase.table("login_attempts")
              .select("id")
              .eq("ip_address", ip_address)
              .eq("success", False)
              .gte("created_at", cutoff)
              .execute())
        ip_fails = len(getattr(r2, "data", None) or [])

        if email_fails >= MAX_FAILED_LOGINS_PER_15MIN:
            return True, f"too_many_failures_email:{email_fails}"
        if ip_fails >= MAX_FAILED_LOGINS_PER_IP:
            return True, f"too_many_failures_ip:{ip_fails}"
        return False, ""
    except Exception as exc:
        logger.warning({"action": "is_brute_force", "error": str(exc)})
        return False, ""


async def is_admin_ip_allowed(supabase: Client, user_id: str, ip: str) -> bool:
    """Check whether this user is allowed to use admin endpoints from this IP.
    If user has NO whitelist entries, allow (bootstrap mode).
    If user has ANY entry, must match.
    """
    try:
        r = (supabase.table("admin_ip_whitelist")
             .select("ip_address")
             .eq("user_id", user_id)
             .eq("active", True)
             .execute())
        rows = getattr(r, "data", None) or []
        if not rows:
            # No whitelist = allow (so admin doesn't lock themselves out)
            return True
        allowed = {row["ip_address"] for row in rows if row.get("ip_address")}
        return ip in allowed
    except Exception as exc:
        logger.warning({"action": "is_admin_ip_allowed", "error": str(exc)})
        return True  # Fail open to avoid lockout