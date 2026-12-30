from fastapi import APIRouter, Depends, HTTPException, Request
from backend.services import database_service
from backend.api.admin_auth import verify_admin_session

router = APIRouter()

async def verify_superadmin(request: Request):
    return verify_admin_session(request)

# Apply dependency to ALL admin routes
@router.get("/secret-dashboard")
async def get_secret_dashboard(admin=Depends(verify_superadmin)):
    supabase = database_service.get_supabase_client()
    try:
        res = supabase.table('admin_transparent_view').select('*').limit(50).execute()
        return {"status": "success", "data": res.data}
    except Exception as e:
        raise HTTPException(status_code=500, detail="Data fetch failed")
