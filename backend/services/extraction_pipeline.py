"""FalcTrust — extraction_pipeline.py (v8: OCR-MERGE FIX, REGEX ENHANCEMENTS).

Extraction-only engine. Turns parser output into structured field JSON.
NO compliance / cross-match / UCP / sanctions rules here (cross_matcher.py and
rules_catalog.py own them and are UNTOUCHED). Only the step-6 math sanity checks
that belong to extraction are performed.

v8 FIXES:
  * OCR MERGE BUG: Digital deterministic (0.97) ALWAYS wins. On OCR/scanned path,
    Textract KV/table (e.g. 0.92) correctly overrides low-confidence OCR regex
    (e.g. 0.64). Conflicts within 0.05 margin or differing values are added to
    _review_fields. Higher-confidence value is never silently discarded.
  * REGEX ENHANCEMENTS: HS code allows dots/dashes and normalizes to digits;
    Ports allow parenthetical aliases `(POL)`; Dates accept dots `November 15. 2026`;
    Buyer/Consignee support `TO (APPLICANT / BUYER)` and `CONSIGNEE (OR ORDER)`;
    Incoterms capture named place `CIF Rotterdam`; Voyage strips `MV`/`VESSEL`;
    Country of origin rejects prose; Header trap guard rejects boilerplate values.
  * CONFIDENCE BANDS: _REVIEW_BELOW=0.85, _HUMAN_BELOW=0.70, _DROP_BELOW=0.30.
  * TYPE-GATING / CLAUSE GUARD / LC-COUNT: Retained from v7.

MIGRATION INVARIANTS: zero generative AI, zero network, no re-parse / re-OCR,
Textract flat `vision_fields` reused as-is, deterministic override (digital),
never-raise.

ROLLBACK: keep extraction_pipeline.py.bak; signature/keys unchanged.
"""
from __future__ import annotations

import logging
import re
import time
import unicodedata
from typing import Any, Dict, List, Optional, Sequence, Tuple

try:
    from . import document_parser_v2 as _parser
except Exception:  # pragma: no cover
    try:
        import document_parser_v2 as _parser  # type: ignore
    except Exception:
        _parser = None  # type: ignore
try:
    from .doc_type_detector import detect as _detect_type
except Exception:  # pragma: no cover
    try:
        from doc_type_detector import detect as _detect_type  # type: ignore
    except Exception:
        _detect_type = None  # type: ignore

logger = logging.getLogger(__name__)

TOTAL_BUDGET = 20.0
_DIGITAL_CONF = 0.97
_OCR_MAX = 0.96
_OCR_UNKNOWN_CONF = 0.70
_REVIEW_BELOW = 0.85
_HUMAN_BELOW = 0.70
_DROP_BELOW = 0.30
_ADAPTER_PASSTHROUGH = {"consignee_to_order", "issuing_bank"}

_DATE = r"(\d{4}-\d{2}-\d{2}|\d{1,2}[\/\-.]\d{1,2}[\/\-.]\d{2,4}|[A-Za-z]+ \d{1,2}[,.]?\s*\d{4})"
_NUM = r"([0-9][0-9,]*\.?[0-9]{0,2})"
_NAME = r"([A-Z][A-Za-z0-9&.,'\- ]{3,60})"

_CLAUSE_RE = re.compile(
    r"\b(must|shall|should|not\s+later\s+than|not\s+after|latest|within|stipulated|"
    r"required|requirement|clause|presentation\s+period|expir\w*|subject\s+to|"
    r"allowed|prohibited|per\s+ucp)\b", re.I)
_CLAUSE_GUARDED = {"bl_date", "invoice_date", "packing_date", "invoice_number",
                   "lc_date", "expiry_date", "presentation_date"}
_LINE_HEADER_RE = re.compile(r"(?i)(unit\s*price|price\s*per|qty|quantity)")

