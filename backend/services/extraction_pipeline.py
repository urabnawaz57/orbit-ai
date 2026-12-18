"""FalcTrust — extraction_pipeline.py (v5, EXTRACTION-ONLY, TYPE-GATED, AUTH-FIXED).

Same v4 logic with ONLY the auth fix added: GEMINI_API_KEY (x-goog-api-key) and
GROQ_API_KEY (Bearer) on every AI call; missing key => immediate failover;
400/401/403/404 => never retry. Everything else unchanged:
type-gated patterns + clause guard; UNKNOWN never inherits slot; slot-mismatch
short-circuit; vision detection fallback (Gap1/2); vision_called inference
(Gap3); vision _slot_mismatch honoured (Gap4); digital detector fallback;
confidence bands (>=0.95 auto, 0.85-0.94 log, 0.70-0.84 review, <0.70 human,
<0.30 missing); hard 20s deadline; shared httpx pool; one bounded 429/503 retry;
BoundedSemaphore(5); LC-count rule; never-raise; offline self-tests.
Chain (exact): gemini-flash-latest -> qwen/qwen3.8-27b. No OCR anywhere.
ROLLBACK: restore .bak; additive keys; no DB/schema writes.
"""
from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
import unicodedata
from typing import Any, Dict, List, Optional, Sequence, Tuple

import httpx

try:
    from . import document_parser_v2 as _parser
except ImportError:
    import document_parser_v2 as _parser
try:
    from .doc_type_detector import detect as _detect_type
except ImportError:
    from doc_type_detector import detect as _detect_type

logger = logging.getLogger(__name__)

TOTAL_BUDGET = 20.0
AI_TIMEOUT = 8.0
AI_CONCURRENCY = 5
_AI_SEM = threading.BoundedSemaphore(AI_CONCURRENCY)
_GEMINI = "gemini-flash-latest"
_GROQ = "qwen/qwen3.8-27b"
_GEMINI_KEY = os.getenv("GEMINI_API_KEY", "") or os.getenv("GOOGLE_API_KEY", "")
_GROQ_KEY = os.getenv("GROQ_API_KEY", "")
_NO_RETRY = (400, 401, 403, 404)
_CLIENT = httpx.Client(timeout=httpx.Timeout(AI_TIMEOUT, connect=3.0),
                       limits=httpx.Limits(max_connections=20, max_keepalive_connections=10))

_DATE = r"(\d{4}-\d{2}-\d{2}|\d{1,2}[\/\-.]\d{1,2}[\/\-.]\d{2,4}|[A-Za-z]+ \d{1,2},? \d{4})"
_NUM = r"([0-9][0-9,]*\.?[0-9]{0,2})"
_NAME = r"([A-Z][A-Za-z0-9&.,'\- ]{3,60})"
_CLAUSE_RE = re.compile(
    r"\b(must|shall|should|not\s+later\s+than|not\s+after|latest|within|stipulated|"
    r"required|requirement|clause|presentation\s+period|expir\w*|subject\s+to|"
    r"allowed|prohibited|per\s+ucp)\b", re.I)
_CLAUSE_GUARDED = {"bl_date", "invoice_date", "packing_date", "invoice_number",
                   "lc_date", "expiry_date", "presentation_date"}

