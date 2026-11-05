# File: backend/services/oauth_google_service.py
# Purpose: Verify Google ID tokens + find/create user + issue app JWT
# Version: 1.0.0
# Dependencies: google-auth, os, logging, jwt_handler, supabase_client

import os
import logging
from typing import Any, Dict, Optional

from google.oauth2 import id_token as google_id_token
from google.auth.transport import requests as google_requests

logger = logging.getLogger(__name__)

GOOGLE_CLIENT_ID = os.getenv("GOOGLE_CLIENT_ID", "").strip()


def verify_google_id_token(raw_token: str, client_id: Optional[str] = None) -> Dict[str, Any]:
    """
    Verify a Google ID token (from GIS / One Tap / Sign in with Google).
    Returns decoded claims dict on success. Raises ValueError on failure.
    """
    if not raw_token or not isinstance(raw_token, str):
        raise ValueError("empty_id_token")

    aud = (client_id or GOOGLE_CLIENT_ID or "").strip()
    if not aud:
        raise ValueError("google_client_id_not_configured")

    try:
        claims = google_id_token.verify_oauth2_token(
            raw_token, google_requests.Request(), aud
        )
    except Exception as exc:
        logger.warning("google id_token verification failed: %s", exc)
        raise ValueError("invalid_google_token")

    iss = claims.get("iss", "")
    if iss not in ("accounts.google.com", "https://accounts.google.com"):
        raise ValueError("invalid_issuer")

    email = (claims.get("email") or "").strip().lower()
    if not email:
        raise ValueError("email_missing")
    if not claims.get("email_verified", False):
        raise ValueError("email_not_verified")

    return {
        "sub": claims.get("sub"),
        "email": email,
        "email_verified": True,
        "name": claims.get("name") or email.split("@")[0],
        "picture": claims.get("picture"),
        "locale": claims.get("locale"),
        "given_name": claims.get("given_name"),
        "family_name": claims.get("family_name"),
    }


def _get_supabase():
    try:
        from backend.db.supabase_client import get_supabase as get_supabase_client
        return get_supabase_client()
    except Exception as exc:
        logger.warning("supabase client unavailable: %s", exc)
        return None


def _find_user_by_email(client, email: str) -> Optional[Dict[str, Any]]:
    try:
        res = (client.table("users")
               .select("*")
               .eq("email", email)
               .limit(1)
               .execute())
    except Exception as exc:
        logger.warning("find_user_by_email failed: %s", exc)
        return None
    data = getattr(res, "data", None) or []
    if isinstance(data, list) and data:
        return data[0]
    return None


def _create_user_from_google(client, profile: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """
    Create a user record from Google profile. Uses a random local password
    (Google users don't need it; login is via OAuth only).
    """
    import secrets
    from passlib.hash import bcrypt

    email = profile["email"]
    full_name = profile.get("name") or email.split("@")[0]
    # Random, unusable-by-user password (OAuth-only login)
    random_pw = secrets.token_urlsafe(32)
    pw_hash = bcrypt.hash(random_pw)[:72]

    row = {
        "email": email,
        "full_name": full_name,
        "country": "PK",  # default; user can update later
        "role": "user",
        "kyc_status": "pending",
        "kyc_level": "none",
        "trust_score": 50,
        "email_verified": True,
        "password_hash": pw_hash,
    }

    try:
        res = client.table("users").insert(row).execute()
    except Exception as exc:
        logger.warning("create_user_from_google failed: %s", exc)
        return None
    data = getattr(res, "data", None) or []
    if isinstance(data, list) and data:
        return data[0]
    return None


def find_or_create_user(profile: Dict[str, Any], client=None) -> Dict[str, Any]:
    """
    Given a verified Google profile, find existing user by email or create.
    Returns { ok, created, user, error }.
    """
    if not isinstance(profile, dict) or not profile.get("email"):
        return {"ok": False, "error": "invalid_profile"}

    if client is None:
        client = _get_supabase()
    if client is None:
        return {"ok": False, "error": "supabase_not_configured"}

    existing = _find_user_by_email(client, profile["email"])
    if existing:
        if existing.get("is_blocked"):
            return {"ok": False, "error": "account_blocked", "user": existing}
        return {"ok": True, "created": False, "user": existing}

    created = _create_user_from_google(client, profile)
    if not created:
        return {"ok": False, "error": "user_creation_failed"}
    return {"ok": True, "created": True, "user": created}
