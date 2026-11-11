import os

print("--- Adding Missing PDF Download Endpoint ---")
api_path = "backend/api/ai_trade_integration.py"

if os.path.exists(api_path):
    with open(api_path, "r", encoding="utf-8") as f:
        content = f.read()

    # Check if the endpoint already exists to prevent duplicates
    if "@router.post(\"/report/download\")" not in content:
        
        # We need Pydantic BaseModel for the request body
        if "from pydantic import BaseModel" not in content:
            content = "from pydantic import BaseModel\n" + content
            
        endpoint_code = """

# ==========================================
# MISSING ENDPOINT: PDF Download from Database
# ==========================================
from fastapi.responses import Response
from backend.services import database_service

class DownloadRequest(BaseModel):
    analysis_id: str

@router.post("/report/download")
async def download_report(payload: DownloadRequest):
    try:
        # Fetch the saved PDF from Supabase
        record = database_service.get_verification_record(payload.analysis_id)
        
        if not record or not record.get("pdf_base64"):
            raise HTTPException(status_code=404, detail="PDF not found in secure database")
        
        # Decode the Base64 string back to raw PDF bytes
        pdf_bytes = base64.b64decode(record["pdf_base64"])
        
        # Return as a downloadable file
        return Response(
            content=pdf_bytes,
            media_type="application/pdf",
            headers={
                "Content-Disposition": f"attachment; filename=Orbit_Report_{payload.analysis_id}.pdf"
            }
        )
    except Exception as e:
        logger.error(f"Download failed: {e}")
        raise HTTPException(status_code=500, detail="Failed to download PDF")
"""
        with open(api_path, "a", encoding="utf-8") as f:
            f.write(endpoint_code)
        print("[OK] Added /report/download endpoint to ai_trade_integration.py")
    else:
        print("[INFO] Endpoint already exists.")
else:
    print("[ERROR] File not found.")