PATTERNS: Dict[str, List[str]] = {
    "invoice_number": [r"INVOICE\s*(?:NO|NUMBER|NUM|#)[.:\s#]*([A-Z0-9][A-Z0-9\-_/]{2,})"],
    "invoice_date": [r"INVOICE\s+DATE[.:\s]*" + _DATE, r"DATE\s+OF\s+INVOICE[.:\s]*" + _DATE],
    "packing_date": [r"PACKING\s+(?:LIST\s+)?DATE[.:\s]*" + _DATE],
    "bl_date": [r"(?:SHIPPED\s+ON\s+BOARD|B/L|BILL\s+OF\s+LADING)\s+DATE[.:\s]*" + _DATE,
                r"ON\s+BOARD\s+DATE[.:\s]*" + _DATE],
    "lc_date": [r"(?:LC|L/C|CREDIT)\s+DATE[.:\s]*" + _DATE, r"DATE\s+OF\s+ISSUE[.:\s]*" + _DATE],
    "expiry_date": [r"EXPIRY\s+DATE[.:\s]*" + _DATE, r"DATE\s+OF\s+EXPIRY[.:\s]*" + _DATE],
    "total_amount": [r"(?:TOTAL\s+(?:AMOUNT|VALUE|CIF|FOB|INVOICE\s+VALUE)|GRAND\s+TOTAL|AMOUNT\s+DUE)[^\d\n]{0,20}" + _NUM],
    "lc_amount": [r"(?:LC|L/C|CREDIT)\s+(?:AMOUNT|VALUE)[^\d\n]{0,20}" + _NUM],
    "insurance_amount": [r"INSUR(?:ANCE|ED)\s+(?:AMOUNT|VALUE|COVER)[^\d\n]{0,20}" + _NUM],
    "freight_amount": [r"FREIGHT\s+(?:AMOUNT|VALUE|CHARGES?)[^\d\n]{0,20}" + _NUM],
    "currency": [r"(?:CURRENCY|CCY)[.:\s]*([A-Z]{3})", r"\b(USD|EUR|GBP|AED|SAR|CNY|JPY|PKR|INR|CAD|AUD|CHF)\b"],
    "seller_name": [r"(?:SELLER|EXPORTER|BENEFICIARY|SHIPPER)[.:\s\n]+" + _NAME],
    "buyer_name": [r"(?:BUYER|IMPORTER|APPLICANT|CONSIGNEE)[.:\s\n]+" + _NAME],
    "seller_address": [r"(?:SELLER|EXPORTER|SHIPPER)\s+ADDRESS[.:\s\n]+([A-Za-z0-9&.,'\- ]{6,90})"],
    "buyer_address": [r"(?:BUYER|IMPORTER|CONSIGNEE)\s+ADDRESS[.:\s\n]+([A-Za-z0-9&.,'\- ]{6,90})"],
    "seller_contact": [r"(?:SELLER|EXPORTER)\s+(?:CONTACT|TEL|PHONE|EMAIL)[.:\s]+([A-Za-z0-9@.+\- ]{5,60})"],
    "consignee": [r"CONSIGNEE[.:\s\n]+" + _NAME],
    "notify_party": [r"NOTIFY\s+(?:PARTY|ADDRESS)[.:\s\n]+" + _NAME],
    "shipper_name": [r"SHIPPER[.:\s\n]+" + _NAME],
    "applicant": [r"APPLICANT[.:\s\n]+" + _NAME],
    "beneficiary": [r"BENEFICIARY[.:\s\n]+" + _NAME],
    "issuing_bank": [r"ISSUING\s+BANK[.:\s\n]+" + _NAME],
    "incoterms": [r"\b(EXW|FCA|FOB|CFR|CIF|CPT|CIP|DAP|DPU|DDP)\b"],
    "country_of_origin": [r"(?:COUNTRY\s+OF\s+ORIGIN|ORIGIN)[.:\s]*([A-Za-z ]{3,30})"],
    "port_of_loading": [r"(?:PORT\s+OF\s+LOADING|POL|PLACE\s+OF\s+RECEIPT)[.:\s]*([A-Za-z ,'\-]{3,40})"],
    "port_of_discharge": [r"(?:PORT\s+OF\s+DISCHARGE|POD|FINAL\s+DESTINATION)[.:\s]*([A-Za-z ,'\-]{3,40})"],
    "airport_of_departure": [r"(?:AIRPORT\s+OF\s+DEPARTURE|DEPARTURE\s+AIRPORT)[.:\s]*([A-Za-z ,'\-]{3,40})"],
    "airport_of_destination": [r"(?:AIRPORT\s+OF\s+DESTINATION|DESTINATION\s+AIRPORT)[.:\s]*([A-Za-z ,'\-]{3,40})"],
    "gross_weight": [r"GROSS\s+WEIGHT[^\d\n]{0,15}" + _NUM, r"G\.?W\.?[.:\s]*" + _NUM],
    "net_weight": [r"NET\s+WEIGHT[^\d\n]{0,15}" + _NUM, r"N\.?W\.?[.:\s]*" + _NUM],
    "weight_unit": [r"\b(KGS?|MT|TONS?|LBS?)\b"],
    "number_of_packages": [r"(?:NUMBER|NO|TOTAL)\s+OF\s+(?:PACKAGES|CARTONS|CTNS|CRATES)[.:\s]*(\d+)",
                           r"(\d+)\s*(?:CARTONS|CTNS|CRATES|PACKAGES)\b"],
    "cbm": [r"(?:CBM|CUBIC\s+MET(?:RE|ER)S?|VOLUME)[^\d\n]{0,15}" + _NUM],
    "marks_and_numbers": [r"MARKS?\s+(?:AND|&|/)\s+NUMBERS?[.:\s\n]+([A-Za-z0-9 /\-|]{3,60})"],
    "hs_code": [r"(?:HS\s*(?:CODE)?|H\.?S\.?|HTS)[.:\s#]*(\d{4,10})", r"\bHS\s+(\d{4,10})\b"],
    "goods_description": [r"(?:DESCRIPTION\s+OF\s+GOODS|GOODS\s+DESCRIPTION|COMMODITY)[.:\s\n]+([A-Za-z0-9 ,.'\-/]{6,120})"],
    "model_code": [r"\bMODEL[.:\s#]*([A-Z0-9\-]{3,20})"],
    "vessel_name": [r"(?:VESSEL|OCEAN\s+VESSEL|M/V|MV)[.:\s]*([A-Z][A-Za-z0-9 '\-]{3,40})"],
    "voyage_number": [r"(?:VOYAGE|VOY)[.:\s#]*([A-Z0-9\-]{2,15})"],
    "flight_number": [r"(?:FLIGHT|FLT)[.:\s#]*([A-Z0-9]{2,10})"],
    "container_number": [r"(?:CONTAINER|CNTR|CONT)[.:\s#]*([A-Z]{4}\d{7})"],
    "seal_number": [r"SEAL\s*(?:NO|NUMBER|#)?[.:\s#]*([A-Z0-9\-]{3,20})"],
    "freight_terms": [r"FREIGHT\s+(PREPAID|COLLECT|PAYABLE\s+AT\s+DESTINATION)"],
    "bl_number": [r"(?:B/L|BILL\s+OF\s+LADING)\s*(?:NO|NUMBER|#)[.:\s#]*([A-Z0-9\-_/]{3,})"],
    "bl_invoice_ref": [r"(?:B/L|BL)\s+(?:INVOICE|REF)[.:\s#]*([A-Z0-9\-_/]{3,})"],
    "awb_number": [r"(?:AWB|AIR\s+WAYBILL)\s*(?:NO|NUMBER|#)?[.:\s#]*(\d{3}-?\d{8})"],
    "lc_number": [r"(?:LC|L/C|CREDIT|DC)\s*(?:NO|NUMBER|#)[.:\s#]*([A-Z0-9\-_/]{3,})"],
    "presentation_date": [r"PRESENTATION\s+DATE[.:\s]*" + _DATE],
    "number_of_originals": [r"(?:NUMBER|NO)\s+OF\s+ORIGINALS?[.:\s]*(\d+)"],
    "partial_shipment": [r"PARTIAL\s+SHIPMENTS?\s+(ALLOWED|PROHIBITED|NOT\s+ALLOWED)"],
    "transshipment": [r"TRANSSHIP?MENT\s+(ALLOWED|PROHIBITED|NOT\s+ALLOWED)"],
    "quantity": [r"(?:QUANTITY|QTY|TOTAL\s+QTY)[.:\s]*(\d[\d,]*)"],
    "unit_price": [r"UNIT\s+PRICE[^\d\n]{0,15}" + _NUM],
    "line_amount": [r"LINE\s+(?:AMOUNT|TOTAL|VALUE)[^\d\n]{0,15}" + _NUM],
    "carton_ranges": [r"(?:CARTON|CTN)\s+(?:RANGE|NO)?[.:\s#]*(\d+\s*[-–]\s*\d+)"],
    "dimensions": [r"(\d+(?:\.\d+)?\s*[xX×]\s*\d+(?:\.\d+)?\s*[xX×]\s*\d+(?:\.\d+)?)"],
    "destination_country": [r"(?:DESTINATION|FINAL\s+DESTINATION)\s+COUNTRY[.:\s]*([A-Za-z ]{3,30})"],
    "insurance_ratio": [r"INSUR(?:ANCE|ED)\s+(?:COVER|RATIO)[^\d\n]{0,10}(\d{2,3})\s*%"],
    "charter_party": [r"(CHARTER\s+PARTY)"],
    "clean_on_board": [r"(CLEAN\s+ON\s+BOARD)"],
    "signed_by": [r"(?:SIGNED|AS\s+AGENT)\s+BY[.:\s]*([A-Za-z0-9&.,'\- ]{4,60})"],
    "to_order_of": [r"TO\s+(?:THE\s+)?ORDER\s+OF\s+([A-Za-z0-9&.,'\- ]{4,60})"],
    "endorsement": [r"(ENDORSED|ENDORSEMENT)"],
    "amendments": [r"(AMENDMENT\s*(?:NO|#)?\s*\d*)"],
    "certificate_of_origin": [r"(CERTIFICATE\s+OF\s+ORIGIN)"],
    "inspection_certificate": [r"(INSPECTION\s+CERTIFICATE)"],
}

