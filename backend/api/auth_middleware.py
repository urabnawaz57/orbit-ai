from fastapi import Header, HTTPException, Depends
import jwt
import os

# In production, this is your Supabase JWT Secret
JWT_SECRET = os.getenv("SUPABASE_JWT_SECRET", "super-secret-key")

async def get_current_user(authorization: str = Header(None)):
    # Local testing bypass (if no header, give a mock user ID)
    if not authorization:
        return {"user_id": "mock-user-123", "email": "test@orbitai.pk"}
    
    try:
        token = authorization.split(" ")[1]
        # Decode JWT (Verify signature in production)
        payload = jwt.decode(token, options={"verify_signature": False})
        return {"user_id": payload.get("sub"), "email": payload.get("email")}
    except Exception as e:
        raise HTTPException(status_code=401, detail="Invalid or expired token")

def validate_tenant(user_id: str, requested_id: str):
    # Prevents User A from accessing User B's data
    if user_id != requested_id:
        raise HTTPException(status_code=403, detail="Unauthorized access to this data")
