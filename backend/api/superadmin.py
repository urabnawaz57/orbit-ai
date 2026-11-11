import os
import jwt
from fastapi import APIRouter, Depends, HTTPException, Request
from backend.services import database_service

router = APIRouter()
JWT_SECRET = os.getenv("JWT_SECRET", "super-secret-enterprise-jwt-key")

# STRICT JWT VERIFICATION DEPENDENCY
async def verify_superadmin(request: Request):
    token = request.cookies.get("admin_token")
    
    if not token:
        raise HTTPException(status_code=403, detail="Access Denied: No Token Provided")
        
    try:
        payload = jwt.decode(token, JWT_SECRET, algorithms=["HS256"])
        if payload.get("role") != "superadmin":
            raise HTTPException(status_code=403, detail="Access Denied: Invalid Role")
        return payload
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=403, detail="Access Denied: Token Expired")
    except Exception:
        raise HTTPException(status_code=403, detail="Access Denied: Invalid Token")

# Apply dependency to ALL admin routes
@router.get("/secret-dashboard")
async def get_secret_dashboard(admin=Depends(verify_superadmin)):
    supabase = database_service.get_supabase_client()
    try:
        res = supabase.table('admin_transparent_view').select('*').limit(50).execute()
        return {"status": "success", "data": res.data}
    except Exception as e:
        raise HTTPException(status_code=500, detail="Data fetch failed")