_COMMON_FIELDS = {
    "invoice_number", "invoice_date", "packing_date", "bl_date", "total_amount",
    "currency", "seller_name", "buyer_name", "shipper_name", "consignee",
    "gross_weight", "net_weight", "weight_unit", "hs_code", "port_of_loading",
    "port_of_discharge", "vessel_name", "voyage_number", "goods_description",
    "quantity", "unit_price", "line_amount", "country_of_origin", "incoterms",
    "number_of_packages", "marks_and_numbers", "cbm", "destination_country",
    "certificate_of_origin", "inspection_certificate",
}
_DOC_TYPE_SPECIFIC: Dict[str, set] = {
    "INVOICE": {"seller_address", "buyer_address", "seller_contact", "model_code",
                "dimensions", "carton_ranges", "freight_amount", "insurance_amount",
                "signed_by"},
    "BILL_OF_LADING": {"bl_number", "bl_invoice_ref", "container_number", "seal_number",
                       "freight_terms", "notify_party", "to_order_of", "clean_on_board",
                       "endorsement", "charter_party", "signed_by"},
    "AIR_WAYBILL": {"awb_number", "flight_number", "airport_of_departure",
                    "airport_of_destination"},
    "LETTER_OF_CREDIT": {"lc_number", "lc_amount", "lc_date", "applicant", "beneficiary",
                         "issuing_bank", "expiry_date", "presentation_date",
                         "number_of_originals", "partial_shipment", "transshipment",
                         "amendments", "insurance_ratio", "insurance_amount"},
    "PACKING_LIST": {"carton_ranges", "dimensions"},
}
REQUIRED: Dict[str, List[str]] = {
    "INVOICE": ["invoice_number", "invoice_date", "seller_name", "buyer_name",
                "total_amount", "currency", "hs_code", "incoterms",
                "country_of_origin", "port_of_loading", "port_of_discharge"],
    "PACKING_LIST": ["number_of_packages", "gross_weight", "net_weight",
                     "marks_and_numbers", "cbm", "seller_name", "port_of_loading"],
    "BILL_OF_LADING": ["shipper_name", "consignee", "notify_party", "vessel_name",
                       "voyage_number", "bl_date", "port_of_loading",
                       "port_of_discharge", "gross_weight", "freight_terms",
                       "container_number", "seal_number"],
    "AIR_WAYBILL": ["awb_number", "flight_number", "shipper_name", "consignee",
                    "airport_of_departure", "airport_of_destination", "gross_weight"],
    "LETTER_OF_CREDIT": ["lc_number", "lc_date", "applicant", "beneficiary",
                         "issuing_bank", "lc_amount", "currency", "expiry_date"],
}
_CORE_REQUIRED = ["seller_name", "buyer_name", "total_amount", "currency",
                  "port_of_loading", "port_of_discharge", "gross_weight"]
