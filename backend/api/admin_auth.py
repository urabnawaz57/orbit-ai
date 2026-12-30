import hmac
import os
from datetime import datetime, timedelta, timezone

import jwt
from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field

router = APIRouter()
SESSION_COOKIE = "admin_token"
SESSION_TTL_SECONDS = 2 * 60 * 60


class LoginRequest(BaseModel):
    password: str = Field(min_length=1, max_length=256)


def _secret() -> str:
    secret = os.getenv("JWT_SECRET", "")
    if len(secret) < 32:
        raise HTTPException(status_code=503, detail="Admin authentication is not configured.")
    return secret


def verify_admin_session(request: Request) -> dict:
    password = os.getenv("ADMIN_PASSWORD", "")
    token = request.cookies.get(SESSION_COOKIE)
    if not password or not token:
        raise HTTPException(status_code=401, detail="Admin authentication required.")
    try:
        payload = jwt.decode(token, _secret(), algorithms=["HS256"], issuer="falctrust-admin")
    except jwt.InvalidTokenError as exc:
        raise HTTPException(status_code=401, detail="Admin session is invalid or expired.") from exc
    if payload.get("role") != "superadmin":
        raise HTTPException(status_code=403, detail="Admin privileges required.")
    return payload


@router.post("/login")
async def admin_login(data: LoginRequest, response: Response):
    configured_password = os.getenv("ADMIN_PASSWORD", "")
    if not configured_password or not hmac.compare_digest(data.password, configured_password):
        raise HTTPException(status_code=401, detail="Invalid credentials.")
    secret = _secret()
    now = datetime.now(timezone.utc)
    token = jwt.encode({
        "sub": "master-admin", "role": "superadmin", "iss": "falctrust-admin",
        "iat": now, "exp": now + timedelta(seconds=SESSION_TTL_SECONDS),
    }, secret, algorithm="HS256")
    secure = os.getenv("ENVIRONMENT", "production").lower() not in {"development", "dev", "test"}
    response.set_cookie(
        key=SESSION_COOKIE, value=token, httponly=True, secure=secure,
        samesite="none" if secure else "lax", max_age=SESSION_TTL_SECONDS,
        path="/",
    )
    return {"status": "success"}


@router.get("/session")
async def admin_session(request: Request):
    verify_admin_session(request)
    return {"authenticated": True}


@router.post("/logout")
async def admin_logout(response: Response):
    response.delete_cookie(SESSION_COOKIE, path="/")
    return {"ok": True}
