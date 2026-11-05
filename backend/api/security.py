# File: backend/api/security.py
# Purpose: Admin security — 2FA, IP whitelist, logs, score, password
# Version: 1.2.0
# Dependencies: fastapi, pyotp, qrcode, backend.auth, backend.services

import csv
import io
import logging
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field, field_validator
from supabase import Client

from backend.auth.middleware import get_current_user
from backend.db.supabase_client import get_supabase
from backend.middleware.admin_guard import require_admin_hardened
from backend.middleware.rate_limit import rate_limit
from backend.services import audit_logger, totp_service
from backend.services.escrow_helpers import log_event
from backend.services.security_utils import get_client_ip, log_security_event

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/security", tags=["security"])


# ─── Models ───────────────────────────────────────────────────
class TotpEnableRequest(BaseModel):
    code: str = Field(..., min_length=6, max_length=6)

    @field_validator("code")
    @classmethod
    def v_code(cls, v: str) -> str:
        v = (v or "").strip().replace(" ", "")
        if not v.isdigit() or len(v) != 6:
            raise ValueError("code must be 6 digits")
        return v


class IpWhitelistRequest(BaseModel):
    ip_address: str = Field(..., min_length=3, max_length=64)
    label: str | None = Field(None, max_length=80)

    @field_validator("ip_address")
    @classmethod
    def v_ip(cls, v: str) -> str:
        v = (v or "").strip()
        if not v:
            raise ValueError("ip required")
        return v


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(..., min_length=8, max_length=72)
    new_password: str = Field(..., min_length=12, max_length=72)


# ─── Helpers ──────────────────────────────────────────────────
def _require_admin(user: dict) -> None:
    claims = user.get("claims") or {}
    if claims.get("role") != "admin":
        raise HTTPException(status_code=403, detail="admin_only")


def _fetch_me(supabase: Client, uid: str) -> dict[str, Any] | None:
    r = supabase.table("users").select("*").eq("id", uid).limit(1).execute()
    rows = getattr(r, "data", None) or []
    return rows[0] if rows else None


# ═══════════════════════════════════════════════════════════════
# 2FA
# ═══════════════════════════════════════════════════════════════
@router.post("/2fa/setup")
async def setup_2fa(
    user: dict = Depends(rate_limit(max_requests=10, window_seconds=3600, scope="sec_2fa_setup")),
    supabase: Client = Depends(get_supabase),
) -> dict[str, Any]:
    _require_admin(user)
    me = _fetch_me(supabase, user["user_id"])
    if not me:
        raise HTTPException(status_code=404, detail="user_not_found")
    if me.get("totp_enabled"):
        raise HTTPException(status_code=409, detail="2fa_already_enabled")

    secret = totp_service.generate_secret()
    uri = totp_service.build_provisioning_uri(me["email"], secret)
    qr = totp_service.qr_code_data_uri(uri)

    try:
        supabase.table("users").update(
            {"totp_secret": secret, "totp_enabled": False}
        ).eq("id", user["user_id"]).execute()
    except Exception as exc:
        log_event("error", "setup_2fa", f"save failed: {exc}", user["user_id"])
        raise HTTPException(status_code=500, detail="save_failed")

    log_event("info", "setup_2fa", "secret generated", user["user_id"])
    return {"ok": True, "secret": secret, "uri": uri, "qr_data_uri": qr}


