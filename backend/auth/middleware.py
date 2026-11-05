# File: backend/auth/middleware.py
# Purpose: FastAPI auth middleware: JWT verification + current_user dependency
# Version: 1.0.0
# Dependencies: fastapi, backend.auth.jwt_handler, backend.config

import logging
from datetime import datetime, timezone
from typing import Any

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from backend.auth import jwt_handler
from backend.config import settings

logger = logging.getLogger(__name__)

bearer_scheme = HTTPBearer(auto_error=False)


def _log(level: str, action: str, message: str, user_id: str | None = None) -> None:
    entry = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "user_id": user_id or "system",
        "action": action,
        "message": message,
    }
    getattr(logger, level, logger.info)(entry)


def _unauthorized(detail: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail=detail,
        headers={"WWW-Authenticate": "Bearer"},
    )


async def get_current_user(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
) -> dict[str, Any]:
    """
    FastAPI dependency: returns the authenticated user payload.
    Raises HTTPException(401) if invalid.
    """
    if credentials is None or not credentials.credentials:
        _log("warning", "get_current_user", "missing bearer token")
        raise _unauthorized("missing_token")

    token = credentials.credentials
    result = jwt_handler.verify_token(token)

    if not result.get("ok"):
        _log("warning", "get_current_user", f"invalid token: {result.get('error')}")
        raise _unauthorized("invalid_token")

    payload = result["payload"]
    user_id = payload.get("sub")
    if not user_id:
        _log("error", "get_current_user", "token missing sub")
        raise _unauthorized("invalid_token")

    _log("info", "get_current_user", "authenticated", user_id)
    return {
        "user_id": user_id,
        "email": payload.get("email"),
        "claims": payload,
    }


async def require_role(
    required_role: str,
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    """FastAPI dependency factory: ensures the user has a specific role."""
    if not isinstance(required_role, str) or not required_role.strip():
        raise HTTPException(status_code=500, detail="misconfigured_role")

    claims = user.get("claims") or {}
    role = claims.get("role")

    if role != required_role:
        _log("warning", "require_role",
             f"role mismatch: has={role} needs={required_role}", user.get("user_id"))
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="forbidden",
        )

    return user


class AuthMiddleware:
    """
    Optional ASGI middleware to inject auth context into request.state.
    Does NOT block the request — route dependencies handle blocking.
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)

        headers = dict(scope.get("headers") or [])
        auth_header = headers.get(b"authorization")
        token = None

        if auth_header:
            try:
                token = jwt_handler.extract_bearer_token(auth_header.decode("utf-8"))
            except Exception:
                token = None

        scope.setdefault("state", {})
        scope["state"]["auth_token_present"] = bool(token)
        scope["state"]["auth_user"] = None

        if token:
            result = jwt_handler.verify_token(token)
            if result.get("ok"):
                payload = result["payload"]
                scope["state"]["auth_user"] = {
                    "user_id": payload.get("sub"),
                    "email": payload.get("email"),
                    "claims": payload,
                }

        await self.app(scope, receive, send)