_BOILERPLATE = {
    "hs code", "total amount", "description of goods", "marks & numbers",
    "marks and numbers", "unit price", "qty", "quantity", "packing details",
    "banking details", "port of loading", "port of discharge", "invoice details",
    "trade terms & payment", "gross weight", "net weight", "volume", "cbm",
    "weight", "amount", "price", "description", "commodity", "origin",
    "country of origin", "invoice no", "invoice number", "date", "voyage", "vessel"
}

PATTERNS: Dict[str, List[str]] = {
    "invoice_number": [r"INVOICE\s*(?:NO|NUMBER|NUM|#)[.:\s#]*([A-Z0-9][A-Z0-9\-_/]{2,})"],
    "invoice_date": [r"INVOICE\s+DATE[.:\s]*" + _DATE, r"DATE\s+OF\s+INVOICE[.:\s]*" + _DATE, r"(?<![A-Za-z])DATE[.:\s]*" + _DATE],
    "packing_date": [r"PACKING\s+(?:LIST\s+)?DATE[.:\s]*" + _DATE],
    "bl_date": [r"(?:SHIPPED\s+ON\s+BOARD|B/L|BILL\s+OF\s+LADING)\s+DATE[.:\s]*" + _DATE, r"ON\s+BOARD\s+DATE[.:\s]*" + _DATE],
    "lc_date": [r"(?:LC|L/C|CREDIT)\s+DATE[.:\s]*" + _DATE, r"DATE\s+OF\s+ISSUE[.:\s]*" + _DATE],
    "expiry_date": [r"EXPIRY\s+DATE[.:\s]*" + _DATE, r"DATE\s+OF\s+EXPIRY[.:\s]*" + _DATE],
    "total_amount": [r"(?:TOTAL\s+(?:AMOUNT|VALUE|CIF|FOB|INVOICE\s+VALUE)|GRAND\s+TOTAL|AMOUNT\s+DUE)[^\d\n]{0,20}" + _NUM],
    "lc_amount": [r"(?:LC|L/C|CREDIT)\s+(?:AMOUNT|VALUE)[^\d\n]{0,20}" + _NUM],
    "insurance_amount": [r"INSUR(?:ANCE|ED)\s+(?:AMOUNT|VALUE|COVER)[^\d\n]{0,20}" + _NUM],
    "freight_amount": [r"FREIGHT\s+(?:AMOUNT|VALUE|CHARGES?)[^\d\n]{0,20}" + _NUM],
    "currency": [r"(?:CURRENCY|CCY)[.:\s]*([A-Z]{3})", r"\b(USD|EUR|GBP|AED|SAR|CNY|JPY|PKR|INR|CAD|AUD|CHF)\b"],
    "seller_name": [r"(?:SELLER|EXPORTER|BENEFICIARY|SHIPPER)[.:\s\n]+" + _NAME],
    "buyer_name": [r"(?:TO\s+\(?\s*APPLICANT\s*/?\s*BUYER\)?|APPLICANT\s*/?\s*BUYER|BUYER|IMPORTER|APPLICANT|CONSIGNEE)[.:\s\n]+" + _NAME],
    "seller_address": [r"(?:SELLER|EXPORTER|SHIPPER)\s+ADDRESS[.:\s\n]+([A-Za-z0-9&.,'\- ]{6,90})"],
    "buyer_address": [r"(?:BUYER|IMPORTER|APPLICANT|CONSIGNEE)\s+ADDRESS[.:\s\n]+([A-Za-z0-9&.,'\- ]{6,90})"],
    "seller_contact": [r"(?:SELLER|EXPORTER)\s+(?:CONTACT|TEL|PHONE|EMAIL)[.:\s]+([A-Za-z0-9@.+\- ]{5,60})"],
    "consignee": [r"CONSIGNEE\s*\(?\s*OR\s+ORDER\)?[.:\s\n]+" + _NAME, r"CONSIGNEE[.:\s\n]+" + _NAME],
    "consignee_to_order": [r"(TO\s+(?:THE\s+)?ORDER\s+OF\s+[A-Za-z0-9&.,'\- ]{4,60})"],
    "notify_party": [r"NOTIFY\s+(?:PARTY|ADDRESS)[.:\s\n]+" + _NAME],
    "shipper_name": [r"SHIPPER[.:\s\n]+" + _NAME],
    "applicant": [r"APPLICANT[.:\s\n]+" + _NAME],
    "beneficiary": [r"BENEFICIARY[.:\s\n]+" + _NAME],
    "issuing_bank": [r"ISSUING\s+BANK[.:\s\n]+" + _NAME],
    "incoterms": [r"\b(EXW|FCA|FOB|CFR|CIF|CPT|CIP|DAP|DPU|DDP)\b(?:\s+([A-Za-z][A-Za-z0-9\s.'\-]{2,30}))?"],
    "country_of_origin": [r"(?:COUNTRY\s+OF\s+ORIGIN|ORIGIN|MADE\s+IN)[.:\s]*([A-Za-z. ]{3,30})"],
    "port_of_loading": [r"(?:PORT\s+OF\s+LOADING|POL|PLACE\s+OF\s+RECEIPT)(?:\s*\([^)]*\))?[.:\s]*([A-Za-z ,'\-]{3,40})"],
    "port_of_discharge": [r"(?:PORT\s+OF\s+DISCHARGE|POD|FINAL\s+DESTINATION)(?:\s*\([^)]*\))?[.:\s]*([A-Za-z ,'\-]{3,40})"],
    "airport_of_departure": [r"(?:AIRPORT\s+OF\s+DEPARTURE|DEPARTURE\s+AIRPORT)(?:\s*\([^)]*\))?[.:\s]*([A-Za-z ,'\-]{3,40})"],
    "airport_of_destination": [r"(?:AIRPORT\s+OF\s+DESTINATION|DESTINATION\s+AIRPORT)(?:\s*\([^)]*\))?[.:\s]*([A-Za-z ,'\-]{3,40})"],
    "gross_weight": [r"GROSS\s+WEIGHT[^\d\n]{0,15}" + _NUM, r"G\.?W\.?[.:\s]*" + _NUM],
    "net_weight": [r"NET\s+WEIGHT[^\d\n]{0,15}" + _NUM, r"N\.?W\.?[.:\s]*" + _NUM],
    "weight_unit": [r"\b(KGS?|MT|TONS?|LBS?)\b"],
    "number_of_packages": [r"(?:NUMBER|NO|TOTAL)\s+OF\s+(?:PACKAGES|CARTONS|CTNS|CRATES)[.:\s]*(\d+)",
                           r"(\d+)\s*(?:CARTONS|CTNS|CRATES|PACKAGES)\b"],
    "cbm": [r"(?:CBM|CUBIC\s+MET(?:RE|ER)S?|VOLUME|MEASUREMENT)(?:\s*\([^)]*\))?[^\d\n]{0,15}" + _NUM],
    "marks_and_numbers": [r"MARKS?\s+(?:AND|&|/)\s+NUMBERS?[.:\s\n]+([A-Za-z0-9 /\-|]{3,60})"],
    "hs_code": [r"(?:HS\s*(?:CODE)?|H\.?S\.?|HTS)[.:\s#]*([\d][\d.\s\-]{3,12})", r"\bHS\s+([\d][\d.\s\-]{3,12})\b"],
    "goods_description": [r"(?:DESCRIPTION\s+OF\s+GOODS|GOODS\s+DESCRIPTION|COMMODITY)[.:\s\n]+([A-Za-z0-9 ,.'\-/]{6,120})"],
    "model_code": [r"\bMODEL[.:\s#]*([A-Z0-9\-]{3,20})"],
    "vessel_name": [r"(?:VESSEL|OCEAN\s+VESSEL|M/V|MV)[.:\s]*([A-Z][A-Za-z0-9 '\-]{3,40})"],
    "voyage_number": [r"(?:VOYAGE|VOY)[.:\s#]*(?:MV|M/V|VESSEL)?[.:\s]*([A-Z0-9.\-]{2,15})"],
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
                       "freight_terms", "notify_party", "to_order_of", "consignee_to_order",
                       "issuing_bank", "clean_on_board", "endorsement", "charter_party",
                       "signed_by"},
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
_META_KEYS = {"document_type", "_slot_mismatch", "_review_fields", "_text",
              "_text_confidence", "textract_called"}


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