@router.post("/2fa/enable")
async def enable_2fa(
    body: TotpEnableRequest,
    user: dict = Depends(rate_limit(max_requests=10, window_seconds=3600, scope="sec_2fa_enable")),
    supabase: Client = Depends(get_supabase),
) -> dict[str, Any]:
    _require_admin(user)
    me = _fetch_me(supabase, user["user_id"])
    if not me:
        raise HTTPException(status_code=404, detail="user_not_found")
    secret = me.get("totp_secret")
    if not secret:
        raise HTTPException(status_code=409, detail="2fa_not_initialized")
    if me.get("totp_enabled"):
        raise HTTPException(status_code=409, detail="2fa_already_enabled")
    if not totp_service.verify_code(secret, body.code):
        raise HTTPException(status_code=400, detail="invalid_code")

    now = datetime.now(timezone.utc).isoformat()
    try:
        supabase.table("users").update(
            {"totp_enabled": True, "totp_verified_at": now}
        ).eq("id", user["user_id"]).execute()
    except Exception as exc:
        log_event("error", "enable_2fa", f"failed: {exc}", user["user_id"])
        raise HTTPException(status_code=500, detail="enable_failed")

    try:
        await audit_logger.log_action(
            supabase=supabase, action="admin_2fa_enabled",
            actor_id=user["user_id"], transaction_id=None, payload={},
        )
    except Exception:
        pass

    log_event("info", "enable_2fa", "enabled", user["user_id"])
    return {"ok": True, "totp_enabled": True}


@router.post("/2fa/disable")
async def disable_2fa(
    body: TotpEnableRequest,
    user: dict = Depends(rate_limit(max_requests=5, window_seconds=3600, scope="sec_2fa_disable")),
    supabase: Client = Depends(get_supabase),
) -> dict[str, Any]:
    _require_admin(user)
    me = _fetch_me(supabase, user["user_id"])
    if not me:
        raise HTTPException(status_code=404, detail="user_not_found")
    if not me.get("totp_enabled"):
        raise HTTPException(status_code=409, detail="2fa_not_enabled")
    if not totp_service.verify_code(me.get("totp_secret") or "", body.code):
        raise HTTPException(status_code=400, detail="invalid_code")

    try:
        supabase.table("users").update(
            {"totp_enabled": False, "totp_secret": None, "totp_verified_at": None}
        ).eq("id", user["user_id"]).execute()
    except Exception as exc:
        log_event("error", "disable_2fa", f"failed: {exc}", user["user_id"])
        raise HTTPException(status_code=500, detail="disable_failed")

    try:
        await audit_logger.log_action(
            supabase=supabase, action="admin_2fa_disabled",
            actor_id=user["user_id"], transaction_id=None, payload={},
        )
    except Exception:
        pass

    log_event("info", "disable_2fa", "disabled", user["user_id"])
    return {"ok": True, "totp_enabled": False}


@router.get("/2fa/status")
async def status_2fa(
    user: dict = Depends(get_current_user),
    supabase: Client = Depends(get_supabase),
) -> dict[str, Any]:
    me = _fetch_me(supabase, user["user_id"])
    return {"ok": True, "totp_enabled": bool(me and me.get("totp_enabled"))}


# ═══════════════════════════════════════════════════════════════
# IP whitelist
# ═══════════════════════════════════════════════════════════════
@router.get("/ip-whitelist")
async def list_ip_whitelist(
    user: dict = Depends(get_current_user),
    supabase: Client = Depends(get_supabase),
) -> dict[str, Any]:
    _require_admin(user)
    try:
        r = (supabase.table("admin_ip_whitelist").select("*")
             .eq("user_id", user["user_id"])
             .order("created_at", desc=False).execute())
        rows = getattr(r, "data", None) or []
        return {"ok": True, "entries": rows, "count": len(rows)}
    except Exception as exc:
        log_event("error", "list_ip", f"failed: {exc}", user["user_id"])
        raise HTTPException(status_code=500, detail="list_failed")


@router.post("/ip-whitelist", status_code=status.HTTP_201_CREATED)
async def add_ip_whitelist(
    body: IpWhitelistRequest,
    user: dict = Depends(rate_limit(max_requests=20, window_seconds=3600, scope="sec_ip_add")),
    supabase: Client = Depends(get_supabase),
) -> dict[str, Any]:
    _require_admin(user)
    try:
        r = supabase.table("admin_ip_whitelist").insert({
            "user_id": user["user_id"],
            "ip_address": body.ip_address,
            "label": body.label,
        }).execute()
        created = (getattr(r, "data", None) or [{}])[0]
    except Exception as exc:
        msg = str(exc).lower()
        if "unique" in msg or "duplicate" in msg:
            raise HTTPException(status_code=409, detail="ip_already_whitelisted")
        log_event("error", "add_ip", f"failed: {exc}", user["user_id"])
        raise HTTPException(status_code=500, detail="add_failed")

    try:
        await audit_logger.log_action(
            supabase=supabase, action="admin_ip_added",
            actor_id=user["user_id"], transaction_id=None,
            payload={"ip": body.ip_address},
        )
    except Exception:
        pass
    return {"ok": True, "entry": created}


