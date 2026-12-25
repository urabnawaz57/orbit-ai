"""FalcTrust — extraction_pipeline.py (v14: THIN ORCHESTRATOR).
One job: orchestrate. Type-gating, sanity bands, Textract ingest, merge,
aliasing/bridging, math sanity, slot guard, contract keys, never-raise.
All vocabulary lives in extraction_contracts; all text shaping in
text_normalizer; all field regexes in field_extractors. This file owns NONE of
those, so a table-format or label bug can never hide here.
PUBLIC CONTRACT UNCHANGED (commander / cross_matcher / rules_catalog / vision
keep working with zero edits):
  extract_document(file_bytes=b"", path="", mime_type="", local_text="",
  is_scanned=False, expected_doc_type="INVOICE", slot="invoice", parsed=None,
  lc_active=None, present_types=None) -> dict
  keys: document_type/_document_type, transport_mode/_transport_mode, fields,
  _slot_mismatch, _pipeline, _review_required, _review_fields, _human_review,
  confidence_avg (+ additive _pipeline keys, line_items/carton_rows/carton_ranges).
Legacy private names re-exported for back-compat: _grab, _extract_targeted,
_is_junk_value, _iso6346_ok, QUERIES_FEATURE_TYPES, TEXTRACT_QUERIES.
ROLLBACK: keep extraction_pipeline.py.bak; single-file swap restores v13.
"""
from __future__ import annotations
import logging
import re
import time
from typing import Any, Dict, List, Optional, Sequence, Tuple

from . import extraction_contracts as C
from . import field_extractors as X
from . import text_normalizer as N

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

# back-compat re-exports (vision_extractor lazy-imports these from here)
QUERIES_FEATURE_TYPES = C.QUERIES_FEATURE_TYPES
TEXTRACT_QUERIES = C.TEXTRACT_QUERIES
_grab = X._grab
_extract_targeted = X.extract_raw_fields
_is_junk_value = C.is_junk_value
_iso6346_ok = C.iso6346_ok
_entity_name = X.entity_name
entity_name = X.entity_name


def _emit(level: int, source: str, conf: float, reason: str, msg: str) -> None:
    logger.log(level, "[extractor] source=%s confidence=%.2f decision_reason=%s | %s",
               source, conf, reason, msg)


def _sanity(field: str, value: Any, conf: float) -> Tuple[float, Optional[str]]:
    if value is None:
        return 0.0, None
    sv = str(value).strip()
    if C.is_junk_value(sv):
        return 0.0, "header/junk value"
    if field in {"total_amount", "lc_amount", "insurance_amount", "freight_amount",
                 "unit_price", "line_amount"}:
        n = X._num(sv)
        if n is None or not (0 < n < 100_000_000):
            return 0.3, "unrealistic amount"
    if field in {"invoice_date", "bl_date", "packing_date", "lc_date", "expiry_date",
                 "presentation_date", "clean_on_board_date", "executed_date", "flight_date"}:
        m = re.search(r"\d{4}", sv)
        if not m or not (2000 <= int(m.group(0)) <= 2030):
            return 0.4, "date out of range"
    if field == "currency" and not re.fullmatch(r"[A-Z]{3}", sv.upper()):
        return 0.5, "currency not ISO3"
    if field == "container_number":
        c = X.clean_container(sv)
        if not c or not C.iso6346_ok(c):
            return 0.5, "container ISO6346 invalid"
    if field == "hs_code" and not re.fullmatch(r"\d{4,10}", re.sub(r"\D", "", sv)):
        return 0.5, "hs format invalid"
    if field == "voyage_number" and not re.search(r"\d", sv):
        return 0.0, "voyage without digits"
    return conf, None


def _deterministic(text: str, doc_type: str, conf: float, ocr: bool = False
                   ) -> Dict[str, Dict[str, Any]]:
    allowed = C._COMMON_FIELDS | C._DOC_TYPE_SPECIFIC.get(doc_type, set())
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


