# File: backend/api/admin_list_refresh.py
# Purpose: Admin endpoints for sanctions list refresh
# Version: 1.0.0

from typing import Optional

from fastapi import APIRouter, Header, HTTPException

from backend.services.list_refresh_service import (
    refresh_all_users, last_refresh_summary, refresh_summary,
)

router = APIRouter(prefix="/api/admin/list-refresh", tags=["Admin-List-Refresh"])


@router.get("/health")
async def health():
    return {"ok": True, "service": "list_refresh", "version": "1.0.0"}


@router.get("/summary")
async def summary():
    return {"ok": True, "summary": refresh_summary()}


@router.get("/last")
async def last():
    return last_refresh_summary()


@router.post("/run")
async def run_now(max_users: int = 500,
                  x_user_id: Optional[str] = Header(None)):
    if not x_user_id:
        raise HTTPException(status_code=401, detail="missing_user_id")
    if max_users < 1 or max_users > 5000:
        raise HTTPException(status_code=400, detail="max_users_out_of_range")
    try:
        r = await refresh_all_users(max_users=max_users)
        return r
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)[:200])