@router.delete("/ip-whitelist/{entry_id}")
async def delete_ip_whitelist(
    entry_id: str,
    user: dict = Depends(rate_limit(max_requests=20, window_seconds=3600, scope="sec_ip_del")),
    supabase: Client = Depends(get_supabase),
) -> dict[str, Any]:
    _require_admin(user)
    try:
        supabase.table("admin_ip_whitelist").delete().eq("id", entry_id).eq("user_id", user["user_id"]).execute()
    except Exception as exc:
        log_event("error", "del_ip", f"failed: {exc}", user["user_id"])
        raise HTTPException(status_code=500, detail="delete_failed")
    try:
        await audit_logger.log_action(
            supabase=supabase, action="admin_ip_removed",
            actor_id=user["user_id"], transaction_id=None, payload={"entry_id": entry_id},
        )
    except Exception:
        pass
    return {"ok": True}


@router.get("/my-ip")
async def my_ip(
    request: Request,
    user: dict = Depends(get_current_user),
) -> dict[str, Any]:
    return {"ok": True, "ip": get_client_ip(request)}


# ═══════════════════════════════════════════════════════════════
# Security log viewer
# ═══════════════════════════════════════════════════════════════
@router.get("/logs")
async def list_security_logs(
    severity: str | None = None,
    event_type: str | None = None,
    limit: int = 50,
    offset: int = 0,
    user: dict = Depends(require_admin_hardened),
    supabase: Client = Depends(get_supabase),
) -> dict[str, Any]:
    if limit < 1: limit = 50
    if limit > 200: limit = 200
    if offset < 0: offset = 0
    try:
        q = supabase.table("security_log").select("*", count="exact")
        if severity and severity in ("info", "warning", "critical"):
            q = q.eq("severity", severity)
        if event_type:
            q = q.eq("event_type", event_type)
        q = q.order("created_at", desc=True).range(offset, offset + limit - 1)
        r = q.execute()
        rows = getattr(r, "data", None) or []
        total = getattr(r, "count", None) or len(rows)
        return {"ok": True, "entries": rows, "count": len(rows), "total": total}
    except Exception as exc:
        log_event("error", "list_security_logs", f"failed: {exc}", user.get("user_id"))
        raise HTTPException(status_code=500, detail="logs_failed")


@router.get("/logs/stats")
async def logs_stats(
    user: dict = Depends(require_admin_hardened),
    supabase: Client = Depends(get_supabase),
) -> dict[str, Any]:
    try:
        cutoff = (datetime.now(timezone.utc) - timedelta(days=7)).isoformat()
        stats: dict[str, Any] = {"info": 0, "warning": 0, "critical": 0, "total": 0}
        for sev in ("info", "warning", "critical"):
            try:
                r = (supabase.table("security_log").select("id", count="exact")
                     .eq("severity", sev).gte("created_at", cutoff).execute())
                c = getattr(r, "count", None) or len(getattr(r, "data", None) or [])
                stats[sev] = c
            except Exception:
                pass
        stats["total"] = stats["info"] + stats["warning"] + stats["critical"]

        try:
            r2 = (supabase.table("security_log").select("event_type")
                  .gte("created_at", cutoff).execute())
            rows2 = getattr(r2, "data", None) or []
            from collections import Counter
            cnt = Counter(row.get("event_type", "?") for row in rows2)
            stats["top_events"] = cnt.most_common(5)
        except Exception:
            stats["top_events"] = []

        try:
            r3 = (supabase.table("login_attempts").select("id", count="exact")
                  .eq("success", False).gte("created_at", cutoff).execute())
            stats["failed_logins"] = getattr(r3, "count", None) or len(getattr(r3, "data", None) or [])
        except Exception:
            stats["failed_logins"] = 0

        return {"ok": True, "stats": stats}
    except Exception as exc:
        log_event("error", "logs_stats", f"failed: {exc}", user.get("user_id"))
        raise HTTPException(status_code=500, detail="stats_failed")


