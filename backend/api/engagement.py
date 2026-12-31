import logging
import hashlib
import os
import uuid
from decimal import Decimal
from datetime import datetime, timezone
from fastapi import APIRouter, HTTPException, Depends, Body, BackgroundTasks, File, Form, UploadFile
from pydantic import BaseModel
from typing import Optional
from backend.services import database_service
from backend.api.ai_trade_integration import get_current_user
from backend.integrations.email_service import send_admin_notification
from backend.services.pricing import purchase_details

logger = logging.getLogger(__name__)
router = APIRouter()


async def _send_payment_admin_alert(email: str, plan_name: str, amount_pkr: int, transaction_id: str):
    recipient = os.getenv("ADMIN_NOTIFICATION_EMAIL") or os.getenv("ADMIN_EMAIL")
    if not recipient:
        logger.warning("payment admin alert not sent: ADMIN_NOTIFICATION_EMAIL is not configured")
        return
    await send_admin_notification(
        recipient, "New payment proof submitted",
        f"{email} submitted {plan_name} (PKR {amount_pkr}) with transaction reference {transaction_id}.",
    )

async def _send_support_admin_alert(email: str, subject: str):
    recipient = os.getenv("ADMIN_NOTIFICATION_EMAIL") or os.getenv("ADMIN_EMAIL")
    if not recipient:
        logger.warning("support admin alert not sent: ADMIN_NOTIFICATION_EMAIL is not configured")
        return
    await send_admin_notification(
        recipient, "New customer support message",
        f"{email} opened or replied to a support thread: {subject}.",
    )

def sb():
    c = database_service.get_supabase_client()
    if not c: raise HTTPException(500, "DB unavailable")
    return c

