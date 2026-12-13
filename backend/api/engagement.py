import logging
from datetime import datetime, timezone
from fastapi import APIRouter, HTTPException, Depends, Body
from pydantic import BaseModel
from typing import Optional
from backend.services import database_service
from backend.api.ai_trade_integration import get_current_user

logger = logging.getLogger(__name__)
router = APIRouter()

def sb():
    c = database_service.get_supabase_client()
    if not c:
        raise HTTPException(500, "DB unavailable")
    return c

class SupportMsg(BaseModel):
    body: str
    subject: Optional[str] = "Support"

@router.post("/support/message")
async def send_support(m: SupportMsg, user_id: str = Depends(get_current_user)):
    c = sb()
    th = (c.table("support_threads").select("id,unread_admin").eq("user_id", user_id).eq("status", "open").order("created_at", desc=True).limit(1).execute()).data or []
    if th:
        tid = th[0]["id"]
        unread = (th[0].get("unread_admin") or 0) + 1
        c.table("support_threads").update({"unread_admin": unread, "last_message_at": datetime.now(timezone.utc).isoformat()}).eq("id", tid).execute()
    else:
        ins = (c.table("support_threads").insert({"user_id": user_id, "subject": m.subject, "unread_admin": 1}).execute()).data
        tid = ins[0]["id"]
    c.table("support_messages").insert({"thread_id": tid, "sender": "user", "body": m.body}).execute()
    return {"ok": True, "thread_id": tid}

@router.get("/support/mine")
async def my_support(user_id: str = Depends(get_current_user)):
    c = sb()
    th = (c.table("support_threads").select("*").eq("user_id", user_id).order("last_message_at", desc=True).execute()).data or []
    for t in th:
        t["messages"] = (c.table("support_messages").select("*").eq("thread_id", t["id"]).order("created_at").execute()).data or []
    return {"threads": th}

class PayReq(BaseModel):
    plan_id: str
    plan_name: str
    amount_usd: float
    method: str
    transaction_id: str
    screenshot: Optional[str] = ""

@router.post("/payment/request")
async def request_payment(p: PayReq, user_id: str = Depends(get_current_user)):
    c = sb()
    e = c.table("users").select("email").eq("id", user_id).limit(1).execute()
    user_email = (e.data or [{}])[0].get("email")
    if not user_email:
        raise HTTPException(status_code=400, detail="Profile email missing; contact support.")
    row = {"user_id": user_id, "user_email": user_email, "plan_id": p.plan_id,
           "amount_usd": p.amount_usd, "method": p.method,
           "transaction_id": p.transaction_id, "screenshot_url": p.screenshot,
           "status": "Pending"}
    ins = (c.table("payments").insert(row).execute()).data
    return {"ok": True, "id": ins[0]["id"] if ins else None}

@router.get("/payment/mine")
async def my_payments(user_id: str = Depends(get_current_user)):
    c = sb()
    return {"payments": (c.table("payments").select("*").eq("user_id", user_id).order("created_at", desc=True).execute()).data or []}

@router.get("/notifications/mine")
async def my_notifications(user_id: str = Depends(get_current_user)):
    c = sb()
    r = c.table("notifications").select("id,kind,title,body,link,read,created_at").eq("user_id", user_id).order("created_at", desc=True).limit(50).execute()
    return {"notifications": r.data or []}

@router.post("/notifications/read")
async def mark_notifications_read(payload: dict = Body(default={}), user_id: str = Depends(get_current_user)):
    c = sb()
    ids = payload.get("ids") or []
    q = c.table("notifications").update({"read": True}).eq("user_id", user_id)
    if ids:
        q = q.in_("id", ids)
    q.execute()
    return {"ok": True}