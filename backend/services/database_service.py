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

def _safe_date_opt(val: Any) -> Optional[str]:
    v = str(val or "").strip()[:10]
    if not v or v.upper() == "MISSING": return None
    try:
        datetime.strptime(v, "%Y-%m-%d"); return v
    except Exception:
        return None

def _value_tier(amount: float) -> str:
    if amount < 10000: return "tier_1_under_10k"
    if amount < 50000: return "tier_2_10k_50k"
    if amount < 200000: return "tier_3_50k_200k"
    return "tier_4_above_200k"

def _value_tier_label(amount: float) -> str:
    if amount < 10000: return "Low (<10k)"
    if amount < 50000: return "Medium (10k-50k)"
    if amount < 250000: return "High (50k-250k)"
    return "Enterprise (>250k)"

def _num(val: Any) -> Optional[float]:
    if val in (None, "", "MISSING"): return None
    m = re.search(r"-?\d+(?:\.\d+)?", str(val).replace(",", ""))
    if not m: return None
    try: return float(m.group(0))
    except Exception: return None

def _kg(val: Any) -> Optional[float]:
    if val in (None, "", "MISSING"): return None
    n = _num(val)
    if n is None: return None
    u = str(val).upper()
    if "MT" in u or "TON" in u: return round(n * 1000.0, 3)
    if "LB" in u: return round(n * 0.45359237, 3)
    return round(n, 3)

def _int(val: Any) -> Optional[int]:
    n = _num(val)
    return int(n) if n is not None else None

def _first(extracted: dict, doc: str, *keys) -> Any:
    d = extracted.get(doc, {}) or {}
    for k in keys:
        v = get_val(d.get(k))
        if v not in (None, "", "MISSING"):
            return v
    return None

def _split_list(val: Any) -> list:
    if not val: return []
    if isinstance(val, list): return [str(x) for x in val]
    return [p.strip() for p in str(val).split(",") if p.strip()]