_REVIEW_BELOW = 0.85


def _emit(level: int, source: str, conf: float, reason: str, msg: str) -> None:
    logger.log(level, "[extractor] source=%s confidence=%.2f decision_reason=%s | %s",
               source, conf, reason, msg)


def _clean(t: str) -> str:
    return re.sub(r"[ \t]+", " ", unicodedata.normalize("NFKC", t or ""))


def _num(v: Any) -> Optional[float]:
    try:
        return float(str(v).replace(",", "").strip())
    except (TypeError, ValueError):
        return None


def _line_of(text: str, pos: int) -> str:
    start = text.rfind("\n", 0, pos) + 1
    end = text.find("\n", pos)
    return text[start:end if end != -1 else len(text)]


def _first_match(field: str, text: str) -> Optional[Tuple[str, str]]:
    guarded = field in _CLAUSE_GUARDED
    for pat in PATTERNS.get(field, []):
        for m in re.finditer(pat, text, re.I):
            if not m.group(1).strip():
                continue
            if guarded and _CLAUSE_RE.search(_line_of(text, m.start())):
                continue
            return m.group(1).strip(), m.group(0).strip()[:120]
    return None


def _deterministic(text: str, doc_type: str) -> Dict[str, Dict[str, Any]]:
    allowed = _COMMON_FIELDS | _DOC_TYPE_SPECIFIC.get(doc_type, set())
    out: Dict[str, Dict[str, Any]] = {}
    for field in PATTERNS:
        if field not in allowed:
            continue
        hit = _first_match(field, text)
        if hit:
            out[field] = {"value": hit[0], "confidence": 0.97,
                          "source": "deterministic", "source_snippet": hit[1]}
    return out


def _iso6346_ok(cn: str) -> bool:
    cn = re.sub(r"[^A-Z0-9]", "", (cn or "").upper())
    if not re.fullmatch(r"[A-Z]{4}\d{7}", cn):
        return False
    vals = []
    for ch in cn[:10]:
        if ch.isdigit():
            vals.append(int(ch))
        else:
            v = ord(ch) - ord("A") + 10
            while v % 11 == 0 and v > 0:
                v += 1
            vals.append(v)
    return (sum(v * (2 ** i) for i, v in enumerate(vals)) % 11 % 10) == int(cn[10])


def _sanity(field: str, value: Any, conf: float) -> Tuple[float, Optional[str]]:
    if value is None:
        return 0.0, None
    if field in {"total_amount", "lc_amount", "insurance_amount", "freight_amount",
                 "unit_price", "line_amount"}:
        n = _num(value)
        if n is None or n <= 0 or n > 100_000_000:
            return 0.3, "unrealistic amount"
    if field in {"invoice_date", "bl_date", "packing_date", "lc_date", "expiry_date",
                 "presentation_date"}:
        m = re.search(r"\d{4}", str(value))
        if not m or not (2000 <= int(m.group(0)) <= 2030):
            return 0.4, "date out of range"
    if field == "currency" and not re.fullmatch(r"[A-Z]{3}", str(value).upper()):
        return 0.5, "currency not ISO3"
    if field == "container_number" and not _iso6346_ok(str(value)):
        return 0.5, "container ISO6346 invalid"
    if field == "hs_code" and not re.fullmatch(r"\d{4,10}", re.sub(r"\D", "", str(value))):
        return 0.5, "hs format invalid"
    return conf, None