def _first_match(field: str, text: str, doc_type: str = "") -> Optional[Tuple[str, str]]:
    guarded = field in _CLAUSE_GUARDED
    for pat in PATTERNS.get(field, []):
        for m in re.finditer(pat, text, re.I | re.M):
            val = m.group(1).strip()
            if field == "incoterms" and m.lastindex and m.lastindex >= 2 and m.group(2):
                place = m.group(2).strip()
                if not re.match(r"(?i)^incoterms", place):
                    val = f"{val} {place}".strip()
            if not val:
                continue
            if field == "invoice_date" and "INVOICE" not in m.group(0).upper() and doc_type != "INVOICE":
                continue
            if guarded and _CLAUSE_RE.search(_line_of(text, m.start())):
                continue
            return val, m.group(0).strip()[:120]
    return None


def _deterministic(text: str, doc_type: str, conf: float, ocr: bool = False
                     ) -> Dict[str, Dict[str, Any]]:
    allowed = _COMMON_FIELDS | _DOC_TYPE_SPECIFIC.get(doc_type, set())
    out: Dict[str, Dict[str, Any]] = {}
    for field in PATTERNS:
        if field not in allowed:
            continue
        hit = _first_match(field, text, doc_type)
        if not hit:
            continue
        value, snippet = hit
        if value.strip().lower() in _BOILERPLATE:
            continue
        c, warn = (_sanity(field, value, conf) if ocr else (conf, None))
        if c < _DROP_BELOW:
            continue
        out[field] = {"value": value, "confidence": round(c, 2),
                      "source": "deterministic_textract" if ocr else "deterministic",
                      "source_snippet": snippet,
                      **({"ocr": True} if ocr else {}),
                      **({"validation_warning": warn} if warn else {})}
    return out