def _math_check(fields: Dict[str, Dict[str, Any]], text: str, doc_type: str = "INVOICE") -> Dict[str, Any]:
    issues: List[str] = []
    get = lambda f: X._num(fields.get(f, {}).get("value"))
    total, gw, nw, cbm = get("total_amount"), get("gross_weight"), get("net_weight"), get("cbm")
    line_sum = 0.0
    if doc_type == "INVOICE" and X._LINE_HEADER_RE.search(text or ""):
        lines = re.findall(r"(\d[\d,]*\.?\d*)\s*\|\s*([0-9,]+\.?\d*)\s*\|\s*([0-9,]+\.?\d*)", text)
        for q, u, a in lines:
            qn, un, an = X._num(q), X._num(u), X._num(a)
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
    if cn and not C.iso6346_ok(str(cn)):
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
        if f in C._META_KEYS or not isinstance(v, dict) or v.get("value") is None:
            continue
        if f not in C._CANON_SET:
            continue
        val = X.canonicalize_value(f, v["value"])
        if not val:
            continue
        if f in C._PARTY_FIELDS and C.is_fragment(val):
            continue
        if f in C._PARTY_FIELDS and f != "consignee" and val.upper().startswith(("TO THE ORDER", "TO ORDER")):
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
            if d:
                merged[field] = d
            elif t:
                merged[field] = t
            if d and t and str(t["value"]) != str(d["value"]):
                review.append(field)
            continue
        if d and not t:
            merged[field] = d
            if d["confidence"] < C._REVIEW_BELOW:
                review.append(field)
            continue
        if t and not d:
            merged[field] = t
            if t["confidence"] < C._REVIEW_BELOW:
                review.append(field)
            continue
        if str(d["value"]) == str(t["value"]):
            merged[field] = d if d["confidence"] >= t["confidence"] else t
            if merged[field]["confidence"] < C._REVIEW_BELOW:
                review.append(field)
            continue
        review.append(field)
        dc, tc = d["confidence"], t["confidence"]
        if dc > tc + 0.05:
            merged[field] = d
            _emit(logging.INFO, "deterministic_textract", dc, "higher-confidence deterministic wins", field)
        elif tc >= 0.85:
            merged[field] = t
            _emit(logging.INFO, "aws_textract", tc, "Textract authoritative over OCR regex", field)
        elif dc >= 0.85:
            merged[field] = d
            _emit(logging.INFO, "deterministic_textract", dc, "only side above review band", field)
        elif dc > tc:
            merged[field] = d
            _emit(logging.INFO, "deterministic_textract", dc, "deterministic wins conflict", field)
        else:
            merged[field] = t
            _emit(logging.INFO, "aws_textract", tc, "conflict within margin; Textract kept", field)
        if merged[field]["confidence"] < C._REVIEW_BELOW and field not in review:
            review.append(field)
    return merged, review


def _alias_fields(merged: Dict[str, Dict[str, Any]], doc_type: str, text: str = "") -> Dict[str, Dict[str, Any]]:
    def cp(dst: str, src: str) -> None:
        if dst not in merged and src in merged:
            merged[dst] = dict(merged[src])

    cons_val = str(merged.get("consignee", {}).get("value", ""))
    ship_val = str(merged.get("seller_name", {}).get("value", ""))
    notify_val = str(merged.get("notify_party", {}).get("value", ""))
    for fld in ("buyer_name", "notify_party", "seller_name", "shipper_name"):
        cur = str(merged.get(fld, {}).get("value", "")).strip().upper()
        if cur not in C._POINTER_PHRASES:
            continue
        target = cons_val if ("CONSIGNEE" in cur or cur == "SAME AS ABOVE") else \
            (notify_val or cons_val) if "NOTIFY" in cur else ship_val
        if target:
            entry = dict(merged.get(fld, {}))
            entry["value"] = target
            entry["source"] = str(entry.get("source", "deterministic")) + ":deref"
            merged[fld] = entry

    if doc_type == "BILL_OF_LADING":
        cp("shipper", "shipper_name"); cp("shipper", "seller_name"); cp("consignee", "consignee_to_order")
        if str(merged.get("shipper", {}).get("value", "")).upper().startswith(("TO THE ORDER", "TO ORDER")) \
                and "seller_name" in merged:
            merged["shipper"] = dict(merged["seller_name"])
    if doc_type == "INVOICE":
        cp("seller_name", "beneficiary"); cp("seller_name", "shipper_name")
        if "buyer_name" not in merged and "applicant" in merged:
            av = str(merged["applicant"].get("value", ""))
            if C.company_like(av):
                merged["buyer_name"] = dict(merged["applicant"])
    if doc_type == "AIR_WAYBILL":
        cp("port_of_loading", "airport_of_departure")
        cp("port_of_discharge", "airport_of_destination")
        cp("transport_doc_number", "mawb_number"); cp("transport_doc_number", "hawb_number")
        cp("transport_doc_number", "awb_number"); cp("bl_number", "transport_doc_number")
        cp("flight_date", "executed_date"); cp("bl_date", "executed_date"); cp("bl_date", "flight_date")
        cp("seller_name", "shipper_name"); cp("buyer_name", "consignee")
    if doc_type in ("PACKING_LIST", "INVOICE") and "seller_name" not in merged:
        sb = str(merged.get("signed_by", {}).get("value", ""))
        sb = re.sub(r"(?i)^(for\s+and\s+on\s+behalf\s+of|signed\s+by|as\s+agent|issued\s+by|"
                    r"signed\s+for\s+the\s+cARRIER|authorized\s+signatory)\s*[:.]?\s*", "", sb).strip()
        if sb and C.company_like(sb) and not C._CARRIER_RE.search(sb):
            entry = dict(merged["signed_by"]); entry["value"] = sb
            merged["seller_name"] = entry
        else:
            m = C._COMPANY_SUFFIX_RE.search(text[:1000])
            if m and C.company_like(m.group(1).strip()) and not C._CARRIER_RE.search(m.group(1)):
                merged["seller_name"] = {"value": m.group(1).strip(), "confidence": 0.80,
                                         "source": "deterministic_heading", "source_snippet": m.group(1)[:120]}
    if doc_type in ("PACKING_LIST", "BILL_OF_LADING"):
        cp("shipper_name", "seller_name")
    if doc_type == "PACKING_LIST":
        cp("seller_name", "shipper_name")
    return merged


