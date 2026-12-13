import os, logging
from datetime import datetime, timedelta, timezone
from fastapi import APIRouter, HTTPException, Header
from pydantic import BaseModel
from typing import Optional
from backend.services import database_service
logger = logging.getLogger(__name__)
router = APIRouter()
KEY = os.getenv("ORBIT_ADMIN_PASSWORD", "OrbitMaster@2026!")
PLANS = {"free": (50, None), "basic": (150, 30), "pro": (400, 30),
         "business": (1000, 30), "annual_pro": (4800, 365)}

def sb():
    c = database_service.get_supabase_client()
    if not c: raise HTTPException(500, "DB unavailable")
    return c

def auth(k):
    if k != KEY: raise HTTPException(403, "Master key required.")

def _safe_count(table, query_builder):
    """Execute count query; return 0 if table doesn't exist."""
    try:
        res = query_builder.execute()
        return res.count or 0
    except Exception:
        return 0

def _safe_query(query_builder):
    """Execute data query; return [] if table doesn't exist."""
    try:
        res = query_builder.execute()
        return res.data or []
    except Exception:
        return []

@router.get("/overview")
async def overview(x_admin_key: str = Header(None)):
    auth(x_admin_key); c = sb()
    users = _safe_query(c.table("users").select(
        "id,email,full_name,company_name,plan,status,is_blocked,blocked_reason,"
        "scans_used,scans_limit,created_at,last_login,role,subscription_end_date"
    ).order("created_at", desc=True))
    trades = _safe_count(None, c.table("global_trade_intelligence").select("id", count="exact"))
    pend = _safe_count(None, c.table("payments").select("id", count="exact").eq("status", "Pending"))
    threads = _safe_count(None, c.table("support_threads").select("id", count="exact").eq("status", "open"))
    active = sum(1 for u in users if not u.get("is_blocked"))
    blocked = sum(1 for u in users if u.get("is_blocked"))
    return {"stats": {"total": len(users), "active": active, "blocked": blocked,
                      "trades": trades, "pending": pend, "openThreads": threads},
            "users": users}

@router.get("/users")
async def users(x_admin_key: str = Header(None)):
    auth(x_admin_key)
    return {"users": _safe_query(sb().table("users").select("*").order("created_at", desc=True))}

class BlockReq(BaseModel):
    blocked: bool
    reason: Optional[str] = ""

@router.post("/users/{uid}/block")
async def block(uid: str, r: BlockReq, x_admin_key: str = Header(None)):
    auth(x_admin_key)
    sb().table("users").update({
        "is_blocked": r.blocked,
        "blocked_reason": r.reason if r.blocked else None,
        "blocked_at": datetime.now(timezone.utc).isoformat() if r.blocked else None
    }).eq("id", uid).execute()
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
    rows = _safe_query(c.table("global_trade_intelligence").select("*").order("created_at", desc=True).limit(300))
    umap = {u["id"]: u.get("email") for u in _safe_query(c.table("users").select("id,email"))}
    for r in rows: r["user_email"] = umap.get(r.get("user_id"), "unknown")
    return {"trades": rows}

@router.get("/support/threads")
async def threads(x_admin_key: str = Header(None)):
    auth(x_admin_key); c = sb()
    th = _safe_query(c.table("support_threads").select("*").order("last_message_at", desc=True))
    if not th: return {"threads": []}
    umap = {u["id"]: (u.get("full_name") or u.get("email")) for u in _safe_query(c.table("users").select("id,email,full_name"))}
    for t in th:
        t["user_name"] = umap.get(t.get("user_id"), "unknown")
        last = _safe_query(c.table("support_messages").select("body,sender,created_at").eq("thread_id", t["id"]).order("created_at", desc=True).limit(1))
        t["last"] = last[0] if last else None
    return {"threads": th}

@router.get("/support/threads/{tid}/messages")
async def messages(tid: str, x_admin_key: str = Header(None)):
    auth(x_admin_key); c = sb()
    msgs = _safe_query(c.table("support_messages").select("*").eq("thread_id", tid).order("created_at"))
    try: c.table("support_threads").update({"unread_admin": 0}).eq("id", tid).execute()
    except Exception: pass
    return {"messages": msgs}

