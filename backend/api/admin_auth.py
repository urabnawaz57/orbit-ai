import os
import jwt
import bcrypt
from datetime import datetime, timedelta
from fastapi import APIRouter, Response, HTTPException
from pydantic import BaseModel
from backend.services import database_service

router = APIRouter()
JWT_SECRET = os.getenv("JWT_SECRET", "super-secret-enterprise-jwt-key")

class LoginRequest(BaseModel):
    email: str
    password: str

@router.post("/login")
async def admin_login(data: LoginRequest, response: Response):
    supabase = database_service.get_supabase_client()
    
    # 1. Fetch Admin from Database
    res = supabase.table('admin_users').select('*').eq('email', data.email).execute()
    
    if not res.data:
        raise HTTPException(status_code=401, detail="Invalid Credentials")
        
    stored_hash = res.data[0]['password_hash'].encode('utf-8')
    
    # 2. Verify Password (using direct bcrypt for safety)
    password_bytes = data.password.encode('utf-8')[:72]
    if not bcrypt.checkpw(password_bytes, stored_hash):
        raise HTTPException(status_code=401, detail="Invalid Credentials")
        
    # 3. Generate JWT (Valid for 2 hours)
    expire = datetime.utcnow() + timedelta(hours=2)
    token = jwt.encode({"role": "superadmin", "email": data.email, "exp": expire}, JWT_SECRET, algorithm="HS256")
    
    # 4. Set HttpOnly Cookie (The Ultimate Security)
    response.set_cookie(
        key="admin_token",
        value=token,
        httponly=True,      # JS (F12) cannot read this!
        secure=False,       # Set to True in production (HTTPS)
        samesite="strict",  # Prevents CSRF attacks
        max_age=7200        # Expires in 2 hours
    )
    
    return {"status": "success", "message": "Authenticated successfully"}
