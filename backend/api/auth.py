# File: backend/api/auth.py
# Purpose: Auth endpoints (register, verify, login with 2FA, resend, me)
# Version: 1.1.0
# Dependencies: fastapi, passlib, backend.auth, backend.db, backend.services

import logging
import re
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from passlib.context import CryptContext
from pydantic import BaseModel, Field, field_validator
from supabase import Client

from backend.auth import jwt_handler
from backend.auth.middleware import get_current_user
from backend.db.supabase_client import get_supabase
from backend.middleware.rate_limit import rate_limit, rate_limit_public
from backend.services import security_utils, totp_service
from backend.services.email_verification_service import (
    send_verification_email_to_user,
    verify_email_token,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/auth", tags=["auth"])

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")
EMAIL_REGEX = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")
BCRYPT_MAX_BYTES = 72
COUNTRIES = frozenset({
    "PK", "AE", "SA", "US", "GB", "DE", "FR", "IN", "BD", "TR", "MY", "ID",
    "EG", "NG", "ZA", "KE", "CN", "JP", "KR", "AU", "CA", "NZ", "SG", "QA",
})


def _log(level: str, action: str, message: str, user_id: str | None = None) -> None:
    entry = {"timestamp": datetime.now(timezone.utc).isoformat(),
             "user_id": user_id or "system", "action": action, "message": message}
    getattr(logger, level, logger.info)(entry)


class RegisterRequest(BaseModel):
    email: str = Field(..., description="User email")
    password: str = Field(..., description="8-72 bytes")
    full_name: str = Field(..., description="2-120 chars")
    country: str = Field(..., description="ISO 3166-1 alpha-2")
    company_name: str | None = None
    phone: str | None = None

    @field_validator("email")
    @classmethod
    def v_email(cls, v: str) -> str:
        v = (v or "").strip().lower()
        if len(v) < 3 or len(v) > 254:
            raise ValueError("email must be 3-254 characters")
        if not EMAIL_REGEX.match(v):
            raise ValueError("invalid email format")
        return v

    @field_validator("password")
    @classmethod
    def v_password(cls, v: str) -> str:
        b = len(v.encode("utf-8"))
        if b < 8:
            raise ValueError("password must be at least 8 bytes")
        if b > BCRYPT_MAX_BYTES:
            raise ValueError(f"password cannot exceed {BCRYPT_MAX_BYTES} bytes")
        return v

    @field_validator("full_name")
    @classmethod
    def v_name(cls, v: str) -> str:
        v = (v or "").strip()
        if len(v) < 2:
            raise ValueError("full_name must be at least 2 characters")
        if len(v) > 120:
            raise ValueError("full_name too long")
        return v

    @field_validator("country")
    @classmethod
    def v_country(cls, v: str) -> str:
        v = (v or "").strip().upper()
        if len(v) != 2:
            raise ValueError("country must be exactly 2 letters")
        if v not in COUNTRIES:
            raise ValueError("unsupported country")
        return v

    @field_validator("company_name")
    @classmethod
    def v_company(cls, v: str | None) -> str | None:
        if v is None:
            return None
        v = v.strip()
        return v or None

    @field_validator("phone")
    @classmethod
    def v_phone(cls, v: str | None) -> str | None:
        if v is None:
            return None
        v = v.strip()
        return v or None


class LoginRequest(BaseModel):
    email: str
    password: str
    totp_code: str | None = None

    @field_validator("email")
    @classmethod
    def v_email(cls, v: str) -> str:
        v = (v or "").strip().lower()
        if len(v) < 3 or len(v) > 254:
            raise ValueError("email must be 3-254 characters")
        return v

    @field_validator("password")
    @classmethod
    def v_password(cls, v: str) -> str:
        if len(v.encode("utf-8")) > BCRYPT_MAX_BYTES:
            raise ValueError("password too long")
        return v


def _hash_password(plain: str) -> str:
    if len(plain.encode("utf-8")) > BCRYPT_MAX_BYTES:
        raise ValueError("password too long for bcrypt")
    return pwd_context.hash(plain)


def _verify_password(plain: str, hashed: str) -> bool:
    try:
        if len(plain.encode("utf-8")) > BCRYPT_MAX_BYTES:
            return False
        return pwd_context.verify(plain, hashed)
    except Exception:
        return False


def _fetch_user_by_email(supabase: Client, email: str) -> dict[str, Any] | None:
    try:
        resp = supabase.table("users").select("*").eq("email", email).limit(1).execute()
        data = getattr(resp, "data", None) or []
        return data[0] if data else None
    except Exception as exc:
        _log("error", "fetch_user_by_email", f"failed: {exc}")
        raise


def _fetch_user_by_id(supabase: Client, user_id: str) -> dict[str, Any] | None:
    try:
        resp = supabase.table("users").select("*").eq("id", user_id).limit(1).execute()
        data = getattr(resp, "data", None) or []
        return data[0] if data else None
    except Exception as exc:
        _log("error", "fetch_user_by_id", f"failed: {exc}", user_id)
        raise


@router.post("/register", status_code=status.HTTP_201_CREATED)
async def register(
    body: RegisterRequest,
    _: None = Depends(rate_limit_public(max_requests=10, window_seconds=3600, scope="auth_register")),
    supabase: Client = Depends(get_supabase),
) -> dict[str, Any]:
    existing = _fetch_user_by_email(supabase, body.email)
    if existing:
        raise HTTPException(status_code=409, detail="email_already_registered")

    row = {
        "email": body.email,
        "password_hash": _hash_password(body.password),
        "full_name": body.full_name,
        "country": body.country,
        "company_name": body.company_name,
        "phone": body.phone,
        "kyc_status": "pending",
        "email_verified": False,
        "role": "user",
    }
    try:
        resp = supabase.table("users").insert(row).execute()
        created = (getattr(resp, "data", None) or [{}])[0]
    except Exception as exc:
        _log("error", "register", f"insert failed: {exc}")
        raise HTTPException(status_code=500, detail="registration_failed")

    user_id = created.get("id")
    _log("info", "register", "user created", user_id)

    try:
        await send_verification_email_to_user(user_id, body.email, body.full_name)
    except Exception as exc:
        _log("warning", "register", f"email failed: {exc}", user_id)

    return {"ok": True, "user_id": user_id, "email": body.email,
            "message": "Verification email sent. Please check your inbox."}


@router.get("/verify-email")
async def verify_email(
    token: str = Query(..., min_length=20),
    supabase: Client = Depends(get_supabase),
) -> dict[str, Any]:
    result = verify_email_token(token)
    if not result.get("ok"):
        raise HTTPException(status_code=400, detail=result.get("error", "invalid_token"))
    user_id = result["user_id"]
    user = _fetch_user_by_id(supabase, user_id)
    if not user:
        raise HTTPException(status_code=404, detail="user_not_found")
    if user.get("email_verified"):
        return {"ok": True, "already_verified": True, "user_id": user_id}
    try:
        supabase.table("users").update({
            "email_verified": True,
            "email_verified_at": datetime.now(timezone.utc).isoformat(),
        }).eq("id", user_id).execute()
    except Exception as exc:
        _log("error", "verify_email", f"update failed: {exc}", user_id)
        raise HTTPException(status_code=500, detail="verification_failed")
    _log("info", "verify_email", "email verified", user_id)
    return {"ok": True, "user_id": user_id, "email_verified": True}


@router.post("/resend-verification")
async def resend_verification(
    user: dict = Depends(rate_limit(max_requests=3, window_seconds=3600, scope="auth_resend")),
    supabase: Client = Depends(get_supabase),
) -> dict[str, Any]:
    user_id = user["user_id"]
    db_user = _fetch_user_by_id(supabase, user_id)
    if not db_user:
        raise HTTPException(status_code=404, detail="user_not_found")
    if db_user.get("email_verified"):
        return {"ok": True, "already_verified": True}
    result = await send_verification_email_to_user(
        user_id=user_id,
        email=db_user["email"],
        full_name=db_user.get("full_name") or "there",
    )
    if not result.get("ok"):
        raise HTTPException(status_code=500, detail="email_send_failed")
    return {"ok": True, "message": "Verification email resent."}


@router.post("/login")
async def login(
    request: Request,
    body: LoginRequest,
    _: None = Depends(rate_limit_public(max_requests=20, window_seconds=300, scope="auth_login")),
    supabase: Client = Depends(get_supabase),
) -> dict[str, Any]:
    email = body.email.lower().strip()
    ip = security_utils.get_client_ip(request)
    ua = security_utils.get_user_agent(request)

    blocked, reason = await security_utils.is_brute_force(supabase, email, ip)
    if blocked:
        await security_utils.log_security_event(
            supabase, "login_bruteforce_blocked", severity="critical",
            email=email, ip_address=ip, user_agent=ua, detail={"reason": reason},
        )
        raise HTTPException(status_code=429, detail="too_many_attempts_try_again_later")

    user = _fetch_user_by_email(supabase, email)

    if not user:
        await security_utils.record_login_attempt(supabase, email, ip, False, "user_not_found")
        await security_utils.log_security_event(
            supabase, "login_failed", severity="warning",
            email=email, ip_address=ip, user_agent=ua,
            detail={"reason": "user_not_found"},
        )
        raise HTTPException(status_code=401, detail="invalid_credentials")

    if not _verify_password(body.password, user.get("password_hash", "")):
        await security_utils.record_login_attempt(supabase, email, ip, False, "bad_password")
        await security_utils.log_security_event(
            supabase, "login_failed", severity="warning",
            user_id=user["id"], email=email, ip_address=ip, user_agent=ua,
            detail={"reason": "bad_password"},
        )
        raise HTTPException(status_code=401, detail="invalid_credentials")

    if not user.get("email_verified"):
        await security_utils.record_login_attempt(supabase, email, ip, False, "email_not_verified")
        raise HTTPException(status_code=403, detail="email_not_verified")

    role = user.get("role", "user")

    # Admin 2FA check
    if role == "admin" and user.get("totp_enabled"):
        totp_code = (body.totp_code or "").strip()
        if not totp_code:
            await security_utils.log_security_event(
                supabase, "admin_login_2fa_required", severity="info",
                user_id=user["id"], email=email, ip_address=ip, user_agent=ua,
            )
            raise HTTPException(status_code=401, detail="totp_required")
        if not totp_service.verify_code(user.get("totp_secret") or "", totp_code):
            await security_utils.record_login_attempt(supabase, email, ip, False, "bad_totp")
            await security_utils.log_security_event(
                supabase, "admin_login_2fa_failed", severity="warning",
                user_id=user["id"], email=email, ip_address=ip, user_agent=ua,
            )
            raise HTTPException(status_code=401, detail="invalid_totp")

    token_result = jwt_handler.create_access_token(
        user["id"], user["email"], extra={"role": role},
    )
    if not token_result.get("ok"):
        raise HTTPException(status_code=500, detail="token_creation_failed")

    await security_utils.record_login_attempt(supabase, email, ip, True, None)
    await security_utils.log_security_event(
        supabase, "login_success", severity="info",
        user_id=user["id"], email=email, ip_address=ip, user_agent=ua,
        detail={"role": role},
    )

    _log("info", "login", f"login success role={role}", user["id"])
    return {
        "ok": True,
        "token": token_result["token"],
        "expires_at": token_result["expires_at"],
        "user": {
            "id": user["id"],
            "email": user["email"],
            "full_name": user.get("full_name"),
            "country": user.get("country"),
            "kyc_status": user.get("kyc_status"),
            "role": role,
            "totp_enabled": bool(user.get("totp_enabled")),
        },
    }


@router.get("/me")
async def me(
    user: dict = Depends(get_current_user),
    supabase: Client = Depends(get_supabase),
) -> dict[str, Any]:
    db_user = _fetch_user_by_id(supabase, user["user_id"])
    if not db_user:
        raise HTTPException(status_code=404, detail="user_not_found")
    return {
        "ok": True,
        "user": {
            "id": db_user["id"],
            "email": db_user["email"],
            "full_name": db_user.get("full_name"),
            "company_name": db_user.get("company_name"),
            "country": db_user.get("country"),
            "phone": db_user.get("phone"),
            "kyc_status": db_user.get("kyc_status"),
            "email_verified": db_user.get("email_verified"),
            "role": db_user.get("role", "user"),
            "totp_enabled": bool(db_user.get("totp_enabled")),
            "created_at": db_user.get("created_at"),
        },
    }