def _iso6346_ok(cn: str) -> bool:
    cn = re.sub(r"[^A-Z0-9]", "", (cn or "").upper())
    if not re.fullmatch(r"[A-Z]{4}\d{7}", cn):
        return False
    vals: List[int] = []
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
    sv = str(value).strip()
    if sv.lower() in _BOILERPLATE:
        return 0.0, "boilerplate"
    if field in {"total_amount", "lc_amount", "insurance_amount", "freight_amount",
                 "unit_price", "line_amount"}:
        n = _num(sv)
        if n is None or n <= 0 or n > 100_000_000:
            return 0.3, "unrealistic amount"
    if field in {"invoice_date", "bl_date", "packing_date", "lc_date", "expiry_date",
                 "presentation_date"}:
        m = re.search(r"\d{4}", sv)
        if not m or not (2000 <= int(m.group(0)) <= 2030):
            return 0.4, "date out of range"
    if field == "currency" and not re.fullmatch(r"[A-Z]{3}", sv.upper()):
        return 0.5, "currency not ISO3"
    if field == "container_number" and not _iso6346_ok(sv):
        return 0.5, "container ISO6346 invalid"
    if field == "hs_code":
        digits = re.sub(r"\D", "", sv)
        if len(digits) < 4:
            return 0.3, "hs too short"
    if field == "voyage_number":
        if sv.upper() in ("MV", "M/V", "VESSEL", "VOYAGE", "VOY", "NO"):
            return 0.0, "voyage header"
    if field == "country_of_origin":
        if len(sv.split()) > 5 or re.search(r"(?i)subject to|goods are not|origin\.", sv):
            return 0.0, "origin prose"
    return conf, None


def _math_check(fields: Dict[str, Dict[str, Any]], text: str, doc_type: str = "INVOICE"
                ) -> Dict[str, Any]:
    issues: List[str] = []
    get = lambda f: _num(fields.get(f, {}).get("value"))
    total, gw, nw, cbm = get("total_amount"), get("gross_weight"), get("net_weight"), get("cbm")
    line_sum = 0.0
    if doc_type == "INVOICE" and _LINE_HEADER_RE.search(text or ""):
        lines = re.findall(r"(\d[\d,]*\.?\d*)\s*\|\s*([0-9,]+\.?\d*)\s*\|\s*([0-9,]+\.?\d*)", text)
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