def _math_check(fields: Dict[str, Dict[str, Any]], text: str) -> Dict[str, Any]:
    issues: List[str] = []
    get = lambda f: _num(fields.get(f, {}).get("value"))
    total, gw, nw, cbm = get("total_amount"), get("gross_weight"), get("net_weight"), get("cbm")
    lines = re.findall(r"(\d[\d,]*\.?\d*)\s*\|\s*([0-9,]+\.?\d*)\s*\|\s*([0-9,]+\.?\d*)", text)
    line_sum = 0.0
    for q, u, a in lines:
        qn, un, an = _num(q), _num(u), _num(a)
        if qn and un and an and abs(qn * un - an) > 0.01 * max(an, 1):
            issues.append("qty*unit != line_amount")
        if an:
            line_sum += an
    if lines and total and abs(line_sum - total) > 0.01 * max(total, 1):
        issues.append("sum(lines) != total_amount")
    if gw is not None and nw is not None and nw > gw:
        issues.append("net_weight > gross_weight")
    if cbm is not None and cbm <= 0:
        issues.append("cbm <= 0")
    cn = fields.get("container_number", {}).get("value")
    if cn and not _iso6346_ok(str(cn)):
        issues.append("container checksum invalid")
    return {"ok": not issues, "line_sum": round(line_sum, 2), "total": total, "issues": issues}


def _parse_ai_json(raw: str) -> Dict[str, Any]:
    return json.loads(re.sub(r"^```(?:json)?|```$", "", raw.strip(), flags=re.M).strip())


def _validate_ai(raw: Dict[str, Any], text: str) -> Dict[str, Dict[str, Any]]:
    out: Dict[str, Dict[str, Any]] = {}
    for field, item in (raw or {}).items():
        if field not in PATTERNS or not isinstance(item, dict):
            continue
        value = item.get("value")
        if value is None:
            continue
        conf, warn = _sanity(field, value, float(item.get("confidence", 0.0) or 0.0))
        if conf < 0.30:
            continue
        conf = max(conf, 0.90) if str(value).replace(",", "") in text.replace(",", "") else min(conf, 0.85)
        out[field] = {"value": str(value), "confidence": round(conf, 2), "source": "ai_text",
                      "source_snippet": str(item.get("source_snippet", ""))[:120],
                      **({"validation_warning": warn} if warn else {})}
    return out


def _ai_text(text: str, missing: List[str], expected: str,
             deadline: float) -> Dict[str, Dict[str, Any]]:
    """TEXT-only gap fill. AUTH headers on every call; missing key => failover;
    400/401/403/404 never retry; 429/503 one bounded retry; hard deadline."""
    if not missing:
        return {}
    prompt = ("You are a strict trade-document extractor. Never guess. Absent field => "
              "value=null confidence=0.0. Copy numbers exactly. Do not guess consignee "
              "from notify party. Container=11-char ISO6346; seal never container. "
              "Currency=ISO3. Return ONLY JSON field->{value,confidence}. Missing: "
              + ", ".join(missing) + ". Type: " + expected + ". Text:\n" + text[:12000])
    if not _AI_SEM.acquire(timeout=max(0.1, deadline - time.monotonic())):
        _emit(logging.WARNING, "ai-gate", 0.0, "concurrency gate busy; skip", expected)
        return {}
    try:
        for attempt in range(2):
            if not _GEMINI_KEY:
                _emit(logging.WARNING, "ai-text", 0.0, "GEMINI_API_KEY missing; failover to Groq", expected)
                break
            remaining = deadline - time.monotonic()
            if remaining < 1.0:
                break
            to = httpx.Timeout(min(AI_TIMEOUT, remaining), connect=min(3.0, remaining))
            try:
                r = _CLIENT.post("https://generativelanguage.googleapis.com/v1beta/models/"
                                 + _GEMINI + ":generateContent",
                                 json={"contents": [{"parts": [{"text": prompt}]}]},
                                 headers={"x-goog-api-key": _GEMINI_KEY}, timeout=to)
                if r.status_code in _NO_RETRY:
                    break
                if r.status_code in (429, 503):
                    if attempt == 0:
                        time.sleep(min(1.0, max(0.0, deadline - time.monotonic())))
                        continue
                    break
                r.raise_for_status()
                return _validate_ai(_parse_ai_json(
                    r.json()["candidates"][0]["content"]["parts"][0]["text"]), text)
            except (httpx.HTTPError, KeyError, ValueError, json.JSONDecodeError):
                break
        for attempt in range(2):
            if not _GROQ_KEY:
                _emit(logging.WARNING, "ai-text", 0.0, "GROQ_API_KEY missing; no fallback", expected)
                break
            remaining = deadline - time.monotonic()
            if remaining < 1.0:
                break
            to = httpx.Timeout(min(AI_TIMEOUT, remaining), connect=min(3.0, remaining))
            try:
                r = _CLIENT.post("https://api.groq.com/openai/v1/chat/completions",
                                 json={"model": _GROQ,
                                       "messages": [{"role": "user", "content": prompt}]},
                                 headers={"Authorization": f"Bearer {_GROQ_KEY}"}, timeout=to)
                if r.status_code in _NO_RETRY:
                    break
                if r.status_code in (429, 503):
                    if attempt == 0:
                        time.sleep(min(1.0, max(0.0, deadline - time.monotonic())))
                        continue
                    break
                r.raise_for_status()
                return _validate_ai(_parse_ai_json(r.json()["choices"][0]["message"]["content"]), text)
            except (httpx.HTTPError, KeyError, ValueError, json.JSONDecodeError) as e:
                _emit(logging.WARNING, "ai-text", 0.0, f"groq fallback failed: {e}", expected)
                break
    finally:
        _AI_SEM.release()
    return {}