@router.get("/logs/export")
async def export_logs_csv(
    user: dict = Depends(require_admin_hardened),
    supabase: Client = Depends(get_supabase),
) -> Response:
    try:
        r = (supabase.table("security_log").select("*")
             .order("created_at", desc=True).limit(5000).execute())
        rows = getattr(r, "data", None) or []

        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(["id", "created_at", "event_type", "severity", "user_id",
                    "email", "ip_address", "user_agent", "detail"])
        for row in rows:
            w.writerow([
                row.get("id", ""),
                row.get("created_at", ""),
                row.get("event_type", ""),
                row.get("severity", ""),
                row.get("user_id", "") or "",
                row.get("email", "") or "",
                row.get("ip_address", "") or "",
                (row.get("user_agent", "") or "")[:120],
                str(row.get("detail", "")),
            ])
        csv_bytes = buf.getvalue().encode("utf-8")
        return Response(
            content=csv_bytes,
            media_type="text/csv",
            headers={"Content-Disposition": "attachment; filename=orbit-security-log.csv"},
        )
    except Exception as exc:
        log_event("error", "export_logs", f"failed: {exc}", user.get("user_id"))
        raise HTTPException(status_code=500, detail="export_failed")


# ═══════════════════════════════════════════════════════════════
# Login attempts
# ═══════════════════════════════════════════════════════════════
@router.get("/login-attempts")
async def list_login_attempts(
    limit: int = 50,
    offset: int = 0,
    user: dict = Depends(require_admin_hardened),
    supabase: Client = Depends(get_supabase),
) -> dict[str, Any]:
    if limit < 1: limit = 50
    if limit > 200: limit = 200
    try:
        q = (supabase.table("login_attempts").select("*", count="exact")
             .order("created_at", desc=True)
             .range(offset, offset + limit - 1))
        r = q.execute()
        rows = getattr(r, "data", None) or []
        total = getattr(r, "count", None) or len(rows)
        return {"ok": True, "attempts": rows, "count": len(rows), "total": total}
    except Exception as exc:
        log_event("error", "list_login_attempts", f"failed: {exc}", user.get("user_id"))
        raise HTTPException(status_code=500, detail="attempts_failed")