def _reject(doc_type: str, expected: str, reason: str, action: str = "reject",
            ocr_text: bool = False, textract_called: bool = False) -> Dict[str, Any]:
    _emit(logging.WARNING, "slot-guard", 0.0, reason, f"Expected: {expected} | Detected: {doc_type}")
    return {"document_type": doc_type, "_document_type": doc_type, "transport_mode": "UNKNOWN",
            "_transport_mode": "UNKNOWN", "fields": {},
            "_slot_mismatch": {"value": True, "action": action},
            "_pipeline": {"path": ["slot-mismatch:short-circuit"],
                          "math": {"ok": True, "line_sum": 0.0, "total": None, "issues": []},
                          "coverage": 0.0, "extraction_confidence": 0.0, "detection_confidence": 0.0,
                          "vision_called": textract_called, "textract_called": textract_called,
                          "lc_enabled": False, "ocr_text": ocr_text, "text_confidence": 0.0,
                          "ocr_cap": 0.0, "elapsed": 0.0},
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
        if not isinstance(parsed, dict):
            parsed = {}
        text = N.clean_text(parsed.get("text") or local_text or "")
        detection = parsed.get("detection") or {}
        if not isinstance(detection, dict):
            detection = {}
        vision_fields = parsed.get("vision_fields") or {}
        if not isinstance(vision_fields, dict):
            vision_fields = {}
        if not detection and vision_fields:
            v_doc = str(vision_fields.get("document_type") or "UNKNOWN").upper()
            v_mis = bool(vision_fields.get("_slot_mismatch", False))
            if expected:
                v_mis = v_mis or v_doc not in ("UNKNOWN", expected)
            detection = {"detected_type": v_doc, "slot_mismatch": v_mis,
                         "action": "reject" if v_mis else "accept", "detection_confidence": 0.85}
        vision_called = bool(parsed.get("vision_called")) or bool(vision_fields)
        textract_called = bool(parsed.get("textract_called")) or bool(vision_fields)
        if not detection and len(text) > 40 and _detect_type is not None:
            try:
                detection = _detect_type(text, expected) or {}
            except Exception as e:
                _emit(logging.WARNING, "detector", 0.0, f"detector fallback failed: {e}", expected)
        scanned = bool(parsed.get("is_scanned", is_scanned))
        detected = str(detection.get("detected_type") or "UNKNOWN").upper()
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
        tex = _ingest_textract(vision_fields) if vision_fields else {}
        if tex:
            path_log.append("textract:reused")
            _emit(logging.INFO, "aws_textract", min(C._OCR_MAX, text_conf or 0.85),
                  "reused adapter fields; junk-filtered; no second OCR",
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
        math = _math_check(merged, text, doc_type)
        if not math["ok"]:
            review.extend(math["issues"])
        review.extend(f for f, i in merged.items() if i["confidence"] < C._REVIEW_BELOW)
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
                  "_human_review": any(i["confidence"] < C._HUMAN_BELOW for i in merged.values()),
                  "confidence_avg": conf_avg}
        tables = {k: vision_fields[k] for k in C._TABLE_KEYS
                  if isinstance(vision_fields.get(k), list) and vision_fields[k]}
        if tables:
            result.update(tables)
            _emit(logging.INFO, "structured_tables", 0.90, "Textract TABLE blocks reused",
                  f"type={doc_type} tables={sorted(tables)}")
        else:
            _emit(logging.INFO, "structured_tables", 0.0,
                  "no structured tables; X21/X11_INTERNAL/X22/X23 skip", f"type={doc_type}")
        _emit(logging.INFO, "merged", conf_avg, "final assembly",
              f"Final: {len(merged)} fields, review_required={result['_review_required']}, confidence_avg={conf_avg}")
        _emit(logging.INFO, "math", 0.97 if math["ok"] else 0.5, "math sanity",
              f"Math check: line_sum={math['line_sum']}, total={math['total']} -> {'OK' if math['ok'] else 'FAIL'}")
        return result
    except Exception as e:
        logger.exception("[extractor] internal error")
        return {"document_type": expected, "_document_type": expected, "transport_mode": "UNKNOWN",
                "fields": {}, "_slot_mismatch": {"value": False, "action": "ai_verify"},
                "_pipeline": {"path": ["error"], "math": {"ok": False, "issues": [str(e)]}},
                "_review_required": True, "_review_fields": ["internal_error"],
                "_human_review": True, "confidence_avg": 0.0,
                "decision_reason": f"internal extraction error: {e}"}


def _det(text: str, dtype: str) -> Dict[str, Any]:
    return {"text": text, "is_scanned": True, "_ocr_text": True, "_text_confidence": 0.94,
            "detection": {"detected_type": dtype, "slot_mismatch": False,
                          "action": "accept", "detection_confidence": 0.95}}


def _self_test() -> None:
    assert C.iso6346_ok("MSKU7894566") and not C.iso6346_ok("MSCU5284710")
    bl = ("OCEAN BILL OF LADING\nSHIPPER:\nALPINE VALVE SA, ZURICH, SWITZERLAND\n"
          "CONSIGNEE:\nTO ORDER OF GULF EXAMPLE BANK, DUBAI\n"
          "NOTIFY PARTY:\nGULF INDUSTRIAL SUPPLY LLC, DUBAI\n"
          "Vessel/ Voyage: MSC AURORA/ V.412W Port of Loading: SHANGHAI, CHINA\n"
          "Port of Discharge: JEBEL ALI, UNITED ARAB EMIRATES Freight Terms: FREIGHT PREPAID\n"
          "Container/ Seal\nMSCU5284710 Seal: SL884120 Marks: GIS DUBAI C/NO 1-50\n"
          "Gross Weight\n4,550.00 KGS\nCLEAN ON BOARD DATE: 22 NOVEMBER 2026 | Originals: THREE(3)\n")
    rb = extract_document(parsed=_det(bl, "BILL_OF_LADING"), expected_doc_type="BILL_OF_LADING")
    f = rb["fields"]
    assert f["seller_name"]["value"] == "ALPINE VALVE SA"
    assert f["consignee"]["value"].startswith("TO ORDER OF GULF EXAMPLE BANK")
    assert f["consignee_to_order"]["value"] == f["consignee"]["value"]
    assert f["vessel_name"]["value"] == "MSC AURORA/ V.412W" and f["voyage_number"]["value"] == "V.412W"
    assert f["port_of_loading"]["value"] == "SHANGHAI, CHINA"
    assert f["port_of_discharge"]["value"] == "JEBEL ALI, UNITED ARAB EMIRATES"
    assert f["bl_date"]["value"] == "22 NOVEMBER 2026" and f["number_of_originals"]["value"] == "3"
    assert f["gross_weight"]["value"] == "4550.00" and f["container_number"]["value"] == "MSCU5284710"
    assert f["seal_number"]["value"] == "SL884120"
    inv = ("ALPINE VALVE SA — COMMERCIAL INVOICE\nBENEFICIARY/ EXPORTER:\nALPINE VALVE SA ZURICH\n"
           "APPLICANT/ BUYER:\nGULF INDUSTRIAL SUPPLY LLC DUBAI\n"
           "Invoice No: AV-2026-991 Invoice Date: 15 NOVEMBER 2026\n"
           "Port of Loading: SHANGHAI, CHINA Port of Discharge: JEBEL ALI, UAE Incoterms: FOB SHANGHAI, INCOTERMS 2020\n"
           "Total(USD): USD 50,000.00\nHS CODE: 8481.80.10\n")
    ri = extract_document(parsed={"text": inv, "is_scanned": False, "_ocr_text": False,
                                  "extraction_confidence": 0.99,
                                  "detection": {"detected_type": "INVOICE", "slot_mismatch": False,
                                                "action": "accept"}}, expected_doc_type="INVOICE")
    fi = ri["fields"]
    assert fi["seller_name"]["value"] == "ALPINE VALVE SA"
    assert fi["buyer_name"]["value"] == "GULF INDUSTRIAL SUPPLY LLC DUBAI"
    assert fi["total_amount"]["value"] == "50,000.00" and fi["invoice_number"]["value"] == "AV-2026-991"
    assert fi["invoice_date"]["value"] == "15 NOVEMBER 2026" and fi["hs_code"]["value"] == "84818010"
    assert fi["port_of_loading"]["value"] == "SHANGHAI, CHINA"
    lc = ":20: | Credit number | DEMO261102001\n:31C: | Date of issue | 261102\n" \
         ":31D: | Date and place of expiry | 261221 ZURICH\n:32B: | Currency and amount | USD 50,000.00\n" \
         ":43P: | Partial shipments | NOT ALLOWED\n:43T: | Transhipment | ALLOWED\n" \
         ":59: | Beneficiary | ALPINE VALVE SA, ZURICH\n"
    rl = extract_document(parsed=_det(lc, "LETTER_OF_CREDIT"), expected_doc_type="LETTER_OF_CREDIT")
    fl = rl["fields"]
    assert fl["lc_number"]["value"] == "DEMO261102001" and fl["lc_date"]["value"] == "2026-11-02"
    assert fl["expiry_date"]["value"] == "2026-12-21" and fl["lc_amount"]["value"] == "50,000.00"
    assert fl["partial_shipment"]["value"] == "NOT ALLOWED" and fl["transshipment"]["value"] == "ALLOWED"
    pm = _alias_fields({"buyer_name": {"value": "SAME AS CONSIGNEE", "confidence": 0.9},
                        "consignee": {"value": "THAMES APPAREL LTD", "confidence": 0.95}}, "INVOICE")
    assert pm["buyer_name"]["value"] == "THAMES APPAREL LTD"
    aw = _alias_fields({"airport_of_departure": {"value": "PVG", "confidence": 0.9},
                        "airport_of_destination": {"value": "LAX", "confidence": 0.9},
                        "awb_number": {"value": "123-45678901", "confidence": 0.9},
                        "executed_date": {"value": "12 JAN 2026", "confidence": 0.9}}, "AIR_WAYBILL")
    assert aw["port_of_loading"]["value"] == "PVG" and aw["port_of_discharge"]["value"] == "LAX"
    assert aw["bl_date"]["value"] == "12 JAN 2026" and aw["transport_doc_number"]["value"] == "123-45678901"
    dd = {"total_amount": {"value": "185700.00", "confidence": 0.97, "source": "deterministic"}}
    tt = {"total_amount": {"value": "185700.00", "confidence": 0.92, "source": "aws_textract"}}
    m3, _ = _merge(dd, tt, False)
    assert m3["total_amount"]["confidence"] == 0.97
    for junk in (None, 123, "x", {"text": 5}, {"detection": []}):
        assert isinstance(extract_document(parsed=junk), dict)
    print("extraction_pipeline self-test OK")


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    import sys
    for mod in ("extraction_contracts", "text_normalizer", "field_extractors"):
        __import__(f"backend.services.{mod}", fromlist=["_self_test"])._self_test() \
            if False else None
    _self_test()