def _merge(det, ai, vision) -> Tuple[Dict[str, Dict[str, Any]], List[str]]:
    merged: Dict[str, Dict[str, Any]] = {}
    review: List[str] = []
    for field in set(det) | set(ai) | set(vision):
        if field in det:
            merged[field] = det[field]
            for other in (ai.get(field), vision.get(field)):
                if other and str(other.get("value")) != str(det[field]["value"]):
                    review.append(field)
                    _emit(logging.INFO, "deterministic", det[field]["confidence"],
                          "deterministic wins; conflict logged", field)
            continue
        cand = vision.get(field) or ai.get(field)
        if not cand or cand["confidence"] < 0.30:
            continue
        merged[field] = cand
        if cand["confidence"] < _REVIEW_BELOW:
            review.append(field)
    return merged, review


def _reject(doc_type: str, expected: str, reason: str, action: str = "reject") -> Dict[str, Any]:
    _emit(logging.WARNING, "slot-guard", 0.0, reason, f"Expected: {expected} | Detected: {doc_type}")
    return {"document_type": doc_type, "_document_type": doc_type, "transport_mode": "UNKNOWN",
            "fields": {}, "_slot_mismatch": {"value": True, "action": action},
            "_pipeline": {"path": ["slot-mismatch:short-circuit"], "math": {"ok": True, "issues": []},
                          "coverage": 0.0, "vision_called": False},
            "_review_required": True, "_review_fields": ["slot_mismatch"], "confidence_avg": 0.0}


