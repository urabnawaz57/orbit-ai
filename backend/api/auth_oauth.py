# File: backend/api/auth_oauth.py
# Purpose: OAuth endpoints (Google ID-token flow)
# Version: 1.0.0
# Dependencies: fastapi, pydantic, oauth_google_service, jwt_handler

import logging
from typing import Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from backend.services.oauth_google_service import (
    verify_google_id_token, find_or_create_user,
)
from backend.auth.jwt_handler import create_access_token

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/auth/oauth", tags=["OAuth"])


class GoogleLoginRequest(BaseModel):
    id_token: str


@router.get("/health")
async def health():
    return {"ok": True, "service": "oauth", "version": "1.0.0"}


@router.post("/google")
async def google_login(req: GoogleLoginRequest):
    if not req.id_token:
        raise HTTPException(status_code=400, detail="missing_id_token")

    try:
        profile = verify_google_id_token(req.id_token)
    except ValueError as exc:
        raise HTTPException(status_code=401, detail=str(exc))

    try:
        result = find_or_create_user(profile)
    except Exception as exc:
        logger.exception("find_or_create_user crashed")
        raise HTTPException(status_code=500, detail="user_lookup_failed")

    if not result.get("ok"):
        err = result.get("error", "oauth_failed")
        status = 403 if err == "account_blocked" else 400
        raise HTTPException(status_code=status, detail=err)

    user = result["user"]
    try:
        # Signature: create_access_token(user_id, email, role)
        token = create_access_token(
            str(user.get("id")),
            str(user.get("email")),
            str(user.get("role", "user")),
        )
    except Exception as exc:
        logger.exception("token issue failed")
        raise HTTPException(status_code=500, detail="token_issue_failed")

    return {
        "ok": True,
        "created": bool(result.get("created")),
        "token": token,
        "user": {
            "id": user.get("id"),
            "email": user.get("email"),
            "full_name": user.get("full_name"),
            "role": user.get("role", "user"),
            "kyc_status": user.get("kyc_status"),
            "trust_score": user.get("trust_score"),
            "email_verified": user.get("email_verified"),
        },
    }
