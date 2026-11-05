# File: backend/services/email_verification_service.py
# Purpose: JWT-based email verification tokens (no extra DB table)
# Version: 1.0.0
# Dependencies: backend.auth.jwt_handler, backend.config

import logging
from datetime import datetime, timezone
from typing import Any

from backend.auth import jwt_handler
from backend.config import settings
from backend.integrations import email_service

logger = logging.getLogger(__name__)

PURPOSE = "email_verification"


def _log(level: str, action: str, message: str, user_id: str | None = None) -> None:
    entry = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "user_id": user_id or "system",
        "action": action,
        "message": message,
    }
    getattr(logger, level, logger.info)(entry)


def _build_verify_link(token: str) -> str:
    base = (settings.FRONTEND_URL or "http://localhost:3000").rstrip("/")
    return f"{base}/verify-email?token={token}"


def create_verification_token(user_id: str, email: str) -> dict[str, Any]:
    """Create a 24h JWT token with purpose=email_verification."""
    try:
        result = jwt_handler.create_access_token(
            user_id=user_id,
            email=email,
            extra={"purpose": PURPOSE},
            expires_minutes=settings.EMAIL_VERIFY_EXPIRE_MINUTES,
        )
        if not result.get("ok"):
            return result
        return {
            "ok": True,
            "token": result["token"],
            "link": _build_verify_link(result["token"]),
            "expires_at": result["expires_at"],
        }
    except Exception as exc:
        _log("error", "create_verification_token", f"unexpected: {exc}", user_id)
        return {"ok": False, "error": "internal_error"}


def verify_email_token(token: str) -> dict[str, Any]:
    """Verify token and ensure purpose=email_verification."""
    try:
        result = jwt_handler.verify_token(token)
        if not result.get("ok"):
            return result
        payload = result["payload"]
        if payload.get("purpose") != PURPOSE:
            _log("warning", "verify_email_token", "wrong purpose claim")
            return {"ok": False, "error": "invalid_purpose"}
        user_id = payload.get("sub")
        if not user_id:
            return {"ok": False, "error": "missing_sub"}
        return {"ok": True, "user_id": user_id, "email": payload.get("email")}
    except Exception as exc:
        _log("error", "verify_email_token", f"unexpected: {exc}")
        return {"ok": False, "error": "internal_error"}


async def send_verification_email_to_user(
    user_id: str, email: str, full_name: str
) -> dict[str, Any]:
    """Create token + send email. Best-effort."""
    token_result = create_verification_token(user_id, email)
    if not token_result.get("ok"):
        return token_result
    email_result = await email_service.send_verification_email(
        to_email=email,
        full_name=full_name or "there",
        user_id=user_id,
        verification_link=token_result["link"],
    )
    if not email_result.get("ok"):
        return {"ok": False, "error": "email_send_failed", "detail": email_result.get("error")}
    return {"ok": True, "expires_at": token_result["expires_at"]}