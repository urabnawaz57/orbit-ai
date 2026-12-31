import logging
from datetime import datetime, timezone
from fastapi import APIRouter, HTTPException, Request, BackgroundTasks
from pydantic import BaseModel
from typing import Optional
from backend.services import database_service
from backend.api.admin_auth import verify_admin_session
from backend.integrations.email_service import send_payment_decision, send_support_reply

logger = logging.getLogger(__name__)
router = APIRouter()
PLANS = {
    "free_trial": 15, "starter_pack": 200, "growth_pack": 500,
    "business_pro": 1000, "custom_enterprise": 10000,
}

def sb():
    c = database_service.get_supabase_client()
    if not c: raise HTTPException(500, "DB unavailable")
    return c

def auth(request: Request):
    return verify_admin_session(request)

def _q(qb):
    try:
        return qb.execute().data or []
    except Exception as e:
        logger.exception("master_admin query failed")
        raise HTTPException(status_code=503, detail="Admin data service unavailable.") from e

def _count(qb):
    try:
        return qb.execute().count or 0
    except Exception as e:
        logger.exception("master_admin count query failed")
        raise HTTPException(status_code=503, detail="Admin data service unavailable.") from e

@router.get("/overview")
async def overview(request: Request):
    auth(request); c = sb()
    users = _q(c.table("users").select(
        "id,email,full_name,company_name,plan,status,is_blocked,blocked_reason,"
        "scans_used,scans_limit,created_at,last_login,role,subscription_end_date"
    ).order("created_at", desc=True))
    trades = _count(c.table("global_trade_intelligence").select("id", count="exact"))
    pend = _count(c.table("payment_requests").select("id", count="exact").eq("status", "pending"))
    threads = _count(c.table("support_threads").select("id", count="exact").eq("status", "open"))
    active = sum(1 for u in users if not u.get("is_blocked"))
    blocked = sum(1 for u in users if u.get("is_blocked"))
    return {"stats": {"total": len(users), "active": active, "blocked": blocked,
                      "trades": trades, "pending": pend, "openThreads": threads}, "users": users}

@router.get("/users")
async def users(request: Request):
    auth(request); return {"users": _q(sb().table("users").select("*").order("created_at", desc=True))}

class BlockReq(BaseModel):
    blocked: bool
    reason: Optional[str] = ""

@router.post("/users/{uid}/block")
async def block(uid: str, r: BlockReq, request: Request):
    auth(request)
    sb().table("users").update({"is_blocked": r.blocked,
        "blocked_reason": r.reason if r.blocked else None,
        "blocked_at": datetime.now(timezone.utc).isoformat() if r.blocked else None}).eq("id", uid).execute()
    return {"ok": True}

class PlanReq(BaseModel):
    plan: str
    scans_limit: Optional[int] = None
    reset_used: bool = True

@router.post("/users/{uid}/plan")
async def plan(uid: str, r: PlanReq, request: Request):
    auth(request)
    if r.plan not in PLANS:
        raise HTTPException(422, "Unknown credit plan.")
    limit = PLANS[r.plan]
    if r.scans_limit is not None: limit = r.scans_limit
    payload = {"plan": r.plan, "scans_limit": limit, "status": "Active",
               "subscription_end_date": None}
    if r.reset_used: payload["scans_used"] = 0
    sb().table("users").update(payload).eq("id", uid).execute()
    return {"ok": True}

@router.get("/trades")
async def trades(request: Request):
    auth(request); c = sb()
    rows = _q(c.table("global_trade_intelligence").select("*").order("created_at", desc=True).limit(300))
    umap = {u["id"]: u.get("email") for u in _q(c.table("users").select("id,email"))}
    for r in rows: r["user_email"] = umap.get(r.get("user_id"), "unknown")
    return {"trades": rows}

@router.get("/support/threads")
async def threads(request: Request):
    auth(request); c = sb()
    th = _q(c.table("support_threads").select("*").order("last_message_at", desc=True))
    umap = {u["id"]: (u.get("full_name") or u.get("email")) for u in _q(c.table("users").select("id,email,full_name"))}
    for t in th:
        t["user_name"] = umap.get(t.get("user_id"), "unknown")
        last = _q(c.table("support_messages").select("body,sender,created_at").eq("thread_id", t["id"]).order("created_at", desc=True).limit(1))
        t["last"] = last[0] if last else None
    return {"threads": th}

@router.get("/support/threads/{tid}/messages")
async def messages(tid: str, request: Request):
    auth(request); c = sb()
    msgs = _q(c.table("support_messages").select("*").eq("thread_id", tid).order("created_at"))
    for msg in msgs:
        path = msg.get("attachment_path")
        if path:
            try:
                signed = c.storage.from_("support-attachments").create_signed_url(path, 3600)
                msg["attachment_url"] = signed.get("signedURL") or signed.get("signed_url")
            except Exception as exc:
                logger.warning("Support image URL could not be signed: %s", exc)
    try: c.table("support_threads").update({"unread_admin": 0}).eq("id", tid).execute()
    except Exception: pass
    return {"messages": msgs}

