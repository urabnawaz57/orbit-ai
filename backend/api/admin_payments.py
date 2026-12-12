from fastapi import APIRouter, Depends, HTTPException
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from datetime import datetime, timedelta, timezone
import jwt
import os
import logging
from backend.services import database_service

router = APIRouter()
security = HTTPBearer()
logger = logging.getLogger(__name__)
JWT_SECRET = os.getenv("JWT_SECRET", "super-secret-enterprise-jwt-key")

PLAN_SCANS = {"free": 50, "basic": 150, "pro": 400, "business": 1000, "annual_pro": 4800}

async def verify_admin(credentials: HTTPAuthorizationCredentials = Depends(security)):
    try:
        payload = jwt.decode(credentials.credentials, JWT_SECRET, algorithms=["HS256"])
        if payload.get("role") != "superadmin":
            raise HTTPException(status_code=403, detail="Admin privileges required")
        return payload
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=401, detail="Token expired")
    except jwt.InvalidTokenError:
        raise HTTPException(status_code=401, detail="Invalid token")

@router.get("/payments/pending")
async def get_pending_payments(admin=Depends(verify_admin)):
    supabase = database_service.get_supabase_client()
    if not supabase:
        raise HTTPException(status_code=500, detail="Database connection failed")
    try:
        res = supabase.table('payments').select('*').eq('status', 'Pending').order('created_at', desc=True).execute()
        return {"pending_payments": res.data}
    except Exception as e:
        logger.error(f"Error fetching pending payments: {e}")
        raise HTTPException(status_code=500, detail="Failed to fetch payments")

@router.post("/payments/approve/{payment_id}")
async def approve_payment(payment_id: str, admin=Depends(verify_admin)):
    supabase = database_service.get_supabase_client()
    if not supabase:
        raise HTTPException(status_code=500, detail="Database connection failed")
    try:
        payment_res = supabase.table('payments').select('*').eq('id', payment_id).execute()
        if not payment_res.data:
            raise HTTPException(status_code=404, detail="Payment not found")
        payment = payment_res.data[0]
        if payment['status'] != 'Pending':
            raise HTTPException(status_code=400, detail="Payment is already processed")
        user_email = payment['user_email']
        plan_id = str(payment['plan_id']).lower()
        days_to_add = 365 if plan_id == 'annual_pro' else 30
        new_expiry = (datetime.now(timezone.utc) + timedelta(days=days_to_add)).isoformat()
        fields = {
            "plan": plan_id,
            "subscription_end_date": new_expiry,
            "scans_limit": PLAN_SCANS.get(plan_id, 50),
            "scans_used": 0,
        }
        q = supabase.table('users')
        if payment.get('user_id'):
            user_update = q.update(fields).eq('id', payment['user_id']).execute()
        else:
            user_update = q.update(fields).eq('email', user_email).execute()
        if not user_update.data:
            raise Exception("User not found or failed to update user plan")
        supabase.table('payments').update({"status": "Approved"}).eq('id', payment_id).execute()
        return {"status": "success", "message": f"Payment approved. {user_email} upgraded to {plan_id}."}
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Approval Transaction Failed: {e}")
        raise HTTPException(status_code=500, detail="Failed to approve payment securely.")

@router.post("/payments/reject/{payment_id}")
async def reject_payment(payment_id: str, admin=Depends(verify_admin)):
    supabase = database_service.get_supabase_client()
    if not supabase:
        raise HTTPException(status_code=500, detail="Database connection failed")
    try:
        res = supabase.table('payments').update({"status": "Rejected"}).eq('id', payment_id).eq('status', 'Pending').execute()
        if not res.data:
            raise HTTPException(status_code=404, detail="Pending payment not found")
        return {"status": "success", "message": "Payment rejected successfully."}
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error rejecting payment: {e}")
        raise HTTPException(status_code=500, detail="Failed to reject payment")