# ═══════════════════════════════════════════════════════════════
# Security Score
# ═══════════════════════════════════════════════════════════════
@router.get("/score")
async def security_score(
    user: dict = Depends(require_admin_hardened),
    supabase: Client = Depends(get_supabase),
) -> dict[str, Any]:
    try:
        me = _fetch_me(supabase, user["user_id"])
        if not me:
            raise HTTPException(status_code=404, detail="user_not_found")

        items: list[dict[str, Any]] = []
        total = 0

        has_2fa = bool(me.get("totp_enabled"))
        items.append({"key": "2fa", "label": "Two-factor authentication enabled",
                      "weight": 30, "ok": has_2fa,
                      "hint": "" if has_2fa else "Enable 2FA for maximum protection"})
        if has_2fa: total += 30

        try:
            ipr = (supabase.table("admin_ip_whitelist").select("id")
                   .eq("user_id", user["user_id"]).eq("active", True).execute())
            ip_rows = getattr(ipr, "data", None) or []
            has_ip = len(ip_rows) > 0
        except Exception:
            has_ip = False
        items.append({"key": "ip", "label": "IP whitelist configured",
                      "weight": 20, "ok": has_ip,
                      "hint": "" if has_ip else "Add at least one trusted IP"})
        if has_ip: total += 20

        pwd_at = me.get("password_changed_at")
        fresh = False
        if pwd_at:
            try:
                dt = datetime.fromisoformat(str(pwd_at).replace("Z", "+00:00"))
                fresh = (datetime.now(timezone.utc) - dt) < timedelta(days=90)
            except Exception:
                fresh = False
        items.append({"key": "pwd", "label": "Password changed in last 90 days",
                      "weight": 15, "ok": fresh,
                      "hint": "" if fresh else "Change your password regularly"})
        if fresh: total += 15

        cutoff = (datetime.now(timezone.utc) - timedelta(days=7)).isoformat()
        try:
            fa = (supabase.table("login_attempts").select("id")
                  .eq("email", me["email"]).eq("success", False)
                  .gte("created_at", cutoff).execute())
            failed_count = len(getattr(fa, "data", None) or [])
            no_fails = failed_count == 0
        except Exception:
            failed_count = 0
            no_fails = True
        items.append({"key": "fails", "label": "No failed logins in last 7 days",
                      "weight": 10, "ok": no_fails,
                      "hint": "" if no_fails else f"{failed_count} failed attempts"})
        if no_fails: total += 10

        try:
            ce = (supabase.table("security_log").select("id")
                  .eq("severity", "critical").gte("created_at", cutoff).execute())
            crit_count = len(getattr(ce, "data", None) or [])
            no_crit = crit_count == 0
        except Exception:
            crit_count = 0
            no_crit = True
        items.append({"key": "crit", "label": "No critical events in last 7 days",
                      "weight": 10, "ok": no_crit,
                      "hint": "" if no_crit else f"{crit_count} critical events"})
        if no_crit: total += 10

        ev = bool(me.get("email_verified"))
        items.append({"key": "email", "label": "Email verified", "weight": 5, "ok": ev, "hint": ""})
        if ev: total += 5

        kyc = me.get("kyc_status") == "verified"
        items.append({"key": "kyc", "label": "KYC verified", "weight": 10, "ok": kyc,
                      "hint": "" if kyc else "Complete KYC for higher trust"})
        if kyc: total += 10

        total = min(total, 100)
        grade = "A" if total >= 85 else "B" if total >= 70 else "C" if total >= 50 else "D" if total >= 30 else "F"

        return {"ok": True, "score": total, "grade": grade, "items": items}
    except HTTPException:
        raise
    except Exception as exc:
        log_event("error", "security_score", f"failed: {exc}", user.get("user_id"))
        raise HTTPException(status_code=500, detail="score_failed")


# ═══════════════════════════════════════════════════════════════
# Change password
# ═══════════════════════════════════════════════════════════════
@router.post("/change-password")
async def change_password(
    body: ChangePasswordRequest,
    user: dict = Depends(rate_limit(max_requests=5, window_seconds=3600, scope="sec_pwd")),
    supabase: Client = Depends(get_supabase),
) -> dict[str, Any]:
    from passlib.context import CryptContext as _CC
    _ctx = _CC(schemes=["bcrypt"], deprecated="auto")

    if body.current_password == body.new_password:
        raise HTTPException(status_code=422, detail="new_must_differ")

    me = _fetch_me(supabase, user["user_id"])
    if not me:
        raise HTTPException(status_code=404, detail="user_not_found")

    try:
        ok = _ctx.verify(body.current_password, me.get("password_hash", ""))
    except Exception:
        ok = False
    if not ok:
        await log_security_event(
            supabase, "admin_password_change_failed", severity="warning",
            user_id=user["user_id"], email=me.get("email"),
        )
        raise HTTPException(status_code=401, detail="current_password_invalid")

    new_hash = _ctx.hash(body.new_password)
    try:
        supabase.table("users").update({
            "password_hash": new_hash,
            "password_changed_at": datetime.now(timezone.utc).isoformat(),
        }).eq("id", user["user_id"]).execute()
    except Exception as exc:
        log_event("error", "change_password", f"failed: {exc}", user["user_id"])
        raise HTTPException(status_code=500, detail="change_failed")

    try:
        await audit_logger.log_action(
            supabase=supabase, action="admin_password_changed",
            actor_id=user["user_id"], transaction_id=None, payload={},
        )
    except Exception:
        pass

    await log_security_event(
        supabase, "admin_password_changed", severity="info",
        user_id=user["user_id"], email=me.get("email"),
    )
    return {"ok": True, "message": "Password changed. Please login again."}