import os
import re
import hashlib
import logging
from datetime import datetime, date
from typing import Optional, Dict, Any
from supabase import create_client, Client

logger = logging.getLogger(__name__)
SUPABASE_URL = (os.getenv("SUPABASE_URL", "") or "").strip()
SUPABASE_SERVICE_KEY = re.sub(r"[^A-Za-z0-9._-]", "", os.getenv("SUPABASE_SERVICE_ROLE_KEY", "") or "") or re.sub(r"[^A-Za-z0-9._-]", "", os.getenv("SUPABASE_SERVICE_KEY", "") or "")
_supabase_client: Optional[Client] = None

def get_supabase_client() -> Optional[Client]:
    global _supabase_client
    if _supabase_client is not None: return _supabase_client
    if not SUPABASE_URL or not SUPABASE_SERVICE_KEY: return None
    try:
        _supabase_client = create_client(SUPABASE_URL, SUPABASE_SERVICE_KEY)
        return _supabase_client
    except Exception as e:
        logger.error(f"Failed to initialize Supabase client: {e}")
        return None

def safe_float(val: Any) -> float:
    if val is None: return 0.0
    if isinstance(val, (int, float)): return float(val)
    try: return float(str(val).replace("$", "").replace(",", "").replace(" ", "").strip())
    except: return 0.0

def get_val(field: Any) -> Any:
    if isinstance(field, dict): return field.get("value", "")
    return field

def _safe_date(val: Any) -> str:
    v = str(val or "").strip()[:10]
    try:
        datetime.strptime(v, "%Y-%m-%d"); return v
    except Exception:
        return date.today().isoformat()

def _value_tier(amount: float) -> str:
    if amount < 10000: return "tier_1_under_10k"
    if amount < 50000: return "tier_2_10k_50k"
    if amount < 200000: return "tier_3_50k_200k"
    return "tier_4_above_200k"

_LINE = {"MSCU": "MSC", "MEDU": "MSC", "MAEU": "Maersk", "MSKU": "Maersk",
         "CMDU": "CMA CGM", "CGMU": "CMA CGM", "COSU": "COSCO", "OOLU": "OOCL",
         "HLCU": "Hapag-Lloyd", "EGLV": "Evergreen", "ONEY": "ONE", "HDMU": "HMM"}
def _shipping_line(extracted: dict) -> str:
    bl = extracted.get("bill_of_lading", {})
    direct = get_val(bl.get("shipping_line", "")) or get_val(bl.get("carrier", ""))
    if direct: return str(direct)
    for key in ("container_number", "bl_number"):
        v = str(get_val(bl.get(key, ""))).upper()
        for pre, name in _LINE.items():
            if v.startswith(pre): return name
    return ""

def sanitize_data(result: dict) -> dict:
    extracted = result.get("extracted", {})
    invoice = extracted.get("invoice", {})
    bl = extracted.get("bill_of_lading", {})
    buyer_name = str(get_val(invoice.get("buyer_name", "Unknown Buyer")))
    cross_match = result.get("cross_match", {})
    errors = cross_match.get("errors", [])
    overall = str(result.get("overall") or cross_match.get("overall_status") or "").upper()
    status = overall if overall in ("PASSED", "REVIEW", "FAILED") else ("FAILED" if errors else "PASSED")
    err_fields = [str(e.get("field", "")) for e in errors if e.get("field")]
    error_type = ",".join(dict.fromkeys(err_fields)) if err_fields else "None"
    errors_detail = [{"type": str(e.get("type", "")), "field": str(e.get("field", "")),
                      "message": str(e.get("message", ""))[:160]} for e in errors[:20]]
    amount = safe_float(get_val(invoice.get("total_amount", 0)))
    inv_no = str(get_val(invoice.get("invoice_number", "")) or "")
    vessel = get_val(bl.get("vessel_name", ""))
    route = get_val(bl.get("port_of_loading", ""))
    docmap = {"invoice": "INVOICE", "packing_list": "PL", "bill_of_lading": "BL"}
    return {
        "date": _safe_date(get_val(invoice.get("invoice_date", ""))),
        "origin_country": get_val(invoice.get("country_of_origin", "")),
        "destination_country": result.get("destination_country", ""),
        "hs_code": get_val(invoice.get("hs_code", "")),
        "status": status,
        "error_type": error_type,
        "discrepancy_field": error_type,
        "errors_detail": errors_detail,
        "invoice_number_hash": hashlib.sha256(inv_no.encode()).hexdigest() if inv_no else "",
        "value_tier": _value_tier(amount),
        "incoterms": get_val(invoice.get("incoterms", "")),
        "payment_term": get_val(invoice.get("payment_terms", "")),
        "currency": get_val(invoice.get("currency", "")),
        "pol": get_val(bl.get("port_of_loading", "")) or get_val(invoice.get("port_of_loading", "")),
        "pod": get_val(bl.get("port_of_discharge", "")) or get_val(invoice.get("port_of_discharge", "")),
        "shipping_line": _shipping_line(extracted),
        "doc_types_checked": [docmap[k] for k in ("invoice", "packing_list", "bill_of_lading") if extracted.get(k)],
        "vessel_route": f"{vessel} -> {route}".strip(" ->"),
        "hashed_entity_id": hashlib.sha256(buyer_name.encode()).hexdigest(),
    }

def save_full_record(analysis_id: str, user_id: str, result: dict, pdf_bytes: bytes, sha256_hash: str, risk_score: float) -> bool:
    # PDF kahin store NAHI hota; sirf data + SHA-256 fingerprint (QR/tamper-check isi se)
    try:
        supabase = get_supabase_client()
        if not supabase:
            logger.error("Save skipped: Supabase client not available (env missing).")
            return False
        m = sanitize_data(result)
        payload = {
            "analysis_id": analysis_id,
            "user_id": user_id,
            "date": m["date"],
            "origin_country": m["origin_country"],
            "destination_country": m["destination_country"],
            "hs_code": m["hs_code"],
            "status": m["status"],
            "error_type": m["error_type"],
            "discrepancy_field": m["discrepancy_field"],
            "vessel_route": m["vessel_route"],
            "hashed_entity_id": m["hashed_entity_id"],
            "incoterms": m["incoterms"],
            "payment_term": m["payment_term"],
            "currency": m["currency"],
            "value_tier": m["value_tier"],
            "pol": m["pol"],
            "pod": m["pod"],
            "shipping_line": m["shipping_line"],
            "doc_types_checked": m["doc_types_checked"],
            "invoice_number_hash": m["invoice_number_hash"],
            "masked_9_columns": m,
            "verification_hash": sha256_hash,
            "risk_score": safe_float(risk_score),
        }
        response = supabase.table('global_trade_intelligence').upsert(payload, on_conflict="analysis_id").execute()
        if not response.data:
            logger.error(f"Save returned empty for {analysis_id}")
            return False
        logger.info(f"Record saved: {analysis_id} | status={m['status']} | errors={len(m['errors_detail'])}")
        return True
    except Exception as e:
        logger.error(f"Failed to save full record: {e}")
        return False

def get_verification_record(analysis_id: str) -> Optional[Dict[str, Any]]:
    try:
        supabase = get_supabase_client()
        if not supabase: return None
        response = supabase.table('global_trade_intelligence').select(
            "verification_hash, created_at, risk_score, masked_9_columns, status, user_id"
        ).eq("analysis_id", analysis_id).execute()
        return response.data[0] if response.data else None
    except Exception as e:
        logger.error(f"Failed to fetch record: {e}")
        return None