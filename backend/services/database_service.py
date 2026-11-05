import os
import hashlib
import logging
from supabase import create_client, Client

logger = logging.getLogger(__name__)

SUPABASE_URL = os.getenv("SUPABASE_URL", "")
SUPABASE_SERVICE_KEY = os.getenv("SUPABASE_SERVICE_KEY", "")

def get_supabase_client() -> Client:
    if not SUPABASE_URL or not SUPABASE_SERVICE_KEY:
        logger.warning("Supabase credentials missing. DB operations will fail.")
        return None
    return create_client(SUPABASE_URL, SUPABASE_SERVICE_KEY)

def safe_float(val) -> float:
    """Strips $, commas, and spaces. Returns 0.0 on failure."""
    if val is None:
        return 0.0
    if isinstance(val, (int, float)):
        return float(val)
    try:
        clean_val = str(val).replace("$", "").replace(",", "").replace(" ", "").strip()
        return float(clean_val)
    except Exception:
        return 0.0

def get_val(field):
    """Helper function to handle the Dictionary Trap from AI extraction."""
    if isinstance(field, dict):
        return field.get("value", "")
    return field

def save_trade_data(user_id: str, result: dict):
    try:
        supabase = get_supabase_client()
        if not supabase:
            return

        # 1. Extract Invoice Data safely using get_val
        extracted = result.get("extracted", {})
        invoice = extracted.get("invoice", {})
        
        date = get_val(invoice.get("invoice_date", ""))
        origin_country = get_val(invoice.get("country_of_origin", ""))
        destination_country = result.get("destination_country", "")
        hs_code = get_val(invoice.get("hs_code", ""))
        buyer_name = get_val(invoice.get("buyer_name", "Unknown Buyer"))
        total_amount = get_val(invoice.get("total_amount", 0))
        
        # 2. Extract Cross Match Errors safely
        cross_match = result.get("cross_match", {})
        errors = cross_match.get("errors", [])
        
        if errors and len(errors) > 0:
            first_error = errors[0]
            status = "FAILED"
            error_type = first_error.get("field", "Unknown")
            value = safe_float(first_error.get("expected", 0))
        else:
            status = "PASSED"
            error_type = "None"
            value = safe_float(total_amount)

        # Vessel Route extraction (B/L fallback to empty)
        bl = extracted.get("bill_of_lading", {})
        vessel = get_val(bl.get("vessel_name", ""))
        route = get_val(bl.get("port_of_loading", ""))
        vessel_route = f"{vessel} -> {route}".strip(" ->")

        # Hash the buyer's name for privacy
        hashed_entity_id = hashlib.sha256(str(buyer_name).encode()).hexdigest()

        # Map to 9 columns (+ user_id)
        data = {
            "user_id": user_id,
            "date": date,
            "origin_country": origin_country,
            "destination_country": destination_country,
            "hs_code": hs_code,
            "status": status,
            "error_type": error_type,
            "value": value,
            "vessel_route": vessel_route,
            "hashed_entity_id": hashed_entity_id
        }

        supabase.table('global_trade_intelligence').insert(data).execute()
        logger.info(f"Trade data saved successfully for user {user_id}")

    except Exception as e:
        # Catch ALL exceptions to prevent background task crashes
        logger.error(f"Failed to save trade data to Supabase: {str(e)}")