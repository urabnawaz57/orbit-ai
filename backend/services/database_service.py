import os
import hashlib
import logging
import json
from typing import Optional, Dict, Any
import re
from supabase import create_client, Client

logger = logging.getLogger(__name__)
SUPABASE_URL = (os.getenv("SUPABASE_URL", "") or "").strip()
SUPABASE_SERVICE_KEY = re.sub(r"[^A-Za-z0-9._\-]", "", os.getenv("SUPABASE_SERVICE_ROLE_KEY", "") or "") or re.sub(r"[^A-Za-z0-9._\-]", "", os.getenv("SUPABASE_SERVICE_KEY", "") or "")

_supabase_client: Optional[Client] = None

def get_supabase_client() -> Optional[Client]:
    global _supabase_client
    if _supabase_client is not None:
        return _supabase_client
    if not SUPABASE_URL or not SUPABASE_SERVICE_KEY:
        return None
    try:
        _supabase_client = create_client(SUPABASE_URL, SUPABASE_SERVICE_KEY)
        return _supabase_client
    except Exception as e:
        logger.error(f"Failed to initialize Supabase client: {e}")
        return None

def safe_float(val: Any) -> float:
    if val is None: return 0.0
    if isinstance(val, (int, float)): return float(val)
    try:
        return float(str(val).replace("$", "").replace(",", "").replace(" ", "").strip())
    except:
        return 0.0

def get_val(field: Any) -> Any:
    if isinstance(field, dict): return field.get("value", "")
    return field

def sanitize_data(result: dict) -> dict:
    extracted = result.get("extracted", {})
    invoice = extracted.get("invoice", {})
    bl = extracted.get("bill_of_lading", {})
    
    buyer_name = str(get_val(invoice.get("buyer_name", "Unknown Buyer")))
    hashed_buyer = hashlib.sha256(buyer_name.encode()).hexdigest()
    
    cross_match = result.get("cross_match", {})
    errors = cross_match.get("errors", [])
    
    status = "FAILED" if errors else "PASSED"
    error_type = errors[0].get("field", "Unknown") if errors else "None"
    value = safe_float(errors[0].get("expected", 0)) if errors else safe_float(get_val(invoice.get("total_amount", 0)))
    
    vessel = get_val(bl.get("vessel_name", ""))
    route = get_val(bl.get("port_of_loading", ""))
    vessel_route = f"{vessel} -> {route}".strip(" ->")

    return {
        "date": get_val(invoice.get("invoice_date", "")),
        "origin_country": get_val(invoice.get("country_of_origin", "")),
        "destination_country": result.get("destination_country", ""),
        "hs_code": get_val(invoice.get("hs_code", "")),
        "status": status,
        "error_type": error_type,
        "value": value,
        "vessel_route": vessel_route,
        "hashed_entity_id": hashed_buyer
    }

def save_full_record(analysis_id: str, user_id: str, result: dict, pdf_bytes: bytes, sha256_hash: str, risk_score: float) -> bool:
    try:
        supabase = get_supabase_client()
        if not supabase: return False

        masked_9 = sanitize_data(result)
        file_path = f"{analysis_id}.pdf"
        
        # Upload PDF to Storage
        try:
            supabase.storage.from_("reports").upload(
                path=file_path,
                file=pdf_bytes,
                file_options={"content-type": "application/pdf", "upsert": "true"}
            )
        except Exception as upload_err:
            logger.error(f"Storage Upload Failed: {upload_err}")
            return False

        # Prepare Data
        payload = {
            "analysis_id": analysis_id,
            "user_id": user_id,
            "date": masked_9["date"],
            "origin_country": masked_9["origin_country"],
            "destination_country": masked_9["destination_country"],
            "hs_code": masked_9["hs_code"],
            "status": masked_9["status"],
            "error_type": masked_9["error_type"],
            "value": masked_9["value"],
            "vessel_route": masked_9["vessel_route"],
            "hashed_entity_id": masked_9["hashed_entity_id"],
            "masked_9_columns": masked_9,
            "verification_hash": sha256_hash,
            "pdf_storage_path": file_path,
            "risk_score": safe_float(risk_score)
        }

        response = supabase.table('global_trade_intelligence').upsert(
            payload, on_conflict="analysis_id"
        ).execute()

        return bool(response.data)
    except Exception as e:
        logger.error(f"Failed to save full record: {e}")
        return False

def get_verification_record(analysis_id: str) -> Optional[Dict[str, Any]]:
    try:
        supabase = get_supabase_client()
        if not supabase: return None
        response = supabase.table('global_trade_intelligence').select(
            "verification_hash, created_at, risk_score, pdf_storage_path, masked_9_columns"
        ).eq("analysis_id", analysis_id).execute()
        return response.data[0] if response.data else None
    except Exception as e:
        logger.error(f"Failed to fetch record: {e}")
        return None