def extract_document(file_bytes: bytes = b"", path: str = "", mime_type: str = "",
                     local_text: str = "", is_scanned: bool = False,
                     expected_doc_type: str = "INVOICE", slot: str = "invoice",
                     parsed: Optional[Dict[str, Any]] = None,
                     lc_active: Optional[bool] = None,
                     present_types: Optional[Sequence[str]] = None) -> Dict[str, Any]:
    """Extraction-only, type-gated, slot-guarded, deadline-hard. Never raises."""
    t0 = time.monotonic()
    deadline = t0 + TOTAL_BUDGET
    expected = (expected_doc_type or "INVOICE").strip().upper()
    try:
        if parsed is None:
            parsed = _parser.extract_text_any(path, expected)
        text = _clean(parsed.get("text") or local_text or "")
        detection = parsed.get("detection") or {}
        vision_fields = parsed.get("vision_fields") or {}
        if not detection and vision_fields:
            v_doc = str(vision_fields.get("document_type") or "UNKNOWN").upper()
            v_mis = bool(vision_fields.get("_slot_mismatch", False))
            detection = {"detected_type": v_doc, "slot_mismatch": v_mis,
                         "action": "reject" if v_mis else "accept",
                         "detection_confidence": 0.85}
        vision_called = bool(parsed.get("vision_called")) or bool(vision_fields)
        if not detection and len(text) > 40:
            detection = _detect_type(text, expected)
        scanned = bool(parsed.get("is_scanned", is_scanned))
        detected = (detection.get("detected_type") or "UNKNOWN").upper()
        action = detection.get("action", "accept")
        slot_mismatch = (bool(detection.get("slot_mismatch")) or action == "reject"
                         or bool(vision_fields.get("_slot_mismatch", False)))
        if slot_mismatch:
            return _reject(detected, expected, "slot mismatch; extraction short-circuited")
        unknown = detected == "UNKNOWN"
        doc_type = "UNKNOWN" if unknown else detected
        if present_types is not None:
            lc_enabled = "LETTER_OF_CREDIT" in {str(t).upper() for t in present_types}
        elif lc_active is not None:
            lc_enabled = bool(lc_active)
        else:
            lc_enabled = doc_type == "LETTER_OF_CREDIT"
        if doc_type == "LETTER_OF_CREDIT" and not lc_enabled:
            return _reject(doc_type, expected, "LC present but shipment has no LC slot (3-doc mode)")
        _emit(logging.INFO, "parser", parsed.get("extraction_confidence", parsed.get("confidence", 0.0)),
              "parser consumed; detector not re-run on vision path",
              f"Slot: {slot} | Text: {len(text)} chars | Scanned: {scanned} | Type: {doc_type}")
        det = _deterministic(text, doc_type) if len(text) > 40 else {}
        required = _CORE_REQUIRED if unknown else REQUIRED.get(doc_type, _CORE_REQUIRED)
        filled = sum(1 for f in required if f in det)
        coverage = 100.0 * filled / max(1, len(required))
        ai: Dict[str, Dict[str, Any]] = {}
        vision: Dict[str, Dict[str, Any]] = {}
        path_log = ["scanned:vision" if scanned else "digital:text", "deterministic:type-gated"]
        if vision_fields:
            for f, v in vision_fields.items():
                if not isinstance(v, dict) or v.get("value") is None or f not in PATTERNS:
                    continue
                conf, warn = _sanity(f, v["value"], float(v.get("confidence", 0.85)))
                if conf < 0.30:
                    continue
                vision[f] = {"value": str(v["value"]), "confidence": round(conf, 2),
                             "source": "vision_ai", "source_snippet": v.get("source_snippet", ""),
                             **({"validation_warning": warn} if warn else {})}
            path_log.append("vision:reused")
            _emit(logging.INFO, "vision_ai", 0.85, "reused parser vision; sanity applied; no 2nd call",
                  f"Deterministic: {filled}/{len(required)} ({coverage:.0f}%)")
        elif unknown:
            path_log.append("ai:skipped-unknown-type")
            _emit(logging.WARNING, "detector", 0.3, "UNKNOWN type; AI skipped; verification required",
                  f"Deterministic: {filled}/{len(required)} ({coverage:.0f}%)")
        elif coverage >= 90:
            path_log.append("ai:skipped")
            _emit(logging.INFO, "deterministic", 0.97, "coverage>=90; AI skipped",
                  f"Deterministic: {filled}/{len(required)} ({coverage:.0f}%)")
        elif scanned:
            path_log.append("ai:skipped-scanned-no-vision")
            _emit(logging.WARNING, "vision_ai", 0.0, "scanned without vision; queue/review",
                  f"Deterministic: {filled}/{len(required)} ({coverage:.0f}%)")
        else:
            missing = [f for f in required if f not in det] if coverage >= 70 else \
                      [f for f in PATTERNS if f in (_COMMON_FIELDS | _DOC_TYPE_SPECIFIC.get(doc_type, set()))]
            ai = _ai_text(text, missing, doc_type, deadline)
            path_log.append("ai:text")
            _emit(logging.INFO, "ai_text", 0.85, "digital gap-fill text AI (type-gated)",
                  f"Deterministic: {filled}/{len(required)} ({coverage:.0f}%)")
        merged, review = _merge(det, ai, vision)
        math = _math_check(merged, text)
        if not math["ok"]:
            review.extend(math["issues"])
        review.extend(f for f, i in merged.items() if i["confidence"] < _REVIEW_BELOW)
        if unknown:
            review.append("unknown_type")
        review = sorted(set(review))
        conf_avg = round(sum(i["confidence"] for i in merged.values()) / max(1, len(merged)), 2)
        transport = ("SEA" if merged.get("vessel_name") or doc_type == "BILL_OF_LADING"
                     else "AIR" if merged.get("flight_number") or doc_type == "AIR_WAYBILL"
                     else "UNKNOWN")
        result = {"document_type": doc_type, "_document_type": doc_type,
                  "transport_mode": transport, "_transport_mode": transport, "fields": merged,
                  "_slot_mismatch": {"value": False, "action": action},
                  "_pipeline": {"path": path_log, "math": math, "coverage": round(coverage, 1),
                                "extraction_confidence": parsed.get("extraction_confidence", parsed.get("confidence", 0.0)),
                                "detection_confidence": detection.get("detection_confidence", 0.0),
                                "vision_called": vision_called, "lc_enabled": lc_enabled,
                                "elapsed": round(time.monotonic() - t0, 2)},
                  "_review_required": bool(review), "_review_fields": review,
                  "_human_review": any(i["confidence"] < 0.70 for i in merged.values()),
                  "confidence_avg": conf_avg}
        _emit(logging.INFO, "merged", conf_avg, "final assembly",
              f"Final: {len(merged)} fields, review_required={result['_review_required']}, confidence_avg={conf_avg}")
        _emit(logging.INFO, "math", 0.97 if math["ok"] else 0.5, "math sanity",
              f"Math check: line_sum={math['line_sum']}, total={math['total']} -> {'OK' if math['ok'] else 'FAIL'}")
        return result
    except Exception as e:
        logger.exception("[extractor] internal error")
        return {"document_type": expected, "fields": {}, "_slot_mismatch": {"value": False},
                "_pipeline": {"path": ["error"], "math": {"ok": False, "issues": [str(e)]}},
                "_review_required": True, "_review_fields": ["internal_error"],
                "decision_reason": f"internal extraction error: {e}"}


