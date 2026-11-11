from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import RedirectResponse
from slowapi import Limiter
from slowapi.util import get_remote_address
from backend.services import database_service
import logging

router = APIRouter()
limiter = Limiter(key_func=get_remote_address)
logger = logging.getLogger(__name__)

@router.get("/api/download/pdf/{analysis_id}")
@limiter.limit("5/minute")
async def download_pdf(request: Request, analysis_id: str):
    record = database_service.get_verification_record(analysis_id)
    if not record or not record.get("pdf_storage_path"):
        raise HTTPException(status_code=404, detail="Report not found.")
    try:
        supabase = database_service.get_supabase_client()
        response = supabase.storage.from_("reports").create_signed_url(record["pdf_storage_path"], 60) # 60s Expiry
        return RedirectResponse(url=response.get("signedURL") or response.get("signedUrl"))
    except Exception as e:
        logger.error(f"PDF Download Error: {e}")
        raise HTTPException(status_code=500, detail="Download link failed.")

@router.get("/api/download/data/{analysis_id}")
@limiter.limit("10/minute")
async def download_data(request: Request, analysis_id: str):
    record = database_service.get_verification_record(analysis_id)
    if not record: raise HTTPException(status_code=404, detail="Data not found.")
    return {"analysis_id": analysis_id, "sha256_hash": record.get("verification_hash"), "masked_9_columns": record.get("masked_9_columns")}