def _days_between(a: Optional[str], b: Optional[str]) -> Optional[int]:
    if not a or not b: return None
    try:
        return (datetime.strptime(b[:10], "%Y-%m-%d") - datetime.strptime(a[:10], "%Y-%m-%d")).days
    except Exception:
        return None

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
    error_type = ", ".join(dict.fromkeys(err_fields)) if err_fields else "None"
    errors_detail = [{"type": str(e.get("type", "")), "field": str(e.get("field", "")),
                      "message": str(e.get("message", ""))[:160]} for e in errors[:20]]
    amount = safe_float(get_val(invoice.get("total_amount", 0)))
    inv_no = str(get_val(invoice.get("invoice_number", "")) or "")
    vessel = get_val(bl.get("vessel_name", ""))
    route = get_val(bl.get("port_of_loading", ""))
    docmap = {
        "invoice": "COMMERCIAL_INVOICE", "packing_list": "PACKING_LIST",
        "bill_of_lading": "BILL_OF_LADING", "air_waybill": "AIR_WAYBILL",
        "letter_of_credit": "LETTER_OF_CREDIT",
        "customs_declaration": "CUSTOMS_DECLARATION",
        "certificate_of_origin": "CERTIFICATE_OF_ORIGIN",
        "insurance_certificate": "INSURANCE_CERTIFICATE",
    }
    executive_summary = cross_match.get("executive_summary") or {}
    rule_findings = [
        {
            "rule_id": str(check.get("code") or check.get("rule_id") or "UNKNOWN"),
            "title": str(check.get("rule") or check.get("name") or check.get("code") or "Compliance check"),
            "status": str(check.get("status") or "REVIEW").upper(),
        }
        for check in (cross_match.get("checks") or [])
        if isinstance(check, dict)
    ]

    inv_gw = _kg(_first(extracted, "invoice", "gross_weight", "gross_weight_kg", "total_gross_weight"))
    pl_gw = _kg(_first(extracted, "packing_list", "gross_weight", "gross_weight_kg", "total_gross_weight"))
    bl_gw = _kg(_first(extracted, "bill_of_lading", "gross_weight", "gross_weight_kg"))
    inv_nw = _kg(_first(extracted, "invoice", "net_weight", "net_weight_kg"))
    pl_nw = _kg(_first(extracted, "packing_list", "net_weight", "net_weight_kg"))
    gw = inv_gw if inv_gw is not None else (pl_gw if pl_gw is not None else bl_gw)
    nw = inv_nw if inv_nw is not None else pl_nw
    inv_qty = _num(_first(extracted, "invoice", "total_quantity", "quantity", "packages"))
    pl_qty = _num(_first(extracted, "packing_list", "total_quantity", "quantity", "package_count"))
    qty = inv_qty if inv_qty is not None else pl_qty
    qvar = None
    if inv_qty is not None and pl_qty is not None and max(inv_qty, pl_qty) > 0:
        qvar = round(abs(inv_qty - pl_qty) / max(inv_qty, pl_qty) * 100.0, 2)
    wvar = None
    if inv_gw is not None and pl_gw is not None and max(inv_gw, pl_gw) > 0:
        wvar = round(abs(inv_gw - pl_gw) / max(inv_gw, pl_gw) * 100.0, 2)
    cbm = _num(_first(extracted, "packing_list", "cbm", "total_cbm", "measurement")) or _num(_first(extracted, "bill_of_lading", "cbm", "total_cbm"))
    inv_date = _safe_date(get_val(invoice.get("invoice_date", "")))
    sob = _safe_date_opt(_first(extracted, "bill_of_lading", "shipped_on_board_date", "on_board_date", "date_of_issue"))
    lc_exp = _safe_date_opt(_first(extracted, "invoice", "lc_expiry_date", "lc_expiry", "latest_shipment_date"))
    freight = _num(_first(extracted, "invoice", "freight_amount", "freight", "freight_charges")) or _num(_first(extracted, "bill_of_lading", "freight_amount", "freight"))
    unit_price = _num(_first(extracted, "invoice", "unit_price", "unit_price_avg", "price_per_unit"))

    macro = {
        "origin_country": get_val(invoice.get("country_of_origin", "")) or None,
        "destination_country": result.get("destination_country", "") or None,
        "pol": get_val(bl.get("port_of_loading", "")) or get_val(invoice.get("port_of_loading", "")) or None,
        "pod": get_val(bl.get("port_of_discharge", "")) or get_val(invoice.get("port_of_discharge", "")) or None,
        "transshipment_ports": _split_list(_first(extracted, "bill_of_lading", "transshipment_ports", "transshipment_port")),
        "shipping_line": _shipping_line(extracted) or None,
        "vessel_route": f"{vessel} -> {route}".strip(" -> ") or None,
        "invoice_date": inv_date or None,
        "shipped_on_board_date": sob,
        "lead_time_days": _days_between(inv_date, sob),
        "lc_expiry_date": lc_exp,
        "date_gap_days": _days_between(sob, lc_exp),
        "hs_code": get_val(invoice.get("hs_code", "")) or None,
        "total_quantity": qty,
        "uom": _first(extracted, "invoice", "uom", "unit", "units") or _first(extracted, "packing_list", "uom", "unit"),
        "gross_weight_kg": gw,
        "net_weight_kg": nw,
        "total_cbm": cbm,
        "container_count": _int(_first(extracted, "bill_of_lading", "container_count", "number_of_containers", "containers")),
        "container_type": _first(extracted, "bill_of_lading", "container_type", "container_size_type"),
        "currency": get_val(invoice.get("currency", "")) or None,
        "value_tier": _value_tier_label(amount),
        "unit_price_avg": unit_price,
        "freight_to_value_pct": round(freight / amount * 100.0, 2) if (freight is not None and amount) else None,
        "incoterms": get_val(invoice.get("incoterms", "")) or None,
        "payment_terms": get_val(invoice.get("payment_terms", "")) or None,
        "bank_bic_code": _first(extracted, "invoice", "bank_bic_code", "swift_code", "bic"),
        "status": {"PASSED": "Passed", "REVIEW": "Warning", "FAILED": "Failed"}.get(status, status),
        "risk_score": int(round(safe_float(result.get("risk_score", 0.0)))),
        "weight_variance_pct": wvar,
        "quantity_variance_pct": qvar,
        "error_fields": err_fields,
        "errors_detail": [{"field": e["field"], "issue": e["message"],
                           "severity": "High" if e["type"] == "CRITICAL_FAIL" else ("Medium" if e["type"] == "WARNING" else "Low")}
                          for e in errors_detail],
        "masked_9_columns": {"buyer": "[BUYER_NAME]", "seller": "[SELLER_NAME]", "consignee": "[CONSIGNEE_NAME]",
                             "invoice_number_hash": hashlib.sha256(inv_no.encode()).hexdigest() if inv_no else "",
                             "hashed_entity_id": hashlib.sha256(buyer_name.encode()).hexdigest()},
    }

    m = {
        "date": inv_date,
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
        "doc_types_checked": [doc_type for slot, doc_type in docmap.items() if extracted.get(slot)],
        "documents_count": int(result.get("documents_count") or len(extracted)),
        "summary_counts": {
            "passed": int(executive_summary.get("passed") or 0),
            "warnings": int(executive_summary.get("warnings") or 0),
            "failures": int(executive_summary.get("failures") or 0),
        },
        "rule_findings": rule_findings,
        "vessel_route": f"{vessel} -> {route}".strip(" -> "),
        "hashed_entity_id": hashlib.sha256(buyer_name.encode()).hexdigest(),
        "profile": result.get("profile", {}),
        "macro": macro,
    }
    return m

def save_full_record(analysis_id: str, user_id: str, result: dict, pdf_bytes: bytes, sha256_hash: str, risk_score: float) -> bool:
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
            "analysis_id, verification_hash, created_at, risk_score, masked_9_columns, status, user_id"
        ).eq("analysis_id", analysis_id).execute()
        return response.data[0] if response.data else None
    except Exception as e:
        logger.error(f"Failed to fetch record: {e}")
        return None