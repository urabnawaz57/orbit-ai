import os

from fastapi import APIRouter, Header, HTTPException
from supabase import create_client

from backend.services import database_service

router = APIRouter()


@router.post("/sync")
async def sync_profile(authorization: str = Header(default="")):
    if not authorization.lower().startswith("bearer "):
        raise HTTPException(status_code=401, detail="A valid sign-in session is required.")

    url = os.getenv("SUPABASE_URL", "").strip()
    anon_key = os.getenv("SUPABASE_ANON_KEY", "").strip()
    if not url or not anon_key:
        raise HTTPException(status_code=503, detail="Authentication service is unavailable.")

    try:
        verified = create_client(url, anon_key).auth.get_user(authorization[7:].strip())
        auth_user = verified.user
    except Exception as exc:
        raise HTTPException(status_code=401, detail="The sign-in session is invalid.") from exc

    if not auth_user or not getattr(auth_user, "email_confirmed_at", None):
        raise HTTPException(status_code=403, detail="Verify your email before syncing your profile.")

    metadata = auth_user.user_metadata or {}
    email = auth_user.email or ""
    client = database_service.get_supabase_client()
    if client is None:
        raise HTTPException(status_code=503, detail="Profile service is unavailable.")

    try:
        result = client.rpc("sync_user_profile", {
            "p_user_id": auth_user.id,
            "p_email": email,
            "p_full_name": metadata.get("full_name") or metadata.get("name") or email.split("@", 1)[0],
            "p_company_name": metadata.get("company_name") or "",
        }).execute()
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Could not synchronize the account profile.") from exc
    profile = (result.data or [None])[0]
    if not profile:
        raise HTTPException(status_code=503, detail="Profile synchronization returned no account.")
    return {
        "id": profile["id"],
        "email": profile["email"],
        "full_name": profile["full_name"],
        "company_name": profile.get("company_name") or "",
        "plan": profile.get("plan") or "Free Trial",
        "scans_used": profile.get("scans_used") or 0,
        "scans_limit": profile.get("scans_limit") or 15,
    }
