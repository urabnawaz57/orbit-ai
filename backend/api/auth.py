import os
from fastapi import APIRouter, Request, Response, HTTPException, Header
from pydantic import BaseModel
import jwt
import bcrypt # Using bcrypt directly
from datetime import datetime, timezone, timedelta
from backend.services import database_service
from backend.core.limiter import limiter

router = APIRouter()
JWT_SECRET = os.getenv("JWT_SECRET", "super-secret-enterprise-jwt-key")

class LoginRequest(BaseModel):
    email: str
    password: str

@router.post("/admin/login")
@limiter.limit("3/minute")
async def admin_login(
    request: Request, 
    data: LoginRequest, 
    response: Response,
    x_device_id: str = Header(default="unknown_device")
):
    supabase = database_service.get_supabase_client()
    ip_address = request.client.host if request.client else "unknown_ip"
    
    # 1. Check if BANNED
    ban_check = supabase.table('banned_entities').select('*').eq('ip_address', ip_address).eq('device_id', x_device_id).execute()
    
    if ban_check.data and ban_check.data[0]['is_blocked']:
        raise HTTPException(status_code=403, detail="SYSTEM COMPROMISED: DEVICE BANNED")

    # 2. Verify Email
    res = supabase.table('system_settings').select('*').eq('admin_email', data.email).execute()
    
    if not res.data:
        raise HTTPException(status_code=401, detail="Invalid credentials")

    stored_hash = res.data[0]['master_password_hash'].encode('utf-8')
    
    # 3. Verify Password using Bcrypt directly
    try:
        password_bytes = data.password.encode('utf-8')[:72]
        is_valid = bcrypt.checkpw(password_bytes, stored_hash)
    except Exception:
        is_valid = False

    if not is_valid:
        # WRONG PASSWORD: Increment attempts or Ban
        if ban_check.data:
            attempts = ban_check.data[0]['attempts'] + 1
            if attempts >= 3:
                supabase.table('banned_entities').update({
                    "attempts": attempts, 
                    "is_blocked": True, 
                    "banned_at": datetime.now(timezone.utc).isoformat()
                }).eq('id', ban_check.data[0]['id']).execute()
                raise HTTPException(status_code=403, detail="SYSTEM COMPROMISED: DEVICE BANNED")
            else:
                supabase.table('banned_entities').update({"attempts": attempts}).eq('id', ban_check.data[0]['id']).execute()
        else:
            supabase.table('banned_entities').insert({
                "ip_address": ip_address, 
                "device_id": x_device_id, 
                "attempts": 1
            }).execute()
            
        raise HTTPException(status_code=401, detail="Invalid credentials")

    # 4. SUCCESS: Clear previous failed attempts
    if ban_check.data:
        supabase.table('banned_entities').delete().eq('id', ban_check.data[0]['id']).execute()

    # 5. Generate JWT (2 Hours)
    expire_time = datetime.utcnow() + timedelta(hours=2)
    payload = {"sub": data.email, "role": "superadmin", "exp": expire_time}
    token = jwt.encode(payload, JWT_SECRET, algorithm="HS256")

    # 6. Set Secure HttpOnly Cookie
    response.set_cookie(
        key="admin_token",
        value=token,
        httponly=True,
        secure=False, # Set to True in production
        samesite="strict",
        max_age=7200
    )

    return {"status": "success", "message": "Secure login successful"}
