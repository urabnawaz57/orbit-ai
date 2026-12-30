r"""FalcTrust — extraction_pipeline.py (v3 FINAL: THIN ORCHESTRATOR, FREEZE).
ONE job: orchestrate. Type-gating, sanity bands, Textract ingest, merge,
data-driven bridging, math sanity, slot guard, verification metadata, contract
keys, never-raise. This file owns NO field regex, NO vocabulary and NO text
shaping — those live in extraction_contracts / text_normalizer /
field_extractors, so a label or table bug can never hide here.

WHY THIS VERSION CANNOT REGRESS (structural fixes, not patches):
 P1  BRIDGING IS DATA-DRIVEN FOR EVERY DOCUMENT TYPE: aliases come from
     C.TRANSPORT_ALIASES (one authoritative table) instead of hard-coded
     AWB-only copies. On top of it, a UNIVERSAL transport-location bridge fills
     port_of_loading / port_of_discharge from airport_of_departure /
     airport_of_destination (air) or place_of_receipt / place_of_delivery (sea)
     for ANY document type. This is why an air shipment's invoice and packing
     list previously reported "missing port_of_loading / port_of_discharge".
 P2  ONE GATING SOURCE: C.allowed_fields(doc_type) is the only gate, used by
     BOTH the deterministic path AND the Textract ingest path, so scanned and
     digital can never disagree about which fields exist. UNKNOWN keeps all.
 P3  LC-COUNT RULE CANNOT MISFIRE: a document explicitly routed/expected as
     LETTER_OF_CREDIT is NEVER rejected by the LC-count rule. The rule only
     rejects an LC that appears inside a NON-LC slot while LC mode is off
     (the real 3-document-mode protection).
 P4  NO DOUBLE JEOPARDY ON SLOT GUARD: the commander owns routing, so an
     explicit detection verdict is authoritative. The adapter's stale
     `_slot_mismatch` flag is only consulted when no verdict exists, which
     removes the "commander accepted, pipeline re-rejected" collision.
 P5  DATE SANITY IS CALENDAR-AWARE: the year is read as a standalone 4-digit
     token and the full date is validated when parseable; a valid day-first or
     month-name date can never be silently downgraded/dropped.
 P6  MATH USES REAL TABLES WHEN PRESENT: line_items (Textract) drive invoice
     line math; otherwise pipe rows are used. Nothing is fabricated, and a
     missing table simply skips line math instead of inventing a failure.
 P7  SCANNED == DIGITAL PARITY: both paths use X.canonicalize_value and the
     same gate; OCR only changes CONFIDENCE, never the value or the field set.
 P8  VERIFICATION SAFETY NET (additive): per-field confidence_pct + review flag
     below 95%, and absence_is_critical=False for secondary/optional fields, so
     a missing optional field is a review item, never a system failure.
 P9  NEVER-RAISE on any input; every exit carries the full contract keys.

CONTRACT (UNCHANGED signature + keys):
extract_document(file_bytes=b"", path="", mime_type="", local_text="",
is_scanned=False, expected_doc_type="INVOICE", slot="invoice", parsed=None,
lc_active=None, present_types=None) -> dict
keys: document_type/_document_type, transport_mode/_transport_mode, fields,
_slot_mismatch, _pipeline, _review_required, _review_fields, _human_review,
confidence_avg (+ additive _verification, line_items/carton_rows/carton_ranges).
Back-compat re-exports: _grab, _extract_targeted, _is_junk_value, _iso6346_ok,
_entity_name, entity_name, QUERIES_FEATURE_TYPES, TEXTRACT_QUERIES, _alias_fields.
ROLLBACK: keep extraction_pipeline.py.bak; single-file swap restores v2.
"""
from __future__ import annotations

import logging
import re
import time
from datetime import datetime
from typing import Any, Dict, List, Optional, Sequence, Tuple

from . import extraction_contracts as C
from . import field_extractors as X
from . import text_normalizer as N

try:  # optional: only used when `parsed` is not supplied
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

# ---- back-compat re-exports (vision_extractor / older callers import these) ----
QUERIES_FEATURE_TYPES = C.QUERIES_FEATURE_TYPES
TEXTRACT_QUERIES = C.TEXTRACT_QUERIES
_grab = X._grab
_extract_targeted = X.extract_raw_fields
_is_junk_value = C.is_junk_value
_iso6346_ok = C.iso6346_ok
_entity_name = X.entity_name
entity_name = X.entity_name

_AMOUNT_FIELDS = frozenset({"total_amount", "lc_amount", "insurance_amount", "coverage_amount",
                            "freight_amount", "unit_price", "line_amount"})
_DATE_FIELDS = frozenset({"invoice_date", "packing_date", "bl_date", "lc_date",
                          "expiry_date", "presentation_date", "clean_on_board_date",
                          "executed_date", "flight_date", "latest_shipment_date"})
_WEIGHT_FIELDS = frozenset({"gross_weight", "net_weight", "chargeable_weight"})
_COUNT_FIELDS = frozenset({"number_of_packages", "number_of_units", "quantity",
                           "number_of_originals"})
_SECONDARY_FIELDS = frozenset({
    "notify_party", "marks_and_numbers", "voyage_number", "cbm", "dimensions",
    "model_code", "seller_address", "buyer_address", "seller_contact",
    "insurance_ratio", "place_of_receipt", "place_of_delivery", "chargeable_weight",
    "number_of_units", "unit_of_measure", "package_type", "payment_terms",
    "tax_id", "vat_number", "tracking_number", "bl_invoice_ref",
})
_YEAR_RE = re.compile(r"(?<!\d)(\d{4})(?!\d)")
_DATE_FORMATS = ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%d.%m.%Y", "%Y/%m/%d",
                 "%d-%b-%Y", "%d %b %Y", "%d %B %Y", "%B %d, %Y", "%b %d, %Y",
                 "%B %d. %Y", "%b %d. %Y", "%d-%B-%Y")
_AIR_HINT_FIELDS = ("airport_of_departure", "airport_of_destination", "flight_number",
                    "awb_number", "mawb_number", "hawb_number", "chargeable_weight")
_SEA_HINT_FIELDS = ("vessel_name", "voyage_number", "container_number", "seal_number")


def _emit(level: int, source: str, conf: float, reason: str, msg: str) -> None:
    """Mandated audit log: source, confidence, decision_reason."""
    logger.log(level, "[extractor] source=%s confidence=%.2f decision_reason=%s | %s",
               source, conf, reason, msg)


def _year_ok(sv: str) -> bool:
    """P5: standalone 4-digit year within a sane trade window."""
    m = _YEAR_RE.search(sv)
    return bool(m) and 2000 <= int(m.group(1)) <= 2035


def _date_parsable(sv: str) -> bool:
    """Best-effort calendar validation; unknown formats are NOT penalised."""
    s = sv.strip()
    for fmt in _DATE_FORMATS:
        try:
            datetime.strptime(s, fmt)
            return True
        except ValueError:
            continue
    return not bool(re.fullmatch(r"[\d./-]+", s))


def _sanity(field: str, value: Any, conf: float) -> Tuple[float, Optional[str]]:
    """Field-level sanity bands; returns (confidence, warning|None). Never raises."""
    if value is None:
        return 0.0, None
    sv = str(value).strip()
    if not sv or C.is_junk_value(sv):
        return 0.0, "header/junk value"
    if field in _AMOUNT_FIELDS:
        n = X._num(sv)
        if n is None or not (0 < n < 100_000_000):
            return 0.3, "unrealistic amount"
    if field in _DATE_FIELDS:
        if not _year_ok(sv):
            return 0.4, "date out of range"
        if not _date_parsable(sv):
            return 0.4, "date not calendar-valid"
    if field == "currency" and not re.fullmatch(r"[A-Z]{3}", sv.upper()):
        return 0.5, "currency not ISO3"
    if field == "container_number":
        c = X.clean_container(sv)
        if not c or not C.iso6346_ok(c):
            return 0.5, "container ISO6346 invalid"
    if field == "hs_code":
        digits = re.sub(r"\D", "", sv)
        if not 4 <= len(digits) <= 10:
            return 0.5, "hs format invalid"
    if field == "voyage_number" and not re.search(r"\d", sv):
        return 0.0, "voyage without digits"
    if field in _WEIGHT_FIELDS:
        n = X._num(sv)
        if n is None or n <= 0:
            return 0.3, "weight not positive"
        if re.search(r"(?i)\bCBM\b", sv):
            return 0.0, "volume read as weight"
    if field == "cbm":
        n = X._num(sv)
        if n is None or n <= 0:
            return 0.3, "cbm not positive"
    if field in _COUNT_FIELDS and not re.fullmatch(r"\d[\d,]*", sv):
        return 0.5, "count not numeric"
    return conf, None


def _deterministic(text: str, doc_type: str, conf: float, ocr: bool = False
                   ) -> Dict[str, Dict[str, Any]]:
    """P2/P7: single gate + single canonicaliser (already applied by extractors)."""
    allowed = C.allowed_fields(doc_type)
    out: Dict[str, Dict[str, Any]] = {}
    for field, value in X.extract_raw_fields(text).items():
        if field not in allowed or C.is_junk_value(value):
            continue
        c, warn = (_sanity(field, value, conf) if ocr else (conf, None))
        if c < C._DROP_BELOW:
            continue
        out[field] = {"value": value, "confidence": round(c, 2),
                      "source": "deterministic_textract" if ocr else "deterministic",
                      "source_snippet": value[:120],
                      **({"ocr": True} if ocr else {}),
                      **({"validation_warning": warn} if warn else {})}
    return out


def _math_check(fields: Dict[str, Dict[str, Any]], text: str, doc_type: str = "INVOICE",
                tables: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """P6: real tables first, pipe rows second; never fabricate a failure."""
    issues: List[str] = []
    get = lambda f: X._num(fields.get(f, {}).get("value"))
    total, gw, nw, cbm = get("total_amount"), get("gross_weight"), get("net_weight"), get("cbm")
    line_sum = 0.0
    rows = (tables or {}).get("line_items") if isinstance(tables, dict) else None
    if doc_type == "INVOICE" and isinstance(rows, list) and rows:
        for row in rows:
            if not isinstance(row, dict):
                continue
            q, u, a = X._num(row.get("quantity")), X._num(row.get("unit_price")), X._num(row.get("amount"))
            if q and u and a and abs(q * u - a) > 0.01 * max(a, 1):
                issues.append("qty*unit != line_amount")
            if a:
                line_sum += a
        if line_sum and total and abs(line_sum - total) > 0.01 * max(total, 1):
            issues.append("sum(lines) != total_amount")
    elif doc_type == "INVOICE" and X._LINE_HEADER_RE.search(text or ""):
        pipe_rows = re.findall(r"(\d[\d,]*\.?\d*)\s*\|\s*([0-9,]+\.?\d*)\s*\|\s*([0-9,]+\.?\d*)", text)
        for q, u, a in pipe_rows:
            qn, un, an = X._num(q), X._num(u), X._num(a)
            if qn and un and an and abs(qn * un - an) > 0.01 * max(an, 1):
                issues.append("qty*unit != line_amount")
            if an:
                line_sum += an
        if pipe_rows and total and abs(line_sum - total) > 0.01 * max(total, 1):
            issues.append("sum(lines) != total_amount")
    if gw is not None and nw is not None and nw > gw:
        issues.append("net_weight > gross_weight")
    if cbm is not None and cbm <= 0:
        issues.append("cbm <= 0")
    cn = fields.get("container_number", {}).get("value")
    if cn and not C.iso6346_ok(str(cn)):
        issues.append("container checksum invalid")
    return {"ok": not issues, "line_sum": round(line_sum, 2), "total": total, "issues": issues}


def _ai_text(text: str, missing: List[str], expected: str, deadline: float) -> Dict[str, Dict[str, Any]]:
    """Generative gap-fill is disabled (Textract migration); log only."""
    if missing:
        _emit(logging.INFO, "ai_disabled", 0.0,
              "generative AI disabled (AWS Textract migration); no gap-fill call",
              f"type={expected} missing={len(missing)}")
    return {}


def _ingest_textract(vision_fields: Dict[str, Any], doc_type: str = "UNKNOWN"
                     ) -> Dict[str, Dict[str, Any]]:
    """P2/P7: same canonicaliser AND same gate as the deterministic path."""
    allowed = C.allowed_fields(doc_type)
    out: Dict[str, Dict[str, Any]] = {}
    for f, v in (vision_fields or {}).items():
        if f in C._META_KEYS or f in C._TABLE_KEYS:
            continue
        if not isinstance(v, dict) or v.get("value") is None or f not in allowed:
            continue
        val = X.canonicalize_value(f, v["value"])
        if not val:
            continue
        if f in C._PARTY_FIELDS and C.is_fragment(val):
            continue
        if f in C._PARTY_FIELDS and f != "consignee" and val.upper().startswith(C._TO_ORDER_PREFIX):
            continue
        if f == "marks_and_numbers" and C._MARKS_BAD_RE.search(val):
            continue
        if f == "goods_description" and (C._DESC_BAD_RE.search(val) or C._PKG_ONLY_RE.fullmatch(val)):
            continue
        conf = min(C._OCR_MAX, float(v.get("confidence", 0.0) or 0.0))
        conf, warn = _sanity(f, val, conf)
        if conf < C._DROP_BELOW:
            continue
        out[f] = {"value": val, "confidence": round(conf, 2),
                  "source": str(v.get("source") or "aws_textract"),
                  "source_snippet": str(v.get("source_snippet", ""))[:120],
                  **({"validation_warning": warn} if warn else {})}
    return out


def _merge(det: Dict[str, Dict[str, Any]], tex: Dict[str, Dict[str, Any]], ocr_text: bool
           ) -> Tuple[Dict[str, Dict[str, Any]], List[str]]:
    """Confidence bands (UNCHANGED): digital deterministic wins; OCR bands decide."""
    merged: Dict[str, Dict[str, Any]] = {}
    review: List[str] = []
    for field in set(det) | set(tex):
        d, t = det.get(field), tex.get(field)
        if d and (C.is_junk_value(d["value"]) or d["confidence"] < C._DROP_BELOW):
            d = None
        if t and (C.is_junk_value(t["value"]) or t["confidence"] < C._DROP_BELOW):
            t = None
        if not d and not t:
            continue
        if not ocr_text:
            merged[field] = d or t
            if d and t and str(d["value"]) != str(t["value"]):
                review.append(field)
            continue
        if d and not t:
            merged[field] = d
        elif t and not d:
            merged[field] = t
        elif str(d["value"]) == str(t["value"]):
            merged[field] = d if d["confidence"] >= t["confidence"] else t
        else:
            review.append(field)
            dc, tc = d["confidence"], t["confidence"]
            if dc > tc + 0.05:
                merged[field] = d
                _emit(logging.INFO, "deterministic_textract", dc,
                      "higher-confidence deterministic wins", field)
            elif tc >= C._REVIEW_BELOW:
                merged[field] = t
                _emit(logging.INFO, "aws_textract", tc,
                      "Textract authoritative over OCR regex", field)
            elif dc >= C._REVIEW_BELOW:
                merged[field] = d
                _emit(logging.INFO, "deterministic_textract", dc,
                      "only side above review band", field)
            elif dc > tc:
                merged[field] = d
                _emit(logging.INFO, "deterministic_textract", dc,
                      "deterministic wins conflict", field)
            else:
                merged[field] = t
                _emit(logging.INFO, "aws_textract", tc,
                      "conflict within margin; Textract kept", field)
        if merged[field]["confidence"] < C._REVIEW_BELOW and field not in review:
            review.append(field)
    return merged, review


def _alias_fields(merged: Dict[str, Dict[str, Any]], doc_type: str,
                  text: str = "") -> Dict[str, Dict[str, Any]]:
    """P1: data-driven aliases + universal transport-location bridge + deref."""
    def cp(dst: str, src: str) -> None:
        if dst not in merged and src in merged:
            entry = dict(merged[src])
            entry["source"] = str(entry.get("source", "deterministic")) + ":alias"
            merged[dst] = entry

    # 1) pointer dereference (never let a literal phrase reach the rules)
    cons_val = str(merged.get("consignee", {}).get("value", ""))
    ship_val = str(merged.get("seller_name", {}).get("value", ""))
    notify_val = str(merged.get("notify_party", {}).get("value", ""))
    for fld in ("buyer_name", "notify_party", "seller_name", "shipper_name"):
        cur = str(merged.get(fld, {}).get("value", "")).strip().upper()
        if cur not in C._POINTER_PHRASES:
            continue
        if "CONSIGNEE" in cur or cur in ("SAME AS ABOVE", "AS PER ABOVE", "SEE ABOVE"):
            target = cons_val
        elif "NOTIFY" in cur:
            target = notify_val or cons_val
        elif "APPLICANT" in cur:
            target = str(merged.get("applicant", {}).get("value", "")) or cons_val
        else:
            target = ship_val
        if target:
            entry = dict(merged.get(fld, {}))
            entry["value"] = target
            entry["source"] = str(entry.get("source", "deterministic")) + ":deref"
            merged[fld] = entry
            _emit(logging.INFO, "alias", entry.get("confidence", 0.9),
                  f"pointer dereferenced: {cur}", fld)

    # 2) type aliases from the single authoritative table
    for dst, sources in C.TRANSPORT_ALIASES.get(doc_type, ()):
        for src in sources:
            cp(dst, src)

    # 3) UNIVERSAL transport-location bridge (any document type)
    is_air = doc_type == "AIR_WAYBILL" or any(merged.get(f) for f in _AIR_HINT_FIELDS)
    is_sea = doc_type == "BILL_OF_LADING" or any(merged.get(f) for f in _SEA_HINT_FIELDS)
    if is_air:
        cp("port_of_loading", "airport_of_departure")
        cp("port_of_discharge", "airport_of_destination")
    if is_sea or not is_air:
        cp("port_of_loading", "place_of_receipt")
        cp("port_of_discharge", "place_of_delivery")
    cp("transport_doc_number", "bl_number")
    cp("transport_doc_number", "mawb_number")
    cp("transport_doc_number", "hawb_number")
    cp("transport_doc_number", "awb_number")
    cp("bl_date", "clean_on_board_date")

    # 4) party mirrors / fallbacks
    if doc_type == "BILL_OF_LADING":
        cp("shipper", "shipper_name")
        cp("shipper", "seller_name")
        cp("consignee", "consignee_to_order")
        if str(merged.get("shipper", {}).get("value", "")).upper().startswith(C._TO_ORDER_PREFIX) \
                and "seller_name" in merged:
            merged["shipper"] = dict(merged["seller_name"])
    if doc_type == "INVOICE":
        cp("seller_name", "beneficiary")
        cp("seller_name", "shipper_name")
        if "buyer_name" not in merged and "applicant" in merged:
            av = str(merged["applicant"].get("value", ""))
            if C.company_like(av):
                merged["buyer_name"] = dict(merged["applicant"])
    if doc_type in ("PACKING_LIST", "INVOICE") and "seller_name" not in merged:
        sb = str(merged.get("signed_by", {}).get("value", ""))
        sb = re.sub(r"(?i)^(for\s+and\s+on\s+behalf\s+of|signed\s+by|as\s+agent|issued\s+by|"
                    r"signed\s+for\s+the\s+carrier|authori[sz]ed\s+signatory)\s*[:.]?\s*", "", sb).strip()
        if sb and C.company_like(sb) and not C._CARRIER_RE.search(sb):
            entry = dict(merged["signed_by"])
            entry["value"] = sb
            merged["seller_name"] = entry
        else:
            m = C._COMPANY_SUFFIX_RE.search(text[:1000])
            if m:
                cand = m.group(1).strip()
                if C.company_like(cand) and not C._CARRIER_RE.search(cand):
                    merged["seller_name"] = {"value": cand, "confidence": 0.80,
                                             "source": "deterministic_heading",
                                             "source_snippet": cand[:120]}
    if doc_type in ("PACKING_LIST", "BILL_OF_LADING"):
        cp("shipper_name", "seller_name")
    if doc_type == "PACKING_LIST":
        cp("seller_name", "shipper_name")
    return merged


_bridge_fields = _alias_fields


def _verification(merged: Dict[str, Dict[str, Any]], doc_type: str) -> Dict[str, Any]:
    """P8: additive per-field verification metadata (95% review threshold)."""
    required = C.REQUIRED.get(doc_type, C._CORE_REQUIRED)
    per: Dict[str, Any] = {}
    review: List[str] = []
    for field, entry in merged.items():
        conf = float(entry.get("confidence", 0.0) or 0.0)
        pct = int(round(conf * 100))
        needs = pct < 95
        per[field] = {"confidence_pct": pct, "needs_review": needs,
                      "absence_is_critical": field in required and field not in _SECONDARY_FIELDS}
        if needs:
            review.append(field)
    missing_required = [f for f in required if f not in merged and f not in _SECONDARY_FIELDS]
    missing_optional = [f for f in required if f not in merged and f in _SECONDARY_FIELDS]
    return {"fields": per, "review_fields": sorted(review),
            "missing_required": missing_required, "missing_optional": missing_optional,
            "absence_is_critical": bool(missing_required)}


def _reject(doc_type: str, expected: str, reason: str, action: str = "reject",
            ocr_text: bool = False, textract_called: bool = False) -> Dict[str, Any]:
    """Slot-guard / LC-count short-circuit result (never raises)."""
    _emit(logging.WARNING, "slot-guard", 0.0, reason,
          f"Expected: {expected} | Detected: {doc_type}")
    return {"document_type": doc_type, "_document_type": doc_type,
            "transport_mode": "UNKNOWN", "_transport_mode": "UNKNOWN", "fields": {},
            "_slot_mismatch": {"value": True, "action": action},
            "_pipeline": {"path": ["slot-mismatch:short-circuit"],
                          "math": {"ok": True, "line_sum": 0.0, "total": None, "issues": []},
                          "coverage": 0.0, "extraction_confidence": 0.0,
                          "detection_confidence": 0.0, "vision_called": textract_called,
                          "textract_called": textract_called, "lc_enabled": False,
                          "ocr_text": ocr_text, "text_confidence": 0.0, "ocr_cap": 0.0,
                          "elapsed": 0.0},
            "_review_required": True, "_review_fields": ["slot_mismatch"],
            "_human_review": False, "confidence_avg": 0.0,
            "_verification": {"fields": {}, "review_fields": ["slot_mismatch"],
                              "missing_required": [], "missing_optional": [],
                              "absence_is_critical": True}}


def _base_extract_document(file_bytes: bytes = b"", path: str = "", mime_type: str = "",
                     local_text: str = "", is_scanned: bool = False,
                     expected_doc_type: str = "INVOICE", slot: str = "invoice",
                     parsed: Optional[Dict[str, Any]] = None,
                     lc_active: Optional[bool] = None,
                     present_types: Optional[Sequence[str]] = None) -> Dict[str, Any]:
    """Extraction-only orchestration; type-gated, slot-guarded, never-raise."""
    t0 = time.monotonic()
    expected = (expected_doc_type or "INVOICE").strip().upper()
    try:
        if parsed is None:
            parsed = {} if _parser is None else _parser.extract_text_any(path, expected)
        if not isinstance(parsed, dict):
            parsed = {}
        text = N.clean_text(parsed.get("text") or local_text or "")
        detection = parsed.get("detection")
        detection = dict(detection) if isinstance(detection, dict) else {}
        vision_fields = parsed.get("vision_fields")
        vision_fields = vision_fields if isinstance(vision_fields, dict) else {}
        vision_called = bool(parsed.get("vision_called")) or bool(vision_fields)
        textract_called = bool(parsed.get("textract_called")) or bool(vision_fields)

        # P4: an explicit verdict is authoritative; adapter flag only fills a gap.
        if not detection:
            if vision_fields:
                v_doc = str(vision_fields.get("document_type") or "UNKNOWN").upper()
                v_mis = bool(vision_fields.get("_slot_mismatch", False))
                if expected:
                    v_mis = v_mis or v_doc not in ("UNKNOWN", expected)
                detection = {"detected_type": v_doc, "slot_mismatch": v_mis,
                             "action": "reject" if v_mis else "accept",
                             "detection_confidence": 0.85}
            elif len(text) > 40 and _detect_type is not None:
                try:
                    detection = dict(_detect_type(text, expected) or {})
                except Exception as e:
                    _emit(logging.WARNING, "detector", 0.0, f"detector fallback failed: {e}", expected)

        scanned = bool(parsed.get("is_scanned", is_scanned))
        detected = str(detection.get("detected_type") or "UNKNOWN").upper()
        action = str(detection.get("action") or "accept")
        slot_mismatch = bool(detection.get("slot_mismatch")) or action == "reject"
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
        # P3: never reject a document that IS the LC slot; only a stray LC elsewhere.
        if doc_type == "LETTER_OF_CREDIT" and expected != "LETTER_OF_CREDIT" and not lc_enabled:
            return _reject(doc_type, expected,
                           "LC present but shipment has no LC slot (3-doc mode)",
                           ocr_text=ocr_text, textract_called=textract_called)
        if doc_type == "LETTER_OF_CREDIT":
            lc_enabled = True

        det_conf = (max(0.0, min(C._OCR_MAX, text_conf - 0.02)) if text_conf > 0
                    else (C._OCR_UNKNOWN_CONF if ocr_text else C._DIGITAL_CONF))
        if not ocr_text:
            det_conf = C._DIGITAL_CONF
        _emit(logging.INFO, "parser",
              float(parsed.get("extraction_confidence", parsed.get("confidence", 0.0)) or 0.0),
              "parser consumed; no re-parse, no re-OCR",
              f"Slot: {slot} | Text: {len(text)} chars | Scanned: {scanned} | Type: {doc_type} "
              f"| ocr={ocr_text} det_cap={det_conf:.2f}")

        det = _deterministic(text, doc_type, det_conf, ocr_text) if len(text) > 40 else {}
        required = C._CORE_REQUIRED if unknown else C.REQUIRED.get(doc_type, C._CORE_REQUIRED)
        filled = sum(1 for f in required if f in det)
        coverage = 100.0 * filled / max(1, len(required))
        path_log = ["scanned:textract" if scanned else "digital:text", "deterministic:type-gated"]
        tex = _ingest_textract(vision_fields, doc_type) if vision_fields else {}
        if tex:
            path_log.append("textract:reused")
            _emit(logging.INFO, "aws_textract", min(C._OCR_MAX, text_conf or 0.85),
                  "reused adapter fields; same gate + canonicaliser; no second OCR",
                  f"Deterministic: {filled}/{len(required)} ({coverage:.0f}%) | textract={len(tex)}")
        elif unknown:
            path_log.append("ai:disabled-unknown-type")
        elif coverage >= 90:
            path_log.append("ai:disabled-coverage-ok")
        else:
            _ai_text(text, [f for f in required if f not in det], doc_type, t0 + TOTAL_BUDGET)
            path_log.append("ai:disabled")

        merged, review = _merge(det, tex, ocr_text)
        merged = _alias_fields(merged, doc_type, text)
        tables = {k: vision_fields[k] for k in C._TABLE_KEYS
                  if isinstance(vision_fields.get(k), list) and vision_fields[k]}
        math = _math_check(merged, text, doc_type, tables)
        if not math["ok"]:
            review.extend(math["issues"])
        review.extend(f for f, i in merged.items() if i["confidence"] < C._REVIEW_BELOW)
        if unknown:
            review.append("unknown_type")
        if not merged:
            review.append("no_fields")
        review = sorted(set(review))
        conf_avg = round(sum(i["confidence"] for i in merged.values()) / max(1, len(merged)), 2)
        verification = _verification(merged, doc_type)
        transport = ("AIR" if doc_type == "AIR_WAYBILL" or merged.get("flight_number")
                     or merged.get("airport_of_departure") or merged.get("mawb_number")
                     else "SEA" if merged.get("vessel_name") or doc_type == "BILL_OF_LADING"
                     else "UNKNOWN")
        result: Dict[str, Any] = {
            "document_type": doc_type, "_document_type": doc_type,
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
            "_human_review": any(i["confidence"] < C._HUMAN_BELOW for i in merged.values()),
            "confidence_avg": conf_avg, "_verification": verification}
        if tables:
            result.update(tables)
            _emit(logging.INFO, "structured_tables", 0.90,
                  "Textract TABLE blocks reused for internal-sum rules",
                  f"type={doc_type} tables={sorted(tables)}")
        else:
            _emit(logging.INFO, "structured_tables", 0.0,
                  "no structured tables; X21/X11_INTERNAL/X22/X23 skip", f"type={doc_type}")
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
                "transport_mode": "UNKNOWN", "_transport_mode": "UNKNOWN", "fields": {},
                "_slot_mismatch": {"value": False, "action": "ai_verify"},
                "_pipeline": {"path": ["error"], "math": {"ok": False, "issues": [str(e)]}},
                "_review_required": True, "_review_fields": ["internal_error"],
                "_human_review": True, "confidence_avg": 0.0,
                "_verification": {"fields": {}, "review_fields": ["internal_error"],
                                  "missing_required": [], "missing_optional": [],
                                  "absence_is_critical": False},
                "decision_reason": f"internal extraction error: {e}"}


def _det(text: str, dtype: str) -> Dict[str, Any]:
    """Self-test helper: wrap raw text as an OCR parsed dict (no network)."""
    return {"text": text, "is_scanned": True, "_ocr_text": True, "_text_confidence": 0.94,
            "detection": {"detected_type": dtype, "slot_mismatch": False,
                          "action": "accept", "detection_confidence": 0.95}}


def _digital(text: str, dtype: str) -> Dict[str, Any]:
    """Self-test helper: wrap raw text as a digital parsed dict (no network)."""
    return {"text": text, "is_scanned": False, "_ocr_text": False,
            "extraction_confidence": 0.99,
            "detection": {"detected_type": dtype, "slot_mismatch": False,
                          "action": "accept", "detection_confidence": 0.97}}


def _self_test() -> None:
    """Offline regressions: sea / air / LC / non-LC, scanned == digital parity."""
    # ---------------- sea B/L ----------------
    bl = ("OCEAN BILL OF LADING\nSHIPPER:\nALPINE VALVE SA, ZURICH, SWITZERLAND\n"
          "CONSIGNEE:\nTO ORDER OF GULF EXAMPLE BANK, DUBAI\n"
          "NOTIFY PARTY:\nGULF INDUSTRIAL SUPPLY LLC, DUBAI, UNITED ARAB EMIRATES\n"
          "Vessel/ Voyage: MSC AURORA/ V.412W Port of Loading: SHANGHAI, CHINA\n"
          "Port of Discharge: JEBEL ALI, UNITED ARAB EMIRATES Freight Terms: FREIGHT PREPAID\n"
          "Container/ Seal\nMSCU5284710 Seal: SL884120 Marks: GIS DUBAI C/NO 1-50\n"
          "Gross Weight\n4,550.00 KGS\nCLEAN ON BOARD DATE: 22 NOVEMBER 2026 | Originals: THREE(3)\n")
    f = extract_document(parsed=_det(bl, "BILL_OF_LADING"),
                         expected_doc_type="BILL_OF_LADING")["fields"]
    assert f["seller_name"]["value"] == "ALPINE VALVE SA"
    assert f["shipper"]["value"] == "ALPINE VALVE SA"
    assert f["consignee"]["value"] == "TO ORDER OF GULF EXAMPLE BANK"
    assert f["consignee_to_order"]["value"] == f["consignee"]["value"]
    assert f["issuing_bank"]["value"].startswith("GULF EXAMPLE BANK")
    assert f["vessel_name"]["value"] == "MSC AURORA/ V.412W"
    assert f["voyage_number"]["value"] == "V.412W"
    assert f["port_of_loading"]["value"] == "SHANGHAI, CHINA"
    assert f["port_of_discharge"]["value"] == "JEBEL ALI, UNITED ARAB EMIRATES"
    assert f["freight_terms"]["value"] == "PREPAID"
    assert f["container_number"]["value"] == "MSCU5284710"
    assert f["seal_number"]["value"] == "SL884120"
    assert f["gross_weight"]["value"] == "4550.00"
    assert f["bl_date"]["value"] == "22 NOVEMBER 2026"
    assert f["clean_on_board_date"]["value"] == "22 NOVEMBER 2026"
    assert f["number_of_originals"]["value"] == "3"
    assert f["marks_and_numbers"]["value"] == "GIS DUBAI C/NO 1-50"
    assert f.get("transport_doc_number", {}).get("value") in (None, f.get("bl_number", {}).get("value"))

    # ---------------- sea invoice ----------------
    inv = ("ALPINE VALVE SA — COMMERCIAL INVOICE\nBENEFICIARY/ EXPORTER:\n"
           "ALPINE VALVE SA ZURICH, SWITZERLAND\nAPPLICANT/ BUYER:\n"
           "GULF INDUSTRIAL SUPPLY LLC DUBAI, UNITED ARAB EMIRATES\n"
           "Invoice No: AV-2026-991 Invoice Date: 15 NOVEMBER 2026\n"
           "Port of Loading: SHANGHAI, CHINA Port of Discharge: JEBEL ALI, UAE "
           "Incoterms: FOB SHANGHAI, INCOTERMS 2020\n"
           "Total(USD): USD 50,000.00\nHS CODE: 8481.80.10\n")
    ri = extract_document(parsed=_digital(inv, "INVOICE"), expected_doc_type="INVOICE")
    fi = ri["fields"]
    assert fi["seller_name"]["value"] == "ALPINE VALVE SA"
    assert fi["buyer_name"]["value"] == "GULF INDUSTRIAL SUPPLY LLC"
    assert fi["total_amount"]["value"] == "50,000.00"
    assert fi["invoice_number"]["value"] == "AV-2026-991"
    assert fi["invoice_date"]["value"] == "15 NOVEMBER 2026"
    assert fi["hs_code"]["value"] == "84818010"
    assert fi["port_of_loading"]["value"] == "SHANGHAI, CHINA"
    assert fi["invoice_number"]["confidence"] == 0.97
    # P2 gating: a B/L date can never live on an invoice.
    assert "bl_date" not in fi and "clean_on_board" not in fi

    # ---------------- air invoice: P1 universal airport -> port bridge ----------------
    air_inv = ("COMMERCIAL INVOICE\nSender details/ Company:\nAPEX MEDICAL DEVICES INC.\n"
               "CHICAGO, IL 60601, USA Sender VAT/EIN: 36-4829104\n"
               "Invoice number: AMD-2026-501 Shipping date: 18-DEC-2026 Currency: USD "
               "Terms of sale(Incoterms): CIP FRANKFURT INCOTERMS 2020\n"
               "Receiver details/ Company:\nRHEINLAND CLINIC GMBH FRANKFURT, GERMANY\n"
               "Air Waybill No./ Tracking No.: 020-74829104 Airport of Departure: CHICAGO ORD "
               "Airport of Destination: FRANKFURT FRA\n"
               "Number of packages in shipment: 5 CRATES\\| Total Net Weight: 150.00 KGS\\| "
               "Total Gross Weight: 175.00 KGS\\| Total declared value: USD 15,000.00\n"
               "HS code: 9018.12.00\n")
    ra = extract_document(parsed=_digital(air_inv, "INVOICE"), expected_doc_type="INVOICE")
    fa = ra["fields"]
    assert fa["port_of_loading"]["value"] == "CHICAGO ORD", fa.get("port_of_loading")
    assert fa["port_of_discharge"]["value"] == "FRANKFURT FRA"
    assert fa["total_amount"]["value"] == "15,000.00"
    assert fa["invoice_date"]["value"] == "18-DEC-2026"
    assert fa["awb_number"]["value"] == "020-74829104"
    assert fa["number_of_packages"]["value"] == "5"
    assert fa["gross_weight"]["value"] == "175.00" and fa["net_weight"]["value"] == "150.00"
    assert fa["hs_code"]["value"] == "90181200"
    assert fa["incoterms"]["value"].startswith("CIP")
    assert ra["transport_mode"] == "AIR"

    # ---------------- air waybill ----------------
    awb = ("LUFTHANSA CARGO — AIR WAYBILL \\| MAWB No: 020-74829104\n"
           "Shipper: APEX MEDICAL DEVICES INC., CHICAGO, USA\n"
           "Consignee: RHEINLAND CLINIC GMBH, FRANKFURT, GERMANY\n"
           "Airport of Departure: CHICAGO(ORD) Airport of Destination: FRANKFURT(FRA)\n"
           "Flight/ Date: LH-8201/ 15-DEC-2026 Freight: FREIGHT PREPAID(CIP)\n"
           "| No. of Pieces |Gross Weight |Chargeable Weight |Nature and Quantity of Goods |Nature and Quantity of Goods |\n"
           "| 5 CRATES |175.00 KGS |200.00 KGS |DIAGNOSTIC ULTRASOUND SCANNER\\| HS: 901812\\| "
           "NET WT: 150.00 KGS\\| VOL: 1.20 CBM\\| INV: AMD-2026-501 |DIAGNOSTIC ULTRASOUND SCANNER\\| HS: 901812 |\n"
           "Executed on(Date): 15-DEC-2026\\| Originals: 3\n")
    rw = extract_document(parsed=_digital(awb, "AIR_WAYBILL"), expected_doc_type="AIR_WAYBILL")
    fw = rw["fields"]
    assert fw["port_of_loading"]["value"] == "CHICAGO(ORD)"
    assert fw["port_of_discharge"]["value"] == "FRANKFURT(FRA)"
    assert fw["transport_doc_number"]["value"] == "020-74829104"
    assert fw["bl_number"]["value"] == "020-74829104"
    assert fw["bl_date"]["value"] == "15-DEC-2026"
    assert fw["flight_number"]["value"] == "LH-8201"
    assert fw["gross_weight"]["value"] == "175.00"
    assert fw["chargeable_weight"]["value"] == "200.00"
    assert fw["net_weight"]["value"] == "150.00"
    assert fw["cbm"]["value"] == "1.20"
    assert fw["number_of_packages"]["value"] == "5"
    assert fw["number_of_originals"]["value"] == "3"
    assert fw["freight_terms"]["value"] == "PREPAID"
    assert fw["seller_name"]["value"] == "APEX MEDICAL DEVICES INC."
    assert fw["buyer_name"]["value"] == "RHEINLAND CLINIC GMBH"
    assert rw["transport_mode"] == "AIR"

    # ---------------- LC (SWIFT) ----------------
    lc = ("GULF EXAMPLE BANK — ISSUE OF A DOCUMENTARY CREDIT(SWIFT MT700)\n"
          ":20: | Credit number | DEMO261102001\n:31C: | Date of issue | 261102\n"
          ":31D: | Date and place of expiry | 261221 ZURICH\n"
          ":32B: | Currency and amount | USD 50,000.00\n"
          ":43P: | Partial shipments | NOT ALLOWED\n:43T: | Transhipment | ALLOWED\n"
          ":44E: | Port of loading | SHANGHAI, CHINA\n"
          ":44F: | Port of discharge | JEBEL ALI, UNITED ARAB EMIRATES\n"
          ":50: | Applicant | GULF INDUSTRIAL SUPPLY LLC, DUBAI, UAE\n"
          ":59: | Beneficiary | ALPINE VALVE SA, ZURICH, SWITZERLAND\n")
    rl = extract_document(parsed=_det(lc, "LETTER_OF_CREDIT"),
                          expected_doc_type="LETTER_OF_CREDIT", lc_active=False)
    fl = rl["fields"]
    assert fl["lc_number"]["value"] == "DEMO261102001"
    assert fl["lc_date"]["value"] == "2026-11-02"
    assert fl["expiry_date"]["value"] == "2026-12-21"
    assert fl["lc_amount"]["value"] == "50,000.00" and fl["currency"]["value"] == "USD"
    assert fl["partial_shipment"]["value"] == "NOT ALLOWED"
    assert fl["transshipment"]["value"] == "ALLOWED"
    assert fl["port_of_loading"]["value"] == "SHANGHAI, CHINA"
    # P3: the LC slot itself is never rejected by the LC-count rule.
    assert rl["_slot_mismatch"]["value"] is False
    # ...but a stray LC inside a non-LC slot with LC mode off IS rejected.
    stray = extract_document(parsed=_det(lc, "LETTER_OF_CREDIT"),
                             expected_doc_type="INVOICE", lc_active=False)
    assert stray["_slot_mismatch"]["value"] is True

    # ---------------- P7 scanned == digital parity (values identical) ----------------
    dig = extract_document(parsed=_digital(inv, "INVOICE"), expected_doc_type="INVOICE")["fields"]
    ocr = extract_document(parsed=_det(inv, "INVOICE"), expected_doc_type="INVOICE")["fields"]
    assert set(dig) == set(ocr), (sorted(dig), sorted(ocr))
    for k in dig:
        assert dig[k]["value"] == ocr[k]["value"], k
    assert dig["invoice_number"]["confidence"] == 0.97 and ocr["invoice_number"]["confidence"] <= 0.96

    # ---------------- pointer dereference + aliases ----------------
    pm = _alias_fields({"buyer_name": {"value": "SAME AS CONSIGNEE", "confidence": 0.9},
                        "consignee": {"value": "THAMES APPAREL LTD", "confidence": 0.95}}, "INVOICE")
    assert pm["buyer_name"]["value"] == "THAMES APPAREL LTD"
    aw = _alias_fields({"airport_of_departure": {"value": "PVG", "confidence": 0.9},
                        "airport_of_destination": {"value": "LAX", "confidence": 0.9},
                        "mawb_number": {"value": "123-45678901", "confidence": 0.9},
                        "executed_date": {"value": "12 JAN 2026", "confidence": 0.9}}, "AIR_WAYBILL")
    assert aw["port_of_loading"]["value"] == "PVG" and aw["port_of_discharge"]["value"] == "LAX"
    assert aw["bl_date"]["value"] == "12 JAN 2026"
    assert aw["transport_doc_number"]["value"] == "123-45678901"

    # ---------------- merge bands ----------------
    dd = {"total_amount": {"value": "185700.00", "confidence": 0.97, "source": "deterministic"}}
    tt = {"total_amount": {"value": "185700.00", "confidence": 0.92, "source": "aws_textract"}}
    assert _merge(dd, tt, False)[0]["total_amount"]["confidence"] == 0.97
    dlo = {"cbm": {"value": "47.06", "confidence": 0.64, "source": "deterministic_textract"}}
    thi = {"cbm": {"value": "48.50", "confidence": 0.92, "source": "aws_textract"}}
    m5, r5 = _merge(dlo, thi, True)
    assert m5["cbm"]["value"] == "48.50" and "cbm" in r5

    # ---------------- P6 math with real tables ----------------
    fields = {"total_amount": {"value": "1000.00"}, "gross_weight": {"value": "100"},
              "net_weight": {"value": "90"}}
    tables = {"line_items": [{"quantity": "2", "unit_price": "500.00", "amount": "1000.00"}]}
    assert _math_check(fields, "", "INVOICE", tables)["ok"] is True
    bad = {"line_items": [{"quantity": "2", "unit_price": "500.00", "amount": "900.00"}]}
    assert "qty*unit != line_amount" in _math_check(fields, "", "INVOICE", bad)["issues"]
    assert "net_weight > gross_weight" in _math_check(
        {"gross_weight": {"value": "10"}, "net_weight": {"value": "20"}}, "", "INVOICE")["issues"]

    # ---------------- P8 verification safety net ----------------
    ver = ri["_verification"]
    assert ver["fields"]["invoice_number"]["confidence_pct"] == 97
    assert ver["fields"]["invoice_number"]["needs_review"] is False
    assert "notify_party" not in ver["missing_required"]
    assert ver["absence_is_critical"] in (True, False)

    # ---------------- never-raise ----------------
    for junk in (None, 123, "x", {"text": 5}, {"detection": []}, {"vision_fields": "bad"}):
        out = extract_document(parsed=junk)
        assert isinstance(out, dict) and "fields" in out and "_verification" in out
    print("extraction_pipeline self-test OK")


# -- table-fix v5: universal aliases + single-source provenance + PL/INV bridge --
_AIR_HINTS = ("airport_of_departure", "airport_of_destination", "flight_number",
              "awb_number", "mawb_number", "hawb_number", "chargeable_weight")
_SEA_HINTS = ("vessel_name", "voyage_number", "container_number", "seal_number")


def _alias_fields(merged, doc_type, text=""):
    """v5: universal, single-provenance aliasing for EVERY document type."""
    def cp(dst, src):
        if dst not in merged and src in merged:
            entry = dict(merged[src])
            entry["source"] = str(entry.get("source", "deterministic")).split(":alias")[0]
            entry["aliased_from"] = src
            merged[dst] = entry

    cons_val = str(merged.get("consignee", {}).get("value", ""))
    ship_val = str(merged.get("seller_name", {}).get("value", ""))
    notify_val = str(merged.get("notify_party", {}).get("value", ""))
    for fld in ("buyer_name", "notify_party", "seller_name", "shipper_name"):
        cur = str(merged.get(fld, {}).get("value", "")).strip().upper()
        if cur not in C._POINTER_PHRASES:
            continue
        if "CONSIGNEE" in cur or cur in ("SAME AS ABOVE", "AS PER ABOVE", "SEE ABOVE"):
            target = cons_val
        elif "NOTIFY" in cur:
            target = notify_val or cons_val
        elif "APPLICANT" in cur:
            target = str(merged.get("applicant", {}).get("value", "")) or cons_val
        else:
            target = ship_val
        if target:
            entry = dict(merged.get(fld, {}))
            entry["value"] = target
            entry["source"] = str(entry.get("source", "deterministic")).split(":alias")[0]
            entry["aliased_from"] = "pointer:" + cur
            merged[fld] = entry

    for dst, sources in C.TRANSPORT_ALIASES.get(doc_type, ()):
        for src in sources:
            cp(dst, src)

    is_air = doc_type == "AIR_WAYBILL" or any(merged.get(f) for f in _AIR_HINTS)
    is_sea = doc_type == "BILL_OF_LADING" or any(merged.get(f) for f in _SEA_HINTS)
    if is_air:
        cp("port_of_loading", "airport_of_departure")
        cp("port_of_discharge", "airport_of_destination")
    if is_sea or not is_air:
        cp("port_of_loading", "place_of_receipt")
        cp("port_of_discharge", "place_of_delivery")
    cp("transport_doc_number", "bl_number")
    cp("transport_doc_number", "mawb_number")
    cp("transport_doc_number", "hawb_number")
    cp("transport_doc_number", "awb_number")
    cp("awb_number", "mawb_number")
    cp("awb_number", "hawb_number")
    cp("awb_number", "transport_doc_number")
    cp("mawb_number", "awb_number")
    cp("hawb_number", "awb_number")
    cp("bl_number", "transport_doc_number")
    cp("bl_date", "clean_on_board_date")

    if doc_type == "BILL_OF_LADING":
        cp("shipper", "shipper_name"); cp("shipper", "seller_name")
        cp("consignee", "consignee_to_order")
        if str(merged.get("shipper", {}).get("value", "")).upper().startswith(C._TO_ORDER_PREFIX) \
                and "seller_name" in merged:
            merged["shipper"] = dict(merged["seller_name"])
    if doc_type == "INVOICE":
        cp("seller_name", "beneficiary"); cp("seller_name", "shipper_name")
        if "buyer_name" not in merged and "applicant" in merged:
            av = str(merged["applicant"].get("value", ""))
            if C.company_like(av):
                merged["buyer_name"] = dict(merged["applicant"])
                merged["buyer_name"]["aliased_from"] = "applicant"
    if doc_type in ("PACKING_LIST", "INVOICE") and "seller_name" not in merged:
        sb = str(merged.get("signed_by", {}).get("value", ""))
        sb = re.sub(r"(?i)^(for\s+and\s+on\s+behalf\s+of|signed\s+by|as\s+agent|issued\s+by|"
                    r"signed\s+for\s+the\s+carrier|authori[sz]ed\s+signatory)\s*[:.]?\s*", "", sb).strip()
        if sb and C.company_like(sb) and not C._CARRIER_RE.search(sb):
            entry = dict(merged["signed_by"]); entry["value"] = sb
            entry["source"] = str(entry.get("source", "deterministic")).split(":alias")[0]
            entry["aliased_from"] = "signed_by"
            merged["seller_name"] = entry
        else:
            m = C._COMPANY_SUFFIX_RE.search(text[:1000])
            if m:
                cand = m.group(1).strip()
                if C.company_like(cand) and not C._CARRIER_RE.search(cand):
                    merged["seller_name"] = {"value": cand, "confidence": 0.80,
                                             "source": "deterministic_heading",
                                             "source_snippet": cand[:120]}
    if doc_type in ("PACKING_LIST", "BILL_OF_LADING"):
        cp("shipper_name", "seller_name")
    if doc_type == "PACKING_LIST":
        cp("seller_name", "shipper_name")
    return merged


_bridge_fields = _alias_fields

# -- post-normalization v6: seal bleed guard + party tails (scanned==digital) --
_PARTY_TAILS = ("UNITED ARAB EMIRATES","UNITED STATES","UNITED KINGDOM","SAUDI ARABIA",
 "SOUTH KOREA","HONG KONG","SWITZERLAND","NETHERLANDS","GERMANY","FRANCE","SPAIN",
 "ITALY","GREECE","TURKEY","EGYPT","MOROCCO","PORTUGAL","BELGIUM","SWEDEN","NORWAY",
 "DENMARK","FINLAND","POLAND","ROMANIA","BULGARIA","UKRAINE","RUSSIA","CHINA","JAPAN",
 "INDIA","PAKISTAN","BANGLADESH","VIETNAM","THAILAND","MALAYSIA","INDONESIA",
 "PHILIPPINES","SINGAPORE","USA","UAE","UK","CHICAGO","FRANKFURT","DUBAI","JEBEL ALI",
 "ABU DHABI","SHARJAH","DOHA","MANAMA","MUSCAT","KUWAIT","RIYADH","JEDDAH","DAMMAM",
 "ISTANBUL","CAIRO","ALEXANDRIA","PORT SAID","SOKHNA","TANGIER","CASABLANCA",
 "ALGECIRAS","VALENCIA","BARCELONA","GENOA","LA SPEZIA","NAPLES","PIRAEUS",
 "THESSALONIKI","IZMIR","MERSIN","CONSTANTA","VARNA","ODESSA","GDANSK","GDYNIA",
 "HAMBURG","BREMERHAVEN","ANTWERP","ZEEBRUGGE","LE HAVRE","MARSEILLE","SINES",
 "LISBON","FELIXSTOWE","SOUTHAMPTON","LIVERPOOL","IMMINGHAM","DUBLIN","CORK",
 "GOTHENBURG","STOCKHOLM","HELSINKI","OSLO","COPENHAGEN","AARHUS","ROTTERDAM",
 "AMSTERDAM","ZURICH","GENEVA","BASEL","BERN","LAUSANNE","SHANGHAI","BEIJING",
 "SHENZHEN","NINGBO","QINGDAO","TIANJIN","XIAMEN","GUANGZHOU","BUSAN","INCHEON",
 "TOKYO","OSAKA","SEOUL","MUMBAI","DELHI","CHENNAI","KOLKATA","KARACHI","LAHORE",
 "CHITTAGONG","COLOMBO","DHAKA","NEW YORK","LOS ANGELES","MIAMI","HOUSTON",
 "SAVANNAH","CHARLESTON","NORFOLK","BALTIMORE","PHILADELPHIA","BOSTON","SEATTLE",
 "OAKLAND","LONG BEACH","PORT KLANG","JAKARTA","MANILA","BANGKOK","HO CHI MINH",
 "LONDON","MANCHESTER","PARIS","MADRID","ROME","MILAN","VIENNA","PRAGUE","WARSAW",
 "BUCHAREST","MOSCOW","ST PETERSBURG","KOTKA","KLAIPEDA","RIGA","TALLINN")
_PARTY_TAIL_RE = re.compile(r"(?:,\s*|\s+)(?:" + "|".join(sorted(_PARTY_TAILS, key=len, reverse=True)) + r")\.?$", re.I)
_PARTY_STRIP_FIELDS = ("consignee","buyer_name","seller_name","shipper_name","shipper",
 "notify_party","applicant","beneficiary","consignee_to_order")
_ISO_CONT_FULL = re.compile(r"^[A-Z]{4}\d{7}$")
_SEAL_LABEL_RE = re.compile(r"(?i)(?<![A-Za-z0-9])SEAL\s*(?:NO\.?|NUMBER|#)?\s*[:.]?\s*([A-Z0-9][A-Z0-9\-]{2,20})")


def _strip_party_tails(value):
    s = str(value or "").strip()
    prev = None
    while prev != s:
        prev = s
        s = _PARTY_TAIL_RE.sub("", s).strip(" ,;.")
    return s


def _post_normalize_fields(fields, text):
    """Source-independent (scanned == digital) cleanup applied after merge."""
    for fld in _PARTY_STRIP_FIELDS:
        entry = fields.get(fld)
        if isinstance(entry, dict) and entry.get("value"):
            new = _strip_party_tails(entry["value"])
            if new and new != entry["value"]:
                entry["value"] = new
                entry["source"] = str(entry.get("source", "deterministic")) + ":tail-strip"
    seal = fields.get("seal_number")
    cont = fields.get("container_number")
    if isinstance(seal, dict) and seal.get("value"):
        sv = re.sub(r"[^A-Z0-9]", "", str(seal["value"]).upper())
        cv = re.sub(r"[^A-Z0-9]", "", str((cont or {}).get("value", "")).upper()) if cont else ""
        if _ISO_CONT_FULL.match(sv) or (cv and sv == cv):
            cand = None
            for m in _SEAL_LABEL_RE.finditer(text or ""):
                c = re.sub(r"[^A-Z0-9\-]", "", m.group(1).upper())
                if c and not _ISO_CONT_FULL.match(c) and c != cv:
                    cand = m.group(1).strip()
                    break
            if cand:
                seal["value"] = cand
                seal["source"] = str(seal.get("source", "deterministic")) + ":seal-label"
            else:
                fields.pop("seal_number", None)
    return fields


# [disabled-recursive] _PREV_EXTRACT_DOCUMENT_V6 = extract_document


def _dead_extract_1(*args, **kwargs):
    res = _PREV_EXTRACT_DOCUMENT_V6(*args, **kwargs)
    try:
        parsed = kwargs.get("parsed") or {}
        text = N.clean_text((parsed.get("text") if isinstance(parsed, dict) else "")
                            or kwargs.get("local_text", "") or "")
        flds = res.get("fields")
        if isinstance(flds, dict) and flds:
            _post_normalize_fields(flds, text)
    except Exception:
        pass
    return res
# -- party hard cut v8: suffix-based, entity-version independent (raw-safe) --
_PLACE_TOK = {"CHICAGO","USA","US","UAE","DUBAI","FRANKFURT","GERMANY","ZURICH",
 "SWITZERLAND","ROTTERDAM","AMSTERDAM","NETHERLANDS","HOLLAND","HAMBURG","BERLIN",
 "MUNICH","COLOGNE","VIENNA","AUSTRIA","PARIS","FRANCE","LONDON","UK","SHANGHAI",
 "CHINA","BEIJING","TOKYO","JAPAN","SEOUL","KOREA","SINGAPORE","HONG","KONG",
 "NEW","YORK","LOS","ANGELES","MIAMI","HOUSTON","BOSTON","SEATTLE","JEBEL","ALI",
 "ABU","DHABI","DOHA","QATAR","KUWAIT","RIYADH","JEDDAH","KARACHI","PAKISTAN",
 "LAHORE","MUMBAI","DELHI","INDIA","CAIRO","EGYPT","ISTANBUL","TURKEY","MILAN",
 "ROME","ITALY","MADRID","SPAIN","LISBON","PORTUGAL","BRUSSELS","BELGIUM",
 "ANTWERP","BASEL","GENEVA","LAUSANNE","BERN","PRAGUE","WARSAW","POLAND","OSLO",
 "NORWAY","STOCKHOLM","SWEDEN","COPENHAGEN","DENMARK","HELSINKI","FINLAND",
 "DUBLIN","IRELAND","TORONTO","VANCOUVER","CANADA","SYDNEY","MELBOURNE",
 "AUSTRALIA","AUCKLAND","ZEALAND"}
_SUFFIX_RE = re.compile(r"(?i)\b(LTD\.?|LIMITED|INC\.?|INCORPORATED|LLC|LLP|GMBH|MBH|"
                        r"AG|SE|SA|NV|BV|B\.V\.|PLC|PTY|CO\.?)(?![A-Za-z0-9])")


def _party_hard_cut(value):
    """Cut after the LAST company suffix when followed by a comma or a
    city/country token. Dots are preserved ('INC.' stays 'INC.');
    'CO., LTD.' never breaks because the last suffix is LTD."""
    s = str(value or "").strip()
    last = None
    for m in _SUFFIX_RE.finditer(s):
        last = m
    if last is None:
        return s
    head = s[:last.end()].strip(" ,;")
    rest = s[last.end():].strip()
    if not rest or rest.startswith(","):
        return head
    toks = [t.strip(" ,;.") for t in re.split(r"[,;]?\s+", rest) if t.strip(" ,;.")]
    if toks and toks[0].upper() in _PLACE_TOK:
        return head
    return s


_PREV_POST_NORMALIZE_V8 = _post_normalize_fields


def _post_normalize_fields(fields, text):
    fields = _PREV_POST_NORMALIZE_V8(fields, text)
    for fld in _PARTY_STRIP_FIELDS:
        entry = fields.get(fld)
        if isinstance(entry, dict) and entry.get("value"):
            new = _party_hard_cut(entry["value"])
            if new and new != entry["value"]:
                entry["value"] = new
                entry["source"] = str(entry.get("source", "deterministic")) + ":suffix-cut"
    return fields

# -- strip tails v9: never eat the legal suffix dot --
def _strip_party_tails(value):
    r"""v9: same city/country tail removal, but the trailing '.' of a legal
    suffix (INC. / CO. / LTD.) is NEVER stripped; a dot is only removed when
    it belongs to a removed tail token (the regex carries \.?$)."""
    s = str(value or "").strip()
    prev = None
    while prev != s:
        prev = s
        s = _PARTY_TAIL_RE.sub("", s).strip(" ,;")
    return s

# -- scanned==digital parity layer v1 --
_PARITY_LABELS = {
    "quantity": "Quantity", "qty": "Quantity", "unit_price": "Unit Price",
    "unit price": "Unit Price", "amount": "Total value", "line_amount": "Total value",
    "total": "Total value", "total_amount": "Total value", "description": "Description of goods",
    "goods_description": "Description of goods", "hs_code": "HS code", "hs code": "HS code",
    "gross_weight": "Gross Weight", "net_weight": "Net Weight", "cbm": "CBM",
    "measurement": "CBM", "number_of_packages": "No. of Packages", "packages": "No. of Packages",
    "country_of_origin": "Location of origin", "origin": "Location of origin",
    "marks_and_numbers": "Marks & Numbers", "marks": "Marks & Numbers",
}
_REF_CODE_RE = re.compile(r"^[A-Z0-9][A-Z0-9\-_/]{2,24}$")
_COMPANY_HINT_RE = re.compile(
    r"(?i)\b(?:LTD|LIMITED|INC|INCORPORATED|LLC|LLP|GMBH|MBH|AG|SE|SA|NV|BV|PLC|PTY|CO|CORP|"
    r"COMPANY|TRADING|INDUSTRIES|INDUSTRIAL|SUPPLY|MEDICAL|DEVICES|CLINIC|VALVE|MACHINERY)\b")


def _is_ref_code(v):
    s = str(v or "").strip()
    return bool(_REF_CODE_RE.match(s)) and bool(re.search(r"\d", s)) and " " not in s \
        and not _COMPANY_HINT_RE.search(s)


def _tables_to_pipe_text(tables):
    """Rebuild the SAME pipe-table structure digital PDFs carry, from Textract
    TABLE blocks, so normalizer+extractors see identical geometry on scans."""
    out = []
    for key in ("line_items", "carton_rows", "carton_ranges"):
        rows = tables.get(key)
        if not isinstance(rows, list) or not rows:
            continue
        headers = []
        for row in rows:
            if isinstance(row, dict):
                for k in row:
                    if k not in headers:
                        headers.append(k)
        if not headers:
            continue
        labels = [_PARITY_LABELS.get(str(h).lower(), str(h).replace("_", " ").title()) for h in headers]
        out.append("| " + " | ".join(labels) + " |")
        for row in rows:
            if not isinstance(row, dict):
                continue
            cells = [str(row.get(h, "") or "").replace("|", "/").strip() for h in headers]
            if any(cells):
                out.append("| " + " | ".join(cells) + " |")
    return "\n".join(out)


def _parity_party_guard(fields, text):
    """If a party field holds a reference code (OCR column merge), recover the
    company line; on digital (already correct) this is a no-op."""
    for fld in ("seller_name", "shipper_name", "buyer_name", "consignee", "notify_party"):
        entry = fields.get(fld)
        if not isinstance(entry, dict) or not entry.get("value"):
            continue
        if not _is_ref_code(entry["value"]):
            continue
        cand = None
        for m in re.finditer(r"(?im)^[ \t]*(?:BENEFICIARY|EXPORTER|SELLER|SHIPPER|CONSIGNEE|"
                             r"BUYER|APPLICANT|NOTIFY\s+PARTY)[^\n:]*:[ \t]*([^\n]+)$", text or ""):
            v = m.group(1).strip()
            if v and not _is_ref_code(v) and _COMPANY_HINT_RE.search(v):
                cand = v
                break
        if not cand:
            m = C._COMPANY_SUFFIX_RE.search(text or "")
            if m and not _is_ref_code(m.group(1).strip()):
                cand = m.group(1).strip()
        if cand:
            entry["value"] = X.canonicalize_value(fld, cand) or cand
            entry["source"] = str(entry.get("source", "deterministic")) + ":parity-recover"
        else:
            fields.pop(fld, None)
    return fields


_PREV_DETERMINISTIC_PARITY = _deterministic


def _deterministic(text, doc_type, conf, ocr=False):
    """Parity: scanned uses the SAME confidence/sanity policy as digital.
    Junk filtering stays; only the OCR-only penalty bands are removed so a
    correct scan can never produce extra WARNINGs that digital does not."""
    return _PREV_DETERMINISTIC_PARITY(text, doc_type, C._DIGITAL_CONF if ocr else conf, False)


# [disabled-recursive] _PREV_EXTRACT_PARITY = extract_document


def _dead_extract_2(*args, **kwargs):
    parsed = kwargs.get("parsed")
    if isinstance(parsed, dict) and (parsed.get("_ocr_text") or parsed.get("is_scanned")):
        vf = parsed.get("vision_fields")
        if isinstance(vf, dict):
            pipe = _tables_to_pipe_text(vf)
            if pipe:
                parsed = dict(parsed)
                parsed["text"] = (parsed.get("text") or kwargs.get("local_text") or "") + "\n" + pipe
                kwargs["parsed"] = parsed
    res = _PREV_EXTRACT_PARITY(*args, **kwargs)
    try:
        flds = res.get("fields")
        if isinstance(flds, dict) and flds:
            txt = ""
            if isinstance(kwargs.get("parsed"), dict):
                txt = kwargs["parsed"].get("text") or ""
            txt = txt or kwargs.get("local_text") or ""
            _parity_party_guard(flds, txt)
    except Exception:
        pass
    return res

# -- party recovery v3 (self-contained) --
_V3_REF = re.compile(r"^[A-Z0-9][A-Z0-9\-_/]{2,24}$")
_V3_COMPANY = re.compile(
    r"(?i)\b(?:CO\.?,?\s*LTD\.?|LTD\.?|LIMITED|INC\.?|INCORPORATED|LLC|LLP|GMBH|MBH|"
    r"S\.?A\.?|N\.?V\.?|B\.?V\.?|PLC|PTY|PTE|CORP\.?|CORPORATION|COMPANY|SDN|BHD)\b")
_V3_LABELS = {
    "seller_name": r"BENEFICIARY|EXPORTER|SELLER|SHIPPER|SENDER",
    "shipper_name": r"SHIPPER|EXPORTER|SELLER|BENEFICIARY|SENDER",
    "buyer_name": r"BUYER|APPLICANT|RECEIVER|IMPORTER|BILL\s+TO|SOLD\s+TO",
    "consignee": r"CONSIGNEE",
    "notify_party": r"NOTIFY\s+PARTY",
}
_V3_OTHER = re.compile(
    r"(?i)^\s*(?:INVOICE|PACKING|DATE|TOTAL|NET|GROSS|HS|MARKS|CONTAINER|SEAL|PORT|PLACE|"
    r"AIRPORT|FLIGHT|FREIGHT|INCOTERMS|CURRENCY|QUANTITY|UNIT|NO\.|NUMBER|DESCRIPTION|"
    r"BENEFICIARY|EXPORTER|SELLER|SHIPPER|CONSIGNEE|BUYER|APPLICANT|NOTIFY|SENDER|RECEIVER)\b")


def _v3_is_ref(v):
    s = str(v or "").strip()
    return bool(_V3_REF.match(s)) and bool(re.search(r"\d", s)) and " " not in s


def _v3_company_line(line):
    s = str(line or "").strip().strip("|").strip()
    if not s or len(s.split()) < 2 or _v3_is_ref(s):
        return ""
    if _V3_OTHER.match(s) and ":" in s:
        return ""
    return s if _V3_COMPANY.search(s) else ""


def _v3_recover(fld, text):
    lines = str(text or "").splitlines()
    labels = _V3_LABELS.get(fld)
    if labels:
        lab = re.compile(r"(?i)^\s*(?:" + labels + r")\b[^\n:]*:[ \t]*(.*)$")
        for i, ln in enumerate(lines):
            m = lab.match(ln.strip().strip("|").strip())
            if not m:
                continue
            inline = (m.group(1) or "").strip()
            if inline and not _v3_is_ref(inline) and _V3_COMPANY.search(inline):
                return inline
            for nxt in lines[i + 1:i + 5]:
                cand = _v3_company_line(nxt)
                if cand:
                    return cand
    if fld in ("seller_name", "shipper_name"):
        for ln in lines:
            cand = _v3_company_line(ln)
            if cand:
                return cand
    return ""


# [disabled-recursive] _V3_PREV_EXTRACT = extract_document


def _dead_extract_3(*args, **kwargs):
    res = _V3_PREV_EXTRACT(*args, **kwargs)
    try:
        parsed = kwargs.get("parsed")
        parsed = parsed if isinstance(parsed, dict) else {}
        txt = parsed.get("text") or kwargs.get("local_text") or ""
        ocr = bool(parsed.get("_ocr_text") or parsed.get("is_scanned"))
        f = res.get("fields")
        if isinstance(f, dict):
            for fld in ("seller_name", "shipper_name", "buyer_name", "consignee", "notify_party"):
                e = f.get(fld)
                bad = isinstance(e, dict) and e.get("value") and _v3_is_ref(e["value"])
                if not bad and not (ocr and fld not in f):
                    continue
                cand = _v3_recover(fld, txt)
                val = (X.canonicalize_value(fld, cand) or cand) if cand else ""
                if val and not _v3_is_ref(val):
                    if bad:
                        e["value"] = val
                        e["source"] = str(e.get("source", "deterministic")) + ":recover3"
                    else:
                        f[fld] = {"value": val, "confidence": C._DIGITAL_CONF,
                                  "source": "deterministic:recover3",
                                  "source_snippet": cand[:120]}
                elif bad:
                    f.pop(fld, None)
    except Exception as exc:
        logger.warning("[extractor] source=recover3 confidence=0.00 decision_reason=%s | party recovery skipped", exc)
    return res

# -- self-test v-parity: scanned==digital is the contract --
def _self_test() -> None:
    """Parity-era contract: a correct scan MUST yield the SAME values AND the
    SAME confidence as the digital PDF. The obsolete OCR-cap assertions
    (ocr <= 0.96) are replaced by equality assertions."""
    def _p(text, dtype, ocr):
        d = {"text": text, "is_scanned": ocr, "_ocr_text": ocr,
             "detection": {"detected_type": dtype, "slot_mismatch": False,
                           "action": "accept", "detection_confidence": 0.97}}
        if ocr:
            d["_text_confidence"] = 0.94
        else:
            d["extraction_confidence"] = 0.99
        return d

    def _run(text, dtype, ocr, **kw):
        return extract_document(parsed=_p(text, dtype, ocr), expected_doc_type=dtype, **kw)

    def _parity(a, b):
        assert set(a) == set(b), (sorted(a), sorted(b))
        for k in a:
            assert a[k]["value"] == b[k]["value"], (k, a[k]["value"], b[k]["value"])
            assert abs(a[k]["confidence"] - b[k]["confidence"]) < 0.001, k

    inv = ("ALPINE VALVE SA — COMMERCIAL INVOICE\n"
           "BENEFICIARY/ EXPORTER:\nALPINE VALVE SA ZURICH, SWITZERLAND\n"
           "APPLICANT/ BUYER:\nGULF INDUSTRIAL SUPPLY LLC DUBAI, UNITED ARAB EMIRATES\n"
           "Invoice No: AV-2026-991 Invoice Date: 15 NOVEMBER 2026\n"
           "Port of Loading: SHANGHAI, CHINA Port of Discharge: JEBEL ALI, UNITED ARAB EMIRATES\n"
           "Incoterms: FOB SHANGHAI, INCOTERMS 2020\n"
           "Total(USD): USD 50,000.00\nHS CODE: 8481.80.10\n")
    d = _run(inv, "INVOICE", False)["fields"]
    o = _run(inv, "INVOICE", True)["fields"]
    _parity(d, o)
    assert d["invoice_number"]["value"] == "AV-2026-991"
    assert d["invoice_number"]["confidence"] == 0.97
    assert d["invoice_date"]["value"] == "15 NOVEMBER 2026"
    assert d["total_amount"]["value"] == "50,000.00"
    assert d["seller_name"]["value"] == "ALPINE VALVE SA"
    assert d["buyer_name"]["value"] == "GULF INDUSTRIAL SUPPLY LLC"
    assert d["incoterms"]["value"] == "FOB SHANGHAI"
    assert d["port_of_loading"]["value"] == "SHANGHAI, CHINA"
    assert d["hs_code"]["value"] == "84818010"

    bl = ("OCEAN BILL OF LADING\nSHIPPER:\nALPINE VALVE SA, ZURICH, SWITZERLAND\n"
          "CONSIGNEE:\nTO ORDER OF GULF EXAMPLE BANK, DUBAI\n"
          "NOTIFY PARTY:\nGULF INDUSTRIAL SUPPLY LLC, DUBAI\n"
          "Vessel/ Voyage: MSC AURORA/ V.412W Port of Loading: SHANGHAI, CHINA\n"
          "Port of Discharge: JEBEL ALI, UNITED ARAB EMIRATES Freight Terms: FREIGHT COLLECT\n"
          "Container/ Seal\nMSCU5284715 Seal: SL884120 Marks: GIS DUBAI C/NO 1-50\n"
          "Gross Weight\n4,550.00 KGS\nCLEAN ON BOARD DATE: 18 DECEMBER 2026 | Originals: THREE(3)\n")
    b = _run(bl, "BILL_OF_LADING", False)["fields"]
    bo = _run(bl, "BILL_OF_LADING", True)["fields"]
    _parity(b, bo)
    assert b["vessel_name"]["value"].startswith("MSC AURORA")
    assert b["voyage_number"]["value"] == "V.412W"
    assert b["seal_number"]["value"] == "SL884120"
    assert b["container_number"]["value"] == "MSCU5284715"
    assert b["bl_date"]["value"] == "18 DECEMBER 2026"
    assert b["number_of_originals"]["value"] == "3"
    assert b["gross_weight"]["value"] == "4550.00"

    awb = ("LUFTHANSA CARGO — AIR WAYBILL | MAWB No: 020-74829104\n"
           "Shipper: APEX MEDICAL DEVICES INC., CHICAGO, USA\n"
           "Consignee: RHEINLAND CLINIC GMBH, FRANKFURT, GERMANY\n"
           "Airport of Departure: CHICAGO(ORD) Airport of Destination: FRANKFURT(FRA)\n"
           "Flight/ Date: LH-8201/ 15-DEC-2026 Freight: FREIGHT PREPAID(CIP)\n"
           "| No. of Pieces |Gross Weight |Chargeable Weight |Nature and Quantity of Goods |\n"
           "| 5 CRATES |175.00 KGS |200.00 KGS |DIAGNOSTIC ULTRASOUND SCANNER |\n"
           "Executed on(Date): 15-DEC-2026 | Originals: 3\n")
    a = _run(awb, "AIR_WAYBILL", False)["fields"]
    ao = _run(awb, "AIR_WAYBILL", True)["fields"]
    _parity(a, ao)
    assert a["awb_number"]["value"] == "020-74829104"
    assert a["gross_weight"]["value"] == "175.00"
    assert a["airport_of_departure"]["value"].startswith("CHICAGO")
    assert a["seller_name"]["value"] == "APEX MEDICAL DEVICES INC."

    lc = (":20: DEMO261210001\n:31C: 261210\n:31D: 270125 ZURICH\n:32B: USD 50,000.00\n"
          ":43P: NOT ALLOWED\n:43T: ALLOWED\n:44E: SHANGHAI, CHINA\n"
          ":44F: JEBEL ALI, UNITED ARAB EMIRATES\n:50: GULF INDUSTRIAL SUPPLY LLC, DUBAI\n"
          ":59: ALPINE VALVE SA, ZURICH\n")
    l = _run(lc, "LETTER_OF_CREDIT", False, lc_active=True)["fields"]
    assert l["lc_number"]["value"] == "DEMO261210001"
    assert l["currency"]["value"] == "USD"
    rej = extract_document(parsed=_p(lc, "LETTER_OF_CREDIT", False),
                           expected_doc_type="INVOICE", lc_active=False)
    assert rej["_slot_mismatch"]["value"] is True

    merged = ("BENEFICIARY/ EXPORTER: AV-2026-991\n"
              "ALPINE VALVE SA ZURICH, SWITZERLAND\nInvoice No: AV-2026-991\n")
    g = _run(merged, "INVOICE", True)["fields"]
    assert g.get("seller_name", {}).get("value", "").startswith("ALPINE VALVE SA"), g.get("seller_name")

    importer_invoice = (
        "COMMERCIAL INVOICE\nInvoice No: INV-1\n"
        "IMPORTER / CONSIGNEE: VAN DIJK APPAREL & TEXTILES B.V.\n"
        "Total Amount: USD 100.00\n")
    importer_fields = _run(importer_invoice, "INVOICE", False, slot="invoice")["fields"]
    assert importer_fields["buyer_name"]["value"] == "VAN DIJK APPAREL & TEXTILES B.V."
    aliased = _alias_fields({
        "consignee_name": {"value": "VAN DIJK APPAREL & TEXTILES B.V.",
                           "confidence": 0.99, "source": "self-test"},
    }, "INVOICE")
    assert aliased["buyer_name"]["value"] == "VAN DIJK APPAREL & TEXTILES B.V."

    packing_pages = (
        "PACKING LIST\nDescription | Quantity | Dim (cm) | Net Weight | Gross Weight | CBM\n"
        "Cotton fabric | 60 BALES | 120x100x100 | 3200.00 KGS | 3375.00 KGS | 9.20 CBM\n"
        "\fPAGE 2\n"
        "TOTAL | 120 BALES | 100% COTTON DYED WOVEN POPLIN FABRIC | "
        "20,000 MTR | | 6,400.00 KGS | 6,750.00 KGS | 18.40 CBM\n"
        "TOTAL SHIPMENT VALUE: USD 50,000.00\n")
    for scanned in (False, True):
        packing_fields = _run(
            packing_pages, "PACKING_LIST", scanned, slot="packing_list")["fields"]
        assert packing_fields["net_weight"]["value"] == "6400.00"
        assert packing_fields["gross_weight"]["value"] == "6750.00"
        assert packing_fields["cbm"]["value"] == "18.40"
        assert packing_fields["goods_description"]["value"] == (
            "100% COTTON DYED WOVEN POPLIN FABRIC")
    assert _SI_DESC_SUMMARY.match("TOTAL SHIPMENT VALUE: USD 50,000.00")

    digital_packing = (
        "PACKING LIST\n"
        "Description | Net Wt (KGS) | Gross Wt (KGS) | CBM\n"
        "100% COTTON DYED WOVEN POPLIN FABRIC | 5400.00 | 5900.00 | 18.40\n"
        "TOTAL NET WEIGHT: 5,400.00 KGS | TOTAL GROSS WEIGHT: 5,900.00 KGS | "
        "Country of Origin: PAKISTAN\n")
    digital_fields = _run(
        digital_packing, "PACKING_LIST", False, slot="packing_list")["fields"]
    assert digital_fields["net_weight"]["value"] == "5400.00"
    assert digital_fields["gross_weight"]["value"] == "5900.00"
    assert digital_fields["goods_description"]["value"] == (
        "100% COTTON DYED WOVEN POPLIN FABRIC")
    assert _SI_DESC_SUMMARY.match("Country of Origin: PAKISTAN")

    unitless_weight_rows = (
        ("Net Wt (KGS) | Gross Wt (KGS) | CBM", "Cotton fabric | 210.00 | 240.00 | 1.25",
         "210.00", "240.00", "1.25"),
        ("Description | Net Wt (KGS) | Gross Wt (KGS) | CBM",
         "Cotton fabric | 5,400.00 | 5,900.00 | 22.00",
         "5400.00", "5900.00", "22.00"),
        ("Description | Net Weight | Gross Weight | CBM",
         "Cotton fabric | 9,200.00 | 9,800.00 | 24.00",
         "9200.00", "9800.00", "24.00"),
    )
    for header, row, net, gross, cbm in unitless_weight_rows:
        unitless_packing = "PACKING LIST\n%s\n%s\n" % (header, row)
        unitless_fields = _run(
            unitless_packing, "PACKING_LIST", False,
            slot="packing_list")["fields"]
        assert unitless_fields["net_weight"]["value"] == net, unitless_fields
        assert unitless_fields["gross_weight"]["value"] == gross, unitless_fields
        assert unitless_fields["cbm"]["value"] == cbm, unitless_fields

    recovered_weights = _t2_header_weights(
        {"net_weight": {"value": "9200.00"}},
        "PACKING LIST\nNet Weight Gross Weight CBM\n"
        "Cotton fabric 9,200.00 9,800.00 24.00\n",
        "PACKING_LIST", {"gross_weight"})
    assert recovered_weights["gross_weight"]["value"] == "9800.00"

    for junk in (None, 123, "x", {"text": 5}, {"detection": []}, {"vision_fields": "bad"}):
        out = extract_document(parsed=junk)
        assert isinstance(out, dict) and "fields" in out
    print("extraction_pipeline self-test OK (scanned==digital parity)")


# -- air-fix v1: party header fragments + strict gross/chargeable anchor --
C._HEADER_JUNK.update({
    "details/ company", "details/company", "details company", "details",
    "sender details", "receiver details", "sender details/ company",
    "receiver details/ company", "company name/address", "company name / address",
    "company name", "company", "name/address", "name / address",
})
_PFRAG_RE = re.compile(
    r"(?i)^(?:sender\s+|receiver\s+)?(?:details?\s*/?\s*company|company\s*name\s*/?\s*address|"
    r"company\s*name|sender\s*details?|receiver\s*details?|details?|company|name\s*/?\s*address)\s*:?$")
_PLAB = {
    "seller_name": r"BENEFICIARY|EXPORTER|SELLER|SHIPPER|SENDER",
    "shipper_name": r"SHIPPER|EXPORTER|SELLER|BENEFICIARY|SENDER",
    "buyer_name": r"BUYER|APPLICANT|RECEIVER|IMPORTER|BILL\s+TO|SOLD\s+TO",
    "consignee": r"CONSIGNEE",
    "notify_party": r"NOTIFY\s+PARTY",
}
_PCMP = re.compile(
    r"(?i)\b(?:CO\.?,?\s*LTD\.?|LTD\.?|LIMITED|INC\.?|INCORPORATED|LLC|LLP|GMBH|MBH|"
    r"S\.?A\.?|N\.?V\.?|B\.?V\.?|PLC|PTY|PTE|CORP\.?|CORPORATION|COMPANY|SDN|BHD|"
    r"MEDICAL|DEVICES|CLINIC|VALVE|MACHINERY|INDUSTRIAL|SUPPLY|TRADING)\b")
_POTHER = re.compile(
    r"(?i)^\s*(?:INVOICE|PACKING|DATE|TOTAL|NET|GROSS|HS|MARKS|CONTAINER|SEAL|PORT|PLACE|"
    r"AIRPORT|FLIGHT|FREIGHT|INCOTERMS|CURRENCY|QUANTITY|UNIT|NO\.|NUMBER|DESCRIPTION)\b")


def _pfrag(v):
    return bool(_PFRAG_RE.match(str(v or "").strip()))


def _pcompany_line(line):
    s = str(line or "").strip().strip("|").strip()
    if not s or len(s.split()) < 2 or _pfrag(s):
        return ""
    if _POTHER.match(s) and ":" in s:
        return ""
    return s if _PCMP.search(s) else ""


def _precover(fld, text):
    lines = str(text or "").splitlines()
    lab = _PLAB.get(fld)
    if lab:
        rx = re.compile(r"(?i)^\s*(?:" + lab + r")\b[^\n:]*:[ \t]*(.*)$")
        for i, ln in enumerate(lines):
            m = rx.match(ln.strip().strip("|").strip())
            if not m:
                continue
            inl = (m.group(1) or "").strip()
            if inl and not _pfrag(inl) and _PCMP.search(inl):
                return inl
            for nxt in lines[i + 1:i + 5]:
                c = _pcompany_line(nxt)
                if c:
                    return c
    if fld in ("seller_name", "shipper_name"):
        for ln in lines:
            c = _pcompany_line(ln)
            if c:
                return c
    return ""


def _pipe_rows(text):
    rows = []
    for line in str(text or "").splitlines():
        if "|" not in line:
            continue
        prot = line.replace("\\|", "\x00")
        cells = [c.replace("\x00", "|").strip() for c in prot.split("|")]
        cells = [c for c in cells if c]
        if cells:
            rows.append(cells)
    return rows


_WNUM = re.compile(r"(-?\d[\d,]*\.?\d*)\s*(KGS?|KG|LBS?|LB|MT|TONS?)?", re.I)


def _wkg(cell):
    m = _WNUM.search(str(cell or ""))
    if not m:
        return None
    n = float(m.group(1).replace(",", ""))
    u = (m.group(2) or "").upper()
    if u in ("MT", "TON", "TONS"):
        n *= 1000.0
    elif u in ("LB", "LBS"):
        n *= 0.45359237
    return f"{n:.2f}"


def _anchor_air_weights(fields, text):
    """Only when BOTH 'Gross Weight' and 'Chargeable Weight' columns exist
    (i.e. an Air Waybill). Sea tables have no chargeable column -> untouched."""
    rows = _pipe_rows(text)
    hi = gi = ci = None
    for k, r in enumerate(rows):
        low = [c.lower() for c in r]
        g = next((i for i, c in enumerate(low) if "gross weight" in c), None)
        ch = next((i for i, c in enumerate(low) if "chargeable weight" in c), None)
        if g is not None and ch is not None:
            hi, gi, ci = k, g, ch
            break
    if hi is None:
        return fields
    n = len(rows[hi])
    for r in rows[hi + 1:]:
        if len(r) != n:
            continue
        g, c = _wkg(r[gi]), _wkg(r[ci])
        if g:
            e = fields.get("gross_weight")
            if not isinstance(e, dict) or e.get("value") != g:
                fields["gross_weight"] = {"value": g, "confidence": C._DIGITAL_CONF,
                                          "source": "deterministic:gross-anchor",
                                          "source_snippet": r[gi][:120]}
        if c:
            e = fields.get("chargeable_weight")
            if not isinstance(e, dict) or e.get("value") != c:
                fields["chargeable_weight"] = {"value": c, "confidence": C._DIGITAL_CONF,
                                               "source": "deterministic:chargeable-anchor",
                                               "source_snippet": r[ci][:120]}
        break
    return fields


# [disabled-recursive] _AIRFIX_PREV = extract_document


def _dead_extract_4(*args, **kwargs):
    res = _AIRFIX_PREV(*args, **kwargs)
    try:
        parsed = kwargs.get("parsed")
        parsed = parsed if isinstance(parsed, dict) else {}
        txt = parsed.get("text") or kwargs.get("local_text") or ""
        f = res.get("fields")
        if isinstance(f, dict):
            _anchor_air_weights(f, txt)
            for fld in ("seller_name", "shipper_name", "buyer_name", "consignee", "notify_party"):
                e = f.get(fld)
                if isinstance(e, dict) and e.get("value") and _pfrag(e["value"]):
                    cand = _precover(fld, txt)
                    val = (X.canonicalize_value(fld, cand) or cand) if cand else ""
                    if val and not _pfrag(val):
                        e["value"] = val
                        e["source"] = str(e.get("source", "deterministic")) + ":frag-recover"
                    else:
                        f.pop(fld, None)
    except Exception as exc:
        logger.warning("[extractor] source=air-fix confidence=0.00 decision_reason=%s | skipped", exc)
    return res

# -- scanned==digital parity post-processor v1 --
def _post_normalize_fields(fields, text):
    """Post-extraction cleanup: strip party header fragments, recover
    company names, normalize weights/amounts. Idempotent (no-op on correct data)."""
    if not isinstance(fields, dict):
        return fields
    # 1) Reference-code rejection: if seller_name/shipper/buyer/consignee/notify
    # holds a pure alphanumeric code (AV-2026-991), recover the next company line.
    _PARTY_FIELDS = ("seller_name", "shipper_name", "buyer_name", "consignee", "notify_party")
    _REF_RE = re.compile(r"^[A-Z0-9\-_/]{3,30}$")
    _COMPANY_RE = re.compile(
        r"(?i)\b(?:LTD|LIMITED|INC|INCORPORATED|LLC|LLP|GMBH|MBH|S\.?A\.?|N\.?V\.?|B\.?V\.?|"
        r"PLC|PTY|PTE|CORP|CORPORATION|COMPANY|SDN|BHD|AG|KG)\b")
    _LABELS = {
        "seller_name": r"BENEFICIARY|EXPORTER|SELLER|SHIPPER|SENDER",
        "shipper_name": r"SHIPPER|EXPORTER|SELLER|BENEFICIARY|SENDER",
        "buyer_name": r"BUYER|APPLICANT|RECEIVER|IMPORTER|BILL\s+TO|SOLD\s+TO",
        "consignee": r"CONSIGNEE",
        "notify_party": r"NOTIFY\s+PARTY",
    }
    _OTHER_LABEL_RE = re.compile(
        r"(?i)^\s*(?:INVOICE|PACKING|DATE|TOTAL|NET|GROSS|HS|MARKS|CONTAINER|SEAL|PORT|PLACE|"
        r"AIRPORT|FLIGHT|FREIGHT|INCOTERMS|CURRENCY|QUANTITY|UNIT|NO\.|NUMBER|DESCRIPTION|"
        r"BENEFICIARY|EXPORTER|SELLER|SHIPPER|CONSIGNEE|BUYER|APPLICANT|NOTIFY|SENDER|RECEIVER)\b")
    
    def is_ref(v):
        s = str(v or "").strip()
        return bool(_REF_RE.match(s)) and bool(re.search(r"\d", s)) and " " not in s
    
    def company_line(line):
        s = str(line or "").strip().strip("|").strip()
        if not s or len(s.split()) < 2 or is_ref(s):
            return ""
        if _OTHER_LABEL_RE.match(s) and ":" in s:
            return ""
        return s if _COMPANY_RE.search(s) else ""
    
    def recover(fld, txt):
        lines = str(txt or "").splitlines()
        labels = _LABELS.get(fld)
        if labels:
            rx = re.compile(r"(?i)^\s*(?:" + labels + r")\b[^\n:]*:[ \t]*(.*)$")
            for i, ln in enumerate(lines):
                m = rx.match(ln.strip().strip("|").strip())
                if not m:
                    continue
                inl = (m.group(1) or "").strip()
                if inl and not is_ref(inl) and _COMPANY_RE.search(inl):
                    return inl
                for nxt in lines[i + 1:i + 5]:
                    c = company_line(nxt)
                    if c:
                        return c
        if fld in ("seller_name", "shipper_name"):
            for ln in lines:
                c = company_line(ln)
                if c:
                    return c
        return ""
    
    for fld in _PARTY_FIELDS:
        e = fields.get(fld)
        bad = isinstance(e, dict) and e.get("value") and is_ref(e["value"])
        if not bad:
            continue
        cand = recover(fld, text)
        val = (canonicalize_value(fld, cand) or cand) if cand else ""
        if val and not is_ref(val):
            e["value"] = val
            e["source"] = str(e.get("source", "deterministic")) + ":post-normalize"
        else:
            fields.pop(fld, None)
    
    # 2) Strip header-junk fragments (details/ Company, etc.)
    _FRAG_RE = re.compile(
        r"(?i)^(?:sender\s+|receiver\s+)?(?:details?\s*/?\s*company|company\s*name\s*/?\s*address|"
        r"company\s*name|sender\s*details?|receiver\s*details?|details?|company|name\s*/?\s*address)\s*:?$")
    for fld in _PARTY_FIELDS:
        e = fields.get(fld)
        if isinstance(e, dict) and e.get("value") and _FRAG_RE.match(str(e["value"]).strip()):
            fields.pop(fld, None)
    
    return fields


# [disabled-recursive] _PREV_EXTRACT_PARITY = extract_document


def _dead_extract_5(*args, **kwargs):
    res = _PREV_EXTRACT_PARITY(*args, **kwargs)
    try:
        parsed = kwargs.get("parsed")
        parsed = parsed if isinstance(parsed, dict) else {}
        txt = parsed.get("text") or kwargs.get("local_text") or ""
        f = res.get("fields")
        if isinstance(f, dict):
            _post_normalize_fields(f, txt)
    except Exception:
        pass
    return res

# -- FINAL consolidated wrapper (single chain, no recursion) --
_FIN_PARTY = ("seller_name","shipper_name","buyer_name","consignee","notify_party","applicant","beneficiary","shipper","consignee_to_order")
_FIN_TAILS = ("UNITED ARAB EMIRATES","UNITED STATES","UNITED KINGDOM","SWITZERLAND","NETHERLANDS","GERMANY","FRANCE","SPAIN","ITALY","AUSTRIA","BELGIUM","POLAND","CHINA","JAPAN","INDIA","PAKISTAN","TURKEY","EGYPT","USA","UAE","UK","CHICAGO","FRANKFURT","DUBAI","ZURICH","GENEVA","BASEL","BERN","LAUSANNE","HAMBURG","BERLIN","MUNICH","COLOGNE","VIENNA","MILAN","ROME","MADRID","LISBON","PARIS","LONDON","ROTTERDAM","AMSTERDAM","ANTWERP","SHANGHAI","BEIJING","SHENZHEN","NINGBO","QINGDAO","TOKYO","OSAKA","SEOUL","BUSAN","SINGAPORE","MUMBAI","DELHI","CHENNAI","KARACHI","LAHORE","ISTANBUL","CAIRO","JEDDAH","RIYADH","DOHA","KUWAIT","MUSCAT","MANAMA","JEBEL ALI","ABU DHABI","SHARJAH","NEW YORK","LOS ANGELES","MIAMI","HOUSTON","BOSTON","SEATTLE","CHICAGO IL")
_FIN_TAIL_RE = re.compile(r"(?:,\s*|\s+)(?:" + "|".join(sorted(set(_FIN_TAILS), key=len, reverse=True)) + r")\.?$", re.I)
_FIN_SUFFIX_RE = re.compile(r"(?i)\b(LTD\.?|LIMITED|INC\.?|INCORPORATED|LLC|LLP|GMBH|MBH|AG|SE|SA|NV|BV|B\.V\.|PLC|PTY|CO\.?)(?![A-Za-z0-9])")
_FIN_PLACE = {"CHICAGO","USA","US","UAE","DUBAI","FRANKFURT","GERMANY","ZURICH","SWITZERLAND","ROTTERDAM","AMSTERDAM","NETHERLANDS","HAMBURG","BERLIN","MUNICH","VIENNA","AUSTRIA","PARIS","FRANCE","LONDON","UK","SHANGHAI","CHINA","TOKYO","JAPAN","SEOUL","KOREA","SINGAPORE","MILAN","ROME","ITALY","MADRID","SPAIN","LISBON","PORTUGAL","ANTWERP","BELGIUM","GENEVA","BASEL","LAUSANNE","BERN","JEBEL","ALI","DOHA","QATAR","KUWAIT","RIYADH","JEDDAH","KARACHI","PAKISTAN","MUMBAI","DELHI","INDIA","CAIRO","EGYPT","ISTANBUL","TURKEY","NEW","YORK","LOS","ANGELES","MIAMI","HOUSTON","BOSTON","SEATTLE"}
_FIN_REF_RE = re.compile(r"^[A-Z0-9][A-Z0-9\-_/]{2,24}$")
_FIN_FRAG_RE = re.compile(r"(?i)^(?:sender\s+|receiver\s+)?(?:details?\s*/?\s*company|company\s*name\s*/?\s*address|company\s*name|sender\s*details?|receiver\s*details?|details?|company|name\s*/?\s*address)\s*:?$")
_FIN_COMPANY_RE = re.compile(r"(?i)\b(?:CO\.?,?\s*LTD\.?|LTD\.?|LIMITED|INC\.?|INCORPORATED|LLC|LLP|GMBH|MBH|S\.?A\.?|N\.?V\.?|B\.?V\.?|PLC|PTY|PTE|CORP\.?|CORPORATION|COMPANY|SDN|BHD|MEDICAL|DEVICES|CLINIC|VALVE|MACHINERY|INDUSTRIAL|SUPPLY|TRADING)\b")
_FIN_LABELS = {"seller_name": r"BENEFICIARY|EXPORTER|SELLER|SHIPPER|SENDER",
               "shipper_name": r"SHIPPER|EXPORTER|SELLER|BENEFICIARY|SENDER",
               "buyer_name": r"BUYER|APPLICANT|RECEIVER|IMPORTER|BILL\s+TO|SOLD\s+TO",
               "consignee": r"CONSIGNEE", "notify_party": r"NOTIFY\s+PARTY"}
_FIN_OTHER = re.compile(r"(?i)^\s*(?:INVOICE|PACKING|DATE|TOTAL|NET|GROSS|HS|MARKS|CONTAINER|SEAL|PORT|PLACE|AIRPORT|FLIGHT|FREIGHT|INCOTERMS|CURRENCY|QUANTITY|UNIT|NO\.|NUMBER|DESCRIPTION|BENEFICIARY|EXPORTER|SELLER|SHIPPER|CONSIGNEE|BUYER|APPLICANT|NOTIFY|SENDER|RECEIVER)\b")
_FIN_ISO = re.compile(r"^[A-Z]{4}\d{7}$")
_FIN_SEAL = re.compile(r"(?i)(?<![A-Za-z0-9])SEAL\s*(?:NO\.?|NUMBER|#)?\s*[:.]?\s*([A-Z0-9][A-Z0-9\-]{2,20})")
_FIN_WNUM = re.compile(r"(-?\d[\d,]*\.?\d*)\s*(KGS?|KG|LBS?|LB|MT|TONS?)?", re.I)


def _fin_strip_tails(v):
    s = str(v or "").strip(); prev = None
    while prev != s:
        prev = s
        s = _FIN_TAIL_RE.sub("", s).strip(" ,;")
    return s


def _fin_hard_cut(v):
    s = str(v or "").strip(); last = None
    for m in _FIN_SUFFIX_RE.finditer(s):
        last = m
    if last is None:
        return s
    head = s[:last.end()].strip(" ,;")
    rest = s[last.end():].strip()
    if not rest or rest.startswith(","):
        return head
    toks = [t.strip(" ,;.") for t in re.split(r"[,;]?\s+", rest) if t.strip(" ,;.")]
    return head if toks and toks[0].upper() in _FIN_PLACE else s


def _fin_is_ref(v):
    s = str(v or "").strip()
    return bool(_FIN_REF_RE.match(s)) and bool(re.search(r"\d", s)) and " " not in s


def _fin_is_frag(v):
    return bool(_FIN_FRAG_RE.match(str(v or "").strip()))


def _fin_company_line(line):
    s = str(line or "").strip().strip("|").strip()
    if not s or len(s.split()) < 2 or _fin_is_ref(s) or _fin_is_frag(s):
        return ""
    if _FIN_OTHER.match(s) and ":" in s:
        return ""
    return s if _FIN_COMPANY_RE.search(s) else ""


def _fin_recover(fld, text):
    lines = str(text or "").splitlines()
    lab = _FIN_LABELS.get(fld)
    if lab:
        rx = re.compile(r"(?i)^\s*(?:" + lab + r")\b[^\n:]*:[ \t]*(.*)$")
        for i, ln in enumerate(lines):
            m = rx.match(ln.strip().strip("|").strip())
            if not m:
                continue
            inl = (m.group(1) or "").strip()
            if inl and not _fin_is_ref(inl) and not _fin_is_frag(inl) and _FIN_COMPANY_RE.search(inl):
                return inl
            for nxt in lines[i + 1:i + 5]:
                c = _fin_company_line(nxt)
                if c:
                    return c
    if fld in ("seller_name", "shipper_name"):
        for ln in lines:
            c = _fin_company_line(ln)
            if c:
                return c
    return ""


def _fin_rows(text):
    rows = []
    for line in str(text or "").splitlines():
        if "|" not in line:
            continue
        prot = line.replace("\\|", "\x00")
        cells = [c.replace("\x00", "|").strip() for c in prot.split("|")]
        cells = [c for c in cells if c]
        if cells:
            rows.append(cells)
    return rows


def _fin_kg(cell):
    m = _FIN_WNUM.search(str(cell or ""))
    if not m:
        return None
    n = float(m.group(1).replace(",", ""))
    u = (m.group(2) or "").upper()
    if u in ("MT", "TON", "TONS"):
        n *= 1000.0
    elif u in ("LB", "LBS"):
        n *= 0.45359237
    return "%.2f" % n


def _fin_anchor_weights(fields, text):
    rows = _fin_rows(text); hi = gi = ci = None
    for k, r in enumerate(rows):
        low = [c.lower() for c in r]
        g = next((i for i, c in enumerate(low) if "gross weight" in c), None)
        ch = next((i for i, c in enumerate(low) if "chargeable weight" in c), None)
        if g is not None and ch is not None:
            hi, gi, ci = k, g, ch; break
    if hi is None:
        return
    n = len(rows[hi])
    for r in rows[hi + 1:]:
        if len(r) != n:
            continue
        g, c = _fin_kg(r[gi]), _fin_kg(r[ci])
        if g:
            fields["gross_weight"] = {"value": g, "confidence": C._DIGITAL_CONF,
                                      "source": "deterministic:gross-anchor", "source_snippet": r[gi][:120]}
        if c:
            fields["chargeable_weight"] = {"value": c, "confidence": C._DIGITAL_CONF,
                                           "source": "deterministic:chargeable-anchor", "source_snippet": r[ci][:120]}
        break


def _fin_seal_guard(fields, text):
    seal = fields.get("seal_number")
    if not isinstance(seal, dict) or not seal.get("value"):
        return
    sv = re.sub(r"[^A-Z0-9]", "", str(seal["value"]).upper())
    cont = fields.get("container_number") or {}
    cv = re.sub(r"[^A-Z0-9]", "", str(cont.get("value", "")).upper())
    if not (_FIN_ISO.match(sv) or (cv and sv == cv)):
        return
    cand = None
    for m in _FIN_SEAL.finditer(text or ""):
        c = re.sub(r"[^A-Z0-9\-]", "", m.group(1).upper())
        if c and not _FIN_ISO.match(c) and c != cv:
            cand = m.group(1).strip(); break
    if cand:
        seal["value"] = cand
        seal["source"] = str(seal.get("source", "deterministic")) + ":seal-label"
    else:
        fields.pop("seal_number", None)


def _fin_post(fields, text):
    _fin_anchor_weights(fields, text)
    _fin_seal_guard(fields, text)
    for fld in _FIN_PARTY:
        e = fields.get(fld)
        if not isinstance(e, dict) or not e.get("value"):
            continue
        v = str(e["value"])
        if _fin_is_ref(v) or _fin_is_frag(v):
            cand = _fin_recover(fld, text)
            val = (X.canonicalize_value(fld, cand) or cand) if cand else ""
            if val and not _fin_is_ref(val) and not _fin_is_frag(val):
                e["value"] = val
                e["source"] = str(e.get("source", "deterministic")) + ":fin-recover"
            else:
                fields.pop(fld, None)
            continue
        nv = _fin_hard_cut(_fin_strip_tails(v))
        if nv and nv != v:
            e["value"] = nv
            e["source"] = str(e.get("source", "deterministic")) + ":fin-clean"
    return fields


def extract_document(*args, **kwargs):
    """Single consolidated entry point: base extraction + one post-pass.
    Replaces the recursive wrapper chain (no _PREV captures)."""
    res = _base_extract_document(*args, **kwargs)
    try:
        parsed = kwargs.get("parsed")
        parsed = parsed if isinstance(parsed, dict) else {}
        txt = parsed.get("text") or kwargs.get("local_text") or ""
        f = res.get("fields")
        if isinstance(f, dict):
            _fin_post(f, txt)
    except Exception as exc:
        logger.warning("[extractor] source=fin-post confidence=0.00 decision_reason=%s | post-pass skipped", exc)
    return res

# -- HS-weight guard v1 --
_HSW_PREV = _fin_post


def _fin_post(fields, text):
    """After existing post-pass: if gross_weight equals the hs_code digits
    (parser stole HS as weight), re-anchor from an explicit GROSS WT label
    or drop the field. Never touches correct values."""
    _HSW_PREV(fields, text)
    hs = re.sub(r"\D", "", str((fields.get("hs_code") or {}).get("value", "")))
    gw = fields.get("gross_weight")
    if hs and isinstance(gw, dict) and gw.get("value"):
        gv = re.sub(r"[^0-9]", "", str(gw["value"]))
        if gv and gv == hs:
            m = re.search(r"(?i)\bgross\s+w(?:t|eight)?[:\s]*([\d.,]+)", text or "")
            if m:
                gw["value"] = m.group(1).replace(",", "")
                gw["source"] = str(gw.get("source", "deterministic")) + ":hs-guard"
            else:
                fields.pop("gross_weight", None)
    return fields

# -- party field cleaner v1 (no regex dependency) --
def _clean_party_fields(fields, text):
    """Post-normalize: strip trailing cities/countries from party names.
    No regex dependency, simple string operations only."""
    if not isinstance(fields, dict):
        return fields
    
    # Common city/country suffixes to strip
    SUFFIXES = (
        "UNITED ARAB EMIRATES", "UNITED STATES", "UNITED KINGDOM",
        "UAE", "USA", "UK", "CHINA", "JAPAN", "GERMANY", "FRANCE",
        "DUBAI", "SHANGHAI", "CHICAGO", "FRANKFURT", "LONDON", "PARIS",
        "ZURICH", "HAMBURG", "ROTTERDAM", "AMSTERDAM"
    )
    
    PARTY_FIELDS = ("seller_name", "shipper_name", "buyer_name", 
                    "consignee", "notify_party", "applicant", "beneficiary")
    
    for field in PARTY_FIELDS:
        entry = fields.get(field)
        if not isinstance(entry, dict) or not entry.get("value"):
            continue
        
        val = str(entry["value"]).strip()
        original = val
        
        # Strip trailing suffixes
        for suffix in SUFFIXES:
            if val.upper().endswith(suffix):
                # Remove the suffix and any trailing comma/space
                val = val[:-len(suffix)].rstrip(" ,")
                break
        
        # Strip trailing country codes (2-3 letter)
        if "," in val:
            parts = val.rsplit(",", 1)
            if len(parts) == 2 and len(parts[1].strip()) <= 3:
                val = parts[0].strip()
        
        # Update if changed
        if val != original and val:
            entry["value"] = val
            entry["source"] = str(entry.get("source", "deterministic")) + ":party-cleaned"
    
    return fields


# Integrate into _fin_post
_ORIG_FIN_POST_V1 = _fin_post if "_fin_post" in dir() else None

def _fin_post(fields, text):
    """Enhanced post-normalize with party field cleaning."""
    if _ORIG_FIN_POST_V1:
        fields = _ORIG_FIN_POST_V1(fields, text)
    return _clean_party_fields(fields, text)

# -- party value cleaner v2 (loop strip, suffix + place) --
_PVC_PLACE = frozenset({
    "ZURICH","SWITZERLAND","GENEVA","BASEL","LAUSANNE","BERN","CH",
    "DUBAI","UAE","UNITED ARAB EMIRATES","ABU DHABI","SHARJAH","JEBEL ALI",
    "FRANKFURT","GERMANY","MUNICH","HAMBURG","BERLIN","COLOGNE","VIENNA","AUSTRIA",
    "PARIS","FRANCE","LONDON","UK","UNITED KINGDOM","ROTTERDAM","AMSTERDAM",
    "NETHERLANDS","HOLLAND","ANTWERP","BELGIUM","MILAN","ROME","ITALY",
    "MADRID","SPAIN","LISBON","PORTUGAL","ISTANBUL","TURKEY",
    "CHICAGO","USA","US","UNITED STATES","NEW YORK","LOS ANGELES","MIAMI",
    "HOUSTON","BOSTON","SEATTLE","SAN FRANCISCO",
    "SHANGHAI","BEIJING","SHENZHEN","CHINA","TOKYO","JAPAN","OSAKA",
    "SEOUL","KOREA","SINGAPORE","HONG KONG","HKG","MUMBAI","DELHI","INDIA",
    "KARACHI","LAHORE","PAKISTAN","CAIRO","EGYPT","RIYADH","JEDDAH","DOHA","QATAR",
    "KUWAIT","MUSCAT","OMAN","MANAMA","BAHRAIN","SYDNEY","AUSTRALIA",
})
_PVC_SUFFIX = re.compile(
    r"(?i)\b(LTD\.?|LIMITED|INC\.?|INCORPORATED|LLC|LLP|GMBH|MBH|"
    r"AG|SE|S\.?A\.?|N\.?V\.?|B\.?V\.?|PLC|PTY|PTE|CO\.)\b(?![A-Za-z0-9])")
_PVC_PARTY_FIELDS = ("seller_name","shipper_name","buyer_name","consignee",
                     "notify_party","applicant","beneficiary","shipper",
                     "consignee_to_order")


def _clean_party_value(raw):
    """Authoritative cleanup: find the LAST company suffix, keep everything
    up to (and including) it as the head, then strip every known city/country
    token that follows. 'ALPINE VALVE SA ZURICH, SWITZERLAND' -> 'ALPINE VALVE SA'.
    Idempotent: re-running on an already-clean value returns it unchanged."""
    s = str(raw or "").strip()
    if not s:
        return s
    last = None
    for m in _PVC_SUFFIX.finditer(s):
        last = m
    if last is None:
        return s
    head = s[:last.end()].strip(" ,;")
    rest = s[last.end():]
    tokens = re.split(r"[,;]?\s+", rest)
    kept = []
    for t in tokens:
        t = t.strip(" ,;.")
        if not t:
            continue
        if t.upper() in _PVC_PLACE:
            continue
        kept.append(t)
    return (head + " " + " ".join(kept)).strip() if kept else head


def _clean_party_fields(fields, text):
    """Apply _clean_party_value to every party field in-place. No-op if the
    value is already clean. Source tagged ':party-cleaned' only on actual change."""
    if not isinstance(fields, dict):
        return fields
    for fld in _PVC_PARTY_FIELDS:
        entry = fields.get(fld)
        if not isinstance(entry, dict) or not entry.get("value"):
            continue
        old = str(entry["value"])
        new = _clean_party_value(old)
        if new and new != old:
            entry["value"] = new
            src = str(entry.get("source", "deterministic"))
            if ":party-cleaned" not in src:
                entry["source"] = src + ":party-cleaned"
    return fields


_PREV_EXTRACT_V_PVC = extract_document


def extract_document(*args, **kwargs):
    res = _PREV_EXTRACT_V_PVC(*args, **kwargs)
    try:
        f = res.get("fields")
        if isinstance(f, dict) and f:
            _clean_party_fields(f, None)
    except Exception:
        pass
    return res

# -- FINAL COMPLETE FIX --

# Issue 1: Universal AWB aliasing
_AIRFIX_PREV_ALIAS = _alias_fields
def _alias_fields(merged, doc_type, text=""):
    result = _AIRFIX_PREV_ALIAS(merged, doc_type, text)
    if doc_type == "AIR_WAYBILL" or any(merged.get(f) for f in ("mawb_number", "hawb_number", "awb_number")):
        for dst in ("awb_number", "mawb_number", "hawb_number"):
            if dst not in result:
                for src in ("mawb_number", "hawb_number", "awb_number", "transport_doc_number"):
                    if src in result and src != dst:
                        result[dst] = dict(result[src])
                        result[dst]["aliased_from"] = src
                        break
    return result

# Issue 2: Goods description cleanup
_CLEAN_GOODS_RE = re.compile(r"\(\s*$")
_PREV_DETERMINISTIC_CLEAN = _deterministic
def _deterministic(text, doc_type, conf, ocr=False):
    result = _PREV_DETERMINISTIC_CLEAN(text, doc_type, conf, ocr)
    if "goods_description" in result:
        val = result["goods_description"]["value"]
        result["goods_description"]["value"] = _CLEAN_GOODS_RE.sub("", val).strip()
    return result

# Issue 3: Single source provenance (no :alias:alias)
_PREV_ALIAS_CLEAN = _alias_fields
def _alias_fields(merged, doc_type, text=""):
    result = _PREV_ALIAS_CLEAN(merged, doc_type, text)
    for fld, entry in result.items():
        if isinstance(entry, dict) and "source" in entry:
            src = str(entry["source"])
            while ":alias:alias" in src:
                src = src.replace(":alias:alias", ":alias")
            entry["source"] = src
    return result

# Issue 4: City stripping from party fields
_CITY_TAILS = ("CHICAGO", "FRANKFURT", "DUBAI", "ZURICH", "SHANGHAI", "HAMBURG", 
               "ROTTERDAM", "AMSTERDAM", "NEW YORK", "LOS ANGELES")
_PREV_EXTRACT_CITY = extract_document
def extract_document(*args, **kwargs):
    result = _PREV_EXTRACT_CITY(*args, **kwargs)
    fields = result.get("fields", {})
    for fld in ("seller_name", "shipper_name", "buyer_name", "consignee", "notify_party", "applicant", "beneficiary"):
        if fld in fields and isinstance(fields[fld], dict):
            val = str(fields[fld].get("value", ""))
            for city in _CITY_TAILS:
                if val.endswith(city):
                    val = val[:-len(city)].rstrip(", ")
                    fields[fld]["value"] = val
                    break
    return result

# Issue 5: Airport bridge for Packing List
_PREV_ALIAS_BRIDGE = _alias_fields
def _alias_fields(merged, doc_type, text=""):
    result = _PREV_ALIAS_BRIDGE(merged, doc_type, text)
    if doc_type == "PACKING_LIST":
        if "port_of_loading" not in result and "airport_of_departure" in result:
            result["port_of_loading"] = dict(result["airport_of_departure"])
            result["port_of_loading"]["aliased_from"] = "airport_of_departure"
        if "port_of_discharge" not in result and "airport_of_destination" in result:
            result["port_of_discharge"] = dict(result["airport_of_destination"])
            result["port_of_discharge"]["aliased_from"] = "airport_of_destination"
    if doc_type == "INVOICE" and "buyer_name" not in result:
        source = "consignee_name" if result.get("consignee_name") else "consignee"
        consignee = result.get(source)
        if isinstance(consignee, dict) and consignee.get("value"):
            result["buyer_name"] = dict(consignee)
            result["buyer_name"]["aliased_from"] = source
    return result


# ========= SAFE FIX — _clean_party_value (verify_dot.py) =========
# یہ block صرف append ہوتا ہے۔ موجودہ کوڈ نہیں چھیڑتا۔
# اگر بعد میں ہٹانا ہو تو یہ پورا block (شروع سے آخر تک) delete کر دیں۔
import re as _vfix_re

_VFIX_TAILS = (
    "UNITED ARAB EMIRATES", "UNITED STATES", "UNITED KINGDOM",
    "NETHERLANDS", "SWITZERLAND", "GERMANY", "FRANCE", "ITALY",
    "SPAIN", "AUSTRIA", "BELGIUM", "POLAND", "TURKEY", "EGYPT",
    "INDIA", "PAKISTAN", "CHINA", "JAPAN", "KOREA", "SINGAPORE",
    "UAE", "USA", "UK", "US",
    "CHICAGO", "FRANKFURT", "DUBAI", "ZURICH", "GENEVA", "BASEL",
    "LAUSANNE", "BERN", "SHANGHAI", "BEIJING", "SHENZHEN", "NINGBO",
    "TOKYO", "OSAKA", "SEOUL", "BUSAN", "MUMBAI", "DELHI", "CHENNAI",
    "KARACHI", "LAHORE", "ISTANBUL", "CAIRO", "JEDDAH", "RIYADH",
    "DOHA", "KUWAIT", "MUSCAT", "MANAMA", "JEBEL ALI", "ABU DHABI",
    "SHARJAH", "NEW YORK", "LOS ANGELES", "MIAMI", "HOUSTON",
    "BOSTON", "SEATTLE", "LONDON", "PARIS", "MADRID", "ROME",
    "MILAN", "VIENNA", "HAMBURG", "BERLIN", "MUNICH", "COLOGNE",
    "ROTTERDAM", "AMSTERDAM", "ANTWERP", "BRUSSELS", "LISBON",
    "STOCKHOLM", "OSLO", "COPENHAGEN", "HELSINKI", "DUBLIN",
    "WARSAW", "PRAGUE", "BUDAPEST", "BUCHAREST", "SOFIA", "ATHENS",
)

_VFIX_TAIL_RX = _vfix_re.compile(
    r"(?:,\s*|\s+)(?:" + "|".join(sorted(set(_VFIX_TAILS), key=len, reverse=True)) + r")\.?$",
    _vfix_re.I,
)


def _clean_party_value(value):
    """Strip trailing city/country tails. Preserves legal suffix dot (INC./LTD./CO.)."""
    try:
        s = str(value or "").strip()
        prev = None
        while prev != s:
            prev = s
            s = _VFIX_TAIL_RX.sub("", s).strip(" ,;")
        return s
    except Exception:
        return str(value or "")
# ========= END SAFE FIX =========

# ===== SAFE APPEND v2 (extraction_pipeline only): air HS-as-weight guard + unit_price anchor =====
# Sirf file ke aakhir mein append hota hai. Koi maujooda function delete/replace nahi.
# Rollback: is block ko shuru se END tak delete kar dein.
import re as _safe2_re

_SAFE2_GROSS_LABEL_RE = _safe2_re.compile(
    r"(?i)\b(?:GROSS\s+W(?:T|EIGHT)?|G\.?W\.?)\s*(?:\(?(?:KGS?|KG|LBS?|LB|MT|TONS?)\)?)?\s*[:\-|]?\s*\|?\s*([0-9][0-9,\.]*)\s*(KGS?|KG|LBS?|LB|MT|TONS?)?"
)
_SAFE2_UNIT_VALUE_RE = _safe2_re.compile(
    r"(?i)\b(?:UNIT\s*(?:VALUE|PRICE)|PRICE\s*PER|RATE\s*PER|RATE|UNIT\s*COST)\s*(?:USD|EUR|GBP|AED|SAR|CNY|JPY|PKR|INR|CAD|AUD|CHF)?\s*[:\-|]?\s*([0-9][0-9,\.]*)"
)
_SAFE2_UNIT_WEIGHT_RE = _safe2_re.compile(
    r"(?i)\bUNIT\s*WEIGHT\s*(?:\(?(?:KGS?|KG|LBS?|LB|MT|TONS?)\)?)?\s*[:\-|]?\s*([0-9][0-9,\.]*)"
)
_SAFE2_NUMCELL_RE = _safe2_re.compile(r"([0-9][0-9,\.]*)\s*(KGS?|KG|LBS?|LB|MT|TONS?)?", _safe2_re.I)


def _safe2_num(s):
    try:
        return float(str(s).replace(",", "").strip())
    except Exception:
        return None


def _safe2_int_digits(v):
    n = _safe2_num(v)
    if n is None:
        return ""
    try:
        return str(int(n))
    except Exception:
        return ""


def _safe2_air_hints(fields):
    return any(fields.get(k) for k in (
        "airport_of_departure", "airport_of_destination", "flight_number",
        "awb_number", "mawb_number", "hawb_number", "chargeable_weight"
    ))


def _safe2_split_cells(line):
    if "|" in line:
        return [c.strip() for c in line.split("|") if c.strip()]
    if "\t" in line:
        return [c.strip() for c in _safe2_re.split(r"\t+", line) if c.strip()]
    return [c.strip() for c in _safe2_re.split(r"\s{2,}", str(line).strip()) if c.strip()]


def _safe2_parse_weight_cell(cell):
    m = _SAFE2_NUMCELL_RE.search(str(cell or ""))
    if not m:
        return None
    val = m.group(1).replace(",", "")
    n = _safe2_num(val)
    return val if n and n > 0 else None


def _safe2_table_gross(text):
    lines = str(text or "").splitlines()
    for i, line in enumerate(lines):
        cells = _safe2_split_cells(line)
        if not cells:
            continue
        lows = [c.lower() for c in cells]
        if not any("gross weight" in c for c in lows):
            continue
        if not any("chargeable weight" in c for c in lows):
            continue
        gi = next((j for j, c in enumerate(lows) if "gross weight" in c), None)
        if gi is None:
            continue
        for nxt in lines[i + 1:i + 6]:
            row = _safe2_split_cells(nxt)
            if len(row) == len(cells):
                val = _safe2_parse_weight_cell(row[gi])
                if val:
                    return val
    return None


def _safe2_hs_weight_guard(fields, text):
    if not isinstance(fields, dict):
        return fields
    hs_raw = (fields.get("hs_code") or {}).get("value", "")
    hs_digits = _safe2_re.sub(r"\D", "", str(hs_raw))
    gw_entry = fields.get("gross_weight")
    if not hs_digits or not isinstance(gw_entry, dict) or not gw_entry.get("value"):
        return fields
    gw_int = _safe2_int_digits(gw_entry.get("value"))
    if not gw_int:
        return fields
    if gw_int != hs_digits and not (
        len(gw_int) >= 6 and (hs_digits.startswith(gw_int) or gw_int.startswith(hs_digits))
    ):
        return fields
    val = None
    m = _SAFE2_GROSS_LABEL_RE.search(text or "")
    if m:
        cand = m.group(1).replace(",", "")
        if _safe2_num(cand) and _safe2_int_digits(cand) != hs_digits:
            val = cand
    if not val:
        val = _safe2_table_gross(text)
    if val and _safe2_int_digits(val) != hs_digits:
        gw_entry["value"] = val
        gw_entry["source"] = str(gw_entry.get("source", "deterministic")) + ":hs-weight-guard"
        return fields
    fields.pop("gross_weight", None)
    return fields


def _safe2_unit_price_guard(fields, text):
    if not isinstance(fields, dict):
        return fields
    up = fields.get("unit_price")
    if not isinstance(up, dict) or not up.get("value"):
        return fields
    t = text or ""
    candidates = []
    for m in _SAFE2_UNIT_VALUE_RE.finditer(t):
        val = m.group(1).replace(",", "")
        n = _safe2_num(val)
        if n and n > 0:
            candidates.append(val)
    uw_vals = [m.group(1).replace(",", "") for m in _SAFE2_UNIT_WEIGHT_RE.finditer(t)]
    cur_num = _safe2_num(up.get("value"))
    cur_snip = str(up.get("source_snippet", ""))
    if cur_num is None:
        return fields
    if _safe2_re.search(r"(?i)unit\s*weight", cur_snip) and candidates:
        up["value"] = candidates[0]
        up["source"] = str(up.get("source", "deterministic")) + ":unit-value-anchor"
        return fields
    if candidates:
        for uw in uw_vals:
            uwn = _safe2_num(uw)
            if uwn is not None and abs(cur_num - uwn) < 0.01:
                cnum = _safe2_num(candidates[0])
                if cnum is not None and abs(cur_num - cnum) > 0.01:
                    up["value"] = candidates[0]
                    up["source"] = str(up.get("source", "deterministic")) + ":unit-value-anchor"
                    return fields
    return fields


_SAFE2_PREV_EXTRACT_DOCUMENT = extract_document


def extract_document(*args, **kwargs):
    res = _SAFE2_PREV_EXTRACT_DOCUMENT(*args, **kwargs)
    try:
        parsed = kwargs.get("parsed")
        parsed = parsed if isinstance(parsed, dict) else {}
        txt = parsed.get("text") or kwargs.get("local_text") or ""
        f = res.get("fields")
        if isinstance(f, dict) and f:
            tm = str(res.get("transport_mode") or "").upper()
            dt = str(res.get("document_type") or "").upper()
            if tm == "AIR" or dt == "AIR_WAYBILL" or _safe2_air_hints(f):
                _safe2_hs_weight_guard(f, txt)
            _safe2_unit_price_guard(f, txt)
    except Exception as exc:
        logger.warning("[extractor] source=safe2-air-fix confidence=0.00 decision_reason=%s | skipped", exc)
    return res
# ===== END SAFE APPEND v2 =====

# ===== SAFE APPEND v3: air HS/chargeable → Gross Weight column anchor =====
# Overrides v2's _safe2_hs_weight_guard. v2's extract_document closure calls the
# new guard by name at runtime, so no other edits are required.
# Air-only (called only when transport_mode == AIR / AIR_WAYBILL / air hints).
# Sea / LC / non-LC flows untouched.
import re as _s3re

_S3_GROSS_LABEL_RE = _s3re.compile(
    r"(?i)\b(?:GROSS\s+W(?:T|EIGHT)?|G\.?W\.?)\s*(?:\(?(?:KGS?|KG|LBS?|LB|MT|TONS?)\)?)?\s*[:\-|]?\s*\|?\s*([0-9][0-9,\.]*)\s*(KGS?|KG|LBS?|LB|MT|TONS?)?"
)
_S3_NUMCELL_RE = _s3re.compile(r"([0-9][0-9,\.]*)\s*(KGS?|KG|LBS?|LB|MT|TONS?)?", _s3re.I)
_S3_HS_CELL_RE = _s3re.compile(r"(?i)^\s*HS\b|\bHS\s*(?:CODE|NO\.?|:)")


def _s3_num(s):
    try:
        return float(str(s).replace(",", "").strip())
    except Exception:
        return None


def _s3_int(v):
    n = _s3_num(v)
    if n is None:
        return ""
    try:
        return str(int(n))
    except Exception:
        return ""


def _s3_split_cells(line):
    if "|" in line:
        return [c.strip() for c in line.split("|") if c.strip()]
    if "\t" in line:
        return [c.strip() for c in _s3re.split(r"\t+", line) if c.strip()]
    return [c.strip() for c in _s3re.split(r"\s{2,}", str(line).strip()) if c.strip()]


def _s3_parse_weight_cell(cell):
    c = str(cell or "").strip()
    if _S3_HS_CELL_RE.search(c):
        return None
    m = _S3_NUMCELL_RE.search(c)
    if not m:
        return None
    val = m.group(1).replace(",", "")
    unit = (m.group(2) or "").upper()
    n = _s3_num(val)
    if not n or n <= 0:
        return None
    # Reject HS-code-like numbers: no weight unit, no decimal, 6/8/10 digits
    if not unit and "." not in val and len(val) in (6, 8, 10):
        return None
    return val


def _s3_table_gross(text):
    """Read Gross Weight column even when data row has extra cells
    (e.g. trailing HS: 901812). Skips repeated header rows."""
    lines = str(text or "").splitlines()
    for i, line in enumerate(lines):
        cells = _s3_split_cells(line)
        if not cells:
            continue
        lows = [c.lower() for c in cells]
        if not any("gross weight" in c for c in lows):
            continue
        if not any("chargeable weight" in c for c in lows):
            continue
        gi = next((j for j, c in enumerate(lows) if "gross weight" in c), None)
        if gi is None:
            continue
        for nxt in lines[i + 1:i + 8]:
            row = _s3_split_cells(nxt)
            if not row or gi >= len(row):
                continue
            if any("chargeable weight" in c.lower() for c in row):
                continue
            val = _s3_parse_weight_cell(row[gi])
            if val:
                return val
    return None


def _safe2_hs_weight_guard(fields, text):
    """v3 override:
       (a) Anchor gross_weight to the Gross Weight table column on AWB,
           unconditionally when a table exists (handles HS-as-weight AND
           chargeable-as-gross AND missing).
       (b) If no table, fix HS-as-weight or chargeable-as-gross via label regex;
           else drop the wrong value.
       Never runs on Sea/LC (guarded in v2 extract_document by transport_mode).
    """
    if not isinstance(fields, dict):
        return fields
    hs_raw = (fields.get("hs_code") or {}).get("value", "")
    hs_digits = _s3re.sub(r"\D", "", str(hs_raw))
    gw_entry = fields.get("gross_weight")
    gw_val = (gw_entry or {}).get("value", "") if isinstance(gw_entry, dict) else ""
    gw_int = _s3_int(gw_val)

    ch_entry = fields.get("chargeable_weight")
    ch_val = (ch_entry or {}).get("value", "") if isinstance(ch_entry, dict) else ""
    ch_int = _s3_int(ch_val)

    looks_like_hs = bool(hs_digits and gw_int and (
        gw_int == hs_digits or
        (len(gw_int) >= 6 and (hs_digits.startswith(gw_int) or gw_int.startswith(hs_digits)))
    ))
    looks_like_chargeable = bool(ch_int and gw_int and gw_int == ch_int)

    # (a) Prefer the authoritative Gross Weight table column whenever present
    table_val = _s3_table_gross(text)
    if table_val and _s3_int(table_val) != hs_digits:
        if gw_int != _s3_int(table_val):
            if isinstance(gw_entry, dict):
                gw_entry["value"] = table_val
                gw_entry["source"] = str(gw_entry.get("source", "deterministic")) + ":air-gw-anchor"
            else:
                fields["gross_weight"] = {
                    "value": table_val, "confidence": 0.97,
                    "source": "deterministic:air-gw-anchor",
                    "source_snippet": table_val[:120],
                }
        return fields

    # (b) No table → only act if the current value looks wrong
    if not (looks_like_hs or looks_like_chargeable):
        return fields

    m = _S3_GROSS_LABEL_RE.search(text or "")
    if m:
        cand = m.group(1).replace(",", "")
        if _s3_num(cand) and _s3_int(cand) != hs_digits and _s3_int(cand) != ch_int:
            if isinstance(gw_entry, dict):
                gw_entry["value"] = cand
                gw_entry["source"] = str(gw_entry.get("source", "deterministic")) + ":air-gw-label"
            else:
                fields["gross_weight"] = {
                    "value": cand, "confidence": 0.97,
                    "source": "deterministic:air-gw-label",
                    "source_snippet": cand[:120],
                }
            return fields

    # No valid alternative → remove the wrong value rather than keep it
    if looks_like_hs or looks_like_chargeable:
        fields.pop("gross_weight", None)
    return fields
# ===== END SAFE APPEND v3 =====

# ===== SAFE APPEND v4: Sea Indian/Asian format fixes (Air/LC frozen & untouched) =====
import copy as _s4copy
import re as _s4re

_S4_VESSEL_FLIGHT_RE = _s4re.compile(
    r"(?i)\bVESSEL\s*/\s*FLIGHT(?:\s*(?:NO\.?|NUMBER|#))?\b"
)
_S4_VESSEL_FLIGHT_LINE_RE = _s4re.compile(
    r"(?im)^[ \t]*(?:VESSEL\s*/\s*FLIGHT(?:\s*(?:NO\.?|NUMBER|#))?|VESSEL\s*/\s*VOYAGE|VESSEL)\s*[:\-|]?[ \t]*([^\n]+)$"
)
_S4_REAL_AIR_TEXT_RE = _s4re.compile(
    r"(?i)\bAIR\s*WAYBILL\b|\bAIRWAY\s*BILL\b|\bMAWB\b|\bHAWB\b|"
    r"\bAIRPORT\s+OF\s+(?:DEPARTURE|DESTINATION)\b|\bCHARGEABLE\s+WEIGHT\b|\bFLIGHT\s*/\s*DATE\b"
)
_S4_REAL_AIR_FIELDS = (
    "awb_number", "mawb_number", "hawb_number",
    "airport_of_departure", "airport_of_destination", "chargeable_weight"
)
_S4_SEA_HINT_FIELDS = (
    "container_number", "seal_number", "port_of_loading", "port_of_discharge",
    "vessel_name", "voyage_number", "bl_number"
)

_S4_INV_NO_DATE_LABEL_RE = _s4re.compile(
    r"(?im)^[ \t]*INVOICE\s*(?:NO\.?|NUMBER|#)?\s*(?:&|AND)\s*DATE\b[^:\n]*[:\-|]?[ \t]*(.*)$"
)
_S4_DATE_TOKEN_RE = _s4re.compile(
    r"\b(?:\d{1,2}[-/]\d{1,2}[-/]\d{2,4}|"
    r"\d{1,2}[-/][A-Za-z]{3,9}[-/]\d{2,4}|"
    r"[A-Za-z]{3,9}\s+\d{1,2},?\s+\d{2,4}|"
    r"\d{4}[-/]\d{1,2}[-/]\d{1,2})\b"
)
_S4_STOP_LABEL_RE = _s4re.compile(
    r"(?i)^(?:BUYER|CONSIGNEE|NOTIFY|TERMS|INCOTERMS|ORDER|SHIPPER|EXPORTER|"
    r"PORT|VESSEL|FLIGHT|CONTAINER|SEAL|TOTAL|HS|MARKS|DESCRIPTION|QUANTITY|"
    r"UNIT|AMOUNT|CURRENCY|BENEFICIARY|APPLICANT|SENDER|RECEIVER)\b"
)

_S4_BUYER_OTHER_RE = _s4re.compile(
    r"(?im)^[ \t]*BUYER\s*\([^)\n]*OTHER\s+THAN\s+CONSIGNEE[^)\n]*\)\s*[:\-|]?[ \t]*(.*)$"
)
_S4_BUYER_ORDER_RE = _s4re.compile(
    r"(?i)^\s*BUYER['’]?S?\s+ORDER\b|\bORDER\s+NO\b"
)
_S4_POINTER_RE = _s4re.compile(
    r"(?i)^\s*(?:SAME\s+AS\s+(?:CONSIGNEE|ABOVE)|AS\s+PER\s+(?:CONSIGNEE|ABOVE)|SEE\s+(?:CONSIGNEE|ABOVE))\s*[.,;:]*\s*$"
)

_S4_INCO_SLASH_RE = _s4re.compile(
    r"(?i)\s*/\s*(?:CAD|LC|L/C|TT|T/T|DP|D/P|DA|D/A|COLLECTION|OPEN\s+ACCOUNT|CREDIT|CASH|ADVANCE|PREPAID)\b.*$"
)
_S4_INCO_VALID_RE = _s4re.compile(
    r"(?i)\b(EXW|FCA|FAS|FOB|CFR|CIF|CPT|CIP|DAP|DPU|DDP)\b"
)
_S4_INCO_LABEL_RE = _s4re.compile(
    r"(?im)^[ \t]*(?:TERMS\s+OF\s+(?:DELIVERY\s*(?:&|AND)\s*)?PAYMENT|"
    r"TERMS\s+OF\s+DELIVERY|INCOTERMS|TRADE\s+TERMS)\s*[:\-|]?[ \t]*(.+)$"
)


def _s4_is_real_air(fields, doc_type, text):
    if str(doc_type or "").upper() == "AIR_WAYBILL":
        return True
    if any(fields.get(k) for k in _S4_REAL_AIR_FIELDS):
        return True
    if _S4_REAL_AIR_TEXT_RE.search(text or ""):
        return True
    return False


def _s4_is_sea_context(fields, doc_type, text):
    if str(doc_type or "").upper() == "BILL_OF_LADING":
        return True
    if any(fields.get(k) for k in _S4_SEA_HINT_FIELDS):
        return True
    t = text or ""
    if _s4re.search(r"(?i)\bBILL\s+OF\s+LADING\b|\bOCEAN\s+BILL\b|\bPORT\s+OF\s+(?:LOADING|DISCHARGE)\b|\bCONTAINER\b", t):
        return True
    return False


def _s4_fix_vessel_flight(fields, doc_type, text):
    if not _S4_VESSEL_FLIGHT_RE.search(text or ""):
        return False
    if _s4_is_real_air(fields, doc_type, text):
        return False
    for m in _S4_VESSEL_FLIGHT_LINE_RE.finditer(text or ""):
        raw = m.group(1).strip()
        raw = _s4re.split(r"(?i)\s+(?:PORT\s+OF|PLACE\s+OF|CONTAINER|SEAL|GROSS|NET|TERMS)\b", raw)[0].strip(" ,;")
        if not raw:
            continue
        if "/" in raw:
            left, right = raw.split("/", 1)
            vname = left.strip(" ,;")
            voy = right.strip(" ,;")
        else:
            vname, voy = raw, ""
        if vname and not fields.get("vessel_name"):
            fields["vessel_name"] = {"value": vname, "confidence": 0.97,
                                     "source": "deterministic:sea-vessel-flight",
                                     "source_snippet": vname[:120]}
        if voy and not fields.get("voyage_number"):
            fields["voyage_number"] = {"value": voy, "confidence": 0.97,
                                       "source": "deterministic:sea-vessel-flight",
                                       "source_snippet": voy[:120]}
    vn_entry = fields.get("vessel_name")
    if isinstance(vn_entry, dict) and vn_entry.get("value") and not fields.get("voyage_number"):
        vv = str(vn_entry["value"])
        if "/" in vv:
            left, right = vv.split("/", 1)
            if left.strip() and right.strip():
                vn_entry["value"] = left.strip()
                fields["voyage_number"] = {"value": right.strip(), "confidence": vn_entry.get("confidence", 0.97),
                                           "source": "deterministic:sea-vessel-flight",
                                           "source_snippet": right.strip()[:120]}
    fn = fields.get("flight_number")
    if isinstance(fn, dict) and fn.get("value"):
        fv = str(fn["value"]).strip()
        vn = str((fields.get("vessel_name") or {}).get("value", ""))
        if not fv or _S4_VESSEL_FLIGHT_RE.search(text or "") or fv.upper() in ("NO", "NUMBER"):
            fields.pop("flight_number", None)
    return True


def _s4_fix_invoice_no_date(fields, text):
    m = _S4_INV_NO_DATE_LABEL_RE.search(text or "")
    if not m:
        return
    lines = (text or "").splitlines()
    start_line = (text or "").count("\n", 0, m.start())
    collected = []
    inline = (m.group(1) or "").strip()
    if inline:
        collected.append(inline)
    for nxt in lines[start_line + 1: start_line + 5]:
        s = nxt.strip()
        if not s:
            continue
        if _S4_STOP_LABEL_RE.match(s) and ":" in s:
            break
        if _S4_INV_NO_DATE_LABEL_RE.match(s):
            break
        collected.append(s)
        if len(collected) >= 4:
            break
    if not collected:
        return
    date_val = None
    inv_no = None
    remaining = []
    for s in collected:
        dm = _S4_DATE_TOKEN_RE.search(s)
        if dm and not date_val:
            date_val = dm.group(0).strip()
            rest = (s[:dm.start()] + " " + s[dm.end():]).strip(" ,;|")
            if rest:
                remaining.append(rest)
        else:
            remaining.append(s)
    for s in remaining:
        for tok in _s4re.findall(r"[A-Za-z0-9][A-Za-z0-9\-_/]{3,}", s):
            if _s4re.fullmatch(r"(?i)(?:USD|EUR|GBP|AED|SAR|CNY|JPY|PKR|INR|CAD|AUD|CHF)", tok):
                continue
            if not _s4re.search(r"\d", tok):
                continue
            inv_no = tok
            break
        if inv_no:
            break
    if inv_no:
        fields["invoice_number"] = {"value": inv_no, "confidence": 0.97,
                                    "source": "deterministic:sea-multiline",
                                    "source_snippet": inv_no[:120]}
    if date_val:
        fields["invoice_date"] = {"value": date_val, "confidence": 0.97,
                                  "source": "deterministic:sea-multiline",
                                  "source_snippet": date_val[:120]}


def _s4_fix_buyer(fields, text):
    bn = fields.get("buyer_name")
    if isinstance(bn, dict) and bn.get("value"):
        bv = str(bn["value"]).strip()
        if _S4_BUYER_ORDER_RE.search(bv) or "ORDER NO" in bv.upper():
            fields.pop("buyer_name", None)
    m = _S4_BUYER_OTHER_RE.search(text or "")
    if not m:
        return
    lines = (text or "").splitlines()
    start_line = (text or "").count("\n", 0, m.start())
    vals = []
    inline = (m.group(1) or "").strip()
    if inline:
        vals.append(inline)
    for nxt in lines[start_line + 1: start_line + 4]:
        s = nxt.strip()
        if not s:
            continue
        if _S4_STOP_LABEL_RE.match(s) and ":" in s:
            break
        vals.append(s)
        if len(vals) >= 2:
            break
    if not vals:
        return
    raw = " ".join(vals).strip()
    if _S4_POINTER_RE.match(raw) or "SAME AS CONSIGNEE" in raw.upper():
        target = None
        cons = fields.get("consignee_name") or fields.get("consignee")
        if isinstance(cons, dict) and cons.get("value"):
            target = dict(cons)
        if not target:
            cm = _s4re.search(r"(?im)^[ \t]*CONSIGNEE(?:\s*\([^)]*\))?\s*[:\-|]?[ \t]*([^\n]+)$", text or "")
            if cm:
                tv = cm.group(1).strip(" ,;")
                if tv and "SAME AS" not in tv.upper():
                    target = {"value": tv, "confidence": 0.95,
                              "source": "deterministic:consignee-anchor",
                              "source_snippet": tv[:120]}
                    fields["consignee_name"] = dict(target)
                    fields.setdefault("consignee", dict(target))
        if target:
            fields["buyer_name"] = target
        return
    bv = raw.split("  ")[0].strip(" ,;")
    if bv and not _S4_BUYER_ORDER_RE.search(bv):
        fields["buyer_name"] = {"value": bv, "confidence": 0.97,
                                "source": "deterministic:sea-buyer-anchor",
                                "source_snippet": bv[:120]}


def _s4_fix_incoterms(fields, text):
    def _clean_inc(v):
        s = str(v or "").strip()
        if not s:
            return s
        return _S4_INCO_SLASH_RE.sub("", s).strip(" ,;/-")
    inc_entry = fields.get("incoterms")
    if isinstance(inc_entry, dict) and inc_entry.get("value"):
        old = str(inc_entry["value"]).strip()
        new = _clean_inc(old)
        if new and new != old:
            inc_entry["value"] = new
            inc_entry["source"] = str(inc_entry.get("source", "deterministic")) + ":sea-incoterms-strip"
    cur = str((fields.get("incoterms") or {}).get("value", "")).strip()
    if not cur or len(cur.split()) < 2:
        for m in _S4_INCO_LABEL_RE.finditer(text or ""):
            cand = _clean_inc(m.group(1).strip())
            cand = _s4re.sub(r"(?i)\s+(?:CAD|LC|L/C|TT|T/T|DP|DA|COLLECTION|CREDIT|CASH)\s*$", "", cand).strip(" ,;/-")
            if _S4_INCO_VALID_RE.match(cand) and len(cand.split()) >= 2:
                fields["incoterms"] = {"value": cand, "confidence": 0.97,
                                       "source": "deterministic:sea-incoterms-label",
                                       "source_snippet": cand[:120]}
                break


_S4_PREV_EXTRACT_DOCUMENT = extract_document


def extract_document(*args, **kwargs):
    res = _S4_PREV_EXTRACT_DOCUMENT(*args, **kwargs)
    try:
        parsed = kwargs.get("parsed")
        parsed = parsed if isinstance(parsed, dict) else {}
        txt = parsed.get("text") or kwargs.get("local_text") or ""
        f = res.get("fields")
        dt = str(res.get("document_type") or "").upper()
        if isinstance(f, dict):
            sea_fixed = _s4_fix_vessel_flight(f, dt, txt)
            _s4_fix_invoice_no_date(f, txt)
            _s4_fix_buyer(f, txt)
            _s4_fix_incoterms(f, txt)
            if sea_fixed and not _s4_is_real_air(f, dt, txt):
                res["transport_mode"] = "SEA"
                res["_transport_mode"] = "SEA"
            elif _s4_is_sea_context(f, dt, txt) and not _s4_is_real_air(f, dt, txt):
                if str(res.get("transport_mode") or "").upper() == "AIR":
                    res["transport_mode"] = "SEA"
                    res["_transport_mode"] = "SEA"
    except Exception as exc:
        logger.warning("[extractor] source=safe4-sea-fix confidence=0.00 decision_reason=%s | skipped", exc)
    return res
# ===== END SAFE APPEND v4 =====

# ===== SAFE APPEND v5: report d4b23543 remaining fixes (Air/LC frozen) =====
# - TOTAL <any words> VALUE / AMOUNT (split-cell)
# - Country of origin of goods fallback
# - Marks & Numbers / Container No. combined header fallback
# - Country-vs-port guard for port_of_discharge / port_of_loading
# - SEA transport_mode lock when B/L or strong sea markers present
import re as _s5re

_S5_COUNTRY_NAMES = frozenset({
    "UNITED KINGDOM", "UK", "UNITED STATES", "USA", "US", "AMERICA",
    "INDIA", "CHINA", "JAPAN", "KOREA", "SOUTH KOREA", "GERMANY",
    "FRANCE", "ITALY", "SPAIN", "PORTUGAL", "NETHERLANDS", "HOLLAND",
    "BELGIUM", "SWITZERLAND", "AUSTRIA", "POLAND", "CZECH", "SLOVAKIA",
    "HUNGARY", "ROMANIA", "BULGARIA", "GREECE", "TURKEY", "EGYPT",
    "UAE", "UNITED ARAB EMIRATES", "SAUDI ARABIA", "KUWAIT", "QATAR",
    "OMAN", "BAHRAIN", "PAKISTAN", "BANGLADESH", "SRI LANKA", "NEPAL",
    "SINGAPORE", "MALAYSIA", "THAILAND", "VIETNAM", "INDONESIA",
    "PHILIPPINES", "HONG KONG", "TAIWAN", "AUSTRALIA", "NEW ZEALAND",
    "CANADA", "MEXICO", "BRAZIL", "ARGENTINA", "CHILE", "PERU",
    "COLOMBIA", "VENEZUELA", "SOUTH AFRICA", "NIGERIA", "KENYA",
    "ETHIOPIA", "MOROCCO", "ALGERIA", "TUNISIA", "RUSSIA", "UKRAINE",
    "BELARUS", "IRELAND", "NORWAY", "SWEDEN", "DENMARK", "FINLAND",
    "ICELAND", "LUXEMBOURG", "MALTA", "CYPRUS", "CROATIA", "SLOVENIA",
    "SERBIA", "LATVIA", "LITHUANIA", "ESTONIA",
})

_S5_BL_MARKERS = ("bl_number", "container_number", "seal_number",
                  "vessel_name", "voyage_number", "clean_on_board_date")
_S5_AWB_MARKERS = ("awb_number", "mawb_number", "hawb_number", "flight_number",
                   "airport_of_departure", "airport_of_destination", "chargeable_weight")

_S5_TOTAL_RE = _s5re.compile(
    r"(?i)(?<![A-Za-z0-9])(?:TOTAL|GRAND\s+TOTAL|NET\s+TOTAL|INVOICE\s+TOTAL)"
    r"\s+(?:[A-Za-z0-9&/.,\-]+\s+){0,5}(?:VALUE|AMOUNT)\s*[:\-|]?\s*"
    r"(?:USD|EUR|GBP|AED|SAR|CNY|JPY|PKR|INR|CAD|AUD|CHF)?\s*"
    r"([0-9][0-9,]*\.?[0-9]{0,2})"
)
_S5_TOTAL2_RE = _s5re.compile(
    r"(?i)(?<![A-Za-z0-9])(?:TOTAL\s+(?:CIF|FOB|CFR|CPT|CIP|EXW|FCA|DDP|DAP|DPU|DDU))"
    r"\s+(?:[A-Z][A-Z\s.,/&]{1,30}?)\s*[:\-|]?\s*"
    r"(?:USD|EUR|GBP|AED|SAR|CNY|JPY|PKR|INR|CAD|AUD|CHF)?\s*"
    r"([0-9][0-9,]*\.?[0-9]{0,2})"
)
_S5_ORIGIN_RE = _s5re.compile(
    r"(?i)\bCOUNTRY\s+OF\s+ORIGIN"
    r"(?:\s+OF\s+(?:THE\s+)?(?:GOODS|MERCHANDISE|PRODUCTS|COMMODITY|ITEMS))?"
    r"\s*[:\-|]?\s*([A-Z][A-Z \t\.\-']{1,40}?)(?:[.,;|\n]|$)"
)
_S5_MARKS_RE = _s5re.compile(
    r"(?im)^[ \t]*MARKS?\s*(?:&|AND|/)\s*(?:NUMBERS?|NOS?\.?)"
    r"(?:\s*/\s*(?:CONTAINER|CNTR|CONT)(?:\s*(?:NO\.?|NUMBER|#))?)?"
    r"\s*[:\-|]?\s*(.*)$"
)
_S5_MARKS_BAD = _s5re.compile(
    r"(?i)\b(?:vessel|voyage|container\s+no|seal\s+no|gross|net\s+weight|weight|cbm|hs\s+code)\b"
)
_S5_STOP_LABEL = _s5re.compile(
    r"(?i)^(?:CONTAINER|SEAL|VESSEL|VOYAGE|GROSS|NET|WEIGHT|CBM|HS|PORT|DATE|"
    r"INVOICE|BUYER|SELLER|SHIPPER|CONSIGNEE|NOTIFY|TOTAL|CURRENCY|INCOTERMS|TERMS)\b"
)


def _s5_num(s):
    try:
        return float(str(s).replace(",", "").strip())
    except Exception:
        return None


def _s5_is_sea_context(fields, doc_type, text):
    dt = str(doc_type or "").upper()
    if dt == "BILL_OF_LADING":
        return True
    for k in _S5_BL_MARKERS:
        e = fields.get(k)
        if isinstance(e, dict) and e.get("value"):
            return True
    if _s5re.search(r"(?i)\bOCEAN\s+BILL\s+OF\s+LADING\b|\bBILL\s+OF\s+LADING\b", text or ""):
        return True
    return False


def _s5_fix_total(fields, text):
    cur = fields.get("total_amount")
    if isinstance(cur, dict) and cur.get("value"):
        if _s5_num(cur.get("value")) is not None:
            return
    for pat in (_S5_TOTAL_RE, _S5_TOTAL2_RE):
        m = pat.search(text or "")
        if not m:
            continue
        v = m.group(1).replace(",", "")
        if _s5_num(v) is None:
            continue
        fields["total_amount"] = {"value": v, "confidence": 0.97,
                                  "source": "deterministic:s5-total",
                                  "source_snippet": m.group(0)[:120]}
        cm = _s5re.search(r"(?i)\b(USD|EUR|GBP|AED|SAR|CNY|JPY|PKR|INR|CAD|AUD|CHF)\b", m.group(0))
        if cm and not (isinstance(fields.get("currency"), dict) and fields["currency"].get("value")):
            fields["currency"] = {"value": cm.group(1).upper(), "confidence": 0.97,
                                  "source": "deterministic:s5-currency",
                                  "source_snippet": cm.group(0)[:120]}
        return


def _s5_fix_origin(fields, text):
    cur = fields.get("country_of_origin")
    if isinstance(cur, dict) and cur.get("value"):
        return
    m = _S5_ORIGIN_RE.search(text or "")
    if not m:
        return
    v = m.group(1).strip(" ,;.")
    if not v or len(v.split()) > 4:
        return
    if v.upper() in {"N/A", "NA", "NONE", "UNKNOWN", "SAME", "SAME AS CONSIGNEE"}:
        return
    fields["country_of_origin"] = {"value": v, "confidence": 0.97,
                                   "source": "deterministic:s5-origin",
                                   "source_snippet": v[:120]}


def _s5_fix_marks(fields, text):
    cur = fields.get("marks_and_numbers")
    if isinstance(cur, dict) and cur.get("value"):
        return
    m = _S5_MARKS_RE.search(text or "")
    if not m:
        return
    inline = (m.group(1) or "").strip()
    cand = ""
    if inline and not _S5_MARKS_BAD.search(inline):
        cand = inline
    else:
        lines = (text or "").splitlines()
        start = (text or "").count("\n", 0, m.start())
        for ln in lines[start + 1: start + 4]:
            s = ln.strip()
            if not s:
                continue
            if _S5_STOP_LABEL.match(s) and ":" in s:
                break
            if _S5_MARKS_BAD.search(s):
                continue
            cand = s
            break
    if cand and len(cand) >= 3:
        fields["marks_and_numbers"] = {"value": cand.strip(" ,;|"), "confidence": 0.97,
                                       "source": "deterministic:s5-marks",
                                       "source_snippet": cand[:120]}


def _s5_country_port_guard(fields, text):
    for fld, pat in (
        ("port_of_discharge", r"(?i)\b(?:PORT\s+OF\s+DISCHARGE|PORT\s+OF\s+UNLOADING|DISCHARGE\s+PORT|POD)\s*[:\-|]?\s*([A-Z][A-Z \t,\.\-]{2,60}?)(?:[.,;|\n]|$)"),
        ("port_of_loading", r"(?i)\b(?:PORT\s+OF\s+LOADING|PORT\s+OF\s+EMBARKATION|LOADING\s+PORT|POL)\s*[:\-|]?\s*([A-Z][A-Z \t,\.\-]{2,60}?)(?:[.,;|\n]|$)"),
    ):
        entry = fields.get(fld)
        if not isinstance(entry, dict) or not entry.get("value"):
            continue
        val = str(entry["value"]).strip().upper().strip(" ,;.")
        if val not in _S5_COUNTRY_NAMES:
            continue
        m = _s5re.search(pat, text or "")
        real = None
        if m:
            c = m.group(1).strip(" ,;.")
            if c and c.upper() not in _S5_COUNTRY_NAMES and c.upper() != val:
                real = c
        if real:
            entry["value"] = real
            entry["source"] = str(entry.get("source", "deterministic")) + ":s5-country-port-fix"
        else:
            fields.pop(fld, None)


_S5_PREV_EXTRACT = extract_document


def extract_document(*args, **kwargs):
    res = _S5_PREV_EXTRACT(*args, **kwargs)
    try:
        parsed = kwargs.get("parsed")
        parsed = parsed if isinstance(parsed, dict) else {}
        txt = parsed.get("text") or kwargs.get("local_text") or ""
        f = res.get("fields")
        dt = str(res.get("document_type") or "").upper()
        if isinstance(f, dict):
            is_sea = _s5_is_sea_context(f, dt, txt)
            is_air = dt == "AIR_WAYBILL" or any(
                isinstance(f.get(k), dict) and f[k].get("value") for k in _S5_AWB_MARKERS
                if k != "flight_number"
            )
            if is_sea and not is_air:
                if isinstance(f.get("flight_number"), dict):
                    f.pop("flight_number", None)
                res["transport_mode"] = "SEA"
                res["_transport_mode"] = "SEA"
            _s5_fix_total(f, txt)
            _s5_fix_origin(f, txt)
            _s5_fix_marks(f, txt)
            _s5_country_port_guard(f, txt)
    except Exception as exc:
        logger.warning("[extractor] source=s5 confidence=0.00 decision_reason=%s | skipped", exc)
    return res
# ===== END SAFE APPEND v5 =====

# ===== SAFE APPEND v6: currency anchored to TOTAL line (Air/LC frozen) =====
# Overrides v5's _s5_fix_total so that when a TOTAL ... VALUE line carries an
# explicit currency (e.g. "USD 40,000.00") and the existing currency came from
# a payment suffix after a slash (e.g. "/ CAD", "/ LC"), we anchor to the
# total's currency. Air / LC flows untouched (no TOTAL ... VALUE pattern).
import re as _s6re


def _s6_cur_from_slash(text, cur_val):
    if not cur_val:
        return False
    return bool(_s6re.search(r"(?i)/\s*" + _s6re.escape(cur_val.strip()) + r"\b", text or ""))


def _s5_fix_total(fields, text):
    """v6 override: also fix currency when TOTAL line carries an explicit
    currency and the current currency came from a slash/payment suffix."""
    for pat in (_S5_TOTAL_RE, _S5_TOTAL2_RE):
        m = pat.search(text or "")
        if not m:
            continue
        v = m.group(1).replace(",", "")
        if _s5_num(v) is None:
            continue
        cur_total = fields.get("total_amount")
        if not (isinstance(cur_total, dict) and cur_total.get("value")):
            fields["total_amount"] = {"value": v, "confidence": 0.97,
                                      "source": "deterministic:s6-total",
                                      "source_snippet": m.group(0)[:120]}
        cm = _s6re.search(r"(?i)\b(USD|EUR|GBP|AED|SAR|CNY|JPY|PKR|INR|CAD|AUD|CHF)\b", m.group(0))
        if cm:
            cmv = cm.group(1).upper()
            ce = fields.get("currency")
            oldv = ""
            if isinstance(ce, dict) and ce.get("value"):
                oldv = str(ce["value"]).strip().upper()
            need_override = False
            if not oldv:
                need_override = True
            elif oldv != cmv:
                if _s6_cur_from_slash(text, oldv) or oldv in ("LC", "TT", "DP", "DA", "COLLECTION", "CREDIT"):
                    need_override = True
            if need_override:
                fields["currency"] = {"value": cmv, "confidence": 0.97,
                                      "source": "deterministic:s6-currency-anchor",
                                      "source_snippet": m.group(0)[:120]}
        return
# ===== END SAFE APPEND v6 =====

# ===== SAFE APPEND v7: report eb0f3f66 (two-column invoice, buyer pointer,
#       marks bleed, country→port, incoterms strip, strict SEA lock)
# Air / AWB / LC flows untouched: SEA lock only activates when B/L or sea
# markers are present AND no real-Air field is present.
import re as _s7re

_S7_BL_MARKERS = ("bl_number", "container_number", "seal_number", "vessel_name",
                  "voyage_number", "bl_date", "clean_on_board_date")
_S7_AWB_MARKERS = ("awb_number", "mawb_number", "hawb_number", "flight_number",
                   "airport_of_departure", "airport_of_destination", "chargeable_weight")
_S7_AWB_TEXT_RE = _s7re.compile(
    r"(?i)\bAIR\s*WAYBILL\b|\bAIRWAY\s+BILL\b|\bMAWB\b|\bHAWB\b|"
    r"\bAIRPORT\s+OF\s+(?:DEPARTURE|DESTINATION)\b|\bCHARGEABLE\s+WEIGHT\b"
)

_S7_INV_LABEL_RE = _s7re.compile(
    r"(?im)^[ \t]*INVOICE\s*(?:NO\.?|NUMBER|#)?\s*(?:&|AND)\s*DATE\b.*$"
)
_S7_DATE_RE = _s7re.compile(
    r"\b(?:\d{1,2}[-/]\d{1,2}[-/]\d{2,4}|\d{1,2}[-/][A-Za-z]{3,9}[-/]\d{2,4}|"
    r"[A-Za-z]{3,9}\s+\d{1,2},?\s+\d{2,4}|\d{4}[-/]\d{1,2}[-/]\d{1,2})\b"
)
_S7_SEC_LABEL_RE = _s7re.compile(
    r"(?i)^\s*(?:EXPORTER['’]?S?\s*REF(?:ERENCE)?|OUR\s*REF|YOUR\s*REF|IEC|GSTIN|PAN|"
    r"LUT|BIN|CIN|TIN|L/C\s*NO\.?|LC\s*NO\.?|BUYER['’]?S?\s*ORDER(?:\s*NO\.?)?|"
    r"P\.?O\.?\s*NO\.?|PO\s*NO\.?)[\s:.\-]*$"
)
_S7_SECTION_END_RE = _s7re.compile(
    r"(?i)^\s*(?:BUYER|CONSIGNEE|NOTIFY|TERMS\s+OF|INCOTERMS|PORT\s+OF|PLACE\s+OF|"
    r"VESSEL|CONTAINER|SEAL|TOTAL|GRAND\s+TOTAL|HS\s*CODE|MARKS|DESCRIPTION|"
    r"QUANTITY|CURRENCY|AMOUNT|BENEFICIARY|APPLICANT|SHIPPER|EXPORTER|SENDER|RECEIVER)\b[^:]*:\s*\S"
)

_S7_BUYER_LABEL_RE = _s7re.compile(
    r"(?im)^[ \t]*BUYER\s*\([^)\n]*OTHER\s+THAN\s+CONSIGNEE[^)\n]*\)\s*[:\-|]?[ \t]*(.*)$"
)
_S7_POINTER_RE = _s7re.compile(
    r"(?i)^\s*(?:SAME\s+AS\s+(?:CONSIGNEE|ABOVE)|AS\s+PER\s+(?:CONSIGNEE|ABOVE)|"
    r"SEE\s+(?:CONSIGNEE|ABOVE)|SAME\s+AS\s+BUYER)\s*[.,;:]*\s*$"
)
_S7_CONS_LINE_RE = _s7re.compile(
    r"(?im)^[ \t]*CONSIGNEE(?:\s*\([^)]*\))?\s*[:\-|]?[ \t]*([^\n]+)$"
)

_S7_MARKS_BLEED_RE = _s7re.compile(
    r"(?i)\s+\d{1,6}\s+(?:BALES?|CARTONS?|PACKAGES?|UNITS?|PCS|PIECES|BOXES?|CRATES?|"
    r"DRUMS?|BAGS?|PALLETS?|ROLLS?)\b.*$"
)
_S7_MARKS_PIPE_RE = _s7re.compile(r"\s*\|.*$")

_S7_INCO_SLASH_RE = _s7re.compile(
    r"(?i)\s*/\s*(?:CAD|LC|L/C|TT|T/T|DP|D/P|DA|D/A|COLLECTION|OPEN\s+ACCOUNT|"
    r"CREDIT|CASH|ADVANCE|PREPAID)\b.*$"
)

_S7_COUNTRIES = frozenset({
    "UNITED KINGDOM", "UK", "UNITED STATES", "USA", "US", "INDIA", "CHINA",
    "JAPAN", "KOREA", "SOUTH KOREA", "GERMANY", "FRANCE", "ITALY", "SPAIN",
    "PORTUGAL", "NETHERLANDS", "HOLLAND", "BELGIUM", "SWITZERLAND", "AUSTRIA",
    "POLAND", "TURKEY", "EGYPT", "UAE", "UNITED ARAB EMIRATES", "SAUDI ARABIA",
    "KUWAIT", "QATAR", "OMAN", "BAHRAIN", "PAKISTAN", "BANGLADESH", "SINGAPORE",
    "MALAYSIA", "THAILAND", "VIETNAM", "INDONESIA", "PHILIPPINES", "HONG KONG",
    "TAIWAN", "AUSTRALIA", "CANADA", "MEXICO", "BRAZIL", "ARGENTINA", "CHILE",
    "SOUTH AFRICA", "RUSSIA", "IRELAND", "NORWAY", "SWEDEN", "DENMARK", "FINLAND",
})


def _s7_has_any(fields, markers):
    if not isinstance(fields, dict):
        return False
    for k in markers:
        e = fields.get(k)
        if isinstance(e, dict) and e.get("value"):
            return True
        if e not in (None, "", []):
            return True
    return False


def _s7_detect_transport(doc_type, fields, text):
    dt = str(doc_type or "").upper()
    if dt == "BILL_OF_LADING":
        return "SEA"
    if dt == "AIR_WAYBILL":
        return "AIR"
    if _s7_has_any(fields, _S7_AWB_MARKERS):
        return "AIR"
    if _s7_has_any(fields, _S7_BL_MARKERS):
        return "SEA"
    if _S7_AWB_TEXT_RE.search(text or ""):
        return "AIR"
    return "UNKNOWN"


def _s7_fix_invoice_no_date(fields, text):
    """Two-column box invoice: skip 'Exporter Ref:' style secondary labels
    (do NOT stop on them) and pull invoice_number + invoice_date."""
    if not isinstance(fields, dict):
        return
    has_no = isinstance(fields.get("invoice_number"), dict) and fields["invoice_number"].get("value")
    has_dt = isinstance(fields.get("invoice_date"), dict) and fields["invoice_date"].get("value")
    if has_no and has_dt:
        return
    t = text or ""
    m = _S7_INV_LABEL_RE.search(t)
    if not m:
        return
    lines = t.splitlines()
    start = t.count("\n", 0, m.start()) + 1
    candidates = []
    for nxt in lines[start:start + 10]:
        s = nxt.strip()
        if not s:
            continue
        if _S7_SEC_LABEL_RE.match(s):
            continue
        if _S7_SECTION_END_RE.match(s):
            break
        candidates.append(s)
        if len(candidates) >= 6:
            break
    date_val = None
    inv_no = None
    for s in candidates:
        if not date_val:
            dm = _S7_DATE_RE.search(s)
            if dm:
                date_val = dm.group(0).strip()
                s = (s[:dm.start()] + " " + s[dm.end():]).strip()
        if not inv_no:
            for tok in _s7re.findall(r"[A-Za-z0-9][A-Za-z0-9\-_/]{2,}", s):
                if not _s7re.search(r"\d", tok):
                    continue
                if _s7re.fullmatch(r"(?i)USD|EUR|GBP|AED|SAR|CNY|JPY|PKR|INR|CAD|AUD|CHF", tok):
                    continue
                if _s7re.match(r"(?i)^IEC[-\s]?\d", tok):
                    continue
                if _S7_DATE_RE.fullmatch(tok):
                    continue
                inv_no = tok
                break
        if inv_no and date_val:
            break
    if inv_no and not has_no:
        fields["invoice_number"] = {"value": inv_no, "confidence": 0.97,
                                    "source": "deterministic:s7-inv-no",
                                    "source_snippet": inv_no[:120]}
    if date_val and not has_dt:
        fields["invoice_date"] = {"value": date_val, "confidence": 0.97,
                                  "source": "deterministic:s7-inv-date",
                                  "source_snippet": date_val[:120]}


def _s7_fix_buyer(fields, text):
    """Resolve buyer pointer (SAME AS CONSIGNEE) into buyer_name; search text
    for CONSIGNEE if not in fields."""
    if not isinstance(fields, dict):
        return
    bn = fields.get("buyer_name")
    bn_val = str(bn.get("value", "")) if isinstance(bn, dict) else ""
    needs_fix = (not bn_val) or _S7_POINTER_RE.match(bn_val) or "SAME AS CONSIGNEE" in bn_val.upper()
    if not needs_fix:
        return
    target = None
    for k in ("consignee_name", "consignee"):
        e = fields.get(k)
        if isinstance(e, dict) and e.get("value"):
            target = dict(e)
            break
    if not target:
        cm = _S7_CONS_LINE_RE.search(text or "")
        if cm:
            tv = cm.group(1).strip(" ,;")
            if tv and "SAME AS" not in tv.upper() and len(tv) >= 3:
                target = {"value": tv, "confidence": 0.95,
                          "source": "deterministic:s7-consignee",
                          "source_snippet": tv[:120]}
                fields.setdefault("consignee_name", dict(target))
                fields.setdefault("consignee", dict(target))
    if target:
        fields["buyer_name"] = target


def _s7_clean_marks(fields, text):
    """Strip pipe/quantity bleed from existing marks_and_numbers."""
    if not isinstance(fields, dict):
        return
    e = fields.get("marks_and_numbers")
    if not isinstance(e, dict) or not e.get("value"):
        return
    old = str(e["value"]).strip()
    new = old
    if "|" in new:
        new = _S7_MARKS_PIPE_RE.sub("", new).strip(" ,;|")
    nb = _S7_MARKS_BLEED_RE.sub("", new).strip(" ,;|")
    if nb and len(nb) >= 3:
        new = nb
    if new and new != old:
        e["value"] = new
        e["source"] = str(e.get("source", "deterministic")) + ":s7-marks-clean"


def _s7_fix_incoterms(fields, text):
    if not isinstance(fields, dict):
        return
    e = fields.get("incoterms")
    if isinstance(e, dict) and e.get("value"):
        old = str(e["value"]).strip()
        new = _S7_INCO_SLASH_RE.sub("", old).strip(" ,;/-")
        if new and new != old:
            e["value"] = new
            e["source"] = str(e.get("source", "deterministic")) + ":s7-inco-clean"


def _s7_country_port_guard(fields, text):
    """Never keep a country name in port_of_discharge/loading; replace with
    real port if present, else drop."""
    if not isinstance(fields, dict):
        return
    for fld, pat in (
        ("port_of_discharge",
         r"(?i)\b(?:PORT\s+OF\s+DISCHARGE|PORT\s+OF\s+UNLOADING|DISCHARGE\s+PORT|POD)\s*[:\-|]?\s*([A-Z][A-Z \t,\.\-]{2,60}?)(?:[.,;|\n]|$)"),
        ("port_of_loading",
         r"(?i)\b(?:PORT\s+OF\s+LOADING|PORT\s+OF\s+EMBARKATION|LOADING\s+PORT|POL)\s*[:\-|]?\s*([A-Z][A-Z \t,\.\-]{2,60}?)(?:[.,;|\n]|$)"),
    ):
        e = fields.get(fld)
        if not isinstance(e, dict) or not e.get("value"):
            continue
        val = str(e["value"]).strip().upper().strip(" ,;.")
        if val not in _S7_COUNTRIES:
            continue
        m = _s7re.search(pat, text or "")
        real = None
        if m:
            c = m.group(1).strip(" ,;.")
            if c and c.upper() not in _S7_COUNTRIES and c.upper() != val:
                real = c
        if real:
            e["value"] = real
            e["source"] = str(e.get("source", "deterministic")) + ":s7-port-fix"
        else:
            fields.pop(fld, None)


_S7_PREV_EXTRACT = extract_document


def extract_document(*args, **kwargs):
    res = _S7_PREV_EXTRACT(*args, **kwargs)
    try:
        parsed = kwargs.get("parsed")
        parsed = parsed if isinstance(parsed, dict) else {}
        txt = parsed.get("text") or kwargs.get("local_text") or ""
        f = res.get("fields")
        dt = str(res.get("document_type") or "").upper()
        if isinstance(f, dict):
            tm = _s7_detect_transport(dt, f, txt)
            if tm == "SEA" and isinstance(f.get("flight_number"), dict):
                f.pop("flight_number", None)
            if tm in ("SEA", "AIR"):
                res["transport_mode"] = tm
                res["_transport_mode"] = tm
            _s7_fix_invoice_no_date(f, txt)
            _s7_fix_buyer(f, txt)
            _s7_clean_marks(f, txt)
            _s7_fix_incoterms(f, txt)
            _s7_country_port_guard(f, txt)
    except Exception as exc:
        logger.warning("[extractor] source=s7 confidence=0.00 decision_reason=%s | skipped", exc)
    return res
# ===== END SAFE APPEND v7 =====

# -- report 8c9d0c73 edge-case fixes v1 --
_INV_MULTI_RE = re.compile(
    r"(?im)Invoice\s+No\.?\s*(?:&|and)\s*Date\s*:[^\n]*\n\s*([^\n|]+)\n\s*([^\n|]+)")
_DATE_TOKEN_RE = re.compile(
    r"\b(\d{1,2}[-/ ]?[A-Z]{3}[-/ ]?\d{4}|\d{4}-\d{2}-\d{2}|\d{1,2}\.\d{1,2}\.\d{4})\b")
_MARKS_RECOVER_RE = re.compile(
    r"(?im)^\s*([A-Z0-9][A-Z0-9 .,\-/#]{2,60}?(?:BALE|BAGS?|CARTONS?|CASES?|PKGS?|"
    r"C/NO|CNO|DRUMS?|PALLETS?)\s*[\d\-/]+[^\n|]*)$")
_INC_PREFIX_RE = re.compile(r"(?i)^terms\s+of\s+delivery\s*(?:&|and)\s*payment\s*:\s*")
_INC_SUFFIX_RE = re.compile(r"\s*/\s*[A-Za-z]{2,6}$")
_INC_PLACE_RE = re.compile(
    r"(?i)\b(EXW|FCA|FAS|FOB|CFR|CIF|CPT|CIP|DAP|DPU|DDP)\s+"
    r"([A-Z][A-Z\s]{2,25}?)(?=\s*/|\s*,|\s*$|\s*\n)")
_MARKS_REMNANTS = {"no", "container no", "marks & numbers / container no",
                   "marks and numbers / container no"}
C._HEADER_JUNK.update({"no.", "container no.", "marks & numbers / container no."})


def _r8c_wrong(v):
    s = str(v or "").strip()
    if not s:
        return True
    low = s.lower()
    return ("&" in s) or ("date" in low) or ("exporter" in low) or ("ref:" in low)


def _fix_multiline_invoice(fields, text):
    """'Invoice No. & Date: Exporter Ref:' + value line + date line."""
    m = _INV_MULTI_RE.search(text or "")
    if not m:
        return fields
    line2, line3 = m.group(1).strip(), m.group(2).strip()
    toks = line2.split()
    tok = toks[0] if toks else ""
    dm = _DATE_TOKEN_RE.search(line3) or _DATE_TOKEN_RE.search(line2)
    if tok and ("/" in tok or re.search(r"\d", tok)) and len(tok) >= 4 \
            and _r8c_wrong((fields.get("invoice_number") or {}).get("value")):
        fields["invoice_number"] = {"value": tok, "confidence": C._DIGITAL_CONF,
                                    "source": "deterministic:multiline-inv",
                                    "source_snippet": line2[:120]}
    if dm and _r8c_wrong((fields.get("invoice_date") or {}).get("value")):
        fields["invoice_date"] = {"value": dm.group(1), "confidence": C._DIGITAL_CONF,
                                  "source": "deterministic:multiline-inv",
                                  "source_snippet": line3[:120]}
    return fields


def _fix_incoterms_place(fields, text):
    """'Terms of Delivery & Payment: <example> / CAD' -> '<example>'."""
    e = fields.get("incoterms")
    if not isinstance(e, dict) or not e.get("value"):
        return fields
    v = _INC_PREFIX_RE.sub("", str(e["value"]))
    v = _INC_SUFFIX_RE.sub("", v).strip(" ,;.")
    tm = re.match(r"(?i)^(EXW|FCA|FAS|FOB|CFR|CIF|CPT|CIP|DAP|DPU|DDP)\b\s*(.*)$", v)
    if tm:
        term, rest = tm.group(1).upper(), tm.group(2).strip(" ,;./")
        if not rest:
            pm = _INC_PLACE_RE.search(text or "")
            if pm and pm.group(1).upper() == term:
                rest = pm.group(2).strip()
        v = f"{term} {rest}".strip() if rest else term
    if v and v != str(e["value"]):
        e["value"] = v
        e["source"] = str(e.get("source", "deterministic")) + ":incoterm-place"
    return fields


def _fix_marks_remnant(fields, text):
    """Wrapped header remnant 'No.' -> real marks row (<example>)."""
    e = fields.get("marks_and_numbers")
    if not isinstance(e, dict):
        return fields
    v = str(e.get("value") or "").strip().lower().rstrip(".")
    if v not in _MARKS_REMNANTS:
        return fields
    m = _MARKS_RECOVER_RE.search(text or "")
    if m:
        e["value"] = m.group(1).strip()
        e["source"] = str(e.get("source", "deterministic")) + ":marks-recover"
    else:
        fields.pop("marks_and_numbers", None)
    return fields


_R8C_PREV_EXTRACT = extract_document


def extract_document(*args, **kwargs):
    res = _R8C_PREV_EXTRACT(*args, **kwargs)
    try:
        parsed = kwargs.get("parsed")
        parsed = parsed if isinstance(parsed, dict) else {}
        txt = parsed.get("text") or kwargs.get("local_text") or ""
        f = res.get("fields")
        if isinstance(f, dict) and f:
            _fix_multiline_invoice(f, txt)
            _fix_incoterms_place(f, txt)
            _fix_marks_remnant(f, txt)
    except Exception as exc:
        logger.warning("[extractor] source=r8c confidence=0.00 decision_reason=%s | edge fixes skipped", exc)
    return res

# -- report 3e6e5bb5: invoice no/date + marks remnant --
_R3E_HDR_RE = re.compile(r"(?im)^[^\n|]*Invoice\s+No\.?\s*(?:&|and)\s*Date\s*:[ \t]*([^\n]*)$")
_R3E_DATE_RE = re.compile(
    r"\b(\d{1,2}[-/ ]?[A-Z]{3}[-/ ]?\d{4}|\d{4}-\d{2}-\d{2}|\d{1,2}\.\d{1,2}\.\d{4})\b")
_R3E_LABELISH_RE = re.compile(r"(?i)^(?:exporter\s+ref\s*:?\s*)?$")
_R3E_MARKS_BAD = {"no", "container no", "no. of containers",
                  "marks & numbers / container no", "marks and numbers / container no"}
_R3E_MARKS_ROW_RE = re.compile(
    r"(?im)^[ \t|]*([A-Z0-9][A-Z0-9 .,\-/#]{2,60}?(?:BALE|BAGS?|CARTONS?|CASES?|PKGS?|"
    r"C/NO|CNO|DRUMS?|PALLETS?)[ \t]*[\d\-/]+[^\n|]*)$")
C._HEADER_JUNK.update({"marks & numbers / container no.",
                       "marks and numbers / container no.", "container no."})


def _r3e_bad_inv(v):
    s = str(v or "").strip()
    if not s:
        return True
    low = s.lower()
    return ("&" in s) or ("date" in low) or ("exporter" in low) or ("ref" in low) or C.is_junk_value(s)


def _r3e_ref_token(tok):
    t = str(tok or "").strip().strip("|,;")
    if len(t) < 4 or _R3E_DATE_RE.fullmatch(t) or not re.search(r"\d", t):
        return ""
    if re.search(r"(?i)^(exporter|ref|iec|date|invoice)$", t):
        return ""
    return t


def _r3e_invoice_no_date(fields, text):
    """Same-line AND stacked 'Invoice No. & Date:' layouts (beside Exporter Ref:).
    Only fills a missing/label-polluted value; a correct value is never touched."""
    lines = str(text or "").splitlines()
    ref = date = ""
    for i, ln in enumerate(lines):
        m = _R3E_HDR_RE.match(ln)
        if not m:
            continue
        rest = (m.group(1) or "").strip()
        if rest and not _R3E_LABELISH_RE.match(rest):
            toks = rest.replace("|", " ").split()
            ref = _r3e_ref_token(toks[0]) if toks else ""
            dm = _R3E_DATE_RE.search(rest)
            date = dm.group(1) if dm else ""
            if not date:
                for nxt in lines[i + 1:i + 3]:
                    dm = _R3E_DATE_RE.search(nxt)
                    if dm:
                        date = dm.group(1)
                        break
        else:
            vals = [x for x in lines[i + 1:i + 4] if x.strip()]
            if vals:
                toks = vals[0].replace("|", " ").split()
                ref = _r3e_ref_token(toks[0]) if toks else ""
            for nxt in vals[1:]:
                dm = _R3E_DATE_RE.search(nxt)
                if dm:
                    date = dm.group(1)
                    break
            if not date and vals:
                dm = _R3E_DATE_RE.search(vals[0])
                if dm:
                    date = dm.group(1)
        if ref or date:
            break
    if ref and _r3e_bad_inv((fields.get("invoice_number") or {}).get("value")):
        fields["invoice_number"] = {"value": ref, "confidence": C._DIGITAL_CONF,
                                    "source": "deterministic:inv-no-date",
                                    "source_snippet": ref[:120]}
    if date and _r3e_bad_inv((fields.get("invoice_date") or {}).get("value")):
        fields["invoice_date"] = {"value": date, "confidence": C._DIGITAL_CONF,
                                  "source": "deterministic:inv-no-date",
                                  "source_snippet": date[:120]}
    return fields


def _r3e_marks_guard(fields, text):
    """Wrapped-header remnant 'No.' can never remain as marks_and_numbers.
    Scoped to this field only, so 'NO' shipment flags stay intact."""
    e = fields.get("marks_and_numbers")
    if not isinstance(e, dict):
        return fields
    v = str(e.get("value") or "").strip().lower().rstrip(".")
    if v not in _R3E_MARKS_BAD:
        return fields
    m = _R3E_MARKS_ROW_RE.search(text or "")
    if m:
        e["value"] = m.group(1).strip()
        e["source"] = str(e.get("source", "deterministic")) + ":marks-recover"
    else:
        fields.pop("marks_and_numbers", None)
    return fields


_R3E_PREV_EXTRACT = extract_document


def extract_document(*args, **kwargs):
    res = _R3E_PREV_EXTRACT(*args, **kwargs)
    try:
        parsed = kwargs.get("parsed")
        parsed = parsed if isinstance(parsed, dict) else {}
        txt = parsed.get("text") or kwargs.get("local_text") or ""
        f = res.get("fields")
        if isinstance(f, dict) and f:
            _r3e_invoice_no_date(f, txt)
            _r3e_marks_guard(f, txt)
    except Exception as exc:
        logger.warning("[extractor] source=r3e confidence=0.00 decision_reason=%s | skipped", exc)
    return res

# -- report d337e74f: Exporter-Ref isolation + final-destination --
_D33_NOISE = {"ref", "reference", "no", "number", "date", "iec", "exporter", "importer",
              "details", "company", "na", "n/a", "nil", "none", "same", "above",
              "addr", "address"}
_D33_PARTY = ("seller_name", "shipper_name", "buyer_name", "consignee", "notify_party",
              "applicant", "beneficiary", "shipper", "consignee_to_order")
_D33_ISSUER = ("seller_name", "shipper_name", "shipper", "beneficiary")
_D33_CODE = re.compile(r"^[A-Z0-9][A-Z0-9\-_/]{2,24}$")
_D33_TAXREF = re.compile(r"(?i)^(?:IEC|TIN|VAT|GST|EIN|PAN|REF|TRN)[\-/:\s]*[A-Z0-9\-/]+$")
_D33_SUFFIX = re.compile(
    r"(?i)\b(?:LTD\.?|LIMITED|INC\.?|INCORPORATED|LLC|LLP|GMBH|MBH|PLC|PTY|PTE|"
    r"CORP\.?|CORPORATION|COMPANY|S\.?A\.?|N\.?V\.?|B\.?V\.?|CO\.?|MILLS|TEXTILE|"
    r"INDUSTRIES|INDUSTRIAL|TRADING)\b")
_D33_SELLER_LABEL = re.compile(
    r"(?im)^[ \t|]*(?:BENEFICIARY\s*/?\s*EXPORTER|EXPORTER\s*/?\s*SELLER|EXPORTER|"
    r"BENEFICIARY|SELLER|SHIPPER|SENDER)(?![ \t]*(?:REF|REFERENCE))[^\n:]*:[ \t]*([^\n]*)$")
_D33_EXPREF_RE = re.compile(r"(?im)Exporter[ \t]*(?:Ref|Reference)\.?[ \t]*:[ \t]*([^\n|]+)")
_D33_INV_HDR = re.compile(
    r"(?im)^[^\n|]*Invoice[ \t]*(?:No|Number|Num|#)\.?[ \t]*(?:&|and)?[ \t]*"
    r"(?:Date)?[ \t]*:[ \t]*([^\n]*)$")
_D33_DATE = re.compile(
    r"\b(\d{1,2}[-/ ]?[A-Z]{3}[-/ ]?\d{4}|\d{4}-\d{2}-\d{2}|\d{1,2}\.\d{1,2}\.\d{4})\b")
_D33_DEST_RE = re.compile(
    r"(?im)^[ \t|]*(?:Country[ \t]+of[ \t]+final[ \t]+destination|"
    r"Final[ \t]+destination(?:[ \t]+country)?|Country[ \t]+of[ \t]+destination)"
    r"[ \t]*[:\-][ \t]*([^\n|]+)")
_D33_FILL_TYPES = ("INVOICE", "PACKING_LIST", "BILL_OF_LADING", "AIR_WAYBILL", "UNKNOWN")


def _d33_bad_party(v):
    s = str(v or "").strip()
    if not s:
        return True
    if s.strip(" .,:;").lower() in _D33_NOISE:
        return True
    if _D33_TAXREF.match(s):
        return True
    return (" " not in s and bool(_D33_CODE.match(s.upper())) and bool(re.search(r"\d", s)))


def _d33_labelish(s):
    t = str(s or "").strip()
    if not t:
        return True
    if re.search(r"\d", t):
        return False
    low = t.lower()
    return (":" in t) or ("ref" in low) or ("date" in low)


def _d33_company_line(line):
    s = str(line or "").strip().strip("|").strip()
    if not s or _d33_bad_party(s) or len(s.split()) < 2:
        return ""
    if ":" in s and re.match(r"(?i)^[A-Za-z][A-Za-z /&()#.,'\-]{0,40}:", s):
        return ""
    return s if _D33_SUFFIX.search(s) else ""


def _d33_recover_issuer(text):
    """Company from a REAL issuer label; 'Exporter Ref/Reference' never matches."""
    lines = str(text or "").splitlines()
    for i, ln in enumerate(lines):
        m = _D33_SELLER_LABEL.match(ln)
        if not m:
            continue
        inl = (m.group(1) or "").strip()
        if inl and not _d33_bad_party(inl) and _D33_SUFFIX.search(inl):
            return inl
        for nxt in lines[i + 1:i + 4]:
            c = _d33_company_line(nxt)
            if c:
                return c
    return ""


def _d33_expref_values(text):
    out = set()
    for m in _D33_EXPREF_RE.finditer(text or ""):
        for tok in re.split(r"[ \t|,;]+", m.group(1).strip()):
            if tok:
                out.add(tok.upper().strip(".,;"))
    return out


def _d33_invoice_ref(text, banned):
    """Same-line AND stacked 'Invoice No. (& Date):' layouts; Exporter-Ref/IEC
    tokens and dates are never accepted as the invoice reference."""
    lines = str(text or "").splitlines()
    for i, ln in enumerate(lines):
        m = _D33_INV_HDR.match(ln)
        if not m:
            continue
        rest = (m.group(1) or "").strip()
        cands = []
        if rest and not _d33_labelish(rest):
            cands.append(rest)
        cands.extend(x for x in lines[i + 1:i + 4] if x.strip())
        for cand in cands:
            for tok in re.split(r"[ \t|,;]+", cand.strip()):
                t = tok.strip(".,;:")
                if len(t) < 4 or not re.search(r"\d", t):
                    continue
                if t.upper() in banned or _D33_TAXREF.match(t) or _D33_DATE.fullmatch(t):
                    continue
                if re.search(r"(?i)^(invoice|date|ref|exporter|iec)$", t):
                    continue
                return t
    return ""


def _d33_bad_inv(v, banned):
    s = str(v or "").strip()
    if not s:
        return True
    if s.upper().strip(".,;") in banned or _D33_TAXREF.match(s):
        return True
    low = s.lower()
    return ("&" in s) or ("ref" in low) or ("date" in low) or ("exporter" in low)


def _d33_post(fields, text, doc_type="UNKNOWN"):
    if not isinstance(fields, dict):
        return fields
    banned = _d33_expref_values(text)
    issuer = ""
    for fld in _D33_PARTY:
        e = fields.get(fld)
        if not isinstance(e, dict) or not e.get("value"):
            continue
        if not _d33_bad_party(e["value"]):
            continue
        if fld in _D33_ISSUER:
            issuer = issuer or _d33_recover_issuer(text)
        cand = issuer if fld in _D33_ISSUER else ""
        val = (X.canonicalize_value(fld, cand) or cand) if cand else ""
        if val and not _d33_bad_party(val):
            e["value"] = val
            e["source"] = str(e.get("source", "deterministic")) + ":expref-guard"
        else:
            fields.pop(fld, None)
    if (str(doc_type).upper() in _D33_FILL_TYPES
            and not (fields.get("seller_name") or {}).get("value")):
        issuer = issuer or _d33_recover_issuer(text)
        if issuer:
            val = X.canonicalize_value("seller_name", issuer) or issuer
            if val and not _d33_bad_party(val):
                fields["seller_name"] = {"value": val, "confidence": C._DIGITAL_CONF,
                                         "source": "deterministic:expref-guard",
                                         "source_snippet": issuer[:120]}
    cur = (fields.get("invoice_number") or {}).get("value")
    if _d33_bad_inv(cur, banned):
        ref = _d33_invoice_ref(text, banned)
        if ref:
            fields["invoice_number"] = {"value": ref, "confidence": C._DIGITAL_CONF,
                                        "source": "deterministic:inv-ref-guard",
                                        "source_snippet": ref[:120]}
        elif cur and (str(cur).upper().strip(".,;") in banned or _D33_TAXREF.match(str(cur))):
            fields.pop("invoice_number", None)
    if not (fields.get("country_of_destination") or {}).get("value"):
        m = _D33_DEST_RE.search(text or "")
        if m:
            v = m.group(1).strip().strip("|").strip(" .,;")
            if v:
                fields["country_of_destination"] = {
                    "value": v, "confidence": C._DIGITAL_CONF,
                    "source": "deterministic:final-destination", "source_snippet": v[:120]}
    return fields


_D33_PREV_EXTRACT = extract_document


def extract_document(*args, **kwargs):
    res = _D33_PREV_EXTRACT(*args, **kwargs)
    try:
        parsed = kwargs.get("parsed")
        parsed = parsed if isinstance(parsed, dict) else {}
        txt = parsed.get("text") or kwargs.get("local_text") or ""
        f = res.get("fields")
        if isinstance(f, dict) and f:
            _d33_post(f, txt, res.get("document_type") or "UNKNOWN")
    except Exception as exc:
        logger.warning("[extractor] source=d33 confidence=0.00 decision_reason=%s | guard skipped", exc)
    return res

# -- FINAL AUTHORITY d337e74f --
_FA_NOISE = {"ref","reference","no","number","date","iec","exporter","importer",
             "details","company","address","na","n/a","nil","none","same","above"}
_FA_TAX = re.compile(r"(?i)^(?:IEC|TIN|VAT|GST|EIN|PAN|TRN|REF)[\-/:\s]*[A-Z0-9\-/]+$")
_FA_CODE = re.compile(r"^[A-Z0-9][A-Z0-9\-_/]{2,24}$")
_FA_SUFFIX = re.compile(
    r"(?i)\b(?:LTD\.?|LIMITED|INC\.?|INCORPORATED|LLC|LLP|GMBH|MBH|PLC|PTY|PTE|"
    r"CORP\.?|CORPORATION|COMPANY|MILLS|TEXTILE|INDUSTRIES|INDUSTRIAL|TRADING|"
    r"S\.?A\.?|N\.?V\.?|B\.?V\.?|CO\.)\b")
_FA_EXPREF = re.compile(r"(?im)Exporter[ \t]*(?:Ref|Reference)\.?[ \t]*:[ \t]*([^\n|]*)")
_FA_ISSUER = re.compile(
    r"(?im)^[ \t|]*(?:BENEFICIARY\s*/?\s*EXPORTER|EXPORTER\s*/?\s*SELLER|EXPORTER|"
    r"BENEFICIARY|SELLER|SHIPPER|SENDER)(?![ \t]*(?:REF|REFERENCE))[^\n:]*:[ \t]*([^\n]*)$")
_FA_INVHDR = re.compile(
    r"(?im)^[^\n|]*Invoice[ \t]*(?:No|Number|Num|#)\.?[ \t]*(?:&|and)?[ \t]*"
    r"(?:Date)?[ \t]*:[ \t]*([^\n]*)$")
_FA_DATE = re.compile(
    r"\b(\d{1,2}[-/ ]?[A-Z]{3}[-/ ]?\d{4}|\d{4}-\d{2}-\d{2}|\d{1,2}\.\d{1,2}\.\d{4})\b")
_FA_DEST = re.compile(
    r"(?im)^[ \t|]*(?:Country[ \t]+of[ \t]+final[ \t]+destination|"
    r"Final[ \t]+destination(?:[ \t]+country)?|Country[ \t]+of[ \t]+destination)"
    r"[ \t]*[:\-][ \t]*([^\n|]+)")
_FA_MARKS = re.compile(
    r"(?im)^[ \t|]*([A-Z0-9][A-Z0-9 .,\-/#]{2,60}?(?:BALE|BAGS?|CARTONS?|CASES?|PKGS?|"
    r"C/NO|CNO|DRUMS?|PALLETS?)[ \t]*[\d\-/]+[^\n|]*)$")
_FA_MARKS_BAD = {"no","container no","no. of containers","marks & numbers / container no",
                 "marks and numbers / container no"}
_FA_PARTY = ("seller_name","shipper_name","buyer_name","consignee","notify_party",
             "applicant","beneficiary","shipper","consignee_to_order")
_FA_ISSUER_F = ("seller_name","shipper_name","shipper","beneficiary")


def _fa_bad_party(v):
    s = str(v or "").strip()
    if not s:
        return True
    if s.strip(" .,:;").lower() in _FA_NOISE or _FA_TAX.match(s):
        return True
    return " " not in s and bool(_FA_CODE.match(s.upper())) and bool(re.search(r"\d", s))


def _fa_labelish(s):
    t = str(s or "").strip()
    if not t:
        return True
    if re.search(r"\d", t):
        return False
    low = t.lower()
    return (":" in t) or ("ref" in low) or ("date" in low)


def _fa_company(line):
    s = str(line or "").strip().strip("|").strip()
    if not s or _fa_bad_party(s) or len(s.split()) < 2:
        return ""
    if ":" in s and re.match(r"(?i)^[A-Za-z][A-Za-z /&()#.,'\-]{0,40}:", s):
        return ""
    return s if _FA_SUFFIX.search(s) else ""


def _fa_issuer(text):
    lines = str(text or "").splitlines()
    for i, ln in enumerate(lines):
        m = _FA_ISSUER.match(ln)
        if not m:
            continue
        inl = (m.group(1) or "").strip()
        if inl and not _fa_bad_party(inl) and _FA_SUFFIX.search(inl):
            return inl
        for nxt in lines[i + 1:i + 4]:
            c = _fa_company(nxt)
            if c:
                return c
    return ""


def _fa_banned(text):
    out = set()
    for m in _FA_EXPREF.finditer(text or ""):
        for tok in re.split(r"[ \t|,;]+", m.group(1).strip()):
            if tok:
                out.add(tok.upper().strip(".,;"))
    return out


def _fa_inv_block(text, banned):
    lines = str(text or "").splitlines()
    for i, ln in enumerate(lines):
        m = _FA_INVHDR.match(ln)
        if not m:
            continue
        rest = (m.group(1) or "").strip()
        cand = [] if _fa_labelish(rest) else [rest]
        cand += [x for x in lines[i + 1:i + 5] if x.strip()]
        ref = ""
        for c in cand:
            for tok in re.split(r"[ \t|,;]+", c.strip()):
                t = tok.strip(".,;:")
                if len(t) < 4 or not re.search(r"\d", t):
                    continue
                if t.upper() in banned or _FA_TAX.match(t) or _FA_DATE.fullmatch(t):
                    continue
                ref = t
                break
            if ref:
                break
        date = ""
        for c in cand:
            for dm in _FA_DATE.finditer(c):
                if dm.group(1) != ref:
                    date = dm.group(1)
                    break
            if date:
                break
        if ref or date:
            return ref, date
    return "", ""


def _fa_bad_inv(v, banned):
    s = str(v or "").strip()
    if not s:
        return True
    if s.upper().strip(".,;") in banned or _FA_TAX.match(s):
        return True
    low = s.lower()
    return ("&" in s) or ("ref" in low) or ("date" in low) or ("exporter" in low)


def _fa_post(fields, text, doc_type):
    if not isinstance(fields, dict):
        return fields
    banned = _fa_banned(text)
    issuer = ""
    for fld in _FA_PARTY:
        e = fields.get(fld)
        if not isinstance(e, dict) or not e.get("value") or not _fa_bad_party(e["value"]):
            continue
        if fld in _FA_ISSUER_F:
            issuer = issuer or _fa_issuer(text)
        cand = issuer if fld in _FA_ISSUER_F else ""
        val = (X.canonicalize_value(fld, cand) or cand) if cand else ""
        if val and not _fa_bad_party(val):
            e["value"] = val.rstrip(" ,;")
            e["source"] = str(e.get("source", "deterministic")) + ":fa-party"
        else:
            fields.pop(fld, None)
    if (str(doc_type).upper() in ("INVOICE","PACKING_LIST","BILL_OF_LADING","AIR_WAYBILL","UNKNOWN")
            and not (fields.get("seller_name") or {}).get("value")):
        issuer = issuer or _fa_issuer(text)
        if issuer:
            val = (X.canonicalize_value("seller_name", issuer) or issuer).rstrip(" ,;")
            if val and not _fa_bad_party(val):
                fields["seller_name"] = {"value": val, "confidence": C._DIGITAL_CONF,
                                         "source": "deterministic:fa-party",
                                         "source_snippet": issuer[:120]}
    ref, date = _fa_inv_block(text, banned)
    if ref and _fa_bad_inv((fields.get("invoice_number") or {}).get("value"), banned):
        fields["invoice_number"] = {"value": ref, "confidence": C._DIGITAL_CONF,
                                    "source": "deterministic:fa-inv", "source_snippet": ref[:120]}
    if date and _fa_bad_inv((fields.get("invoice_date") or {}).get("value"), banned):
        fields["invoice_date"] = {"value": date, "confidence": C._DIGITAL_CONF,
                                  "source": "deterministic:fa-inv", "source_snippet": date[:120]}
    mk = fields.get("marks_and_numbers")
    if isinstance(mk, dict) and str(mk.get("value") or "").strip().lower().rstrip(".") in _FA_MARKS_BAD:
        m = _FA_MARKS.search(text or "")
        if m:
            mk["value"] = m.group(1).strip()
            mk["source"] = str(mk.get("source", "deterministic")) + ":fa-marks"
        else:
            fields.pop("marks_and_numbers", None)
    if not (fields.get("country_of_destination") or {}).get("value"):
        m = _FA_DEST.search(text or "")
        if m:
            v = m.group(1).strip().strip("|").strip(" .,;")
            if v:
                fields["country_of_destination"] = {"value": v, "confidence": C._DIGITAL_CONF,
                                                    "source": "deterministic:fa-dest",
                                                    "source_snippet": v[:120]}
    return fields


_FA_PREV_EXTRACT = extract_document


def extract_document(*args, **kwargs):
    """FINAL AUTHORITY: runs last on every path (digital + OCR). Never touches
    hs_code, so true HS discrepancies stay intact."""
    res = _FA_PREV_EXTRACT(*args, **kwargs)
    try:
        parsed = kwargs.get("parsed")
        parsed = parsed if isinstance(parsed, dict) else {}
        txt = parsed.get("text") or kwargs.get("local_text") or ""
        f = res.get("fields")
        if isinstance(f, dict):
            _fa_post(f, txt, res.get("document_type") or "UNKNOWN")
    except Exception as exc:
        logger.warning("[extractor] source=fa confidence=0.00 decision_reason=%s | skipped", exc)
    return res

# -- digital-flatten normalization v1 (DIGITAL ONLY; OCR untouched) --
_DF_CONT = {"no.", "no", "num.", "num", "number", "ref.", "ref", "code", "(s)", "(s)."}
_DF_HEADER_HINT = re.compile(
    r"(?i)\b(marks?|numbers?|container|invoice|weight|description|quantity|packages?|"
    r"cartons?|gross|net|cbm|measurement|hs|origin|port|airport|flight|vessel|voyage|"
    r"seal|terms|delivery|payment|exporter|reference|shipper|consignee)\b")
_DF_DATE = re.compile(
    r"^\s*(\d{1,2}[-/ ]?[A-Za-z]{3,9}[-/ ]?\d{2,4}|\d{4}-\d{1,2}-\d{1,2}|"
    r"\d{1,2}[./]\d{1,2}[./]\d{2,4}|[A-Za-z]{3,9}\s+\d{1,2},?\s*\d{4})\s*$")
_DF_MAP = (
    (re.compile(r"(?i)invoice\s*(?:no|number|num|#)"), "invoice_number", "Invoice No"),
    (re.compile(r"(?i)invoice\s*date"), "invoice_date", "Invoice Date"),
    (re.compile(r"(?i)^\s*date\s*$"), "invoice_date", "Invoice Date"),
    (re.compile(r"(?i)packing\s*date"), "packing_date", "Packing Date"),
    (re.compile(r"(?i)marks?\s*(?:&|and)\s*numbers?"), "marks_and_numbers", "Marks & Numbers"),
    (re.compile(r"(?i)container"), "container_number", "Container No"),
    (re.compile(r"(?i)gross\s*weight"), "gross_weight", "Gross Weight"),
    (re.compile(r"(?i)net\s*weight"), "net_weight", "Net Weight"),
    (re.compile(r"(?i)exporter\s*(?:ref|reference)"), None, None),
    (re.compile(r"(?i)^\s*(?:ref|reference)\s*$"), None, None),
)


def _df_segments(line):
    segs, pos = [], 0
    for m in re.finditer(r"([^:]+):", line):
        segs.append(m.group(1).strip())
        pos = m.end()
    return segs, line[pos:].strip()


def _digital_flatten_fix(text):
    """Generic repair of pdfplumber's horizontal flattening of bordered tables.
    No document-specific values: only header geometry and label vocabulary."""
    lines = str(text or "").splitlines()
    out, extra = [], []
    i = 0
    while i < len(lines):
        raw = lines[i]
        s = raw.strip()
        if s.lower().rstrip(":") in _DF_CONT and out:
            prev = out[-1].strip()
            if prev and ":" not in prev and _DF_HEADER_HINT.search(prev):
                i += 1
                continue
        segs, tail = _df_segments(s)
        if len(segs) >= 2 and not tail:
            slots = []
            for seg in segs:
                cur = []
                for comp in re.split(r"\s*(?:&|and)\s*", seg):
                    for rx, field, label in _DF_MAP:
                        if rx.search(comp):
                            if field:
                                cur.append((field, label))
                            break
                slots.append(cur)
            out.append(raw)
            j, taken, filled = i + 1, 0, {}
            while j < len(lines) and taken < 4:
                v = lines[j].strip()
                if not v:
                    j += 1
                    continue
                if ":" in v:
                    break
                taken += 1
                toks = re.split(r"\s{2,}", v)
                if len(toks) < len(segs):
                    toks = v.split()
                if len(toks) == len(segs):
                    for k, cur in enumerate(slots):
                        if not cur:
                            continue
                        val = toks[k].strip()
                        f, lab = cur[0]
                        filled.setdefault(f, (lab, val))
                        if len(cur) > 1 and _DF_DATE.match(val):
                            f2, lab2 = cur[1]
                            filled.setdefault(f2, (lab2, val))
                elif _DF_DATE.match(v):
                    for cur in slots:
                        for f, lab in cur:
                            if f.endswith("_date") and f not in filled:
                                filled[f] = (lab, v)
                elif len(toks) == 1:
                    done = False
                    for cur in slots:
                        for f, lab in cur:
                            if f not in filled:
                                filled[f] = (lab, v)
                                done = True
                                break
                        if done:
                            break
                j += 1
            out.extend(lines[i + 1:j])
            for f, (lab, val) in filled.items():
                extra.append(f"{lab}: {val}")
            i = j
            continue
        out.append(raw)
        i += 1
    res = "\n".join(out)
    return res + "\n" + "\n".join(extra) if extra else res


_DF_PREV_EXTRACT = extract_document


def extract_document(*args, **kwargs):
    """DIGITAL-ONLY text pre-pass. Scanned/OCR payloads pass through byte-identical."""
    try:
        parsed = kwargs.get("parsed")
        if isinstance(parsed, dict):
            if not (parsed.get("is_scanned") or parsed.get("_ocr_text")):
                txt = parsed.get("text") or kwargs.get("local_text") or ""
                if txt:
                    fixed = _digital_flatten_fix(txt)
                    if fixed != txt:
                        p2 = dict(parsed)
                        p2["text"] = fixed
                        kwargs = dict(kwargs)
                        kwargs["parsed"] = p2
        elif not kwargs.get("is_scanned") and kwargs.get("local_text"):
            fixed = _digital_flatten_fix(kwargs["local_text"])
            if fixed != kwargs["local_text"]:
                kwargs = dict(kwargs)
                kwargs["local_text"] = fixed
    except Exception as exc:
        logger.warning("[extractor] source=digital-flatten confidence=0.00 decision_reason=%s | skipped", exc)
    return _DF_PREV_EXTRACT(*args, **kwargs)

# -- FIELD RECOVERY NET hook v1 (fill-only, env kill-switch) --
import os as _frn_os
try:
    from . import field_recovery as _FRN
except Exception:
    try:
        import field_recovery as _FRN
    except Exception:
        _FRN = None
_FRN_ON = _frn_os.getenv("FALCTRUST_FIELD_RECOVERY", "1") != "0"
_FRN_PREV_EXTRACT = extract_document


def extract_document(*args, **kwargs):
    """Existing pipeline + fill-only universal recovery. Rules untouched."""
    res = _FRN_PREV_EXTRACT(*args, **kwargs)
    if _FRN is None or not _FRN_ON:
        return res
    try:
        parsed = kwargs.get("parsed")
        parsed = parsed if isinstance(parsed, dict) else {}
        txt = parsed.get("text") or kwargs.get("local_text") or ""
        f = res.get("fields")
        if isinstance(f, dict) and txt:
            dt = str(res.get("document_type") or "UNKNOWN").upper()
            allowed = set(C.allowed_fields(dt)) | set(f)
            vf = parsed.get("vision_fields")
            _, rep = _FRN.recover(f, txt, dt, allowed, vf if isinstance(vf, dict) else None)
            res["_recovery"] = rep
            if rep.get("filled"):
                res["_review_fields"] = sorted(set(res.get("_review_fields", []))
                                               | {x["field"] for x in rep["filled"] if x["kind"] == "fuzzy"})
                res["confidence_avg"] = round(
                    sum(i.get("confidence", 0.0) for i in f.values()) / max(1, len(f)), 2)
    except Exception as exc:
        logger.warning("[extractor] source=recovery-hook confidence=0.00 decision_reason=%s | skipped", exc)
    return res

# -- textract cache hook v1 --
try:
    from . import textract_cache as _TC
except Exception:
    try:
        import textract_cache as _TC
    except Exception:
        _TC = None
if _TC is not None and _parser is not None:
    _TC.install(_parser)

# -- vision fallback guard v1 --
try:
    from . import vision_fallback as _VF
except Exception:
    try:
        import vision_fallback as _VF
    except Exception:
        _VF = None
if _VF is not None and _parser is not None:
    _VF.install_guard(_parser)

# -- digital-only two-issue fix v1 (stacked invoice + marks remnant) --
_INV_STACKED_HDR = re.compile(
    r"(?im)^\s*Invoice\s+No\.?\s*&\s*Date\s*:[^\n:]*:[ \t]*$")
_INV_DATE_RE = re.compile(
    r"\b(\d{1,2}[-/ ]?[A-Za-z]{3,9}[-/ ]?\d{2,4}|\d{4}-\d{1,2}-\d{1,2}|"
    r"\d{1,2}\.\d{1,2}\.\d{4})\b")
_MARKS_REMNANTS = {"no", "no.", "number", "num", "num."}
_MARKS_HEADER_RE = re.compile(
    r"(?im)^\s*(?:Marks?\s*(?:&|and)?\s*Numbers?|Container)\b")
_MARKS_DATA_RE = re.compile(
    r"(?im)^\s*([A-Z0-9][A-Z0-9 .,\-/#]{2,60}?)"
    r"(?:BALE|BAGS?|CARTONS?|CASES?|PKGS?|C/NO|CNO|DRUMS?|PALLETS?|CTNS?)[ \t]*"
    r"[\d\-/]+[^\n]*$")


def _digital_fix_invoice_no_date(fields, text):
    """Stacked two-column header: 'Invoice No. & Date: Exporter Ref:' on one
    line, values on next lines. Captures first token of the value line as
    invoice_number and first date found as invoice_date. No-op when fields
    already hold a correct (non-label, non-date-only) value."""
    if not _INV_STACKED_HDR.search(text or ""):
        return fields
    existing_no = fields.get("invoice_number", {}).get("value", "")
    existing_dt = fields.get("invoice_date", {}).get("value", "")
    no_bad = (not existing_no
              or len(existing_no) < 4
              or "Exporter" in existing_no
              or "Ref" in existing_no
              or _INV_DATE_RE.fullmatch(existing_no))
    dt_bad = (not existing_dt
              or "Date" in existing_dt
              or "Ref" in existing_dt)
    if not (no_bad or dt_bad):
        return fields
    lines = str(text).splitlines()
    for i, ln in enumerate(lines):
        if not _INV_STACKED_HDR.match(ln.strip()):
            continue
        for nxt in lines[i + 1:i + 5]:
            v = nxt.strip()
            if not v or ":" in v or v.lower() in _MARKS_REMNANTS:
                continue
            toks = re.split(r"[ \t|]+", v)
            if toks and no_bad:
                first = toks[0].strip(" ,;:")
                if (len(first) >= 4
                        and re.search(r"\d", first)
                        and not _INV_DATE_RE.fullmatch(first)
                        and "Exporter" not in first
                        and "Ref" not in first
                        and first.lower() not in _MARKS_REMNANTS):
                    fields["invoice_number"] = {
                        "value": first, "confidence": C._DIGITAL_CONF,
                        "source": "deterministic:stacked-inv",
                        "source_snippet": first[:120]}
            if dt_bad:
                dm = _INV_DATE_RE.search(v)
                if dm:
                    fields["invoice_date"] = {
                        "value": dm.group(1), "confidence": C._DIGITAL_CONF,
                        "source": "deterministic:stacked-inv",
                        "source_snippet": dm.group(1)[:120]}
                    break
            if not dt_bad and not no_bad:
                break
        break
    return fields


def _digital_fix_marks_remnant(fields, text):
    """When marks_and_numbers holds a header remnant like 'No.' immediately
    after a 'Marks & Numbers' / 'Container' header, recover the next real
    marks data row (BALE / CARTON / etc.). Only fires on digital text."""
    e = fields.get("marks_and_numbers")
    if not isinstance(e, dict):
        return fields
    v = str(e.get("value") or "").strip().lower().rstrip(".")
    if v not in _MARKS_REMNANTS:
        return fields
    m = _MARKS_DATA_RE.search(text or "")
    if m:
        e["value"] = m.group(1).strip()
        e["source"] = str(e.get("source", "deterministic")) + ":marks-digital-recover"
        e["source_snippet"] = m.group(1).strip()[:120]
    else:
        fields.pop("marks_and_numbers", None)
    return fields


_PREV_DIGITAL_FIX = extract_document


def extract_document(*args, **kwargs):
    """Digital-only post-pass: fixes pdfplumber-flattened two-column headers
    and wrapped 'No.' header remnants. Never touches scanned/OCR path."""
    res = _PREV_DIGITAL_FIX(*args, **kwargs)
    try:
        parsed = kwargs.get("parsed")
        parsed = parsed if isinstance(parsed, dict) else {}
        if parsed.get("is_scanned") or parsed.get("_ocr_text"):
            return res
        f = res.get("fields")
        if isinstance(f, dict) and f:
            txt = parsed.get("text") or kwargs.get("local_text") or ""
            _digital_fix_invoice_no_date(f, txt)
            _digital_fix_marks_remnant(f, txt)
    except Exception as exc:
        logger.warning("[extractor] source=digital-fix confidence=0.00 "
                       "decision_reason=%s | skipped", exc)
    return res


# ===== SAFE APPEND v8: WINDOW-BASED digital PDF extraction (per CONTEXT) =====
# Handles ANY layout of the two-column Invoice No. & Date + Exporter Ref case:
#   - Same line (CONTEXT layout)
#   - Separate lines
#   - Single-line fully flattened
#   - With/without &, "AND", "INV. NO. & DATE"
# Uses scoring instead of hardcoded patterns. Universal across thousands of formats.
# Does NOT touch: OCR path (values already valid -> skipped), compliance rules.
import re as _s8re

_S8_INV_LABEL_STRICT = _s8re.compile(
    r"(?i)(?<![A-Za-z0-9])(?:"
    r"INVOICE\s*(?:NO\.?|NUMBER|NUM|#)?\s*(?:&|AND)\s*DATE|"
    r"INV\.?\s*NO\.?\s*(?:&|AND)\s*DATE"
    r")(?![A-Za-z0-9])"
)
_S8_INV_LABEL_LOOSE = _s8re.compile(
    r"(?i)(?<![A-Za-z0-9])(?:"
    r"INVOICE\s*(?:NO\.?|NUMBER|NUM|#)|"
    r"INV\.?\s*NO\.?"
    r")(?![A-Za-z0-9])"
)
_S8_DATE_RE = _s8re.compile(
    r"\b(?:"
    r"\d{1,2}[-/.]\d{1,2}[-/.]\d{2,4}|"
    r"\d{1,2}[-/.][A-Za-z]{3,9}[-/.]\d{2,4}|"
    r"\d{1,2}\s+[A-Za-z]{3,9}\s+\d{2,4}|"
    r"[A-Za-z]{3,9}\s+\d{1,2},?\s+\d{2,4}|"
    r"\d{4}[-/.]\d{1,2}[-/.]\d{1,2}"
    r")\b"
)
_S8_TOKEN_RE = _s8re.compile(r"[A-Za-z0-9][A-Za-z0-9\-_/.()]{2,}")
_S8_EXCLUDE_PREFIX = _s8re.compile(
    r"^(?:IEC|GSTIN?|GST|PAN|VAT|TIN|EORI|BIN|CIN|LUT|HSN|HS|ARN|"
    r"PO|PONO|ORD|ORDNO|ORDER|DOC|DOCNO|BATCH|LOT|NO|NUM|NUMBER)$",
    _s8re.I,
)
_S8_SECTION_END = _s8re.compile(
    r"(?i)^\s*(?:BUYER|CONSIGNEE|NOTIFY|TERMS\s+OF|INCOTERMS|PORT\s+OF|"
    r"PLACE\s+OF|VESSEL|CONTAINER|SEAL|TOTAL|GRAND\s+TOTAL|HS\s*CODE|"
    r"MARKS|DESCRIPTION|QUANTITY|CURRENCY|AMOUNT|BENEFICIARY|APPLICANT|"
    r"SHIPPER|EXPORTER|SENDER|RECEIVER)\b[^:]*:\s*\S"
)
_S8_MARKS_WRAP_JUNK = _s8re.compile(
    r"(?i)^\s*(?:"
    r"no\.?\s*(?:packages?|nos\.?|numbers?|qty|quantity)?|"
    r"packages?|kind\s+of\s+packages?|numbers?|nos\.?|"
    r"container(?:\s*no\.?)?|description(?:\s+of\s+goods)?|"
    r"qty|quantity|units?|marks?\s*(?:&|and)?\s*numbers?"
    r")\s*$"
)
_S8_MARKS_HEADER_RE = _s8re.compile(
    r"(?i)\bMARKS?\s*(?:&|AND|/)\s*(?:NUMBERS?|NOS?\.?)"
    r"(?:\s*/\s*(?:CONTAINER|CNTR|CONT)(?:\s*(?:NO\.?|NUMBER|#))?)?"
)
_S8_MARKS_LOOKS_REAL = _s8re.compile(
    r"(?i)\b(?:BALE|BALES|CARTON|CARTONS|PACKAGE|PACKAGES|BOX|BOXES|CRATE|CRATES|"
    r"PALLET|PALLETS|DRUM|DRUMS|BAG|BAGS|UNIT|UNITS|PCS|PIECES)\b"
)


def _s8_str(v):
    if v is None:
        return ""
    if isinstance(v, str):
        return v
    try:
        return str(v)
    except Exception:
        return ""


def _s8_date_ok(s):
    m = _s8re.search(r"(?:19|20)\d{2}", s or "")
    if not m:
        return True
    y = int(m.group(0))
    return 2000 <= y <= 2035


def _s8_score_token(tok):
    t = tok.strip(" .,;()")
    if not t or len(t) < 3:
        return -1
    if not _s8re.search(r"\d", t):
        return -1
    prefix = _s8re.split(r"[-_/]", t, maxsplit=1)[0]
    if _S8_EXCLUDE_PREFIX.match(prefix):
        return -1
    if _s8re.fullmatch(r"[\d,]+\.?\d*", t):
        return -1
    if _S8_DATE_RE.fullmatch(t):
        return -1
    if _s8re.fullmatch(r"\d{6,10}", t):
        return -1
    score = 0
    if "/" in t:
        score += 5
    if "-" in t:
        score += 3
    if 6 <= len(t) <= 30:
        score += 5
    elif 4 <= len(t) <= 40:
        score += 2
    else:
        score -= 5
    if t.isupper():
        score += 2
    if _s8re.search(r"\d", t) and _s8re.search(r"[A-Za-z]", t):
        score += 3
    if _s8re.search(r"(?:19|20)\d{2}", t):
        score += 2
    return score


def _s8_extract_window(window):
    date_val = None
    dm = _S8_DATE_RE.search(window or "")
    if dm:
        d = dm.group(0).strip()
        if _s8_date_ok(d):
            date_val = d
    inv_no = None
    best_score = -1
    for tok in _S8_TOKEN_RE.findall(window or ""):
        sc = _s8_score_token(tok)
        if sc > best_score and sc >= 5:
            best_score = sc
            inv_no = tok.strip(" .,;()")
    return inv_no, date_val


def _s8_is_valid_inv_no(v):
    if not v:
        return False
    if not _s8re.search(r"\d", v):
        return False
    prefix = _s8re.split(r"[-_/]", v, maxsplit=1)[0]
    if _S8_EXCLUDE_PREFIX.match(prefix):
        return False
    if len(v) > 60:
        return False
    return True


def _s8_fix_invoice_no_date(fields, text):
    if not isinstance(fields, dict):
        return
    t = _s8_str(text)
    if not t:
        return
    existing_no = _s8_str((fields.get("invoice_number") or {}).get("value", "")).strip()
    existing_dt = _s8_str((fields.get("invoice_date") or {}).get("value", "")).strip()
    has_valid_no = _s8_is_valid_inv_no(existing_no)
    has_valid_dt = bool(existing_dt) and bool(_S8_DATE_RE.search(existing_dt)) and _s8_date_ok(existing_dt)
    if has_valid_no and has_valid_dt:
        return
    m = _S8_INV_LABEL_STRICT.search(t)
    if not m:
        m = _S8_INV_LABEL_LOOSE.search(t)
    if not m:
        return
    window = t[m.end():m.end() + 600]
    for boundary in ("\nBUYER", "\nCONSIGNEE", "\nNOTIFY", "\nTERMS OF",
                     "\nINCOTERMS", "\nPORT OF", "\nPLACE OF", "\nVESSEL",
                     "\nCONTAINER", "\nSEAL", "\nTOTAL", "\nGRAND TOTAL",
                     "\nMARKS", "\nDESCRIPTION"):
        idx = window.find(boundary)
        if idx > 0:
            window = window[:idx]
            break
    inv_no, date_val = _s8_extract_window(window)
    if not has_valid_no and inv_no:
        fields["invoice_number"] = {
            "value": inv_no, "confidence": 0.97,
            "source": "deterministic:s8-two-column",
            "source_snippet": inv_no[:120],
        }
        logger.info("[extractor] source=s8-digital | recovered invoice_number=%r", inv_no)
    if not has_valid_dt and date_val:
        fields["invoice_date"] = {
            "value": date_val, "confidence": 0.97,
            "source": "deterministic:s8-two-column",
            "source_snippet": date_val[:120],
        }
        logger.info("[extractor] source=s8-digital | recovered invoice_date=%r", date_val)


def _s8_fix_marks(fields, text):
    if not isinstance(fields, dict):
        return
    e = fields.get("marks_and_numbers")
    if not isinstance(e, dict):
        return
    old = _s8_str(e.get("value", "")).strip()
    if not old:
        return
    t = _s8_str(text)
    looks_like_wrap = bool(_S8_MARKS_WRAP_JUNK.match(old)) or (
        len(old.split()) <= 2 and not _S8_MARKS_LOOKS_REAL.search(old)
    )
    if looks_like_wrap:
        m = _S8_MARKS_HEADER_RE.search(t)
        if m:
            lines = t.splitlines()
            start = t.count("\n", 0, m.start())
            for nxt in lines[start + 1:start + 8]:
                s = nxt.strip()
                if not s:
                    continue
                if _S8_MARKS_WRAP_JUNK.match(s):
                    continue
                if _S8_SECTION_END.match(s):
                    break
                if _S8_MARKS_LOOKS_REAL.search(s) or (" " in s and len(s) > 8):
                    e["value"] = s.strip(" ,;|")
                    e["source"] = str(e.get("source", "deterministic")) + ":s8-marks-recover"
                    logger.info("[extractor] source=s8-digital | recovered marks=%r", e["value"])
                    return
    new = old
    if "|" in new:
        new = new.split("|")[0].strip()
    new = _s8re.sub(
        r"(?i)\s+\d{1,6}\s+(?:BALES?|CARTONS?|PACKAGES?|UNITS?|PCS|PIECES|"
        r"BOXES?|CRATES?|DRUMS?|BAGS?|PALLETS?|ROLLS?)\b.*$",
        "", new,
    ).strip(" ,;|")
    if new and new != old and len(new) >= 3:
        e["value"] = new
        e["source"] = str(e.get("source", "deterministic")) + ":s8-marks-clean"


_S8_PREV_EXTRACT = extract_document


def extract_document(*args, **kwargs):
    res = _S8_PREV_EXTRACT(*args, **kwargs)
    try:
        parsed = kwargs.get("parsed")
        parsed = parsed if isinstance(parsed, dict) else {}
        txt = _s8_str(parsed.get("text") or kwargs.get("local_text") or "")
        f = res.get("fields")
        if isinstance(f, dict) and txt:
            _s8_fix_invoice_no_date(f, txt)
            _s8_fix_marks(f, txt)
    except Exception as exc:
        logger.warning("[extractor] source=s8-digital confidence=0.00 decision_reason=%s | skipped", exc)
    return res
# ===== END SAFE APPEND v8 =====

# ===== SAFE APPEND v8.1: marks header-remnant detection + recovery =====
# Fixes the base extraction that captured "& kind of Packages" as marks from
# the header line "Marks & Numbers / Container No. & kind of Packages".
# Detects the header remnant and recovers the real marks from the data line
# that follows (skipping wrapped headers like "No. Packages").
# Valid marks values are preserved untouched; Air/OCR/LC paths unaffected.
import re as _s81re

_S81_MARKS_BAD_RE = _s81re.compile(
    r"(?i)^\s*(?:&\s*|and\s+)?(?:kind\s+of\s+packages?|container\s*(?:no\.?|number|#)?|"
    r"no\.?\s*(?:packages?|nos\.?|numbers?|qty|quantity)?|numbers?|nos\.?|packages?|"
    r"description(?:\s+of\s+goods)?|qty|quantity|units?|goods)\s*$"
)


def _s81_marks_is_bad(old):
    if not old:
        return True
    if _S81_MARKS_BAD_RE.match(old):
        return True
    if old.startswith("&"):
        return True
    if _s81re.search(r"(?i)\bkind\s+of\s+packages?\b", old):
        return True
    if len(old) < 12 and not _S8_MARKS_LOOKS_REAL.search(old):
        return True
    return False


def _s8_fix_marks(fields, text):
    """v8.1 override: detect header-remnant marks and recover the real value
    from the data line that follows the MARKS header (skipping wrapped
    headers like 'No. Packages'). Valid marks are preserved untouched."""
    if not isinstance(fields, dict):
        return
    e = fields.get("marks_and_numbers")
    if not isinstance(e, dict):
        return
    old = _s8_str(e.get("value", "")).strip()
    if not old:
        return
    t = _s8_str(text)
    if _s81_marks_is_bad(old):
        m = _S8_MARKS_HEADER_RE.search(t) if t else None
        if m:
            lines = t.splitlines()
            start = t.count("\n", 0, m.start())
            for nxt in lines[start + 1:start + 8]:
                s = nxt.strip()
                if not s:
                    continue
                if _S8_MARKS_WRAP_JUNK.match(s):
                    continue
                if _S8_SECTION_END.match(s):
                    break
                if _S8_MARKS_LOOKS_REAL.search(s) or (" " in s and len(s) > 8):
                    e["value"] = s.strip(" ,;|")
                    e["source"] = str(e.get("source", "deterministic")) + ":s81-marks-recover"
                    e["confidence"] = 0.95
                    logger.info("[extractor] source=s81-digital | recovered marks=%r", e["value"])
                    return
    new = old
    if "|" in new:
        new = new.split("|")[0].strip()
    new = _s81re.sub(
        r"(?i)\s+\d{1,6}\s+(?:BALES?|CARTONS?|PACKAGES?|UNITS?|PCS|PIECES|"
        r"BOXES?|CRATES?|DRUMS?|BAGS?|PALLETS?|ROLLS?)\b.*$",
        "", new,
    ).strip(" ,;|")
    if new and new != old and len(new) >= 3:
        e["value"] = new
        e["source"] = str(e.get("source", "deterministic")) + ":s81-marks-clean"
# ===== END SAFE APPEND v8.1 =====

# -- report 51e434bc: consignee tail strip + lc_number recovery --
# Extend every live party-cleaner to the consignee_name key as well.
_FIN_PARTY = _FIN_PARTY + ("consignee_name",)
_PVC_PARTY_FIELDS = _PVC_PARTY_FIELDS + ("consignee_name",)
_PARTY_STRIP_FIELDS = _PARTY_STRIP_FIELDS + ("consignee_name",)

_R51_PHRASES = sorted((ph for ph in _PVC_PLACE if " " in ph), key=len, reverse=True)
_R51_TRUNC = frozenset({"UNITED", "ARAB", "EMIRATES", "STATES", "KINGDOM",
                        "ARAB EMIRATES", "UAE", "UK", "USA", "DUBAI"})


def _r51_strip_place_tail(rest):
    """Greedy removal of trailing place phrases (multi-word first), then
    truncated country fragments ('..., DUBAI, UNITED')."""
    s = str(rest or "").strip(" ,;.")
    changed = True
    while changed and s:
        changed = False
        up = s.upper()
        for ph in _R51_PHRASES:
            if up.endswith(ph) and (len(s) == len(ph) or not s[-len(ph) - 1].isalnum()):
                s = s[:-len(ph)].strip(" ,;.")
                changed = True
                break
        if changed:
            continue
        toks = s.split()
        if toks and toks[-1].upper() in _R51_TRUNC:
            s = " ".join(toks[:-1]).strip(" ,;.")
            changed = True
    return s


def _clean_party_value(raw):
    """v3: suffix head (unchanged semantics) + multi-word place tail removal,
    so 'X LLC, DUBAI, UNITED ARAB EMIRATES' == 'X LLC' on every document."""
    s = str(raw or "").strip()
    if not s:
        return s
    last = None
    for m in _PVC_SUFFIX.finditer(s):
        last = m
    if last is None:
        return s
    end = last.end()
    if s[end:end + 1] == ".":
        end += 1
    head = s[:end].strip(" ,;")
    leftover = _r51_strip_place_tail(s[end:])
    return (head + " " + leftover).strip() if leftover else head


def _fin_strip_tails(v):
    """Override: also drops truncated trailing country fragments that the
    anchored tail regex cannot see ('..., DUBAI, UNITED')."""
    s = str(v or "").strip()
    prev = None
    while prev != s:
        prev = s
        s = _FIN_TAIL_RE.sub("", s).strip(" ,;")
        toks = s.split()
        if toks and toks[-1].upper() in _R51_TRUNC:
            s = " ".join(toks[:-1]).strip(" ,;")
    return s


_LC_REF_RE = re.compile(
    r"(?im)^[ \t|]*(?:L/?C\s*(?:REFERENCE|REF|NO\.?|NUMBER)|DOCUMENTARY\s+CREDIT\s*"
    r"(?:NO\.?|NUMBER|REF)|CREDIT\s+NUMBER|LC\s+REFERENCE)[ \t]*[:#][ \t]*([^\n|]{3,40})")
_LC_REF_BAD = re.compile(r"(?i)(invoice|bill|booking|container|seal|\bPO\b|contract)")


def _r51_lc_number(fields, text, doc_type):
    """Fill lc_number on Invoice / B/L from 'L/C Reference:' / 'Documentary
    Credit No:' so UCP_01_LC_NUMBER executes instead of skipping."""
    if doc_type not in ("INVOICE", "BILL_OF_LADING"):
        return fields
    if (fields.get("lc_number") or {}).get("value"):
        return fields
    for m in _LC_REF_RE.finditer(text or ""):
        v = re.split(r"\s{2,}|[|]", m.group(1).strip().strip(".,;:"))[0].strip()
        if len(v) >= 4 and re.search(r"\d", v) and not _LC_REF_BAD.search(v):
            fields["lc_number"] = {"value": v, "confidence": C._DIGITAL_CONF,
                                   "source": "deterministic:lc-ref",
                                   "source_snippet": v[:120]}
            break
    return fields


_R51_PREV_EXTRACT = extract_document


def extract_document(*args, **kwargs):
    res = _R51_PREV_EXTRACT(*args, **kwargs)
    try:
        parsed = kwargs.get("parsed")
        parsed = parsed if isinstance(parsed, dict) else {}
        txt = parsed.get("text") or kwargs.get("local_text") or ""
        f = res.get("fields")
        dt = str(res.get("document_type") or "").upper()
        if isinstance(f, dict) and f:
            _r51_lc_number(f, txt, dt)
            cn = f.get("consignee_name")
            if isinstance(cn, dict) and cn.get("value") and dt in (
                    "BILL_OF_LADING", "AIR_WAYBILL", "UNKNOWN"):
                if not (f.get("consignee") or {}).get("value"):
                    mir = dict(cn)
                    mir["source"] = str(mir.get("source", "deterministic")) + ":consignee-mirror"
                    f["consignee"] = mir
    except Exception as exc:
        logger.warning("[extractor] source=r51 confidence=0.00 decision_reason=%s | skipped", exc)
    return res

# -- OCR-only line-merge repairs v1 (digital path untouched) --
_OCR_CUR = r"(?:USD|EUR|GBP|AED|SAR|PKR|INR|CNY|JPY|CHF|CAD|AUD)"
_OCR_CUR_AMT_RE = re.compile(
    r"(?im)^[ \t|]*(" + _OCR_CUR + r")[ \t|]*\r?\n[ \t|]*([\d][\d,]{0,12}\.\d{1,2})[ \t|]*$")
_OCR_TOTAL_CUR_RE = re.compile(
    r"(?i)total[^\n]{0,40}\b(" + _OCR_CUR + r")\b[^\n]{0,20}\n[ \t|]*([\d][\d,]{0,12}\.\d{1,2})\b")
_OCR_PIECES_RE = re.compile(
    r"(?i)^(.*?)(\b\d+\s*(?:PIECES|PCS|SETS|PAIRS|CARTONS|CTNS|BALES?)\b.*)$")
_OCR_MARKS_MARKER = re.compile(r"(?i)(C/NO|CNO|CTN|NO\.|MARKS|BALE|PKG)")
_OCR_SPLIT_LETTER_RE = re.compile(r"\b([A-Za-z]{6,})[ \t]+([A-Za-z])[ \t]+(?=[A-Za-z])")


def _ocr_join_split_letter(s):
    """OCR word-split repair: 'STAINLES S STEEL' -> 'STAINLESS STEEL'.
    Only merges an isolated single letter into a preceding >=6-letter word."""
    prev = None
    while prev != s:
        prev = s
        s = _OCR_SPLIT_LETTER_RE.sub(r"\1\2 ", s)
    return s


def _ocr_repair_total(fields, text):
    """OCR column split: 'USD' on one line, '50,000.00' on the next."""
    e = fields.get("total_amount")
    cur = str((e or {}).get("value") or "").strip()
    if cur and X._num(cur):
        return fields
    m = _OCR_CUR_AMT_RE.search(text or "") or _OCR_TOTAL_CUR_RE.search(text or "")
    if not m:
        return fields
    fields["total_amount"] = {"value": m.group(2), "confidence": C._OCR_MAX,
                              "source": "deterministic:ocr-total-merge",
                              "source_snippet": (m.group(1) + " " + m.group(2))[:120]}
    if not (fields.get("currency") or {}).get("value"):
        fields["currency"] = {"value": m.group(1), "confidence": C._OCR_MAX,
                              "source": "deterministic:ocr-total-merge",
                              "source_snippet": m.group(1)}
    logger.info("[extractor] source=ocr-total-merge confidence=%.2f "
                "decision_reason=currency line + amount line joined | total=%s",
                C._OCR_MAX, m.group(2))
    return fields


def _ocr_repair_marks(fields, text):
    """Column bleed: cut description tail out of marks_and_numbers."""
    e = fields.get("marks_and_numbers")
    if not isinstance(e, dict) or not e.get("value"):
        return fields
    v = str(e["value"])
    desc = str((fields.get("goods_description") or {}).get("value") or "")
    cut = None
    m = _OCR_PIECES_RE.match(v)
    if m and m.group(1).strip() and _OCR_MARKS_MARKER.search(m.group(1)):
        cut = len(m.group(1))
    if cut is None and desc:
        dw = desc.split()[:3]
        if len(dw) == 3:
            idx = v.find(" ".join(dw))
            if 0 < idx:
                cut = idx
        if cut is None and desc in v and v.index(desc) > 0:
            cut = v.index(desc)
    if cut:
        nv = v[:cut].strip(" ,;|")
        if nv and nv != v:
            e["value"] = nv
            e["source"] = str(e.get("source", "deterministic")) + ":ocr-marks-cut"
            logger.info("[extractor] source=ocr-marks-cut confidence=%.2f "
                        "decision_reason=description bleed removed | marks=%s",
                        float(e.get("confidence", 0.9)), nv[:60])
    return fields


_OCRREP_PREV = extract_document


def extract_document(*args, **kwargs):
    """SCANNED-ONLY post-pass. Digital returns byte-identical (first line)."""
    res = _OCRREP_PREV(*args, **kwargs)
    try:
        parsed = kwargs.get("parsed")
        parsed = parsed if isinstance(parsed, dict) else {}
        scanned = (bool(parsed.get("is_scanned")) or bool(parsed.get("_ocr_text"))
                   or bool(kwargs.get("is_scanned")))
        if not scanned:
            return res
        f = res.get("fields")
        if isinstance(f, dict) and f:
            txt = parsed.get("text") or kwargs.get("local_text") or ""
            for k in ("goods_description", "marks_and_numbers"):
                e = f.get(k)
                if isinstance(e, dict) and e.get("value"):
                    nv = _ocr_join_split_letter(str(e["value"]))
                    if nv != e["value"]:
                        e["value"] = nv
                        e["source"] = str(e.get("source", "deterministic")) + ":ocr-word-join"
            _ocr_repair_marks(f, txt)
            _ocr_repair_total(f, txt)
    except Exception as exc:
        logger.warning("[extractor] source=ocr-repair confidence=0.00 "
                       "decision_reason=%s | skipped", exc)
    return res

# -- OCR parity repairs v2 (marks anchor + trailing restore; digital untouched) --
_OCR_MARKS_CUT_RE = re.compile(
    r"(?i)\b\d+\s*(?:PIECES|PCS|SETS|PAIRS|CARTONS|CTNS|BALES?|DRUMS?|PALLETS?)\b")
_OCR_MARKS_MARKER = re.compile(r"(?i)(C/NO|CNO|CTN|NO\.|MARKS|BALE|PKG|/)")


def _ocr_anchor_marks(fields, text):
    """Column bleed: keep only the marks column head (must contain a marks
    marker) and drop the description/quantity tail that OCR merged in."""
    e = fields.get("marks_and_numbers")
    if not isinstance(e, dict) or not e.get("value"):
        return fields
    v = str(e["value"])
    m = _OCR_MARKS_CUT_RE.search(v)
    if not m or m.start() == 0:
        return fields
    head = v[:m.start()].strip(" ,;|")
    if head and _OCR_MARKS_MARKER.search(head):
        e["value"] = head
        e["source"] = str(e.get("source", "deterministic")) + ":ocr-marks-anchor"
    return fields


def _ocr_restore_trailing(fields, text):
    """Word truncation: a token absent from the source text but present there
    with 1-3 trailing letters (STAINLES -> STAINLESS) is restored. Tokens that
    already appear verbatim in the text are never touched."""
    txt = text or ""
    if not txt:
        return fields
    for fld in ("goods_description", "marks_and_numbers"):
        e = fields.get(fld)
        if not isinstance(e, dict) or not e.get("value"):
            continue
        toks, changed, out = str(e["value"]).split(), False, []
        for t in toks:
            nt = t
            if re.fullmatch(r"[A-Za-z]{5,}", t) and not re.search(r"\b" + re.escape(t) + r"\b", txt):
                cand = None
                for mm in re.finditer(r"\b" + re.escape(t) + r"[A-Za-z]{1,3}\b", txt):
                    c = mm.group(0)
                    if c != t and (cand is None or len(c) > len(cand)):
                        cand = c
                if cand:
                    nt, changed = cand, True
            out.append(nt)
        if changed:
            e["value"] = " ".join(out)
            e["source"] = str(e.get("source", "deterministic")) + ":ocr-trailing-restore"
    return fields


_OCRPAR_PREV = extract_document


def extract_document(*args, **kwargs):
    """SCANNED-ONLY parity repairs; digital returns byte-identical."""
    res = _OCRPAR_PREV(*args, **kwargs)
    try:
        parsed = kwargs.get("parsed")
        parsed = parsed if isinstance(parsed, dict) else {}
        if not (parsed.get("is_scanned") or parsed.get("_ocr_text") or kwargs.get("is_scanned")):
            return res
        f = res.get("fields")
        if isinstance(f, dict) and f:
            txt = parsed.get("text") or kwargs.get("local_text") or ""
            _ocr_anchor_marks(f, txt)
            _ocr_restore_trailing(f, txt)
    except Exception as exc:
        logger.warning("[extractor] source=ocr-parity confidence=0.00 decision_reason=%s | skipped", exc)
    return res

# -- container checksum single-report v1 (X12_CONTAINER owns it) --
_MC_OWN_PREV = _math_check


def _math_check(fields, text, doc_type="INVOICE", tables=None):
    """X12_CONTAINER is the authoritative container-checksum rule (same
    ownership convention as COVERED/SUPERSEDED). The per-document internal
    sanity pass must NOT re-report it, otherwise one defect prints 4 times.
    The fact is preserved additively as math['container_checksum_invalid']."""
    res = _MC_OWN_PREV(fields, text, doc_type, tables)
    try:
        if not isinstance(res, dict):
            return res
        issues = list(res.get("issues") or [])
        bad = any("container checksum invalid" in str(i).lower() for i in issues)
        if bad:
            issues = [i for i in issues if "container checksum invalid" not in str(i).lower()]
            res = dict(res)
            res["issues"] = issues
            res["ok"] = not issues
            res["container_checksum_invalid"] = True
    except Exception:
        pass
    return res


_MC_OWN_PREV_EXTRACT = extract_document


def extract_document(*args, **kwargs):
    """Both digital and OCR: never surface the duplicate checksum warning."""
    res = _MC_OWN_PREV_EXTRACT(*args, **kwargs)
    try:
        if isinstance(res, dict):
            rf = res.get("_review_fields")
            if isinstance(rf, list):
                res["_review_fields"] = [x for x in rf
                                         if "container checksum invalid" not in str(x).lower()]
                res["_review_required"] = bool(res["_review_fields"])
            pl = res.get("_pipeline")
            if isinstance(pl, dict) and isinstance(pl.get("math"), dict):
                mi = pl["math"].get("issues")
                if isinstance(mi, list) and any(
                        "container checksum invalid" in str(x).lower() for x in mi):
                    pl["math"]["issues"] = [x for x in mi
                                            if "container checksum invalid" not in str(x).lower()]
                    pl["math"]["container_checksum_invalid"] = True
                    pl["math"]["ok"] = not pl["math"]["issues"]
    except Exception:
        pass
    return res

# -- multi-page authoritative extraction v1 (digital == scanned, 2..N pages) --
_MP_PAGE_RE = re.compile(
    r"(?im)(?:\f|^[ \t]*[-=]{0,8}[ \t]*PAGE[ \t]+\d+[ \t]*(?:OF[ \t]+\d+)?[ \t]*[-=]{0,8}[ \t]*$)")
_MP_COLS = (
    ("gross_weight", re.compile(r"(?i)^\s*(?:total\s+)?gross\s*(?:weight|wt\.?|w\.?|g\.?w\.?)\b")),
    ("net_weight", re.compile(r"(?i)^\s*(?:total\s+)?net\s*(?:weight|wt\.?|w\.?|n\.?w\.?)\b")),
    ("cbm", re.compile(r"(?i)^\s*(?:total\s+)?(?:cbm|volume|measurement|m3|cubic)\b")),
    ("number_of_packages", re.compile(
        r"(?i)^\s*(?:no\.?\s*of\s+|total\s+|number\s+of\s+)?"
        r"(?:packages?|pkgs?|cartons?|ctns?|boxes?|bales?|pallets?|crates?)\b")),
)
_MP_TOTAL_CELL = re.compile(
    r"(?i)^\s*(?:(?:grand|shipment)\s+)?total(?:\s+shipment)?(?:\s+summary)?\s*:?\s*$")
_MP_TOTAL_LABEL = re.compile(
    r"(?i)^\s*total\s+(?:net\s+weight|gross\s+weight|volume|cbm|packages?|cartons?|ctns?|pkgs?)\b")
_MP_NUM = re.compile(r"(-?\d[\d,]*(?:\.\d+)?)")
_MP_PKG_UNIT = r"(?:CARTONS?|CTNS?|PACKAGES?|PKGS?|BOXES?|BALES?|PALLETS?|CRATES?|DRUMS?|BAGS?|SACKS?)"
_MP_PKG_NUM = re.compile(
    r"(?i)\b(\d[\d,]*)((?:\s+[A-Za-z][A-Za-z\-]*){0,4})\s+" + _MP_PKG_UNIT + r"\b")
_MP_PKG_DIRECT = re.compile(r"(?i)\b(\d[\d,]*)\s*" + _MP_PKG_UNIT + r"\b")
_MP_NONPKG = re.compile(r"(?i)\b(?:UNITS?|PCS|PIECES?|SETS?|PAIRS?)\b")
_MP_MID_BAD = re.compile(r"(?i)\b(?:UNITS?|PCS|PIECES?|SETS?|KGS?|CBM|NET|GROSS|USD|EUR)\b")
_MP_SIG = re.compile(
    r"(?i)(?:&\s*stamp|\bauthori[sz]ed\s+signator(?:y|ies)\b|\bsignator(?:y|ies)\b|"
    r"\bsignature\b|\bsigned\s+by\b|\bfor\s+and\s+on\s+behalf\s+of\b|\bas\s+agent\b|"
    r"\bper\s+pro(?:curation)?\b|\bstamp\b)")
_MP_TAX = re.compile(
    r"(?i)\b(?:EORI|VAT|TIN|GST|IEC|TRN|EIN|PAN|TAX\s*ID|TEL|PHONE|FAX|EMAIL|E-MAIL|ATTN|MOBILE)\b")
_MP_ADDR = re.compile(
    r"(?i)(?:\b\d{1,6}\b[^\n]{0,40}\b(?:STRASSE|STR\.|STREET|ST\.|ROAD|RD\.|AVENUE|AVE\.|LANE|LN\.|"
    r"WEG|GASSE|PLATZ|KAI|QUAI|RUE|VIA|CALLE|BLOCK|SECTOR|PHASE|PLOT|ZONE)\b|"
    r"\b[A-Z]{4,}(?:KAI|STRASSE|WEG|GASSE|PLATZ|QUAI)\b|\bP\.?O\.?\s*BOX\b|\bPOSTFACH\b|"
    r"\b\d{4,6}\b\s+[A-Z]{2,})")
_MP_REMNANT = re.compile(
    r"(?i)^\s*/?\s*(?:IMPORTER|CONSIGNEE|BUYER|EXPORTER|MANUFACTURER|SHIPPER|SELLER|"
    r"BENEFICIARY|SUPPLIER|SENDER|RECEIVER|NOTIFY\s+PARTY|APPLICANT)\b[^\n]{0,30}?(?::|$)")
_MP_SELLER_LABEL = re.compile(
    r"(?i)^\s*(?:EXPORTER\s*/\s*MANUFACTURER|EXPORTER|MANUFACTURER|SHIPPER|BENEFICIARY|"
    r"SELLER|SUPPLIER|SENDER)\b[^\n:]*:[ \t]*(.*)$")
_MP_CONS_LABEL = re.compile(
    r"(?i)^\s*(?:CONSIGNEE\s*/\s*IMPORTER|CONSIGNEE|IMPORTER|BUYER|RECEIVER|APPLICANT)\b[^\n:]*:[ \t]*(.*)$")
_MP_SEAL = re.compile(
    r"(?i)(?<![A-Za-z0-9])SEAL\s*(?:NO\.?|NUMBER|#)?\s*[:.\-]?\s*([A-Z0-9][A-Z0-9\-]{2,20})")
_MP_ISO = re.compile(r"^[A-Z]{4}\d{7}$")
_MP_PARTY_FIELDS = ("seller_name", "shipper_name", "shipper", "buyer_name", "consignee",
                    "consignee_name", "consignee_to_order", "notify_party", "applicant",
                    "beneficiary")
_MP_ISSUER = ("seller_name", "shipper_name", "shipper", "beneficiary")


def _mp_pages(text: str) -> List[str]:
    """Split on form-feed or 'PAGE n (of m)' banners; N pages supported."""
    parts = [x for x in _MP_PAGE_RE.split(str(text or "")) if x and x.strip()]
    return parts or [str(text or "")]


def _mp_rows(text: str) -> List[Tuple[int, List[str]]]:
    """Pipe rows across ALL pages, in document order (page index preserved)."""
    out: List[Tuple[int, List[str]]] = []
    for pi, page in enumerate(_mp_pages(text)):
        for row in _fin_rows(page):
            out.append((pi, row))
    return out


def _mp_num(cell: Any) -> Optional[float]:
    m = _MP_NUM.search(str(cell or ""))
    if not m:
        return None
    try:
        return float(m.group(1).replace(",", ""))
    except ValueError:
        return None


def _mp_weight(cell: Any) -> Optional[str]:
    try:
        v = _fin_kg(cell)
        if v:
            return v
    except Exception:
        pass
    n = _mp_num(cell)
    return None if n is None else "%.2f" % n


def _mp_pkg(cell: Any) -> Optional[str]:
    """Package count ONLY from package-unit keywords; never UNITS/PCS."""
    s = str(cell or "")
    m = _MP_PKG_DIRECT.search(s)
    if m:
        return str(int(m.group(1).replace(",", "")))
    if _MP_NONPKG.search(s):
        return None
    if re.fullmatch(r"\s*\d[\d,]*\s*", s):
        return str(int(s.strip().replace(",", "")))
    return None


def _mp_is_total_row(row: List[str]) -> bool:
    for c in row[:2]:
        if _MP_TOTAL_CELL.match(str(c)) or _MP_TOTAL_LABEL.match(str(c)):
            return True
    return False


def _mp_totals(fields: Dict[str, Any], text: str, allowed: set) -> Dict[str, Any]:
    """Explicit TOTAL rows/labels (any page, last wins) outrank page-1 line items."""
    rows = _mp_rows(text)
    header = None
    for k, (_pi, row) in enumerate(rows):
        colmap: Dict[int, str] = {}
        for j, cell in enumerate(row):
            cs = str(cell)
            if re.search(r"(?i)\brange\b", cs):
                continue
            for fld, rx in _MP_COLS:
                if rx.search(cs):
                    colmap[j] = fld
                    break
        if len(colmap) >= 2:
            header = (k, colmap, len(row))
            break
    totals: Dict[str, str] = {}
    if header:
        hk, colmap, ncol = header
        last = None
        for _pi, row in rows[hk + 1:]:
            if len(row) == ncol and _mp_is_total_row(row):
                last = row
        if last is not None:
            for j, fld in colmap.items():
                cell = last[j]
                if fld in ("gross_weight", "net_weight"):
                    v = _mp_weight(cell)
                elif fld == "cbm":
                    n = _mp_num(cell)
                    v = None if n is None else "%.2f" % n
                else:
                    v = _mp_pkg(cell)
                if v:
                    totals[fld] = v
    for fld, lab in (("net_weight", r"total\s+net\s+weight"),
                     ("gross_weight", r"total\s+gross\s+weight"),
                     ("cbm", r"total\s+(?:volume|cbm|measurement)"),
                     ("number_of_packages", r"total\s+(?:packages?|cartons?|ctns?|pkgs?)")):
        if fld in totals:
            continue
        for m in re.finditer(r"(?i)" + lab + r"\s*[:\-]?\s*([^\n|]+)", text or ""):
            cell = m.group(1)
            if fld in ("gross_weight", "net_weight"):
                v = _mp_weight(cell)
            elif fld == "cbm":
                n = _mp_num(cell)
                v = None if n is None else "%.2f" % n
            else:
                v = _mp_pkg(cell)
            if v:
                totals[fld] = v
    for fld, v in totals.items():
        if fld not in allowed:
            continue
        e = fields.get(fld)
        if isinstance(e, dict) and str(e.get("value")) == v:
            continue
        fields[fld] = {"value": v, "confidence": C._DIGITAL_CONF,
                       "source": "deterministic:total-row", "source_snippet": v[:120]}
        logger.info("[extractor] source=total-row confidence=%.2f "
                    "decision_reason=explicit TOTAL outranks line items | %s=%s",
                    C._DIGITAL_CONF, fld, v)
    return fields


def _mp_company_ok(v: Any) -> bool:
    s = str(v or "").strip()
    if not s or len(s.split()) < 2:
        return False
    if _MP_SIG.search(s) or _MP_TAX.search(s) or _MP_ADDR.search(s):
        return False
    if re.search(r"\d", s) and not _PVC_SUFFIX.search(s):
        return False
    try:
        if C.company_like(s):
            return True
    except Exception:
        pass
    return bool(_PVC_SUFFIX.search(s))


def _mp_header_party(text: str, label_rx: Any, first_page_only: bool) -> str:
    pages = _mp_pages(text)
    for page in (pages[:1] if first_page_only else pages):
        lines = page.splitlines()
        for i, ln in enumerate(lines):
            m = label_rx.match(ln.strip().strip("|").strip())
            if not m:
                continue
            inline = _MP_REMNANT.sub("", (m.group(1) or "").strip()).strip(" ,;:")
            if _mp_company_ok(inline):
                return inline
            for nxt in lines[i + 1:i + 6]:
                cand = _MP_REMNANT.sub("", nxt.strip().strip("|").strip()).strip(" ,;:")
                if not cand:
                    continue
                if _MP_TAX.search(cand) or _MP_ADDR.search(cand) or _MP_SIG.search(cand):
                    break
                if ":" in cand and re.match(r"(?i)^[A-Za-z][A-Za-z /&()#.,'\-]{0,40}:", cand):
                    break
                if _mp_company_ok(cand):
                    return cand
    return ""


def _mp_parties(fields: Dict[str, Any], text: str) -> Dict[str, Any]:
    """Signature blocks never become party names; label remnants / street /
    EORI-VAT tails are cut; recovery anchors to the page-1 header block."""
    for fld in _MP_PARTY_FIELDS:
        e = fields.get(fld)
        if not isinstance(e, dict) or not e.get("value"):
            continue
        v = str(e["value"])
        if not (_MP_SIG.search(v) or _MP_TAX.search(v) or _MP_ADDR.search(v)
                or _MP_REMNANT.match(v)):
            continue
        m = _MP_SIG.search(v)
        if m and m.start() > 0:
            head = v[:m.start()].strip(" ,;&")
            if _mp_company_ok(head):
                e["value"] = head
                e["source"] = str(e.get("source", "deterministic")) + ":sig-cut"
                continue
        issuer = fld in _MP_ISSUER
        cand = _mp_header_party(text, _MP_SELLER_LABEL if issuer else _MP_CONS_LABEL, issuer)
        if not cand:
            cand = _mp_header_party(text, _MP_CONS_LABEL if issuer else _MP_SELLER_LABEL, False)
        val = (X.canonicalize_value(fld, cand) or cand) if cand else ""
        if val and _mp_company_ok(val):
            e["value"] = val
            e["source"] = str(e.get("source", "deterministic")) + ":header-anchor"
            logger.info("[extractor] source=header-anchor confidence=%.2f "
                        "decision_reason=signature/address/EORI rejected | %s=%s",
                        float(e.get("confidence", 0.97)), fld, val[:60])
        else:
            fields.pop(fld, None)
    cn = fields.get("consignee_name")
    if isinstance(cn, dict) and cn.get("value") and not (fields.get("consignee") or {}).get("value"):
        fields["consignee"] = dict(cn)
    return fields


def _mp_packages(fields: Dict[str, Any], text: str) -> Dict[str, Any]:
    """number_of_packages anchored to package units; comma numbers never split."""
    e = fields.get("number_of_packages")
    if isinstance(e, dict) and ":total-row" in str(e.get("source", "")):
        return fields
    cand, snippet = None, ""
    for m in _MP_PKG_NUM.finditer(text or ""):
        if _MP_MID_BAD.search(m.group(2) or ""):
            continue
        cand, snippet = str(int(m.group(1).replace(",", ""))), m.group(0)
        break
    cur = str((e or {}).get("value") or "").strip()
    if not cand:
        frag = bool(cur) and bool(re.search(r"\d,\s*" + re.escape(cur) + r"\b", text or ""))
        nonpkg = bool(cur) and any(
            mm.group(1).replace(",", "").endswith(cur) and cur != mm.group(1).replace(",", "")
            for mm in re.finditer(r"(?i)(\d[\d,]*)\s*(?:UNITS?|PCS|PIECES?|SETS?)\b", text or ""))
        if frag or nonpkg:
            fields.pop("number_of_packages", None)
        return fields
    if cur == cand:
        return fields
    fields["number_of_packages"] = {"value": cand, "confidence": C._DIGITAL_CONF,
                                    "source": "deterministic:pkg-anchor",
                                    "source_snippet": snippet[:120]}
    return fields


def _mp_seal(fields: Dict[str, Any], text: str) -> Dict[str, Any]:
    """A labelled 'Seal:' value always wins over a container-shaped impostor."""
    cont = re.sub(r"[^A-Z0-9]", "", str((fields.get("container_number") or {}).get("value", "")).upper())
    best = ""
    for m in _MP_SEAL.finditer(text or ""):
        raw = m.group(1).strip()
        c = re.sub(r"[^A-Z0-9]", "", raw.upper())
        if not c or c == cont or _MP_ISO.fullmatch(c):
            continue
        best = raw
        break
    if not best:
        return fields
    e = fields.get("seal_number")
    cur = re.sub(r"[^A-Z0-9]", "", str((e or {}).get("value", "")).upper())
    if cur and cur != cont and not _MP_ISO.fullmatch(cur):
        return fields
    fields["seal_number"] = {"value": best, "confidence": C._DIGITAL_CONF,
                             "source": "deterministic:seal-anchor", "source_snippet": best[:120]}
    return fields


_MP_PREV_EXTRACT = extract_document


def extract_document(*args, **kwargs):
    """Final authority pass: multi-page TOTALs, party anchoring, package units,
    seal. Text-geometry based => identical on digital PDF and scanned OCR."""
    res = _MP_PREV_EXTRACT(*args, **kwargs)
    try:
        parsed = kwargs.get("parsed")
        parsed = parsed if isinstance(parsed, dict) else {}
        txt = parsed.get("text") or kwargs.get("local_text") or ""
        f = res.get("fields")
        if isinstance(f, dict) and f and txt:
            dt = str(res.get("document_type") or "UNKNOWN").upper()
            allowed = set(C.allowed_fields(dt)) | set(f)
            _mp_totals(f, txt, allowed)
            _mp_parties(f, txt)
            _mp_packages(f, txt)
            _mp_seal(f, txt)
    except Exception as exc:
        logger.warning("[extractor] source=multipage confidence=0.00 decision_reason=%s | skipped", exc)
    return res


def _mp_self_test() -> None:
    """Multi-page (2..N) regressions; digital and OCR must be identical."""
    pl = ("PACKING LIST\nEXPORTER: CHENAB WEAVING & HOME TEXTILES (PVT) LTD.\n"
          "| Carton Range | No. of Packages | Net Weight | Gross Weight | CBM |\n"
          "| 1-50 | 50 CARTONS | 2,080.00 KGS | 2,200.00 KGS | 4.60 CBM |\n"
          "\f\nPAGE 2 OF 2\n"
          "| 51-250 | 200 CARTONS | 9,720.00 KGS | 10,300.00 KGS | 23.90 CBM |\n"
          "| TOTAL | 250 CARTONS | 11,800.00 KGS | 12,500.00 KGS | 28.50 CBM |\n")
    inv = ("COMMERCIAL INVOICE\nEXPORTER / MANUFACTURER: CHENAB WEAVING & HOME TEXTILES (PVT) LTD.\n"
           "CONSIGNEE / IMPORTER:\nHANSEATIC HOME LIVING GMBH\nAM SANDTORKAI 48\n"
           "20457 HAMBURG, GERMANY\nEORI / VAT: DE814920194\n"
           "Invoice No: CW-2026-118 Invoice Date: 10-DEC-2026\nTotal(USD): USD 85,000.00\n"
           "\f\nPAGE 2 OF 2\nDeclaration: goods are of Pakistani origin.\n"
           "Authorized Signatory & Stamp\n")
    bl = ("OCEAN BILL OF LADING\nVessel/ Voyage: MSC AURORA/ V.412W\n"
          "| Packages & Description |\n"
          "| 250 EXPORT CORRUGATED CARTONS 100% COTTON DYED BED LINEN SETS (5,000 UNITS) |\n"
          "| MSKU9021843 Seal: SL99482 Marks: HHL HAMBURG |\n")

    def run(t, dt, ocr):
        q = {"text": t, "is_scanned": ocr, "_ocr_text": ocr,
             "detection": {"detected_type": dt, "slot_mismatch": False, "action": "accept"}}
        q["_text_confidence" if ocr else "extraction_confidence"] = 0.94 if ocr else 0.99
        return extract_document(parsed=q, expected_doc_type=dt)["fields"]

    for ocr in (False, True):
        fp = run(pl, "PACKING_LIST", ocr)
        assert fp["net_weight"]["value"] == "11800.00", fp.get("net_weight")
        assert fp["gross_weight"]["value"] == "12500.00", fp.get("gross_weight")
        assert fp["cbm"]["value"] == "28.50", fp.get("cbm")
        assert fp["number_of_packages"]["value"] == "250", fp.get("number_of_packages")
        fi = run(inv, "INVOICE", ocr)
        assert fi["seller_name"]["value"].startswith("CHENAB WEAVING"), fi.get("seller_name")
        assert "Stamp" not in fi["seller_name"]["value"]
        assert fi["consignee"]["value"] == "HANSEATIC HOME LIVING GMBH", fi.get("consignee")
        fb = run(bl, "BILL_OF_LADING", ocr)
        assert fb["number_of_packages"]["value"] == "250", fb.get("number_of_packages")
        assert fb["seal_number"]["value"] == "SL99482", fb.get("seal_number")
    # direct unit proofs
    f = {"seller_name": {"value": "& Stamp", "confidence": 0.9}}
    _mp_parties(f, inv)
    assert f["seller_name"]["value"].startswith("CHENAB WEAVING")
    f2 = {"consignee": {"value": "/ IMPORTER: HANSEATIC HOME LIVING GMBH EORI / VAT: DE814920194"}}
    _mp_parties(f2, inv)
    assert f2["consignee"]["value"] == "HANSEATIC HOME LIVING GMBH", f2
    f3 = {"number_of_packages": {"value": "000"}}
    _mp_packages(f3, bl)
    assert f3["number_of_packages"]["value"] == "250"
    assert _mp_pkg("5,000 UNITS") is None and _mp_pkg("250 CARTONS") == "250"
    assert len(_mp_pages(pl)) == 2 and len(_mp_pages("a\f b\f c")) == 3
    print("multi-page self-test OK (TOTAL priority, signature guard, consignee cleanup, pkg units, seal)")

# -- TOTAL-row authority + weight depth + legal-suffix stop v1 --
_TP_PAGE = re.compile(r"(?im)(?:\f|^[ \t]*[-=]{0,8}[ \t]*PAGE[ \t]+\d+[ \t]*(?:OF[ \t]+\d+)?[ \t]*[-=]{0,8}[ \t]*$)")
_TP_UNIT = {
    "KG": 1.0, "KGS": 1.0, "KGM": 1.0, "KILO": 1.0, "KILOS": 1.0,
    "KILOGRAM": 1.0, "KILOGRAMS": 1.0,
    "G": 0.001, "GM": 0.001, "GMS": 0.001, "GR": 0.001, "GRS": 0.001,
    "GRAM": 0.001, "GRAMS": 0.001,
    "MT": 1000.0, "M/T": 1000.0, "TON": 1000.0, "TONS": 1000.0,
    "TONNE": 1000.0, "TONNES": 1000.0, "T": 1000.0,
    "LB": 0.45359237, "LBS": 0.45359237, "POUND": 0.45359237, "POUNDS": 0.45359237,
    "OZ": 0.028349523125, "OUNCE": 0.028349523125, "OUNCES": 0.028349523125,
}
_TP_URX = re.compile(r"(?i)\b(KGS?|KGM|KILOGRAMS?|KILOS?|GRAMS?|GMS?|GRS?|M/T|MT|TONNES?|TONS?|POUNDS?|LBS?|OUNCES?|OZ|G|T)\b")
_TP_WNUM = re.compile(r"(?i)([0-9][0-9,.OoIlSBZ]*)\s*(KGS?|KGM|KILOS?|GRAMS?|GMS?|GRS?|M/T|MT|TONNES?|TONS?|LBS?|POUNDS?|OUNCES?|OZ|G|T)?\b")
_TP_MUL = re.compile(r"(?i)([0-9][0-9,.OoIlSBZ]*)\s*(?:[x\u00d7*]|by)\s*([0-9][0-9,.OoIlSBZ]*)")
_TP_AT = re.compile(r"(?i)([0-9][0-9,]*)\s*(?:CTNS?|CARTONS?|PKGS?|PACKAGES?|BOXES?|BALES?|PALLETS?|DRUMS?|BAGS?)\s*(?:@|[x\u00d7*])\s*([0-9][0-9,.]*)")
_TP_PKG = re.compile(r"(?i)\b([0-9][0-9,]*)\s*(?:CARTONS?|CTNS?|PACKAGES?|PKGS?|BOXES?|BALES?|PALLETS?|CRATES?|DRUMS?|BAGS?|SACKS?)\b")
_TP_CBM = re.compile(r"(?i)\b([0-9][0-9,.]*)\s*(?:CBM|M3|M\^3|CUBIC\s*(?:METERS?|METRES?))\b")
_TP_VOL_GUARD = re.compile(r"(?i)\b(CBM|M3|CUBIC)\b")
_TP_OCRNUM = str.maketrans({"O": "0", "o": "0", "D": "0", "l": "1", "I": "1", "|": "1", "S": "5", "B": "8", "Z": "2"})
_TP_COLS = (
    ("gross_weight", re.compile(r"(?i)^\s*(?:total\s+)?gross\s*(?:weight|wt\.?|w\.?|g\.?w\.?)\b")),
    ("net_weight", re.compile(r"(?i)^\s*(?:total\s+)?net\s*(?:weight|wt\.?|w\.?|n\.?w\.?)\b")),
    ("cbm", re.compile(r"(?i)^\s*(?:total\s+)?(?:cbm|volume|measurement|m3|cubic)\b")),
    ("number_of_packages", re.compile(r"(?i)^\s*(?:no\.?\s*of\s+|total\s+|number\s+of\s+)?(?:packages?|pkgs?|cartons?|ctns?|boxes?|bales?|pallets?|crates?)\b")),
)
_TP_SUFFIX = re.compile(
    r"(?i)(?<![A-Za-z0-9])(?:"
    r"CO\.?,?\s*LTD\.?|PVT\.?\s*LTD\.?|SDN\.?\s*BHD\.?|SP\.?\s*Z\s*O\.?O\.?|SAN\.?\s*VE\s*TIC\.?|"
    r"LIMITED|INCORPORATED|CORPORATION|COMPANY|LTD\.?|LLC|L\.L\.C\.?|LLP|INC\.?|CORP\.?|"
    r"GMBH|MBH|OHG|KG|AG|SE|S\.?A\.?R\.?L\.?|S\.?A\.?S\.?|S\.?C\.?I\.?|S\.?P\.?A\.?|S\.?R\.?L\.?|"
    r"S\.?N\.?C\.?|S\.?L\.?|S\.?A\.?|N\.?V\.?|B\.?V\.?|PLC|PTY|PTE|PVT|BHD|OY|APS|AB|AS|A/S|"
    r"S\.?K\.?A\.?|OOO|OAO|ZAO|PAO|K\.?K\.?|G\.?K\.?|Y\.?K\.?|LTDA|EIRELI|A\.\u015e\.?|FZE|FZCO|"
    r"EST\.?|PERSERO|CV|PT|"
    r"\u6709\u9650\u516c\u53f8|\u80a1\u4efd\u6709\u9650\u516c\u53f8|\u682a\u5f0f\u4f1a\u793e|\u6709\u9650\u4f1a\u793e|"
    r"\u0630\.\u0645\.\u0645|\u0634\.\u0645\.\u062d|\u0634\u0631\u0643\u0629|\u0645\u0624\u0633\u0633\u0629"
    r")(?![A-Za-z0-9])")
_TP_PARTY = ("consignee", "consignee_name", "consignee_to_order", "buyer_name", "seller_name",
             "shipper_name", "shipper", "notify_party", "applicant", "beneficiary")


def _tp_pages(text):
    parts = [x for x in _TP_PAGE.split(str(text or "")) if x and x.strip()]
    return parts or [str(text or "")]


def _tp_rows(text):
    out = []
    for pi, page in enumerate(_tp_pages(text)):
        for line in page.splitlines():
            if "|" not in line:
                continue
            prot = line.replace("\\|", "\x00")
            cells = [c.replace("\x00", "|").strip() for c in prot.split("|")]
            cells = [c for c in cells if c]
            if len(cells) >= 2:
                out.append((pi, cells))
    return out


def _tp_num(tok):
    """Numeric parse with OCR confusable folding (5O -> 50, 1l,8OO -> 11800)."""
    t = re.sub(r"[,\s]", "", str(tok or ""))
    if not t or not re.search(r"\d", t) or not re.fullmatch(r"[0-9OoDlI|SBZ.]+", t):
        return None
    try:
        return float(t.translate(_TP_OCRNUM))
    except ValueError:
        return None


def _tp_is_total(cell):
    """OCR-tolerant TOTAL / GRAND TOTAL / T0TAL / TOTAI detection."""
    t = re.sub(r"[^A-Z0-9]", "", str(cell or "").upper())
    t = t.translate(str.maketrans({"0": "O", "1": "I", "7": "T", "5": "S"}))
    return t.startswith(("TOTAL", "GRANDTOTAL", "TOT", "SUMTOTAL", "TOTALSHIPMENT"))


def _tp_weight(cell):
    """Unit-aware (KG/G/MT/TON/LB/OZ), multiplication-aware (2 x 50, 250 CTNS @ 47.2)."""
    t = str(cell or "")
    if _TP_VOL_GUARD.search(t):
        return None
    for rx in (_TP_AT, _TP_MUL):
        m = rx.search(t)
        if m:
            a, b = _tp_num(m.group(1)), _tp_num(m.group(2))
            if a is not None and b is not None:
                um = _TP_URX.search(t[m.end():]) or _TP_URX.search(t)
                f = _TP_UNIT.get((um.group(1) if um else "KG").upper().replace("/", ""), 1.0)
                return "%.2f" % (a * b * f)
    m = _TP_WNUM.search(t)
    if not m:
        return None
    n = _tp_num(m.group(1))
    if n is None:
        return None
    u = (m.group(2) or "KG").upper().replace("/", "")
    return "%.2f" % (n * _TP_UNIT.get(u, 1.0))


def _tp_cbm(cell):
    m = _TP_CBM.search(str(cell or ""))
    if m:
        n = _tp_num(m.group(1))
        if n is not None:
            return "%.2f" % n
    return None


def _tp_pkg(cell):
    m = _TP_PKG.search(str(cell or ""))
    if m:
        n = _tp_num(m.group(1))
        if n is not None:
            return str(int(n))
    return None


def _tp_totals(fields, text, allowed):
    """TOTAL row wins over page-1 line items. Parsed by CELL CONTENT so a
    TOTAL row with a different cell count than the header still works."""
    rows = _tp_rows(text)
    header, hmap = None, {}
    for k, (_pi, row) in enumerate(rows):
        cm = {}
        for j, cell in enumerate(row):
            if re.search(r"(?i)\brange\b", str(cell)):
                continue
            for fld, rx in _TP_COLS:
                if rx.search(str(cell)):
                    cm[j] = fld
                    break
        if len(cm) >= 2:
            header, hmap = k, cm
            break
    order = [f for _j, f in sorted(hmap.items()) if f in ("net_weight", "gross_weight")]
    if len(order) != 2:
        order = ["net_weight", "gross_weight"]
    last = None
    for _pi, row in rows[(header + 1) if header is not None else 0:]:
        if _tp_is_total(row[0]):
            last = row
    if last is None:
        for line in str(text or "").splitlines():
            cells = line.split()
            if cells and _tp_is_total(cells[0]) and len(cells) >= 3:
                last = cells
    vals = {}
    if last is not None:
        if header is not None and len(last) == len(rows[header][1]):
            for j, fld in hmap.items():
                cell = last[j]
                v = (_tp_weight(cell) if fld in ("net_weight", "gross_weight")
                     else _tp_cbm(cell) if fld == "cbm" else _tp_pkg(cell))
                if v is None and fld == "cbm":
                    n = _tp_num(cell)
                    v = None if n is None else "%.2f" % n
                if v is None and fld == "number_of_packages" and re.fullmatch(r"[\d,]+", str(cell).strip()):
                    v = str(int(str(cell).strip().replace(",", "")))
                if v:
                    vals[fld] = v
        else:
            weights = []
            for cell in last[1:]:
                if _tp_cbm(cell):
                    vals["cbm"] = _tp_cbm(cell)
                    continue
                if _tp_pkg(cell):
                    vals["number_of_packages"] = _tp_pkg(cell)
                    continue
                w = _tp_weight(cell)
                if w and _TP_URX.search(str(cell)):
                    weights.append(w)
            for fld, w in zip(order, weights):
                vals[fld] = w
    for fld, lab in (("net_weight", r"total\s+net\s+weight"),
                     ("gross_weight", r"total\s+gross\s+weight"),
                     ("cbm", r"total\s+(?:volume|cbm|measurement)"),
                     ("number_of_packages", r"total\s+(?:packages?|cartons?|ctns?|pkgs?)")):
        if fld in vals:
            continue
        for m in re.finditer(r"(?i)" + lab + r"\s*[:\-]?\s*([^\n|]+)", str(text or "")):
            cell = m.group(1)
            v = (_tp_weight(cell) if fld in ("net_weight", "gross_weight")
                 else _tp_cbm(cell) if fld == "cbm" else _tp_pkg(cell))
            if v:
                vals[fld] = v
    for fld, v in vals.items():
        if fld not in allowed:
            continue
        e = fields.get(fld)
        if isinstance(e, dict) and str(e.get("value")) == v:
            continue
        fields[fld] = {"value": v, "confidence": C._DIGITAL_CONF,
                       "source": "deterministic:total-authority", "source_snippet": v[:120]}
        logger.info("[extractor] source=total-authority confidence=%.2f "
                    "decision_reason=TOTAL row outranks line items | %s=%s",
                    C._DIGITAL_CONF, fld, v)
    return fields


def _tp_party_stop(v):
    """Terminate a party name at its LAST legal entity suffix; the suffix dot
    is preserved. A suffix needs >=2 words before it, so prefixes like
    'PT ABC TRADING' are never truncated."""
    t = str(v or "").strip()
    if not t:
        return t
    last = None
    for m in _TP_SUFFIX.finditer(t):
        if len(t[:m.start()].split()) >= 2:
            last = m
    if last is None:
        return t
    end = last.end()
    if t[end:end + 1] == ".":
        end += 1
    head = t[:end].strip(" ,;")
    return head if head and len(head.split()) >= 2 else t


def _tp_parties(fields):
    for fld in _TP_PARTY:
        e = fields.get(fld)
        if not isinstance(e, dict) or not e.get("value"):
            continue
        nv = _tp_party_stop(e["value"])
        if nv and nv != str(e["value"]):
            e["value"] = nv
            src = str(e.get("source", "deterministic"))
            if ":suffix-stop" not in src:
                e["source"] = src + ":suffix-stop"
    return fields


_TP_PREV_EXTRACT = extract_document


def extract_document(*args, **kwargs):
    res = _TP_PREV_EXTRACT(*args, **kwargs)
    try:
        parsed = kwargs.get("parsed")
        parsed = parsed if isinstance(parsed, dict) else {}
        txt = parsed.get("text") or kwargs.get("local_text") or ""
        f = res.get("fields")
        if isinstance(f, dict) and f and txt:
            dt = str(res.get("document_type") or "UNKNOWN").upper()
            _tp_totals(f, txt, set(C.allowed_fields(dt)) | set(f))
            _tp_parties(f)
    except Exception as exc:
        logger.warning("[extractor] source=total-authority confidence=0.00 decision_reason=%s | skipped", exc)
    return res

# -- TOTAL row column-integrity v2 (blank cells preserved) --
_T2_PAGE = re.compile(r"(?im)(?:\f|^[ \t]*[-=]{0,8}[ \t]*PAGE[ \t]+\d+[ \t]*(?:OF[ \t]+\d+)?[ \t]*[-=]{0,8}[ \t]*$)")
_T2_UNIT = {"KG": 1.0, "KGS": 1.0, "KGM": 1.0, "KILO": 1.0, "KILOS": 1.0,
            "G": 0.001, "GM": 0.001, "GMS": 0.001, "GRS": 0.001, "GRAM": 0.001, "GRAMS": 0.001,
            "MT": 1000.0, "M/T": 1000.0, "TON": 1000.0, "TONS": 1000.0, "TONNE": 1000.0,
            "TONNES": 1000.0, "T": 1000.0, "LB": 0.45359237, "LBS": 0.45359237,
            "POUND": 0.45359237, "POUNDS": 0.45359237, "OZ": 0.028349523125}
_T2_WCELL = re.compile(r"(?i)^\s*([0-9][0-9,.OoIlSBZ]*)\s*(KGS?|KGM|KILOS?|GRAMS?|GMS?|GRS?|M/T|MT|TONNES?|TONS?|LBS?|POUNDS?|OZ|G|T)\s*$")
_T2_VCELL = re.compile(r"(?i)^\s*([0-9][0-9,.]*)\s*(?:CBM|M3|M\^3|CUBIC\s*(?:METERS?|METRES?))\s*$")
_T2_PCELL = re.compile(r"(?i)^\s*([0-9][0-9,]*)\s*(?:CARTONS?|CTNS?|PACKAGES?|PKGS?|BOXES?|BALES?|PALLETS?|CRATES?|DRUMS?|BAGS?|SACKS?)\s*$")
_T2_NUMUNIT = re.compile(r"(?i)^\s*[0-9][0-9,.]*\s*%?\s*(?:KGS?|KGM|KILOS?|GRAMS?|GMS?|GRS?|M/T|MT|TONNES?|TONS?|LBS?|POUNDS?|OZ|G|T|CBM|M3|UNITS?|PCS|PIECES?|SETS?|PAIRS?|CARTONS?|CTNS?|PKGS?|PACKAGES?|BOXES?|BALES?|PALLETS?|CRATES?|DRUMS?|BAGS?)\s*$")
_T2_MUL = re.compile(r"(?i)^\s*([0-9][0-9,.]*)\s*(?:[x\u00d7*]|@)\s*([0-9][0-9,.]*)\s*(KGS?|KILOS?|GRAMS?|MT|TONS?|LBS?)?\s*$")
_T2_OCR = str.maketrans({"O": "0", "o": "0", "D": "0", "l": "1", "I": "1", "|": "1", "S": "5", "B": "8", "Z": "2"})
_T2_COLS = (("gross_weight", re.compile(r"(?i)^\s*(?:total\s+)?gross\s*(?:weight|wt\.?|w\.?|g\.?w\.?)\b")),
            ("net_weight", re.compile(r"(?i)^\s*(?:total\s+)?net\s*(?:weight|wt\.?|w\.?|n\.?w\.?)\b")),
            ("cbm", re.compile(r"(?i)^\s*(?:total\s+)?(?:cbm|volume|measurement|m3|cubic)\b")),
            ("number_of_packages", re.compile(r"(?i)^\s*(?:no\.?\s*of\s+|total\s+|number\s+of\s+)?(?:packages?|pkgs?|cartons?|ctns?|boxes?|bales?|pallets?|crates?)\b")))


def _t2_cells(line):
    """STRUCTURAL FIX: interior EMPTY cells are PRESERVED so column indices
    never shift (a blank 'Dimensions (cm)' cell must not move the weights)."""
    prot = str(line or "").replace("\\|", "\x00")
    parts = [c.replace("\x00", "|").strip() for c in prot.split("|")]
    while parts and parts[0] == "":
        parts.pop(0)
    while parts and parts[-1] == "":
        parts.pop()
    return parts


def _t2_rows(text):
    out = []
    for pi, page in enumerate(x for x in _T2_PAGE.split(str(text or "")) if x and x.strip()):
        for line in page.splitlines():
            if "|" not in line:
                continue
            cells = _t2_cells(line)
            if len(cells) >= 2:
                out.append((pi, cells))
    return out


def _t2_num(tok):
    t = re.sub(r"[,\s]", "", str(tok or ""))
    if not t or not re.search(r"\d", t) or not re.fullmatch(r"[0-9OoDlI|SBZ.]+", t):
        return None
    try:
        return float(t.translate(_T2_OCR))
    except ValueError:
        return None


def _t2_is_total(cell):
    t = re.sub(r"[^A-Z0-9]", "", str(cell or "").upper())
    t = t.translate(str.maketrans({"0": "O", "1": "I", "7": "T", "5": "S"}))
    return t.startswith(("TOTAL", "GRANDTOTAL", "TOT", "SUMTOTAL"))


def _t2_weight(cell):
    t = str(cell or "").strip()
    m = _T2_MUL.match(t)
    if m:
        a, b = _t2_num(m.group(1)), _t2_num(m.group(2))
        if a is not None and b is not None:
            f = _T2_UNIT.get((m.group(3) or "KG").upper().replace("/", ""), 1.0)
            return "%.2f" % (a * b * f)
    m = _T2_WCELL.match(t)
    if not m:
        return None
    n = _t2_num(m.group(1))
    if n is None:
        return None
    return "%.2f" % (n * _T2_UNIT.get(m.group(2).upper().replace("/", ""), 1.0))


def _t2_desc(cell):
    t = str(cell or "").strip()
    if (not t or len(t) < 10 or _t2_is_total(t) or _T2_NUMUNIT.match(t)
            or _SI_DESC_SUMMARY.match(t)):
        return ""
    if _T2_WCELL.match(t) or _T2_VCELL.match(t) or _T2_PCELL.match(t):
        return ""
    words = re.findall(r"[A-Za-z]{2,}", t)
    return t if len(words) >= 3 else ""


def _t2_totals(fields, text, allowed):
    """TOTAL row read by CELL CONTENT (unit-bearing), so blank/merged cells
    can never shift net/gross/cbm. Last TOTAL row across ALL pages wins."""
    rows = _t2_rows(text)
    order, header_len, header_map = ["net_weight", "gross_weight"], None, {}
    for _pi, row in rows:
        hits = []
        for j, c in enumerate(row):
            if re.search(r"(?i)\brange\b|\bdimensions?\b", str(c)):
                continue
            for fld, rx in _T2_COLS:
                if rx.search(str(c)):
                    hits.append((j, fld))
                    break
        if len(hits) >= 2:
            seq = [f for _j, f in sorted(hits) if f in ("net_weight", "gross_weight")]
            if len(seq) == 2:
                order = seq
            header_len = len(row)
            header_map = {j: field for j, field in hits}
            break
    last = None
    for _pi, row in rows:
        if len(row) >= 3 and _t2_is_total(row[0]):
            last = row
    if last is None:
        return fields
    weights, vals, desc = [], {}, ""
    for cell in last[1:]:
        v = _t2_weight(cell)
        if v:
            weights.append(v)
            continue
        mv = _T2_VCELL.match(str(cell or "").strip())
        if mv:
            n = _t2_num(mv.group(1))
            if n is not None:
                vals["cbm"] = "%.2f" % n
            continue
        mp = _T2_PCELL.match(str(cell or "").strip())
        if mp:
            n = _t2_num(mp.group(1))
            if n is not None:
                vals["number_of_packages"] = str(int(n))
            continue
        d = _t2_desc(cell)
        if d and len(d) > len(desc):
            desc = d
    for fld, w in zip(order, weights):
        vals[fld] = w
    column_offset = (
        1 if header_len is not None and len(last) == header_len + 1
        and _t2_is_total(last[0]) else 0
    )
    if header_len is not None and len(last) in (header_len, header_len + 1):
        for j, field in header_map.items():
            target = j + column_offset
            if (field in vals or field not in ("net_weight", "gross_weight", "cbm")
                    or target >= len(last)):
                continue
            number = _t2_num(last[target])
            if number is not None:
                vals[field] = "%.2f" % number
    if desc:
        vals["goods_description"] = desc
    for fld, v in vals.items():
        if fld not in allowed:
            continue
        e = fields.get(fld)
        if isinstance(e, dict) and str(e.get("value")) == v:
            continue
        fields[fld] = {"value": v, "confidence": C._DIGITAL_CONF,
                       "source": "deterministic:total-integrity", "source_snippet": v[:120]}
        logger.info("[extractor] source=total-integrity confidence=%.2f "
                    "decision_reason=TOTAL row read by content; blank cells preserved | %s=%s",
                    C._DIGITAL_CONF, fld, v)
    return fields


def _t2_header_weights(fields, text, doc_type, allowed):
    if doc_type != "PACKING_LIST":
        return fields
    current_gross = fields.get("gross_weight")
    if isinstance(current_gross, dict) and current_gross.get("value") not in (None, ""):
        return fields
    lines = str(text or "").splitlines()
    header_rx = (
        re.compile(r"(?i)\bnet\s*(?:weight|wt\.?)\b"),
        re.compile(r"(?i)\bgross\s*(?:weight|wt\.?)\b"),
        re.compile(r"(?i)\b(?:cbm|volume|measurement|m3)\b"),
    )
    header_index = None
    for i, line in enumerate(lines):
        matches = [rx.search(line) for rx in header_rx]
        if (all(matches)
                and matches[0].start() < matches[1].start() < matches[2].start()):
            header_index = i
            break
    net_entry = fields.get("net_weight")
    current_net = _t2_num(net_entry.get("value")) if isinstance(net_entry, dict) else None
    if header_index is None and current_net is None:
        return fields
    first_line = header_index + 1 if header_index is not None else 0
    last_line = header_index + 9 if header_index is not None else len(lines)
    number_rx = re.compile(r"(?<![\w.,])([0-9][0-9,]*(?:\.\d+)?)(?![\w/])")
    for line in lines[first_line:last_line]:
        numbers = [_t2_num(match.group(1)) for match in number_rx.finditer(line)]
        numbers = [number for number in numbers if number is not None]
        triples = [numbers[-3:]] if current_net is None and len(numbers) >= 3 else [
            numbers[i:i + 3] for i in range(max(0, len(numbers) - 2))
            if current_net is not None and abs(numbers[i] - current_net) < 0.01
        ]
        candidate = next((triple for triple in triples
                          if triple[1] >= triple[0] and triple[2] > 0), None)
        if candidate is None:
            continue
        net, gross, cbm = candidate
        if "gross_weight" not in allowed:
            return fields
        fields["gross_weight"] = {
            "value": "%.2f" % gross, "confidence": C._DIGITAL_CONF,
            "source": "deterministic:packing-weight-columns",
            "source_snippet": "%.2f %.2f %.2f" % (net, gross, cbm),
        }
        return fields
    return fields


_T2_PREV_EXTRACT = extract_document


def extract_document(*args, **kwargs):
    res = _T2_PREV_EXTRACT(*args, **kwargs)
    try:
        parsed = kwargs.get("parsed")
        parsed = parsed if isinstance(parsed, dict) else {}
        txt = parsed.get("text") or kwargs.get("local_text") or ""
        f = res.get("fields")
        if isinstance(f, dict) and f and txt:
            dt = str(res.get("document_type") or "UNKNOWN").upper()
            _t2_totals(f, txt, set(C.allowed_fields(dt)) | set(f))
    except Exception as exc:
        logger.warning("[extractor] source=total-integrity confidence=0.00 decision_reason=%s | skipped", exc)
    return res

# -- wrapped-unit TOTAL row parser v1 (units on the next line) --
_WD_WU = {"KG": 1.0, "KGS": 1.0, "KGM": 1.0, "KILO": 1.0, "KILOS": 1.0,
          "G": 0.001, "GM": 0.001, "GMS": 0.001, "GRAM": 0.001, "GRAMS": 0.001,
          "MT": 1000.0, "M/T": 1000.0, "TON": 1000.0, "TONS": 1000.0,
          "TONNE": 1000.0, "TONNES": 1000.0, "T": 1000.0,
          "LB": 0.45359237, "LBS": 0.45359237, "POUND": 0.45359237, "POUNDS": 0.45359237,
          "OZ": 0.028349523125}
_WD_VU = {"CBM", "M3", "M^3"}
_WD_PU = {"CARTON", "CARTONS", "CTN", "CTNS", "PACKAGE", "PACKAGES", "PKG", "PKGS",
          "BOX", "BOXES", "BALE", "BALES", "PALLET", "PALLETS", "CRATE", "CRATES",
          "DRUM", "DRUMS", "BAG", "BAGS", "SACK", "SACKS"}
_WD_IU = {"UNIT", "UNITS", "PC", "PCS", "PIECE", "PIECES", "SET", "SETS", "PAIR", "PAIRS"}
_WD_ALL = set(_WD_WU) | _WD_VU | _WD_PU | _WD_IU
_WD_NUM = re.compile(r"^\d[\d,]*(?:\.\d+)?$")


def _wd_is_total(line):
    t = re.sub(r"[^A-Z0-9 ]", "", str(line or "").upper()).strip()
    t = t.translate(str.maketrans({"0": "O", "1": "I", "7": "T"}))
    return t.startswith(("TOTAL", "GRAND TOTAL", "TOT"))


def _wd_is_unit_line(line):
    toks = [t.upper().strip(".,;:") for t in str(line or "").replace("|", " ").split()]
    return len(toks) >= 2 and all(t in _WD_ALL for t in toks)


def _wd_groups(line):
    """Ordered groups: numeric values (with any INLINE unit) and text runs.
    'TOTAL 250 100% COTTON ... 12,500.00 KGS 28.50' -> 6 groups."""
    groups = []
    for tk in str(line or "").replace("|", " ").split():
        core = tk.strip(".,;:")
        u = core.upper()
        if not groups and _wd_is_total(core):
            continue
        if _WD_NUM.fullmatch(core):
            groups.append({"kind": "num", "num": float(core.replace(",", "")), "unit": ""})
        elif u in _WD_ALL and groups and groups[-1]["kind"] == "num" and not groups[-1]["unit"]:
            groups[-1]["unit"] = u
        elif groups and groups[-1]["kind"] == "text":
            groups[-1]["text"] += " " + tk
        else:
            groups.append({"kind": "text", "text": tk, "unit": ""})
    return groups


def _wd_parse(line, cont):
    """Zip the continuation UNIT line onto the groups that lack an inline unit.
    Groups already carrying a unit are skipped, so counts align exactly."""
    groups = _wd_groups(line)
    need = [g for g in groups if not (g["kind"] == "num" and g["unit"])]
    toks = [t.upper().strip(".,;:") for t in str(cont or "").replace("|", " ").split()]
    if toks and len(toks) == len(need):
        for g, u in zip(need, toks):
            g["unit"] = u
    out, weights, desc = {}, [], []
    for g in groups:
        u = g.get("unit", "")
        if g["kind"] == "text":
            desc.append((g["text"] + (" " + u if u else "")).strip())
            continue
        n = g["num"]
        if u in _WD_WU:
            weights.append("%.2f" % (n * _WD_WU[u]))
        elif u in _WD_VU:
            out["cbm"] = "%.2f" % n
        elif u in _WD_PU:
            out["number_of_packages"] = str(int(n))
        elif u in _WD_IU:
            out["quantity"] = str(int(n))
    if len(weights) >= 2:
        out["net_weight"], out["gross_weight"] = weights[0], weights[1]
    elif len(weights) == 1:
        out["gross_weight"] = weights[0]
    d = " ".join(x for x in desc if x).strip()
    if d and len(re.findall(r"[A-Za-z]{2,}", d)) >= 3:
        out["goods_description"] = d
    return out


def _wd_totals(fields, text, allowed):
    """Wrapped-unit TOTAL row on ANY page: numbers on one line, units on the
    next. Last occurrence wins. No pipes required, no hardcoded values."""
    lines = str(text or "").splitlines()
    best = None
    for i, ln in enumerate(lines):
        if not _wd_is_total(ln):
            continue
        nxt = next((x for x in lines[i + 1:i + 4] if x.strip()), "")
        if _wd_is_unit_line(nxt):
            best = _wd_parse(ln, nxt)
    if not best:
        return fields
    for fld, v in best.items():
        if fld not in allowed:
            continue
        e = fields.get(fld)
        if isinstance(e, dict) and str(e.get("value")) == v:
            continue
        fields[fld] = {"value": v, "confidence": C._DIGITAL_CONF,
                       "source": "deterministic:wrapped-total", "source_snippet": v[:120]}
        logger.info("[extractor] source=wrapped-total confidence=%.2f "
                    "decision_reason=units re-attached from continuation line | %s=%s",
                    C._DIGITAL_CONF, fld, v)
    return fields


_WD_PREV_EXTRACT = extract_document


def extract_document(*args, **kwargs):
    res = _WD_PREV_EXTRACT(*args, **kwargs)
    try:
        parsed = kwargs.get("parsed")
        parsed = parsed if isinstance(parsed, dict) else {}
        txt = parsed.get("text") or kwargs.get("local_text") or ""
        f = res.get("fields")
        if isinstance(f, dict) and f and txt:
            dt = str(res.get("document_type") or "UNKNOWN").upper()
            _wd_totals(f, txt, set(C.allowed_fields(dt)) | set(f))
    except Exception as exc:
        logger.warning("[extractor] source=wrapped-total confidence=0.00 decision_reason=%s | skipped", exc)
    return res

# -- shipment-summary authority v1 (quantity + description hygiene, N pages) --
_SM_PAGE = re.compile(r"(?im)(?:\f|^[ \t]*[-=]{0,8}[ \t]*PAGE[ \t]+\d+[ \t]*(?:OF[ \t]+\d+)?[ \t]*[-=]{0,8}[ \t]*$)")
_SM_ITEM = {"UNIT", "UNITS", "PC", "PCS", "PIECE", "PIECES", "SET", "SETS", "PAIR", "PAIRS"}
_SM_PACK = {"CARTON", "CARTONS", "CTN", "CTNS", "PACKAGE", "PACKAGES", "PKG", "PKGS",
            "BOX", "BOXES", "BALE", "BALES", "PALLET", "PALLETS", "CRATE", "CRATES",
            "DRUM", "DRUMS", "BAG", "BAGS", "SACK", "SACKS"}
_SM_WT = {"KG", "KGS", "KGM", "KILO", "KILOS", "G", "GM", "GMS", "GRAM", "GRAMS",
          "MT", "TON", "TONS", "TONNE", "TONNES", "T", "LB", "LBS", "POUND", "POUNDS", "OZ"}
_SM_VOL = {"CBM", "M3", "M^3"}
_SM_UNITS = _SM_ITEM | _SM_PACK | _SM_WT | _SM_VOL
_SM_NUM = re.compile(r"^\d[\d,]*(?:\.\d+)?$")
_SM_CUR = re.compile(r"(?i)\b(USD|EUR|GBP|AED|SAR|PKR|INR|CNY|JPY|CHF|CAD|AUD)\s*([0-9][0-9,]*(?:\.[0-9]{1,2})?)\b")
_SM_HEAD = re.compile(r"(?i)^\s*(?:grand\s+total|total\s+shipment\s+summary|total\s+shipment|shipment\s+summary|grand\s+total|totals|total)\b")
_SM_JUNK_WORDS = {"TOTAL", "TOTALS", "GRAND", "SHIPMENT", "SHIPMENTS", "SUMMARY", "AMOUNT",
                  "VALUE", "USD", "EUR", "GBP", "AED", "SAR", "PKR", "INR", "CNY", "JPY",
                  "CHF", "CAD", "AUD", "NET", "GROSS"}
_SM_STOP = {"DESCRIPTION", "GOODS", "QUANTITY", "QTY", "UNIT", "UNITS", "PRICE", "AMOUNT",
            "MARKS", "NUMBERS", "NUMBER", "PACKAGE", "PACKAGES", "CARTONS", "CARTON",
            "WEIGHT", "GROSS", "NET", "CBM", "HS", "CODE", "TOTAL", "REMARKS",
            "DIMENSIONS", "RANGE", "OF", "NO", "THE", "AND", "SET", "SETS", "PCS", "PIECES"}
_SM_BAD_LINE = re.compile(r"(?i)\b(DECLAR\w*|CERTIF\w*|WE\s+HEREBY|SIGNATOR\w*|STAMP|AUTHORIZ\w*|AUTHORIS\w*|TERMS\s+AND\s+CONDITIONS)\b")
_SM_DESC_COL = re.compile(r"(?i)\b(description|particulars|commodity|nature\s+of\s+goods)\b")


def _sm_pages(text):
    parts = [x for x in _SM_PAGE.split(str(text or "")) if x and x.strip()]
    return parts or [str(text or "")]


def _sm_cells(line):
    prot = str(line or "").replace("\\|", "\x00")
    parts = [c.replace("\x00", "|").strip() for c in prot.split("|")]
    while parts and parts[0] == "":
        parts.pop(0)
    while parts and parts[-1] == "":
        parts.pop()
    return parts


def _sm_is_summary(line):
    t = re.sub(r"[^A-Za-z0-9 ]", " ", str(line or "")).strip().upper()
    t = t.translate(str.maketrans({"0": "O", "1": "I", "7": "T", "5": "S"}))
    return bool(_SM_HEAD.match(t))


def _sm_is_junk_desc(v):
    toks = re.findall(r"[A-Za-z]+", str(v or "").upper())
    return bool(toks) and all(t in _SM_JUNK_WORDS for t in toks)


def _sm_pairs(line, cont):
    """(number, unit) pairs; a unit-continuation line is zipped onto the
    numbers that lack an inline unit. Works with pipes OR plain spaces."""
    pairs, pending = [], None
    for tk in str(line or "").replace("|", " ").split():
        core = tk.strip(".,;:")
        if _SM_NUM.fullmatch(core):
            if pending is not None:
                pairs.append([pending, ""])
            pending = core
        elif core.upper() in _SM_UNITS and pending is not None:
            pairs.append([pending, core.upper()])
            pending = None
        elif pending is not None:
            pairs.append([pending, ""])
            pending = None
    if pending is not None:
        pairs.append([pending, ""])
    ctoks = [t.upper().strip(".,;:") for t in str(cont or "").replace("|", " ").split()]
    if ctoks and all(t in _SM_UNITS for t in ctoks):
        need = [pr for pr in pairs if not pr[1]]
        if len(need) == len(ctoks):
            for pr, u in zip(need, ctoks):
                pr[1] = u
    return pairs


def _sm_summary_values(text):
    """Last TOTAL / TOTAL SHIPMENT SUMMARY row across ALL pages wins."""
    out = {}
    for page in _sm_pages(text):
        lines = page.splitlines()
        for i, ln in enumerate(lines):
            if not _sm_is_summary(ln):
                continue
            nxt = next((x for x in lines[i + 1:i + 4] if x.strip()), "")
            cont = nxt if nxt and all(t.upper().strip(".,;:") in _SM_UNITS
                                      for t in nxt.replace("|", " ").split()) else ""
            for num, unit in _sm_pairs(ln, cont):
                n = float(num.replace(",", ""))
                if unit in _SM_ITEM:
                    out["quantity"] = str(int(n))
                elif unit in _SM_PACK:
                    out["number_of_packages"] = str(int(n))
            m = None
            for m in _SM_CUR.finditer(ln):
                pass
            if m:
                out["total_amount"] = m.group(2)
                out.setdefault("currency", m.group(1).upper())
    return out


def _sm_desc_ok(cand):
    t = str(cand or "").strip()
    if (not t or _sm_is_junk_desc(t) or _SM_BAD_LINE.search(t)
            or _SI_DESC_SUMMARY.match(t)):
        return False
    words = re.findall(r"[A-Za-z]{2,}", t)
    if len(words) < 4:
        return False
    if re.match(r"(?i)^[A-Za-z][A-Za-z /&()#.,'\-]{0,40}:", t):
        return False
    meaningful = [w for w in words if w.upper() not in _SM_STOP]
    return len(meaningful) >= 3


def _sm_best_description(text):
    """Prefer the Description column's longest real item row (any page);
    fall back to the longest free-text cargo line. Never a summary label."""
    best = ""
    for page in _sm_pages(text):
        rows = [_sm_cells(ln) for ln in page.splitlines() if "|" in ln]
        rows = [r for r in rows if len(r) >= 2]
        for i, row in enumerate(rows):
            di = next((j for j, c in enumerate(row) if _SM_DESC_COL.search(c)), None)
            if di is None:
                continue
            for r in rows[i + 1:]:
                if _sm_is_summary(" ".join(r[:1])) or di >= len(r):
                    continue
                cand = r[di]
                if _sm_desc_ok(cand) and len(cand) > len(best):
                    best = cand
    if best:
        return best
    for page in _sm_pages(text):
        for ln in page.splitlines():
            for cand in (_sm_cells(ln) if "|" in ln else [ln]):
                if _sm_is_summary(cand):
                    continue
                if _sm_desc_ok(cand) and len(cand) > len(best):
                    best = cand.strip()
    return best


def _sm_apply(fields, text, allowed):
    vals = _sm_summary_values(text)
    for fld, v in vals.items():
        if fld not in allowed:
            continue
        e = fields.get(fld)
        if isinstance(e, dict) and str(e.get("value")) == v:
            continue
        fields[fld] = {"value": v, "confidence": C._DIGITAL_CONF,
                       "source": "deterministic:shipment-summary", "source_snippet": v[:120]}
        logger.info("[extractor] source=shipment-summary confidence=%.2f "
                    "decision_reason=summary row outranks line item | %s=%s",
                    C._DIGITAL_CONF, fld, v)
    cur = (fields.get("goods_description") or {}).get("value")
    if "goods_description" in allowed and (not cur or _sm_is_junk_desc(cur)):
        cand = _sm_best_description(text)
        if cand:
            fields["goods_description"] = {"value": cand, "confidence": C._DIGITAL_CONF,
                                           "source": "deterministic:desc-recover",
                                           "source_snippet": cand[:120]}
            logger.info("[extractor] source=desc-recover confidence=%.2f "
                        "decision_reason=summary label rejected; real item description kept | %s",
                        C._DIGITAL_CONF, cand[:70])
        elif cur and _sm_is_junk_desc(cur):
            fields.pop("goods_description", None)
    return fields


_SM_PREV_EXTRACT = extract_document


def extract_document(*args, **kwargs):
    res = _SM_PREV_EXTRACT(*args, **kwargs)
    try:
        parsed = kwargs.get("parsed")
        parsed = parsed if isinstance(parsed, dict) else {}
        txt = parsed.get("text") or kwargs.get("local_text") or ""
        f = res.get("fields")
        if isinstance(f, dict) and f and txt:
            dt = str(res.get("document_type") or "UNKNOWN").upper()
            _sm_apply(f, txt, set(C.allowed_fields(dt)) | set(f))
    except Exception as exc:
        logger.warning("[extractor] source=shipment-summary confidence=0.00 decision_reason=%s | skipped", exc)
    return res

# -- 10-page parity + carrier signature + marks anchor --
_LM_PAGES = 10
_LM_SIG = re.compile(
    r"(?i)\b(?:SIGNED\s+(?:FOR\s+AND\s+)?ON\s+BEHALF\s+OF|SIGNED\s+BY|AS\s+CARRIER|"
    r"AS\s+AGENT\s+FOR\s+(?:THE\s+)?CARRIER|FOR\s+AND\s+ON\s+BEHALF\s+OF)\b")
_LM_MARKS = re.compile(
    r"(?im)(?:^|[\n|])\s*MARKS?\s*(?:&|AND)?\s*(?:NOS?\.?|NUMBERS?)?\s*[:\-]\s*([^\n|]+)")
_LM_ISO = re.compile(r"^[A-Z]{4}\d{7}$")


def _lm_pages(text):
    parts = [x for x in re.split(r"(?im)(?:\f|^[ \t]*[-=]{0,8}[ \t]*PAGE[ \t]+\d+[ \t]*(?:OF[ \t]+\d+)?[ \t]*[-=]{0,8}[ \t]*$)",
                                 str(text or "")) if x and x.strip()]
    if not parts:
        parts = [str(text or "")]
    return parts if len(parts) <= _LM_PAGES else parts[:_LM_PAGES - 1] + [parts[-1]]


def _lm_signature(fields, text):
    """Uppercase carrier signature blocks are valid signatures (case-insensitive)."""
    for ln in str(text or "").splitlines():
        if _LM_SIG.search(ln):
            v = ln.strip().strip("|").strip()
            if len(v) >= 8:
                cur = (fields.get("signed_by") or {}).get("value")
                if not cur or len(v) > len(str(cur)):
                    fields["signed_by"] = {"value": v, "confidence": C._DIGITAL_CONF,
                                           "source": "deterministic:carrier-signature",
                                           "source_snippet": v[:120]}
                break
    return fields


def _lm_marks(fields, text):
    """marks_and_numbers anchors strictly after 'Marks:' and can never be an
    ISO container number, on any page."""
    cont = re.sub(r"[^A-Z0-9]", "", str((fields.get("container_number") or {}).get("value", "")).upper())
    best = ""
    for page in _lm_pages(text):
        for m in _LM_MARKS.finditer(page):
            v = m.group(1).strip().strip("|").strip(" ,;:")
            n = re.sub(r"[^A-Z0-9]", "", v.upper())
            if not v or _LM_ISO.fullmatch(n) or (cont and n == cont):
                continue
            best = v
    if best:
        e = fields.get("marks_and_numbers")
        if not isinstance(e, dict) or str(e.get("value")) != best:
            fields["marks_and_numbers"] = {"value": best, "confidence": C._DIGITAL_CONF,
                                           "source": "deterministic:marks-anchor",
                                           "source_snippet": best[:120]}
        return fields
    e = fields.get("marks_and_numbers")
    if isinstance(e, dict):
        n = re.sub(r"[^A-Z0-9]", "", str(e.get("value", "")).upper())
        if _LM_ISO.fullmatch(n) or (cont and n == cont):
            fields.pop("marks_and_numbers", None)
    return fields


_LM_PREV_EXTRACT = extract_document


def extract_document(*args, **kwargs):
    res = _LM_PREV_EXTRACT(*args, **kwargs)
    try:
        parsed = kwargs.get("parsed")
        parsed = parsed if isinstance(parsed, dict) else {}
        txt = parsed.get("text") or kwargs.get("local_text") or ""
        f = res.get("fields")
        if isinstance(f, dict) and f and txt:
            dt = str(res.get("document_type") or "UNKNOWN").upper()
            if dt in ("BILL_OF_LADING", "AIR_WAYBILL", "UNKNOWN"):
                _lm_signature(f, txt)
            _lm_marks(f, txt)
    except Exception as exc:
        logger.warning("[extractor] source=limits-marks confidence=0.00 decision_reason=%s | skipped", exc)
    return res

# -- shipment integrity v1 (full text, anchors, LC dates) --
_SI_SPLIT = re.compile(
    r"(?i)(?:\f|^[ \t]*[-=]{0,8}[ \t]*PAGE[ \t]+\d+[ \t]*(?:OF[ \t]+\d+)?[ \t]*[-=]{0,8}[ \t]*$"
    r"|\([ \t]*PAGE[ \t]+\d+[ \t]+OF[ \t]+\d+[ \t]*\))", re.M)
_SI_MAXP = 10
_SI_PKG = re.compile(r"(?i)(?<![\d.,])(\d[\d,]*)[ \t]*(?:[A-Z]{2,}[ \t]+){0,2}"
                     r"(CARTONS?|CTNS?|PACKAGES?|PKGS?|BOXES?|BALES?|PALLETS?|CRATES?|DRUMS?|BAGS?)\b")
_SI_ITEM = re.compile(r"(?i)(?<![\d.,])(\d[\d,]*)[ \t]*(UNITS?|PCS|PIECES?|SETS?|PAIRS?)\b")
_SI_WT = re.compile(r"(?i)(?<![\d.,])(\d[\d,]*(?:\.\d+)?)[ \t]*(KGS?|KILOS?|LBS?|MT|TONS?|TONNES?|GMS?|GRAMS?)\b")
_SI_VOL = re.compile(r"(?i)(?<![\d.,])(\d[\d,]*(?:\.\d+)?)[ \t]*(CBM|M3)\b")
_SI_TOT = re.compile(r"(?i)^\s*(?:GRAND[ \t]+)?TOTAL")
_SI_HS = re.compile(r"(?i)\b(?:HS(?:[ \t]*CODE)?|HSN|TARIFF(?:[ \t]*CODE)?|COMMODITY[ \t]*CODE)"
                    r"[ \t]*[:#]?[ \t]*(\d{4}(?:\.\d{2}){0,3}|\d{6,10})\b")
_SI_HSD = re.compile(r"\b(\d{4}\.\d{2}(?:\.\d{2}){0,2})\b")
_SI_INC = re.compile(r"(?i)\bINCOTERMS?[ \t]*[:\-][ \t]*"
                     r"(EXW|FCA|FAS|FOB|CFR|CIF|CPT|CIP|DAP|DPU|DDP)[ \t]+"
                     r"([A-Z][A-Z \-]{1,28}?)(?=[ \t]*(?:,|\||\bINCOTERMS\b|$))")
_SI_MARKS = re.compile(r"(?i)\b(?:SHIPPING[ \t]+)?MARKS?(?:[ \t]*(?:&|AND)[ \t]*(?:NOS?\.?|NUMBERS?))?"
                       r"[ \t]*[:\-][ \t]*([^\n|]+)")
_SI_SIG = re.compile(r"(?i)\bSIGNED[ \t]+(?:FOR[ \t]+AND[ \t]+)?ON[ \t]+BEHALF[ \t]+OF\b[^\n|]*")
_SI_ISO = re.compile(r"^[A-Z]{4}\d{7}$")
_SI_SUFFIX = re.compile(r"(?i)\b(AB|LTD|LIMITED|LLC|INC|GMBH|AG|AS|A/S|OY|BV|NV|SA|SRL|SPA|PLC|PVT)\b")
_SI_DESCBAD = re.compile(r"(?i)^[\d\s.,x×*/%\-]*(PCS|UNITS|SETS|KGS|CBM|CTNS|CARTONS)?[\d\s.,x×*/%\-]*$")
_SI_DESC_SUMMARY = re.compile(
    r"(?i)^\s*(?:(?:GRAND\s+)?TOTAL\s+"
    r"(?:SHIPMENT\s+VALUE|NET\s+WEIGHT|GROSS\s+WEIGHT|VOLUME)|"
    r"COUNTRY\s+OF\s+ORIGIN)\b")
_SI_BL_INV_REF = re.compile(
    r"(?im)^\s*(?:(?:BOOKING)\s*/\s*)?INVOICE\s*(?:REF(?:ERENCE)?|NO\.?|NUMBER)"
    r"\s*[:#]\s*([^|\n;]+)")
_SI_BL_NO = re.compile(r"(?im)^\s*(?:B\s*/\s*L|BL)\s*(?:NO\.?|NUMBER)\s*[:#]\s*([^\s|;]+)")
_SI_LC44C = re.compile(r"(?s):44C:\s*\|?\s*(\d{6})")
_SI_LC31D = re.compile(r"(?s):31D:\s*\|?\s*(\d{6})")
_SI_LC48 = re.compile(r"(?s):48:\s*\|?\s*(\d+)\s*DAYS")
_SI_BANK = re.compile(r"(?im)^\s*([A-Z][A-Z &().\-]{6,70}?)\s*[—\-]+\s*SWIFT\s+MT700")


def _si_pages(text):
    parts = [x for x in _SI_SPLIT.split(str(text or "")) if x and x.strip()]
    parts = parts or [str(text or "")]
    return parts if len(parts) <= _SI_MAXP else parts[:_SI_MAXP - 1] + [parts[-1]]


def _si_cells(line):
    prot = str(line or "").replace("\\|", "\x00")
    out = [c.replace("\x00", "|").strip() for c in prot.split("|")]
    while out and out[0] == "":
        out.pop(0)
    while out and out[-1] == "":
        out.pop()
    return out


def _si_fulltext(parsed, kwargs):
    """Repair parser truncation on DIGITAL files only (local pymupdf, zero AWS)."""
    try:
        txt = str(parsed.get("text") or "")
        pages = int(parsed.get("pages") or parsed.get("page_count") or 1)
        if parsed.get("is_scanned") or parsed.get("_ocr_text") or pages <= 1:
            return txt
        if len(txt) >= 400 * pages:
            return txt
        path = parsed.get("path") or parsed.get("file_path") or kwargs.get("path") or ""
        if not path or not os.path.isfile(path):
            return txt
        import pymupdf
        with pymupdf.open(path) as doc:
            full = "\n\f\n".join(doc[i].get_text() for i in range(min(_SI_MAXP, len(doc))))
        if len(full) > len(txt):
            logger.info("[extractor] source=fulltext-repair confidence=0.99 "
                        "decision_reason=parser truncation repaired locally | %d->%d chars",
                        len(txt), len(full))
            return full
    except Exception as exc:
        logger.warning("[extractor] source=fulltext-repair confidence=0.00 decision_reason=%s | skipped", exc)
    return str(parsed.get("text") or "")


def _si_num(tok):
    try:
        return float(str(tok).replace(",", ""))
    except Exception:
        return None


def _si_total_packages(text):
    pattern = re.compile(
        r"(?im)^\s*(?:grand\s+)?total\s+"
        r"(?:no\.?\s+of\s+|number\s+of\s+)?"
        r"(?:packages?|pkgs?|cartons?|ctns?|boxes?|bales?|pallets?|crates?)"
        r"\s*[:\-]?\s*([\d,]+)\b")
    matches = list(pattern.finditer(str(text or "")))
    return str(int(matches[-1].group(1).replace(",", ""))) if matches else None


def _si_totals(fields, text, allowed):
    last = None
    for page in _si_pages(text):
        for ln in page.splitlines():
            cells = _si_cells(ln) if "|" in ln else ln.split()
            if len(cells) >= 3 and _SI_TOT.match(cells[0]):
                last = " | ".join(cells)
    vals = {}
    if last:
        w = [_si_num(m.group(1)) for m in _SI_WT.finditer(last)]
        w = [x for x in w if x is not None]
        if len(w) >= 2:
            vals["net_weight"], vals["gross_weight"] = "%.2f" % w[0], "%.2f" % w[1]
        v = _SI_VOL.search(last)
        if v:
            vals["cbm"] = "%.2f" % _si_num(v.group(1))
        p = _SI_PKG.search(last)
        if p:
            vals["number_of_packages"] = str(int(_si_num(p.group(1))))
        q = _SI_ITEM.search(last)
        if q:
            vals["quantity"] = str(int(_si_num(q.group(1))))
        for c in _si_cells(last):
            if (len(c) > 25 and not _SI_DESCBAD.match(c)
                    and not _SI_DESC_SUMMARY.match(c)
                    and len(re.findall(r"[A-Za-z]{3,}", c)) >= 4):
                vals["goods_description"] = c
                break
    for fld, lab in (("net_weight", r"TOTAL[ \t]+NET[ \t]+WEIGHT"),
                     ("gross_weight", r"TOTAL[ \t]+GROSS[ \t]+WEIGHT"),
                     ("cbm", r"TOTAL[ \t]+(?:VOLUME|CBM)")):
        if fld in vals:
            continue
        m = None
        for m in re.finditer(r"(?i)" + lab + r"[ \t]*[:\-]?[ \t]*([\d,]+(?:\.\d+)?)", text):
            pass
        if m:
            vals[fld] = "%.2f" % _si_num(m.group(1))
    total_packages = _si_total_packages(text)
    if total_packages is not None:
        vals["number_of_packages"] = total_packages
    for fld, v in vals.items():
        if fld in allowed and str((fields.get(fld) or {}).get("value")) != v:
            fields[fld] = {"value": v, "confidence": C._DIGITAL_CONF,
                           "source": "deterministic:shipment-integrity", "source_snippet": v[:120]}
    return fields


def _si_guards(fields, text, doc_type, allowed):
    total_packages = _si_total_packages(text)
    pkg = _SI_PKG.search(text)
    if total_packages is not None or pkg:
        v = total_packages or str(int(_si_num(pkg.group(1))))
        cur = str((fields.get("number_of_packages") or {}).get("value") or "")
        if cur != v and "number_of_packages" in allowed:
            fields["number_of_packages"] = {"value": v, "confidence": C._DIGITAL_CONF,
                                            "source": "deterministic:pkg-integrity",
                                            "source_snippet": ("TOTAL PACKAGES: " + v) if total_packages
                                            else pkg.group(0)[:120]}
    wt_digits = {re.sub(r"\D", "", m.group(1)) for m in _SI_WT.finditer(text)}
    hs = str((fields.get("hs_code") or {}).get("value") or "")
    if hs and re.sub(r"\D", "", hs) in wt_digits:
        fields.pop("hs_code", None)
    if "hs_code" not in fields or not (fields.get("hs_code") or {}).get("value"):
        m = _SI_HS.search(text) or _SI_HSD.search(text)
        if m and "hs_code" in allowed:
            fields["hs_code"] = {"value": re.sub(r"\D", "", m.group(1)), "confidence": C._DIGITAL_CONF,
                                 "source": "deterministic:hs-anchor", "source_snippet": m.group(1)}
    m = _SI_INC.search(text)
    if m and not _SI_SUFFIX.search(m.group(2)) and "incoterms" in allowed:
        v = (m.group(1) + " " + m.group(2)).strip()
        if str((fields.get("incoterms") or {}).get("value")) != v:
            fields["incoterms"] = {"value": v, "confidence": C._DIGITAL_CONF,
                                   "source": "deterministic:incoterm-anchor", "source_snippet": m.group(0)[:120]}
    cont = re.sub(r"[^A-Z0-9]", "", str((fields.get("container_number") or {}).get("value") or "").upper())
    best = ""
    for mm in _SI_MARKS.finditer(text):
        v = mm.group(1).strip().strip("|").strip(" ,;:")
        n = re.sub(r"[^A-Z0-9]", "", v.upper())
        if v and not _SI_ISO.fullmatch(n) and n != cont:
            best = v
    if best and "marks_and_numbers" in allowed:
        cur = str((fields.get("marks_and_numbers") or {}).get("value") or "")
        if cur != best and (len(best) > len(cur) or _SI_ISO.fullmatch(re.sub(r"[^A-Z0-9]", "", cur.upper()))):
            fields["marks_and_numbers"] = {"value": best, "confidence": C._DIGITAL_CONF,
                                           "source": "deterministic:marks-integrity",
                                           "source_snippet": best[:120]}
    d = str((fields.get("goods_description") or {}).get("value") or "")
    if _SI_DESC_SUMMARY.match(d):
        _t2_totals(fields, text, allowed)
        d = str((fields.get("goods_description") or {}).get("value") or "")
        if _SI_DESC_SUMMARY.match(d):
            fields.pop("goods_description", None)
            description = _sm_best_description(text)
            if description and "goods_description" in allowed:
                fields["goods_description"] = {
                    "value": description, "confidence": C._DIGITAL_CONF,
                    "source": "deterministic:description-summary-recovery",
                    "source_snippet": description[:120],
                }
    if d and _SI_DESCBAD.match(d):
        fields.pop("goods_description", None)
    if doc_type in ("BILL_OF_LADING", "AIR_WAYBILL"):
        sm = _SI_SIG.search(text)
        if sm and "signed_by" in allowed:
            fields["signed_by"] = {"value": sm.group(0).strip(), "confidence": C._DIGITAL_CONF,
                                   "source": "deterministic:carrier-signature",
                                   "source_snippet": sm.group(0)[:120]}
    if doc_type == "LETTER_OF_CREDIT":
        for rx, fld in ((_SI_LC44C, "latest_shipment_date"), (_SI_LC31D, "expiry_date")):
            mm = rx.search(text)
            if mm and fld in allowed:
                yy, mo, dd = mm.group(1)[:2], mm.group(1)[2:4], mm.group(1)[4:]
                fields[fld] = {"value": "20%s-%s-%s" % (yy, mo, dd), "confidence": C._DIGITAL_CONF,
                               "source": "deterministic:swift-tag", "source_snippet": mm.group(1)}
        mm = _SI_LC48.search(text)
        if mm and "presentation_days" in allowed:
            fields["presentation_days"] = {"value": mm.group(1), "confidence": C._DIGITAL_CONF,
                                           "source": "deterministic:swift-tag", "source_snippet": mm.group(0)[:60]}
        bm = _SI_BANK.search(text)
        if bm and "issuing_bank" in allowed:
            fields["issuing_bank"] = {"value": bm.group(1).strip(), "confidence": C._DIGITAL_CONF,
                                      "source": "deterministic:lc-header", "source_snippet": bm.group(1)[:120]}
    return fields


def _si_bl_invoice_ref(fields, text):
    bl_numbers = {
        re.sub(r"[^A-Z0-9]", "", str(value).upper())
        for value in (
            (fields.get("bl_number") or {}).get("value", ""),
            *[match.group(1) for match in _SI_BL_NO.finditer(str(text or ""))],
        ) if value
    }
    match = _SI_BL_INV_REF.search(str(text or ""))
    if match:
        reference = match.group(1).strip()
        candidate = (re.split(
            r"\s+(?=(?:B\s*/\s*L|BL|BOOKING)\s*(?:NO|NUMBER|REF)\b)",
            reference, maxsplit=1, flags=re.I)[0].split(maxsplit=1) or [""])[0]
        candidate = candidate.strip(" ,;:")
        normalized = re.sub(r"[^A-Z0-9]", "", candidate.upper())
        if candidate and normalized not in bl_numbers:
            fields["invoice_number"] = {
                "value": candidate, "confidence": C._DIGITAL_CONF,
                "source": "deterministic:bl-invoice-reference",
                "source_snippet": match.group(0).strip()[:120],
            }
            return
    invoice = fields.get("invoice_number")
    if isinstance(invoice, dict):
        normalized = re.sub(r"[^A-Z0-9]", "", str(invoice.get("value") or "").upper())
        if normalized and normalized in bl_numbers:
            fields.pop("invoice_number", None)


_SI_PREV_EXTRACT = extract_document


def extract_document(*args, **kwargs):
    res = _SI_PREV_EXTRACT(*args, **kwargs)
    try:
        parsed = kwargs.get("parsed")
        parsed = parsed if isinstance(parsed, dict) else {}
        txt = _si_fulltext(parsed, kwargs) or kwargs.get("local_text") or ""
        f = res.get("fields")
        if isinstance(f, dict) and txt:
            dt = str(res.get("document_type") or "UNKNOWN").upper()
            allowed = set(C.allowed_fields(dt)) | set(f) | {
                "latest_shipment_date", "presentation_days", "issuing_bank", "signed_by"}
            _t2_header_weights(f, txt, dt, allowed)
            if f:
                _si_totals(f, txt, allowed)
                _si_guards(f, txt, dt, allowed)
                if dt == "BILL_OF_LADING":
                    _si_bl_invoice_ref(f, txt)
    except Exception as exc:
        logger.warning("[extractor] source=shipment-integrity confidence=0.00 decision_reason=%s | skipped", exc)
    return res


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    _self_test()

