from fastapi import APIRouter, Depends, HTTPException, BackgroundTasks, Request
from datetime import datetime, timezone
import os, asyncio, logging
from backend.services import database_service
from backend.api.admin_auth import verify_admin_session

router = APIRouter()
logger = logging.getLogger(__name__)

async def verify_admin(request: Request):
    return verify_admin_session(request)

async def _notify(user_id, user_email, kind, title, body, link="/dashboard/billing"):
    try:
        sb = database_service.get_supabase_client()
        if sb and user_id:
            sb.table("notifications").insert({"user_id": user_id, "kind": kind, "title": title, "body": body, "link": link}).execute()
    except Exception as e:
        logger.error(f"notification insert failed: {e}")
    try:
        import resend
        api_key = os.getenv("RESEND_API_KEY")
        if api_key and user_email:
            resend.api_key = api_key
            front = os.getenv("FRONTEND_URL", "https://orbit-ai-2j2xnj3qf-umair-a5d3.vercel.app")
            payload = {"from": os.getenv("FROM_EMAIL", "onboarding@resend.dev"), "to": [user_email],
                       "subject": title, "html": f"<p>{body}</p><p><a href='{front}{link}'>Open FalcTrust</a></p>"}
            await asyncio.to_thread(resend.Emails.send, payload)
    except Exception as e:
        logger.error(f"decision email failed: {e}")

@router.get("/payments/pending")
async def get_pending_payments(admin=Depends(verify_admin)):
    supabase = database_service.get_supabase_client()
    if not supabase:
        raise HTTPException(status_code=500, detail="Database connection failed")
    try:
        res = supabase.table('payment_requests').select('*').eq('status', 'pending').order('created_at', desc=True).execute()
        return {"pending_payments": res.data}
    except Exception as e:
        logger.error(f"Error fetching pending payments: {e}")
        raise HTTPException(status_code=500, detail="Failed to fetch payments")

@router.post("/payments/approve/{payment_id}")
async def approve_payment(payment_id: str, background_tasks: BackgroundTasks, admin=Depends(verify_admin)):
    supabase = database_service.get_supabase_client()
    if not supabase:
        raise HTTPException(status_code=500, detail="Database connection failed")
    try:
        result = supabase.rpc("approve_payment_request", {"p_payment_id": payment_id}).execute()
        data = result.data or {}
        if isinstance(data, list):
            data = data[0] if data else {}
        if not data.get("ok"):
            raise HTTPException(status_code=409, detail="Payment approval failed.")
        return data
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Approval Transaction Failed: {e}")
        raise HTTPException(status_code=500, detail="Failed to approve payment securely.")

@router.post("/payments/reject/{payment_id}")
async def reject_payment(payment_id: str, background_tasks: BackgroundTasks, admin=Depends(verify_admin)):
    supabase = database_service.get_supabase_client()
    if not supabase:
        raise HTTPException(status_code=500, detail="Database connection failed")
    try:
        payment_res = supabase.table('payment_requests').select('*').eq('id', payment_id).eq('status', 'pending').execute()
        if not payment_res.data:
            raise HTTPException(status_code=404, detail="Pending payment not found")
        payment = payment_res.data[0]
        res = supabase.table('payment_requests').update({"status": "rejected", "reviewed_at": datetime.now(timezone.utc).isoformat()}).eq('id', payment_id).eq('status', 'pending').execute()
        if not res.data:
            raise HTTPException(status_code=404, detail="Pending payment not found")
        background_tasks.add_task(_notify, payment.get('user_id'), payment.get('user_email') or '', "rejection",
                                  "Payment Rejected",
                                  f"Your payment for {payment.get('plan_id')} could not be verified. Contact support.")
        return {"status": "success", "message": "Payment rejected successfully."}
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error rejecting payment: {e}")
        raise HTTPException(status_code=500, detail="Failed to reject payment")