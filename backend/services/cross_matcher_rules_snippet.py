import logging
from datetime import datetime

logger = logging.getLogger(__name__)

def _get_val(extracted: dict, key: str) -> str:
    """Helper to safely read values whether they are dicts or strings."""
    val = extracted.get(key, {})
    if isinstance(val, dict):
        return str(val.get("value", "")).strip()
    return str(val or "").strip()

def check_date_hierarchy(extracted_data: dict) -> list:
    errors = []
    
    inv_date_str = _get_val(extracted_data, "invoice_date")
    bl_date_str = _get_val(extracted_data, "bl_date")
    shipped_str = _get_val(extracted_data, "shipped_on_board_date")
    
    # Use shipped_on_board_date as fallback for bl_date if bl_date is missing
    effective_bl_date = bl_date_str or shipped_str

    if inv_date_str and effective_bl_date:
        try:
            inv_dt = datetime.strptime(inv_date_str, "%Y-%m-%d")
            bl_dt = datetime.strptime(effective_bl_date, "%Y-%m-%d")
            
            if bl_dt < inv_dt:
                errors.append({
                    "rule": "DATE_HIERARCHY",
                    "type": "CRITICAL_FAIL",
                    "message": f"B/L Date ({effective_bl_date}) cannot be before Invoice Date ({inv_date_str})."
                })
        except ValueError:
            # Dates might not be perfectly formatted, skip check safely
            pass
            
    return errors

def check_freight_terms(extracted_data: dict) -> list:
    errors = []
    
    incoterms = _get_val(extracted_data, "incoterms").upper()
    freight = _get_val(extracted_data, "freight_terms").upper()
    
    if incoterms and freight:
        if incoterms in ["CIF", "CFR", "CPT", "CIP"] and freight != "PREPAID":
            errors.append({
                "rule": "FREIGHT_TERMS",
                "type": "CRITICAL_FAIL",
                "message": f"Incoterms {incoterms} requires Freight Prepaid, but found {freight}."
            })
        elif incoterms in ["FOB", "FCA", "FAS", "EXW"] and freight != "COLLECT":
            errors.append({
                "rule": "FREIGHT_TERMS",
                "type": "CRITICAL_FAIL",
                "message": f"Incoterms {incoterms} requires Freight Collect, but found {freight}."
            })
            
    return errors