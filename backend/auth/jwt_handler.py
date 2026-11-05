# File: backend/auth/jwt_handler.py
# Purpose: JWT access token creation and verification
# Version: 1.0.0
# Dependencies: python-jose, backend.config

import logging
from datetime import datetime, timedelta, timezone
from typing import Any

from jose import JWTError, jwt

from backend.config import settings

logger = logging.getLogger(__name__)


def _log(level: str, action: str, message: str, user_id: str | None = None) -> None:
    entry = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "user_id": user_id or "system",
        "action": action,
        "message": message,
    }
    getattr(logger, level, logger.info)(entry)


def _validate_secret() -> None:
    if not settings.JWT_SECRET or len(settings.JWT_SECRET) < 32:
        raise ValueError("JWT_SECRET must be at least 32 characters")


def create_access_token(
    user_id: str,
    email: str,
    extra: dict[str, Any] | None = None,
    expires_minutes: int | None = None,
) -> dict[str, Any]:
    """Create a signed JWT access token."""
    try:
        _validate_secret()
        if not isinstance(user_id, str) or not user_id.strip():
            raise ValueError("user_id must be a non-empty string")
        if not isinstance(email, str) or not email.strip():
            raise ValueError("email must be a non-empty string")

        now = datetime.now(timezone.utc)
        minutes = expires_minutes if expires_minutes is not None else settings.JWT_EXPIRE_MINUTES
        if not isinstance(minutes, int) or minutes <= 0:
            raise ValueError("expires_minutes must be a positive integer")

        expire = now + timedelta(minutes=minutes)
        payload: dict[str, Any] = {
            "sub": user_id,
            "email": email,
            "iat": int(now.timestamp()),
            "exp": int(expire.timestamp()),
            "iss": settings.APP_NAME,
        }
        if extra and isinstance(extra, dict):
            payload.update(extra)

        token = jwt.encode(payload, settings.JWT_SECRET, algorithm=settings.JWT_ALGORITHM)
        _log("info", "create_access_token", "token issued", user_id)
        return {"ok": True, "token": token, "expires_at": expire.isoformat()}
    except ValueError as exc:
        _log("error", "create_access_token", f"validation: {exc}", user_id)
        return {"ok": False, "error": str(exc)}
    except Exception as exc:
        _log("error", "create_access_token", f"unexpected: {exc}", user_id)
        return {"ok": False, "error": "internal_error"}


def verify_token(token: str) -> dict[str, Any]:
    """Verify a JWT and return the decoded payload."""
    try:
        _validate_secret()
        if not isinstance(token, str) or not token.strip():
            raise ValueError("token must be a non-empty string")

        payload = jwt.decode(
            token,
            settings.JWT_SECRET,
            algorithms=[settings.JWT_ALGORITHM],
            issuer=settings.APP_NAME,
        )
        user_id = payload.get("sub")
        if not user_id:
            raise ValueError("token missing sub")
        _log("info", "verify_token", "token verified", user_id)
        return {"ok": True, "payload": payload}
    except JWTError as exc:
        _log("warning", "verify_token", f"invalid token: {exc}")
        return {"ok": False, "error": "invalid_token"}
    except ValueError as exc:
        _log("error", "verify_token", f"validation: {exc}")
        return {"ok": False, "error": str(exc)}
    except Exception as exc:
        _log("error", "verify_token", f"unexpected: {exc}")
        return {"ok": False, "error": "internal_error"}


def extract_bearer_token(authorization_header: str | None) -> str | None:
    """Extract token from 'Bearer <token>' header."""
    if not authorization_header or not isinstance(authorization_header, str):
        return None
    parts = authorization_header.strip().split()
    if len(parts) != 2 or parts[0].lower() != "bearer":
        return None
    return parts[1] if parts[1] else None