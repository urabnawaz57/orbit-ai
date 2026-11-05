# File: backend/services/pdf_metadata.py
# Purpose: Check PDF authenticity via metadata
# Version: 1.0.0

import logging
import pypdf

logger = logging.getLogger(__name__)

SUSPICIOUS_SOFTWARE = ["canva", "photoshop", "adobe", "word", "foxit", "ilovepdf", "sejda", "smallpdf", "pdf24"]

def check_metadata(file_path: str) -> dict:
    try:
        reader = pypdf.PdfReader(file_path)
        meta = reader.metadata
        if not meta:
            return {"status": "WARNING", "reason": "No PDF metadata found. Could be a scan or stripped."}
            
        producer = str(meta.get("/Producer", "")).lower()
        creator = str(meta.get("/Creator", "")).lower()
        
        for sw in SUSPICIOUS_SOFTWARE:
            if sw in producer or sw in creator:
                return {
                    "status": "CRITICAL_FAIL", 
                    "reason": f"PDF was created/edited using '{sw}'. Authenticity cannot be verified."
                }
                
        return {"status": "PASS", "reason": f"Metadata looks clean (Producer: {producer[:30]})"}
    except Exception as e:
        logger.warning(f"Metadata check failed: {e}")
        return {"status": "SKIP", "reason": "Could not read metadata"}
