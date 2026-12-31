import os
import logging
from fastapi import APIRouter, Request, HTTPException
from supabase import create_client

try:
    from backend.services import usage_service
except ImportError:
    from services import usage_service

logger = logging.getLogger(__name__)
router = APIRouter()
_sb_client = None

def _sb():
    global _sb_client
    if _sb_client is None:
        _sb_client = create_client(os.getenv("SUPABASE_URL"), os.getenv("SUPABASE_SERVICE_ROLE_KEY"))
    return _sb_client

@router.get("/me")
async def my_usage(request: Request):
    auth = request.headers.get("Authorization", "")
    if not auth.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="No Authorization header found.")
    try:
        u = _sb().auth.get_user(auth[7:])
        if not getattr(u.user, "email_confirmed_at", None):
            raise HTTPException(status_code=403, detail="Verify your email before viewing account usage.")
        uid = u.user.id
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(status_code=401, detail="Invalid session.")
    return usage_service.get_usage(uid)