class ReplyReq(BaseModel):
    body: str

@router.post("/support/threads/{tid}/reply")
async def reply(tid: str, r: ReplyReq, x_admin_key: str = Header(None)):
    auth(x_admin_key); c = sb()
    try:
        c.table("support_messages").insert({"thread_id": tid, "sender": "admin", "body": r.body}).execute()
        th = _safe_query(c.table("support_threads").select("unread_user").eq("id", tid))
        c.table("support_threads").update({
            "unread_user": (th[0].get("unread_user") or 0) + 1,
            "last_message_at": datetime.now(timezone.utc).isoformat()
        }).eq("id", tid).execute()
    except Exception as e:
        raise HTTPException(500, f"Reply failed: {e}")
    return {"ok": True}

@router.get("/payments")
async def payments(x_admin_key: str = Header(None)):
    auth(x_admin_key); c = sb()
    rows = _safe_query(c.table("payments").select("*").order("created_at", desc=True))
    umap = {u["id"]: u.get("email") for u in _safe_query(c.table("users").select("id,email"))}
    for r in rows:
        if r.get("user_id"):
            r["user_email"] = umap.get(r.get("user_id"), r.get("user_email", "unknown"))
    return {"payments": rows}

class NoteReq(BaseModel):
    note: Optional[str] = ""

@router.post("/payments/{pid}/approve")
async def approve(pid: str, x_admin_key: str = Header(None)):
    auth(x_admin_key); c = sb()
    pr = _safe_query(c.table("payments").select("*").eq("id", pid))
    if not pr: raise HTTPException(404, "Payment not found")
    p = pr[0]
    if (p.get("status") or "").lower() != "pending":
        raise HTTPException(400, "Payment already processed")
    user_id = p.get("user_id")
    user_email = p.get("user_email")
    plan_id = str(p.get("plan_id", "free")).lower()
    limit, days = PLANS.get(plan_id, (50, None))
    if not user_id and user_email:
        u = _safe_query(c.table("users").select("id").eq("email", user_email).limit(1))
        if u: user_id = u[0]["id"]
    if not user_id:
        raise HTTPException(404, "User not found for this payment")
    c.table("users").update({
        "plan": plan_id, "scans_limit": limit, "scans_used": 0,
        "subscription_end_date": (datetime.now(timezone.utc) + timedelta(days=days)).isoformat() if days else None
    }).eq("id", user_id).execute()
    c.table("payments").update({
        "status": "Approved",
        "reviewed_at": datetime.now(timezone.utc).isoformat()
    }).eq("id", pid).execute()
    # Notification (safe - won't break approval if insert fails)
    try:
        c.table("notifications").insert({
            "user_id": user_id, "kind": "approval",
            "title": f"Package Approved: {plan_id}",
            "body": f"Your {plan_id} plan is active for {days or 'lifetime'} days. Quota: {limit} scans.",
            "link": "/dashboard/billing"
        }).execute()
    except Exception as e:
        logger.warning(f"approval notification failed: {e}")
    return {"ok": True}

@router.post("/payments/{pid}/reject")
async def reject(pid: str, r: NoteReq, x_admin_key: str = Header(None)):
    auth(x_admin_key)
    c = sb()
    pr = _safe_query(c.table("payments").select("*").eq("id", pid).eq("status", "Pending"))
    if not pr: raise HTTPException(404, "Pending payment not found")
    p = pr[0]
    c.table("payments").update({
        "status": "Rejected", "admin_note": r.note,
        "reviewed_at": datetime.now(timezone.utc).isoformat()
    }).eq("id", pid).execute()
    try:
        if p.get("user_id"):
            c.table("notifications").insert({
                "user_id": p["user_id"], "kind": "rejection",
                "title": "Payment Rejected",
                "body": f"Your payment for {p.get('plan_id')} was rejected. {r.note or 'Contact support.'}",
                "link": "/dashboard/billing"
            }).execute()
    except Exception as e:
        logger.warning(f"rejection notification failed: {e}")
    return {"ok": True}