class ReplyReq(BaseModel):
    body: str

@router.post("/support/threads/{tid}/reply")
async def reply(tid: str, r: ReplyReq, request: Request, background_tasks: BackgroundTasks):
    auth(request); c = sb()
    c.table("support_messages").insert({"thread_id": tid, "sender": "admin", "body": r.body}).execute()
    th = _q(c.table("support_threads").select("user_id,unread_user").eq("id", tid)) or [{}]
    c.table("support_threads").update({"unread_user": (th[0].get("unread_user") or 0) + 1,
        "last_message_at": datetime.now(timezone.utc).isoformat()}).eq("id", tid).execute()
    _notify(c, th[0].get("user_id"), "support_reply", "New support reply", r.body)
    if th[0].get("user_id"):
        profile = _q(c.table("users").select("email,full_name").eq("id", th[0]["user_id"]).limit(1))
        if profile and profile[0].get("email"):
            background_tasks.add_task(
                send_support_reply, profile[0]["email"], profile[0].get("full_name"), r.body
            )
    return {"ok": True}

@router.get("/payments")
async def payments(request: Request):
    auth(request); c = sb()
    rows = _q(c.table("payment_requests").select("*").order("created_at", desc=True))
    umap = {u["id"]: u.get("email") for u in _q(c.table("users").select("id,email"))}
    for r in rows:
        if r.get("user_id"): r["user_email"] = umap.get(r.get("user_id"), r.get("user_email", "unknown"))
        r.setdefault("plan_name", str(r.get("plan_id", "")).title())
        stored_path = str(r.get("screenshot_url") or "")
        if stored_path.startswith("payment-proofs/"):
            try:
                signed = c.storage.from_("payment-proofs").create_signed_url(
                    stored_path.removeprefix("payment-proofs/"), 3600)
                r["screenshot"] = signed.get("signedURL") or signed.get("signed_url") or ""
            except Exception as exc:
                logger.warning("Payment screenshot URL could not be signed: %s", exc)
                r["screenshot"] = ""
        else:
            r["screenshot"] = stored_path
    return {"payments": rows}

class NoteReq(BaseModel):
    note: Optional[str] = ""

def _notify(c, user_id, kind, title, body):
    try:
        if user_id:
            c.table("notifications").insert({"user_id": user_id, "kind": kind, "title": title,
                "body": body, "link": "/dashboard/billing"}).execute()
    except Exception as e: logger.warning(f"notify failed: {e}")

@router.post("/payments/{pid}/approve")
async def approve(pid: str, request: Request, background_tasks: BackgroundTasks):
    auth(request); c = sb()
    try:
        # The service-role client invokes a single database transaction: it locks the
        # pending request, validates its persisted credits/price, stacks the balance,
        # marks approval, and inserts the user notification atomically.
        result = c.rpc("approve_payment_request", {"p_payment_id": pid}).execute()
    except Exception as exc:
        logger.exception("Atomic payment approval failed for request %s", pid)
        raise HTTPException(
            409,
            "Approval was not applied. Confirm migration 0037 is installed and the payment is still pending.",
        ) from exc
    data = result.data or {}
    if isinstance(data, list):
        data = data[0] if data else {}
    if not data.get("ok"):
        raise HTTPException(409, "Approval was not applied; the request is no longer pending or its price is invalid.")
    user_id = data.get("user_id")
    profile = _q(c.table("users").select("email,full_name").eq("id", user_id).limit(1)) if user_id else []
    if profile and profile[0].get("email"):
        background_tasks.add_task(
            send_payment_decision, profile[0]["email"], profile[0].get("full_name"),
            data.get("plan_id", "Your purchase"), data.get("credits", 0), True,
        )
    return data

@router.post("/payments/{pid}/reject")
async def reject(pid: str, r: NoteReq, background_tasks: BackgroundTasks, request: Request):
    auth(request); c = sb()
    pr = _q(c.table("payment_requests").select("*").eq("id", pid).eq("status", "pending"))
    if not pr: raise HTTPException(404, "Pending payment not found")
    p = pr[0]
    updated = c.table("payment_requests").update({"status": "rejected", "admin_note": r.note,
        "reviewed_at": datetime.now(timezone.utc).isoformat()}).eq("id", pid).eq("status", "pending").execute()
    if not updated.data:
        raise HTTPException(409, "Payment request was already reviewed.")
    background_tasks.add_task(_notify, c, p.get("user_id"), "rejection", "Payment Rejected",
        f"Your payment for {p.get('plan_id')} was rejected. {r.note or 'Contact support.'}")
    return {"ok": True}