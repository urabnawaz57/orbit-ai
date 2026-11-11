import os

print("--- Updating Backend Verify API to match Frontend Contract ---")

verify_path = "backend/api/verify.py"

verify_code = '''# File: backend/api/verify.py
from fastapi import APIRouter, HTTPException
from backend.services import database_service
import logging

logger = logging.getLogger(__name__)
router = APIRouter()

@router.get("/{analysis_id}")
async def verify_report(analysis_id: str):
    try:
        # 1. Fetch the record from Supabase using the unique ID
        record = database_service.get_verification_record(analysis_id)
        
        if not record:
            raise HTTPException(status_code=404, detail="Report not found in secure database")
        
        # 2. Prepare the exact data structure the frontend expects
        # Note: If you are using Supabase Storage for PDFs, generate a public URL here.
        # Otherwise, you can return the base64 string or a download endpoint URL.
        
        # For this example, we'll construct a mock pdf_url that points to your download API
        # (You can change this to a Supabase Storage URL later)
        pdf_url = f"/api/ai-trade-integration/report/download?analysis_id={analysis_id}"
        
        # Extracting the masked data we saved earlier
        report_data = record.get("masked_9_columns", {}) 
        
        return {
            "status": "AUTHENTIC",
            "analysis_id": analysis_id,
            "hash": record.get("sha256_hash", "HASH_NOT_FOUND"),
            "timestamp": record.get("created_at", "UNKNOWN"),
            "risk_score": str(record.get("risk_score", "0")),
            "pdf_url": pdf_url,
            "report_data": report_data
        }
    except Exception as e:
        logger.error(f"Verification failed: {e}")
        raise HTTPException(status_code=500, detail="Verification service unavailable")
'''
with open(verify_path, "w", encoding="utf-8") as f:
    f.write(verify_code)

print("[OK] Backend verify.py updated to provide exact data for the Frontend.")
