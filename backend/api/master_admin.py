import os, logging
from datetime import datetime, timedelta, timezone
from fastapi import APIRouter, HTTPException, Header
from pydantic import BaseModel
from typing import Optional
from backend.services import database_service
logger = logging.getLogger(__name__)
router = APIRouter()
KEY = os.getenv("ORBIT_ADMIN_PASSWORD", "OrbitMaster@2026!")
PLANS = {"free": (50, None), "basic": (150, 30), "pro": (400, 30), "business": (1000, 30), "annual_pro": (4800, 365)}

def sb():
    c = database_service.get_supabase_client()
    if not c: raise HTTPException(500, "DB unavailable")
    return c
def auth(k):
    if k != KEY: raise HTTPException(403, "Master key required.")

@router.get("/overview")
async def overview(x_admin_key: str = Header(None)):
    auth(x_admin_key); c = sb()
    users = (c.table("users").select("id,email,full_name,company_name,plan,status,is_blocked,blocked_reason,scans_used,scans_limit,created_at,last_login,role,subscription_end_date").order("created_at", desc=True).execute()).data or []
    trades = (c.table("global_trade_intelligence").select("id", count="exact").execute()).count or 0
    pend = (c.table("payment_requests").select("id", count="exact").eq("status", "pending").execute()).count or 0
    threads = (c.table("support_threads").select("id", count="exact").eq("status", "open").execute()).count or 0
    active = sum(1 for u in users if not u.get("is_blocked"))
    blocked = sum(1 for u in users if u.get("is_blocked"))
    return {"stats": {"total": len(users), "active": active, "blocked": blocked, "trades": trades, "pending": pend, "openThreads": threads}, "users": users}

@router.get("/users")
async def users(x_admin_key: str = Header(None)):
    auth(x_admin_key)
    return {"users": (sb().table("users").select("*").order("created_at", desc=True).execute()).data or []}

class BlockReq(BaseModel):
    blocked: bool
    reason: Optional[str] = ""
@router.post("/users/{uid}/block")
async def block(uid: str, r: BlockReq, x_admin_key: str = Header(None)):
    auth(x_admin_key)
    sb().table("users").update({"is_blocked": r.blocked, "blocked_reason": r.reason if r.blocked else None,
                                "blocked_at": datetime.now(timezone.utc).isoformat() if r.blocked else None}).eq("id", uid).execute()
    return {"ok": True}

class PlanReq(BaseModel):
    plan: str
    scans_limit: Optional[int] = None
    reset_used: bool = True
@router.post("/users/{uid}/plan")
async def plan(uid: str, r: PlanReq, x_admin_key: str = Header(None)):
    auth(x_admin_key)
    limit, days = PLANS.get(r.plan, (50, None))
    if r.scans_limit is not None: limit = r.scans_limit
    payload = {"plan": r.plan, "scans_limit": limit,
               "subscription_end_date": (datetime.now(timezone.utc) + timedelta(days=days)).isoformat() if days else None}
    if r.reset_used: payload["scans_used"] = 0
    sb().table("users").update(payload).eq("id", uid).execute()
    return {"ok": True}

@router.get("/trades")
async def trades(x_admin_key: str = Header(None)):
    auth(x_admin_key); c = sb()
    rows = (c.table("global_trade_intelligence").select("*").order("created_at", desc=True).limit(300).execute()).data or []
    umap = {u["id"]: u.get("email") for u in (c.table("users").select("id,email").execute()).data or []}
    for r in rows: r["user_email"] = umap.get(r.get("user_id"), "unknown")
    return {"trades": rows}

@router.get("/support/threads")
async def threads(x_admin_key: str = Header(None)):
    auth(x_admin_key); c = sb()
    th = (c.table("support_threads").select("*").order("last_message_at", desc=True).execute()).data or []
    umap = {u["id"]: (u.get("full_name") or u.get("email")) for u in (c.table("users").select("id,email,full_name").execute()).data or []}
    for t in th:
        t["user_name"] = umap.get(t.get("user_id"), "unknown")
        last = (c.table("support_messages").select("body,sender,created_at").eq("thread_id", t["id"]).order("created_at", desc=True).limit(1).execute()).data or []
        t["last"] = last[0] if last else None
    return {"threads": th}

@router.get("/support/threads/{tid}/messages")
async def messages(tid: str, x_admin_key: str = Header(None)):
    auth(x_admin_key); c = sb()
    msgs = (c.table("support_messages").select("*").eq("thread_id", tid).order("created_at").execute()).data or []
    c.table("support_threads").update({"unread_admin": 0}).eq("id", tid).execute()
    return {"messages": msgs}

class ReplyReq(BaseModel):
    body: str
@router.post("/support/threads/{tid}/reply")
async def reply(tid: str, r: ReplyReq, x_admin_key: str = Header(None)):
    auth(x_admin_key); c = sb()
    c.table("support_messages").insert({"thread_id": tid, "sender": "admin", "body": r.body}).execute()
    th = (c.table("support_threads").select("unread_user").eq("id", tid).execute()).data or [{}]
    c.table("support_threads").update({"unread_user": (th[0].get("unread_user") or 0) + 1,
                                       "last_message_at": datetime.now(timezone.utc).isoformat()}).eq("id", tid).execute()
    return {"ok": True}

@router.get("/payments")
async def payments(x_admin_key: str = Header(None)):
    auth(x_admin_key); c = sb()
    rows = (c.table("payment_requests").select("*").order("created_at", desc=True).execute()).data or []
    umap = {u["id"]: u.get("email") for u in (c.table("users").select("id,email").execute()).data or []}
    for r in rows: r["user_email"] = umap.get(r.get("user_id"), "unknown")
    return {"payments": rows}

class NoteReq(BaseModel):
    note: Optional[str] = ""
@router.post("/payments/{pid}/approve")
async def approve(pid: str, x_admin_key: str = Header(None)):
    auth(x_admin_key); c = sb()
    pr = (c.table("payment_requests").select("*").eq("id", pid).execute()).data or []
    if not pr: raise HTTPException(404, "Not found")
    p = pr[0]; limit, days = PLANS.get(p["plan_id"], (50, None))
    c.table("users").update({"plan": p["plan_id"], "scans_limit": limit, "scans_used": 0, "status": "active",
                             "subscription_end_date": (datetime.now(timezone.utc) + timedelta(days=days)).isoformat() if days else None}).eq("id", p["user_id"]).execute()
    c.table("payment_requests").update({"status": "approved", "reviewed_at": datetime.now(timezone.utc).isoformat()}).eq("id", pid).execute()
    return {"ok": True}

@router.post("/payments/{pid}/reject")
async def reject(pid: str, r: NoteReq, x_admin_key: str = Header(None)):
    auth(x_admin_key)
    sb().table("payment_requests").update({"status": "rejected", "admin_note": r.note,
                                           "reviewed_at": datetime.now(timezone.utc).isoformat()}).eq("id", pid).execute()
    return {"ok": True}