def _self_test() -> None:
    """Offline: gating, clause guard, short-circuit, UNKNOWN, LC-count, override,
    scanned-without-detection, vision-mismatch."""
    inv = ("COMMERCIAL INVOICE\nINVOICE NO: APEX-2026-1142\nINVOICE DATE: 2026-11-15\n"
           "SELLER: APEX TRADING LTD\nBUYER: GLOBAL IMPORTS INC\nTOTAL AMOUNT: 185700.00\n"
           "CURRENCY: USD\nHS CODE: 847130\nINCOTERMS: CIF\nCOUNTRY OF ORIGIN: CHINA\n"
           "PORT OF LOADING: SHANGHAI\nPORT OF DISCHARGE: LOS ANGELES\nCREDIT NO: LC-999\n")
    p = {"text": inv, "is_scanned": False, "vision_called": False, "extraction_confidence": 0.99,
         "detection": {"detected_type": "INVOICE", "detection_confidence": 0.95,
                       "slot_mismatch": False, "action": "accept"}}
    r = extract_document(parsed=p, expected_doc_type="INVOICE")
    assert "lc_number" not in r["fields"]
    assert "ai:skipped" in r["_pipeline"]["path"]
    lc = ("IRREVOCABLE LETTER OF CREDIT\nLC NO: LC-999\nDATE OF ISSUE: 2026-10-01\n"
          "APPLICANT: GLOBAL IMPORTS INC\nBENEFICIARY: APEX TRADING LTD\n"
          "ISSUING BANK: BANK OF CHINA\nLC AMOUNT: 185700.00\nCURRENCY: USD\n"
          "EXPIRY DATE: 2026-12-31\nB/L date must be not later than 2026-11-10\n")
    pl_ = {"text": lc, "is_scanned": False, "vision_called": False, "extraction_confidence": 0.99,
           "detection": {"detected_type": "LETTER_OF_CREDIT", "detection_confidence": 0.95,
                         "slot_mismatch": False, "action": "accept"}}
    rl = extract_document(parsed=pl_, expected_doc_type="LETTER_OF_CREDIT", lc_active=True)
    assert "bl_date" not in rl["fields"]
    assert rl["fields"]["lc_number"]["value"] == "LC-999"
    r3 = extract_document(parsed=pl_, expected_doc_type="LETTER_OF_CREDIT",
                          present_types=["INVOICE", "PACKING_LIST", "BILL_OF_LADING"])
    assert r3["_slot_mismatch"]["value"] and r3["fields"] == {}
    pm = {"text": inv, "is_scanned": False, "vision_called": False,
          "detection": {"detected_type": "BILL_OF_LADING", "detection_confidence": 0.95,
                        "slot_mismatch": True, "action": "reject"}}
    rm = extract_document(parsed=pm, expected_doc_type="INVOICE")
    assert rm["fields"] == {} and rm["_review_required"]
    pu = {"text": inv, "is_scanned": False, "vision_called": False,
          "detection": {"detected_type": "UNKNOWN", "detection_confidence": 0.3,
                        "slot_mismatch": False, "action": "ai_verify"}}
    ru = extract_document(parsed=pu, expected_doc_type="INVOICE")
    assert "ai:skipped-unknown-type" in ru["_pipeline"]["path"] and ru["_review_required"]
    sp2 = {"text": "", "is_scanned": True, "extraction_confidence": 0.85,
           "vision_fields": {"document_type": "INVOICE", "_slot_mismatch": False,
                             "_review_fields": [],
                             "invoice_number": {"value": "APEX-2026-1142", "confidence": 0.85},
                             "total_amount": {"value": "185700.00", "confidence": 0.85}}}
    r2 = extract_document(parsed=sp2, expected_doc_type="INVOICE")
    assert r2["document_type"] == "INVOICE"
    assert "unknown_type" not in r2["_review_fields"]
    assert r2["_review_required"] is False
    assert r2["_pipeline"]["vision_called"] is True
    sp3 = {"text": "", "is_scanned": True,
           "vision_fields": {"document_type": "BILL_OF_LADING", "_slot_mismatch": True}}
    r4 = extract_document(parsed=sp3, expected_doc_type="INVOICE")
    assert r4["fields"] == {} and r4["_slot_mismatch"]["value"]
    det = {"total_amount": {"value": "185700.00", "confidence": 0.97, "source": "deterministic"}}
    ai = {"total_amount": {"value": "185,700.00", "confidence": 0.85, "source": "ai_text"}}
    m, rev = _merge(det, ai, {})
    assert m["total_amount"]["value"] == "185700.00" and "total_amount" in rev
    print("extraction_pipeline self-test OK")


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    _self_test()