@router.post("/support/message")
async def send_support(
    background_tasks: BackgroundTasks,
    body: str = Form(...),
    subject: str = Form("Support"),
    attachment: Optional[UploadFile] = File(None),
    user_id: str = Depends(get_current_user),
):
    c = sb()
    body = body.strip()
    if not body and attachment is None:
        raise HTTPException(status_code=422, detail="A message or image is required.")
    attachment_path = None
    uploaded_storage = None
    if attachment is not None:
        mime = (attachment.content_type or "").lower()
        extensions = {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp"}
        if mime not in extensions:
            raise HTTPException(status_code=415, detail="Support attachment must be PNG, JPEG or WebP.")
        content = await attachment.read(5 * 1024 * 1024 + 1)
        if not content:
            raise HTTPException(status_code=400, detail="Support attachment is empty.")
        if len(content) > 5 * 1024 * 1024:
            raise HTTPException(status_code=413, detail="Support attachment exceeds 5 MB.")
        attachment_path = f"{user_id}/{uuid.uuid4().hex}.{extensions[mime]}"
        uploaded_storage = c.storage.from_("support-attachments")
        try:
            uploaded_storage.upload(
                path=attachment_path, file=content,
                file_options={"content-type": mime, "upsert": "false"},
            )
        except Exception as exc:
            logger.exception("Support attachment upload failed")
            raise HTTPException(status_code=502, detail="Support attachment upload failed.") from exc
    try:
        th = (c.table("support_threads").select("id,unread_admin").eq("user_id", user_id).eq("status", "open").order("created_at", desc=True).limit(1).execute()).data or []
        if th:
            tid = th[0]["id"]; unread = (th[0].get("unread_admin") or 0) + 1
            c.table("support_threads").update({"unread_admin": unread, "last_message_at": datetime.now(timezone.utc).isoformat()}).eq("id", tid).execute()
        else:
            ins = (c.table("support_threads").insert({"user_id": user_id, "subject": subject.strip() or "Support", "unread_admin": 1}).execute()).data
            tid = ins[0]["id"]
        c.table("support_messages").insert({
            "thread_id": tid, "sender": "user", "body": body,
            "attachment_path": attachment_path,
        }).execute()
    except Exception as exc:
        if uploaded_storage is not None and attachment_path:
            try:
                uploaded_storage.remove([attachment_path])
            except Exception:
                logger.exception("Orphan support attachment cleanup failed")
        logger.exception("Support message persistence failed")
        if isinstance(exc, HTTPException):
            raise
        raise HTTPException(status_code=502, detail="Could not save support message.") from exc
    profile = c.table("users").select("email").eq("id", user_id).limit(1).execute()
    user_email = (profile.data or [{}])[0].get("email") or "unknown customer"
    background_tasks.add_task(_send_support_admin_alert, user_email, subject.strip() or "Support")
    return {"ok": True, "thread_id": tid}

@router.get("/support/mine")
async def my_support(user_id: str = Depends(get_current_user)):
    c = sb()
    th = (c.table("support_threads").select("*").eq("user_id", user_id).order("last_message_at", desc=True).execute()).data or []
    for t in th:
        t["messages"] = (c.table("support_messages").select("*").eq("thread_id", t["id"]).order("created_at").execute()).data or []
        for message in t["messages"]:
            path = message.get("attachment_path")
            if path:
                try:
                    signed = c.storage.from_("support-attachments").create_signed_url(path, 3600)
                    message["attachment_url"] = signed.get("signedURL") or signed.get("signed_url")
                except Exception as exc:
                    logger.warning("Support attachment URL could not be signed: %s", exc)
    return {"threads": th}


@router.post("/support/read")
async def mark_support_read(user_id: str = Depends(get_current_user)):
    c = sb()
    c.table("support_threads").update({"unread_user": 0}).eq("user_id", user_id).execute()
    return {"ok": True}

@router.post("/payment/request")
async def request_payment(
    plan_id: str = Form(...),
    plan_name: str = Form(...),
    amount_pkr: float = Form(...),
    method: str = Form(...),
    transaction_id: str = Form(...),
    credits_to_add: Optional[int] = Form(None),
    screenshot: UploadFile = File(...),
    background_tasks: BackgroundTasks = None,
    user_id: str = Depends(get_current_user),
):
    c = sb()
    package = purchase_details(plan_id, credits_to_add)
    if not package or Decimal(str(amount_pkr)).quantize(Decimal("0.01")) != package[2] or plan_name != package[0]:
        raise HTTPException(status_code=422, detail="Plan or payment amount is invalid.")
    if method not in {"Meezan", "JazzCash", "Payoneer"}:
        raise HTTPException(status_code=422, detail="Unsupported payment method.")
    transaction_id = transaction_id.strip()
    if not transaction_id:
        raise HTTPException(status_code=422, detail="Transaction reference is required.")
    mime = (screenshot.content_type or "").lower()
    extensions = {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp"}
    if mime not in extensions:
        raise HTTPException(status_code=415, detail="Payment screenshot must be PNG, JPEG or WebP.")
    content = await screenshot.read(10 * 1024 * 1024 + 1)
    if not content:
        raise HTTPException(status_code=400, detail="Payment screenshot is empty.")
    if len(content) > 10 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="Payment screenshot exceeds 10 MB.")
    e = c.table("users").select("email").eq("id", user_id).limit(1).execute()
    user_email = (e.data or [{}])[0].get("email")
    if not user_email:
        raise HTTPException(status_code=400, detail="Profile email missing; contact support.")
    pending = c.table("payment_requests").select("id").eq("user_id", user_id).eq("status", "pending").limit(1).execute()
    if pending.data:
        raise HTTPException(status_code=409, detail="A payment request is already awaiting review.")
    proof_path = "%s/%s.%s" % (
        user_id, hashlib.sha256(content).hexdigest()[:20] + "-" + uuid.uuid4().hex,
        extensions[mime],
    )
    storage = c.storage.from_("payment-proofs")
    try:
        storage.upload(
            path=proof_path, file=content,
            file_options={"content-type": mime, "upsert": "false"},
        )
    except Exception as exc:
        logger.exception("Payment screenshot upload failed")
        raise HTTPException(status_code=502, detail="Payment screenshot upload failed.") from exc
    row = {
        "user_id": user_id, "plan_id": plan_id,
        "plan_name": package[0], "amount_pkr": float(package[2]),
        "method": method,
        "transaction_id": transaction_id.strip(),
        "screenshot_url": "payment-proofs/" + proof_path, "status": "pending",
        "credits_to_add": package[1], "credits": package[1],
    }
    try:
        ins = c.table("payment_requests").insert(row).execute()
        if not ins.data:
            raise RuntimeError("Payment request insert returned no saved row.")
    except Exception as exc:
        try:
            storage.remove([proof_path])
        except Exception:
            logger.exception("Orphan payment screenshot cleanup failed")
        if "payment_requests_one_pending_per_user" in str(exc) or "23505" in str(exc):
            raise HTTPException(status_code=409, detail="A payment request is already awaiting review.") from exc
        logger.exception("Payment request insert failed")
        raise HTTPException(status_code=502, detail="Could not save the payment request.") from exc
    if background_tasks is not None:
        background_tasks.add_task(
            _send_payment_admin_alert, user_email, package[0], amount_pkr, transaction_id.strip()
        )
    return {"ok": True, "id": ins.data[0]["id"] if ins.data else None}

@router.get("/payment/mine")
async def my_payments(user_id: str = Depends(get_current_user)):
    c = sb()
    return {"payments": (c.table("payment_requests").select("*").eq("user_id", user_id).order("created_at", desc=True).execute()).data or []}

@router.get("/notifications/mine")
async def my_notifications(user_id: str = Depends(get_current_user)):
    c = sb()
    r = c.table("notifications").select("id,kind,title,body,link,read,created_at").eq("user_id", user_id).order("created_at", desc=True).limit(50).execute()
    return {"notifications": r.data or []}

@router.post("/notifications/read")
async def mark_read(payload: dict = Body(default={}), user_id: str = Depends(get_current_user)):
    c = sb()
    ids = payload.get("ids") or []
    q = c.table("notifications").update({"read": True}).eq("user_id", user_id)
    if ids: q = q.in_("id", ids)
    q.execute()
    return {"ok": True}