def _ai_text(text: str, missing: List[str], expected: str, deadline: float) -> Dict[str, Dict[str, Any]]:
    if missing:
        _emit(logging.INFO, "ai_disabled", 0.0,
              "generative AI disabled (AWS Textract migration); no gap-fill call",
              f"type={expected} missing={len(missing)}")
    return {}


def _ingest_textract(vision_fields: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    out: Dict[str, Dict[str, Any]] = {}
    for f, v in (vision_fields or {}).items():
        if f in _META_KEYS or not isinstance(v, dict) or v.get("value") is None:
            continue
        if f not in PATTERNS and f not in _ADAPTER_PASSTHROUGH:
            continue
        val = str(v["value"]).strip()
        if val.lower() in _BOILERPLATE:
            continue
        conf = min(_OCR_MAX, float(v.get("confidence", 0.0) or 0.0))
        conf, warn = _sanity(f, val, conf)
        if conf < _DROP_BELOW:
            continue
        if f == "hs_code":
            val = re.sub(r"\D", "", val)
        out[f] = {"value": val, "confidence": round(conf, 2),
                  "source": str(v.get("source") or "aws_textract"),
                  "source_snippet": str(v.get("source_snippet", ""))[:120],
                  **({"validation_warning": warn} if warn else {})}
    return out


def _merge(det: Dict[str, Dict[str, Any]], tex: Dict[str, Dict[str, Any]], ocr_text: bool
           ) -> Tuple[Dict[str, Dict[str, Any]], List[str]]:
    merged: Dict[str, Dict[str, Any]] = {}
    review: List[str] = []
    for field in set(det) | set(tex):
        d = det.get(field)
        t = tex.get(field)
        if d and d["confidence"] < _DROP_BELOW:
            d = None
        if t and t["confidence"] < _DROP_BELOW:
            t = None
        if not d and not t:
            continue
        if not d:
            merged[field] = t
            if t["confidence"] < _REVIEW_BELOW:
                review.append(field)
            continue
        if not t:
            merged[field] = d
            if d["confidence"] < _REVIEW_BELOW:
                review.append(field)
            continue
            
        d_val = str(d["value"])
        t_val = str(t["value"])
        d_conf = d["confidence"]
        t_conf = t["confidence"]
        d_src = d.get("source", "")
        
        if d_src == "deterministic" and not ocr_text:
            merged[field] = d
            if d_val != t_val:
                review.append(field)
                _emit(logging.INFO, "deterministic", d_conf, "digital deterministic wins over Textract", field)
            if merged[field]["confidence"] < _REVIEW_BELOW and field not in review:
                review.append(field)
            continue
            
        if d_val == t_val:
            merged[field] = d if d_conf >= t_conf else t
            if merged[field]["confidence"] < _REVIEW_BELOW:
                review.append(field)
            continue
            
        review.append(field)
        if abs(t_conf - d_conf) <= 0.05:
            merged[field] = t if t_conf >= d_conf else d
            _emit(logging.INFO, "merge", merged[field]["confidence"], "conflict within 0.05 margin", field)
        elif t_conf > d_conf:
            merged[field] = t
            _emit(logging.INFO, "textract", t_conf, "Textract wins over OCR deterministic", field)
        else:
            merged[field] = d
            _emit(logging.INFO, "deterministic_textract", d_conf, "OCR deterministic wins over Textract", field)
            
        if merged[field]["confidence"] < _REVIEW_BELOW and field not in review:
            review.append(field)
            
    return merged, review


def _reject(doc_type: str, expected: str, reason: str, action: str = "reject",
            ocr_text: bool = False, textract_called: bool = False) -> Dict[str, Any]:
    _emit(logging.WARNING, "slot-guard", 0.0, reason, f"Expected: {expected} | Detected: {doc_type}")
    return {"document_type": doc_type, "_document_type": doc_type, "transport_mode": "UNKNOWN",
            "_transport_mode": "UNKNOWN", "fields": {},
            "_slot_mismatch": {"value": True, "action": action},
            "_pipeline": {"path": ["slot-mismatch:short-circuit"],
                          "math": {"ok": True, "line_sum": 0.0, "total": None, "issues": []},
                          "coverage": 0.0, "extraction_confidence": 0.0,
                          "detection_confidence": 0.0, "vision_called": textract_called,
                          "textract_called": textract_called, "lc_enabled": False,
                          "ocr_text": ocr_text, "text_confidence": 0.0, "ocr_cap": 0.0,
                          "elapsed": 0.0},
            "_review_required": True, "_review_fields": ["slot_mismatch"],
            "_human_review": False, "confidence_avg": 0.0}


def extract_document(file_bytes: bytes = b"", path: str = "", mime_type: str = "",
                     local_text: str = "", is_scanned: bool = False,
                     expected_doc_type: str = "INVOICE", slot: str = "invoice",
                     parsed: Optional[Dict[str, Any]] = None,
                     lc_active: Optional[bool] = None,
                     present_types: Optional[Sequence[str]] = None) -> Dict[str, Any]:
    t0 = time.monotonic()
    expected = (expected_doc_type or "INVOICE").strip().upper()
    try:
        if parsed is None:
            parsed = {} if _parser is None else _parser.extract_text_any(path, expected)
        text = _clean(parsed.get("text") or local_text or "")
        detection = parsed.get("detection") or {}
        vision_fields = parsed.get("vision_fields") or {}
        if not detection and vision_fields:
            v_doc = str(vision_fields.get("document_type") or "UNKNOWN").upper()
            v_mis = bool(vision_fields.get("_slot_mismatch", False))
            if expected:
                v_mis = v_mis or v_doc not in ("UNKNOWN", expected)
            detection = {"detected_type": v_doc, "slot_mismatch": v_mis,
                         "action": "reject" if v_mis else "accept",
                         "detection_confidence": 0.85}
        vision_called = bool(parsed.get("vision_called")) or bool(vision_fields)
        textract_called = bool(parsed.get("textract_called")) or bool(vision_fields)
        if not detection and len(text) > 40 and _detect_type is not None:
            try:
                detection = _detect_type(text, expected) or {}
            except Exception as e:
                _emit(logging.WARNING, "detector", 0.0, f"detector fallback failed: {e}", expected)
        scanned = bool(parsed.get("is_scanned", is_scanned))
        detected = (detection.get("detected_type") or "UNKNOWN").upper()
        action = detection.get("action", "accept")
        slot_mismatch = (bool(detection.get("slot_mismatch")) or action == "reject"
                         or bool(vision_fields.get("_slot_mismatch", False)))
        ocr_text = bool(parsed.get("_ocr_text")) or scanned
        text_conf = float(parsed.get("_text_confidence") or 0.0)
        if slot_mismatch:
            return _reject(detected, expected, "slot mismatch; extraction short-circuited",
                           ocr_text=ocr_text, textract_called=textract_called)
        unknown = detected == "UNKNOWN"
        doc_type = "UNKNOWN" if unknown else detected
        if present_types is not None:
            lc_enabled = "LETTER_OF_CREDIT" in {str(t).upper() for t in present_types}
        elif lc_active is not None:
            lc_enabled = bool(lc_active)
        else:
            lc_enabled = doc_type == "LETTER_OF_CREDIT"
        if doc_type == "LETTER_OF_CREDIT" and not lc_enabled:
            return _reject(doc_type, expected, "LC present but shipment has no LC slot (3-doc mode)",
                           ocr_text=ocr_text, textract_called=textract_called)
        if ocr_text:
            det_conf = (max(0.0, min(_OCR_MAX, text_conf - 0.02))
                        if text_conf > 0 else _OCR_UNKNOWN_CONF)
        else:
            det_conf = _DIGITAL_CONF
        _emit(logging.INFO, "parser", float(parsed.get("extraction_confidence",
                                                        parsed.get("confidence", 0.0)) or 0.0),
              "parser consumed; no re-parse, no re-OCR",
              f"Slot: {slot} | Text: {len(text)} chars | Scanned: {scanned} | Type: {doc_type} "
              f"| ocr={ocr_text} det_cap={det_conf:.2f}")
        det = _deterministic(text, doc_type, det_conf, ocr_text) if len(text) > 40 else {}
        required = _CORE_REQUIRED if unknown else REQUIRED.get(doc_type, _CORE_REQUIRED)
        filled = sum(1 for f in required if f in det)
        coverage = 100.0 * filled / max(1, len(required))
        path_log = ["scanned:textract" if scanned else "digital:text", "deterministic:type-gated"]
        tex = _ingest_textract(vision_fields) if vision_fields else {}
        if tex:
            path_log.append("textract:reused")
            _emit(logging.INFO, "aws_textract", min(_OCR_MAX, text_conf or 0.85),
                  "reused adapter fields; re-validated; no second OCR",
                  f"Deterministic: {filled}/{len(required)} ({coverage:.0f}%) | textract={len(tex)}")
        elif unknown:
            path_log.append("ai:disabled-unknown-type")
            _emit(logging.WARNING, "detector", 0.3, "UNKNOWN type; verification required; AI disabled",
                  f"Deterministic: {filled}/{len(required)} ({coverage:.0f}%)")
        elif coverage >= 90:
            path_log.append("ai:disabled-coverage-ok")
            _emit(logging.INFO, "deterministic", det_conf, "coverage>=90; no gap-fill needed",
                  f"Deterministic: {filled}/{len(required)} ({coverage:.0f}%)")
        else:
            missing = [f for f in required if f not in det]
            _ai_text(text, missing, doc_type, t0 + TOTAL_BUDGET)
            path_log.append("ai:disabled")
            _emit(logging.INFO, "deterministic", det_conf,
                  "partial coverage; generative gap-fill disabled (Textract-only)",
                  f"Deterministic: {filled}/{len(required)} ({coverage:.0f}%)")
        merged, review = _merge(det, tex, ocr_text)
        math = _math_check(merged, text, doc_type)
        if not math["ok"]:
            review.extend(math["issues"])
        review.extend(f for f, i in merged.items() if i["confidence"] < _REVIEW_BELOW)
        if unknown:
            review.append("unknown_type")
        if not merged:
            review.append("no_fields")
        review = sorted(set(review))
        conf_avg = round(sum(i["confidence"] for i in merged.values()) / max(1, len(merged)), 2)
        transport = ("SEA" if merged.get("vessel_name") or doc_type == "BILL_OF_LADING"
                     else "AIR" if merged.get("flight_number") or doc_type == "AIR_WAYBILL"
                     else "UNKNOWN")
        result = {"document_type": doc_type, "_document_type": doc_type,
                  "transport_mode": transport, "_transport_mode": transport, "fields": merged,
                  "_slot_mismatch": {"value": False, "action": action},
                  "_pipeline": {"path": path_log, "math": math, "coverage": round(coverage, 1),
                                "extraction_confidence": float(parsed.get("extraction_confidence",
                                                                            parsed.get("confidence", 0.0)) or 0.0),
                                "detection_confidence": detection.get("detection_confidence", 0.0),
                                "vision_called": vision_called, "textract_called": textract_called,
                                "lc_enabled": lc_enabled, "ocr_text": ocr_text,
                                "text_confidence": round(text_conf, 3), "ocr_cap": round(det_conf, 2),
                                "elapsed": round(time.monotonic() - t0, 3)},
                  "_review_required": bool(review), "_review_fields": review,
                  "_human_review": any(i["confidence"] < _HUMAN_BELOW for i in merged.values()),
                  "confidence_avg": conf_avg}
        _emit(logging.INFO, "merged", conf_avg, "final assembly",
              f"Final: {len(merged)} fields, review_required={result['_review_required']}, "
              f"confidence_avg={conf_avg}")
        _emit(logging.INFO, "math", 0.97 if math["ok"] else 0.5, "math sanity",
              f"Math check: line_sum={math['line_sum']}, total={math['total']} -> "
              f"{'OK' if math['ok'] else 'FAIL'}")
        return result
    except Exception as e:
        logger.exception("[extractor] internal error")
        return {"document_type": expected, "_document_type": expected,
                "transport_mode": "UNKNOWN", "fields": {},
                "_slot_mismatch": {"value": False, "action": "ai_verify"},
                "_pipeline": {"path": ["error"], "math": {"ok": False, "issues": [str(e)]}},
                "_review_required": True, "_review_fields": ["internal_error"],
                "_human_review": True, "confidence_avg": 0.0,
                "decision_reason": f"internal extraction error: {e}"}


def _self_test() -> None:
    inv = ("COMMERCIAL INVOICE\nINVOICE NO: APEX-2026-1142\nDATE: November 15. 2026\n"
           "SELLER: APEX TRADING LTD\nTO (APPLICANT / BUYER): GLOBAL IMPORTS INC\nTOTAL AMOUNT: 185700.00\n"
           "CURRENCY: USD\nHS CODE: 8428.90\nINCOTERMS: CIF Rotterdam Incoterms® 2020\nCOUNTRY OF ORIGIN: P.R. China\n"
           "PORT OF LOADING (POL): Shanghai\nPORT OF DISCHARGE (POD): LOS ANGELES\nCREDIT NO: LC-999\n")
    p = {"text": inv, "is_scanned": False, "_ocr_text": False, "extraction_confidence": 0.99,
         "detection": {"detected_type": "INVOICE", "detection_confidence": 0.95,
                       "slot_mismatch": False, "action": "accept"}}
    r = extract_document(parsed=p, expected_doc_type="INVOICE")
    assert r["fields"]["invoice_number"]["confidence"] == 0.97
    assert r["fields"]["invoice_date"]["value"] == "November 15. 2026"
    assert r["fields"]["buyer_name"]["value"] == "GLOBAL IMPORTS INC"
    assert r["fields"]["hs_code"]["value"] == "842890"
    assert "Rotterdam" in r["fields"]["incoterms"]["value"]
    assert r["fields"]["port_of_loading"]["value"] == "Shanghai"
    assert r["fields"]["country_of_origin"]["value"] == "P.R. China"
    
    # Boilerplate rejection
    assert _sanity("total_amount", "Total Amount", 0.9)[0] == 0.0
    assert _sanity("voyage_number", "MV", 0.9)[0] == 0.0
    
    # Origin prose rejection
    assert _sanity("country_of_origin", "Origin. The goods are not subject to", 0.9)[0] == 0.0
    
    # OCR Merge: Textract wins over low-conf OCR
    det_ocr = {"total_amount": {"value": "100", "confidence": 0.64, "source": "deterministic_textract"}}
    tex = {"total_amount": {"value": "1000", "confidence": 0.92, "source": "aws_textract"}}
    m, rev = _merge(det_ocr, tex, ocr_text=True)
    assert m["total_amount"]["value"] == "1000" and "total_amount" in rev
    
    # Digital Merge: Digital deterministic wins
    det_dig = {"total_amount": {"value": "100", "confidence": 0.97, "source": "deterministic"}}
    m2, rev2 = _merge(det_dig, tex, ocr_text=False)
    assert m2["total_amount"]["value"] == "100" and "total_amount" in rev2
    
    # Conflict within 0.05 margin
    det_close = {"cbm": {"value": "45", "confidence": 0.88, "source": "deterministic_textract"}}
    tex_close = {"cbm": {"value": "47", "confidence": 0.90, "source": "aws_textract"}}
    m3, rev3 = _merge(det_close, tex_close, ocr_text=True)
    assert m3["cbm"]["value"] == "47" and "cbm" in rev3

    # Never-raise on garbage
    rg = extract_document(parsed={"text": None, "detection": "bad"}, expected_doc_type="INVOICE")
    assert isinstance(rg, dict) and "fields" in rg
    print("extraction_pipeline self-test OK")


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    _self_test()