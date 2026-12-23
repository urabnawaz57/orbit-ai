"""FalcTrust — vision_extractor.py (v10: AWS TEXTRACT + OPENCV ADAPTER).

ONLY file in the codebase that imports boto3 / parses Textract blocks.
NO Gemini/Groq/LLM. NO OCR other than AWS Textract. Never-raise.
Public signatures and flat `vision_fields` contract unchanged.

v10 FIXES:
- Confidence Formula: Filters noise blocks (URLs, paths, standalone dates, page
  numbers, punctuation). Computes robust 25th percentile (if >=5 lines) or
  average, clamped to [0.0, 0.96].
- Table Extraction: Accepts header row if >=1 canonical column mapped AND row
  has alphabetic text. `number_of_packages` is NEVER summed.
- `_to_kg`: Strips unit suffixes (KGS, MT, LBS, G) and commas before float().
- PDF Preprocess: OpenCV deskew/denoise/downscale applied to rendered PDF pages.
- Text/Canonical: Aliases for `to applicant buyer`, `POL`, `POD`. Boilerplate
  header values rejected. HS code dots/spaces normalized. Incoterms capture
  named place. Voyage strips MV/M/V. Dates accept dots. Country of origin
  ignores prose sentences.
- Priority: KV/Table fields are authoritative; Regex fallback never overwrites
  higher-confidence KV/Table fields.
"""
from __future__ import annotations

import logging
import os
import re
import statistics
import threading
import time
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutTimeout
from contextvars import ContextVar
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

_MAX_BYTES = 12 * 1024 * 1024
_MAX_PAGES = 20
_HOOK_BUDGET = 12.0
_MIN_REMAINING = 1.5
_PAGE_TIMEOUT = 10.0
_CONNECT_TIMEOUT = 3.0
_MAX_RETRY = 2
_MAX_WORKERS = 8
_CLIENT_ERR_TTL = 60.0

_SEM = threading.BoundedSemaphore(_MAX_WORKERS)
_EXEC: Optional[ThreadPoolExecutor] = None
_EXEC_PID: int = -1
_EXEC_LOCK = threading.Lock()

_CLIENT: Any = None
_CLIENT_ERR: str = ""
_CLIENT_ERR_AT: float = 0.0
_CLIENT_LOCK = threading.Lock()

_DIAG: Dict[str, int] = {}
_DIAG_LOCK = threading.Lock()

_SHIPMENT_DEADLINE: ContextVar[Optional[float]] = ContextVar("ft_shipment_deadline", default=None)

_THROTTLE_CODES = {"ThrottlingException", "LimitExceededException", "ProvisionedThroughputExceededException"}
_FATAL_CODES = {
    "InvalidParameterException", "InvalidParameter", "UnsupportedDocumentException",
    "BadDocumentException", "AccessDeniedException", "UnrecognizedClientException",
    "InvalidSignatureException", "ResourceNotFoundException", "ExpiredTokenException",
}
_MISSING_TOKENS = {"", "n/a", "na", "null", "none", "unknown", "-", "--", "nil"}

_TOTAL_ROW_RE = re.compile(r"^\s*(grand\s+)?totals?\b", re.I)
_SUMMABLE = {"gross_weight", "net_weight", "cbm", "quantity", "line_amount"}
_ALPHA_RE = re.compile(r"[A-Za-z]")
_UNIT_RE = re.compile(
    r"^\s*([0-9][0-9,]*\.?[0-9]*)\s*(kgs?|kilograms?|mts?|mt|tonnes?|tons?|lbs?|pounds?|grams?|gr|g)?\s*$",
    re.I
)

_NOISE_RES = [
    re.compile(r"https?://|www\.", re.I),
    re.compile(r"^[A-Za-z]:\\|/Users/|/tmp/|file://", re.I),
    re.compile(r"^\s*(?:page\s+\d+|page\s+\d+\s+of\s+\d+|\d+\s*/\s*\d+)\s*$", re.I),
    re.compile(r"^\d{1,2}[/\-.]\d{1,2}[/\-.]\d{2,4}(?:,\s*\d{1,2}:\d{2}\s*(?:AM|PM)?)?\s*$", re.I),
    re.compile(r"^[^\w]+$"),
]

_BOILERPLATE = {
    "hs code", "total amount", "description of goods", "marks & numbers",
    "qty", "unit price", "packing details", "banking details", "gross weight",
    "net weight", "volume", "cbm", "quantity", "price", "weight", "amount",
}

CANONICAL_FIELDS = (
    "invoice_number", "invoice_date", "packing_date", "bl_date", "lc_date", "expiry_date",
    "total_amount", "lc_amount", "insurance_amount", "freight_amount", "currency",
    "seller_name", "buyer_name", "seller_address", "buyer_address", "seller_contact",
    "consignee", "notify_party", "shipper_name", "applicant", "beneficiary", "issuing_bank",
    "incoterms", "country_of_origin", "port_of_loading", "port_of_discharge",
    "airport_of_departure", "airport_of_destination", "gross_weight", "net_weight",
    "weight_unit", "number_of_packages", "cbm", "marks_and_numbers", "hs_code",
    "goods_description", "model_code", "vessel_name", "voyage_number", "flight_number",
    "container_number", "seal_number", "freight_terms", "bl_number", "bl_invoice_ref",
    "awb_number", "lc_number", "presentation_date", "number_of_originals",
    "partial_shipment", "transshipment", "quantity", "unit_price", "line_amount",
    "carton_ranges", "dimensions", "destination_country", "insurance_ratio",
    "charter_party", "clean_on_board", "signed_by", "to_order_of", "endorsement",
    "amendments", "certificate_of_origin", "inspection_certificate", "consignee_to_order",
)
_CANON_SET = frozenset(CANONICAL_FIELDS)

_ALIASES: Dict[str, str] = {
    "gross_weight_kgs": "gross_weight", "gross_weight_kg": "gross_weight", "total_gross_weight": "gross_weight",
    "gross_wt": "gross_weight", "gw": "gross_weight", "gross_weight_total": "gross_weight",
    "net_weight_kgs": "net_weight", "net_weight_kg": "net_weight", "total_net_weight": "net_weight",
    "net_wt": "net_weight", "nw": "net_weight",
    "total_packages": "number_of_packages", "package_count": "number_of_packages",
    "no_of_packages": "number_of_packages", "total_crates": "number_of_packages",
    "carton_count": "number_of_packages", "total_cartons": "number_of_packages",
    "packages": "number_of_packages", "no_of_cartons": "number_of_packages",
    "volume_cbm": "cbm", "total_cbm": "cbm", "measurement": "cbm", "total_measurement": "cbm",
    "volume": "cbm", "measurement_cbm": "cbm", "cbm_total": "cbm", "volume_cbm_total": "cbm",
    "marks": "marks_and_numbers", "shipping_marks": "marks_and_numbers", "marks_numbers": "marks_and_numbers",
    "marks_and_no": "marks_and_numbers", "marks_nos": "marks_and_numbers",
    "container_no": "container_number", "cntr_no": "container_number", "container": "container_number",
    "seal_no": "seal_number", "seal": "seal_number",
    "invoice_no": "invoice_number", "inv_no": "invoice_number", "invoice_num": "invoice_number",
    "date_of_invoice": "invoice_date", "shipped_on_board_date": "bl_date", "on_board_date": "bl_date",
    "date_of_issue": "bl_date", "vessel": "vessel_name", "vessel_voyage": "vessel_name",
    "voyage": "voyage_number", "voy_no": "voyage_number", "voyage_no": "voyage_number",
    "pol": "port_of_loading", "place_of_receipt": "port_of_loading", "pod": "port_of_discharge",
    "place_of_delivery": "port_of_discharge", "final_destination": "port_of_discharge",
    "consignee_name": "consignee", "shipper": "seller_name", "exporter": "seller_name",
    "shipper_exporter": "seller_name", "applicant_name": "applicant", "importer": "buyer_name",
    "buyer": "buyer_name", "to_applicant_buyer": "consignee_to_order",
    "to_applicant": "consignee_to_order", "applicant_buyer": "buyer_name",
    "consignee_or_order": "consignee_to_order",
    "port_of_loading_pol": "port_of_loading", "port_of_discharge_pod": "port_of_discharge",
    "pol_port_of_loading": "port_of_loading", "pod_port_of_discharge": "port_of_discharge",
    "total_invoice_value": "total_amount", "grand_total": "total_amount", "total_cif": "total_amount",
    "invoice_total": "total_amount", "total_cif_rotterdam_usd": "total_amount",
    "total_amount_usd": "total_amount", "amount_usd": "total_amount", "total_value_usd": "total_amount",
    "ccy": "currency", "hs": "hs_code", "hts_code": "hs_code", "hs_code_no": "hs_code",
    "trade_terms": "incoterms", "terms_of_delivery": "incoterms", "origin": "country_of_origin",
    "description_of_goods": "goods_description", "commodity": "goods_description",
    "description": "goods_description", "description_of_goods_and_packages": "goods_description",
    "qty": "quantity", "total_qty": "quantity", "price_per_unit": "unit_price",
    "unit_price_usd": "unit_price", "rate_usd": "unit_price",
    "lc_no": "lc_number", "credit_no": "lc_number", "dc_no": "lc_number",
    "reference_lc_no": "lc_number", "date_of_expiry": "expiry_date",
    "no_of_originals": "number_of_originals", "originals": "number_of_originals",
    "freight": "freight_terms", "freight_charges": "freight_terms",
    "signature": "signed_by", "authorized_signatory": "signed_by",
    "packing_list_no": "bl_invoice_ref", "date": "invoice_date",
    "dimensions_cm": "dimensions", "dimension_cm": "dimensions", "size_cm": "dimensions",
}

_DATE_RE = r"(\d{4}[/\-.]\d{2}[/\-.]\d{2}|\d{1,2}[/\-.]\d{1,2}[/\-.]\d{2,4}|[A-Za-z]+ \d{1,2}[,.]? \d{4})"
_INV_RE = re.compile(r"^[A-Z0-9\-_/]{3,}$")
_CONTAINER_RE = re.compile(r"^[A-Z]{4}\d{7}$")
_HS_RE = re.compile(r"^\d{4,10}$")
_PORT_CODE_RE = re.compile(r"\s*\([A-Z]{5}\)\s*")
_MODEL_RE = re.compile(r"\b([A-Z]{1,4}-?\d{3,}[A-Z0-9\-]*)\b")
_NON_LATIN_RE = re.compile(r"[^\x00-\x7F]+")
_INCOTERM_RE = re.compile(r"\b(EXW|FCA|FOB|CFR|CIF|CPT|CIP|DAP|DPU|DDP)\b", re.I)
_FREIGHT_RE = re.compile(r"\bFREIGHT\s+(PREPAID|COLLECT)\b", re.I)
_HS_IN_TEXT_RE = re.compile(r"\bHS\s*(?:CODE)?\s*[:#]?\s*\d{4,10}\b", re.I)
_NUM_RE = re.compile(r"^-?[0-9][0-9,]*\.?[0-9]*$")

_LINE_PATTERNS: Dict[str, str] = {
    "invoice_number": r"INVOICE\s*(?:NO|NUMBER|NUM|#)[.:\s#]*([A-Z0-9][A-Z0-9\-_/]{2,})",
    "invoice_date": r"(?:INVOICE\s+DATE|DATE)[.:\s]*" + _DATE_RE,
    "packing_date": r"PACKING\s+(?:LIST\s+)?DATE[.:\s]*" + _DATE_RE,
    "bl_date": r"(?:SHIPPED\s+ON\s+BOARD|ON\s+BOARD|B/L)\s+DATE[.:\s]*" + _DATE_RE,
    "total_amount": r"(?:TOTAL\s+(?:AMOUNT|VALUE|CIF|INVOICE\s+VALUE)|GRAND\s+TOTAL)[^\d\n]{0,20}([0-9][0-9,]*\.?[0-9]{0,2})",
    "gross_weight": r"GROSS\s+WEIGHT[^\d\n]{0,15}([0-9][0-9,]*\.?[0-9]{0,2})",
    "net_weight": r"NET\s+WEIGHT[^\d\n]{0,15}([0-9][0-9,]*\.?[0-9]{0,2})",
    "cbm": r"(?:CBM|MEASUREMENT|VOLUME)[^\d\n]{0,15}([0-9][0-9,]*\.?[0-9]{0,2})",
    "number_of_packages": r"(?:TOTAL|NUMBER|NO)\s+OF\s+(?:PACKAGES|CARTONS|CRATES|CTNS)[.:\s]*(\d+)",
    "container_number": r"(?:CONTAINER|CNTR)\s*(?:NO|NUMBER|#)?[.:\s#]*([A-Z]{4}\d{7})",
    "seal_number": r"SEAL\s*(?:NO|NUMBER|#)?[.:\s#]*([A-Z0-9\-]{3,20})",
    "hs_code": r"(?:HS\s*(?:CODE)?|H\.?S\.?|HTS)[.:\s#]*([\d][\d.\s]{3,12})",
    "currency": r"\b(USD|EUR|GBP|AED|SAR|CNY|JPY|PKR|INR|CAD|AUD|CHF)\b",
    "incoterms": r"\b(EXW|FCA|FOB|CFR|CIF|CPT|CIP|DAP|DPU|DDP)\b(?:\s+([A-Za-z][A-Za-z0-9\s.'\-]{2,40}))?",
    "vessel_name": r"(?:VESSEL|M/V|MV)[.:\s]*([A-Za-z0-9 '\-]{3,40})",
    "voyage_number": r"(?:VOYAGE|VOY)[.:\s#]*(?:MV|M/V|V\.?)?\s*([A-Z0-9\-]{2,15})",
    "port_of_loading": r"(?:PORT\s+OF\s+LOADING|POL)[.:\s]*([A-Za-z ,'\-]{3,40})",
    "port_of_discharge": r"(?:PORT\s+OF\s+DISCHARGE|POD)[.:\s]*([A-Za-z ,'\-]{3,40})",
    "lc_number": r"(?:L/C|LC|CREDIT)\s*(?:NO|NUMBER|#)[.:\s#]*([A-Z0-9\-_/]{3,})",
    "country_of_origin": r"(?:COUNTRY\s+OF\s+ORIGIN|ORIGIN|MADE\s+IN)[.:\s]*([A-Za-z ]{3,30})",
    "freight_terms": r"FREIGHT\s+(PREPAID|COLLECT)",
    "number_of_originals": r"NUMBER\s+OF\s+ORIGINALS[.:\s]*([A-Z0-9()]{1,12})",
}

_DOC_KEYS: Dict[str, Tuple[str, ...]] = {
    "BILL_OF_LADING": ("BILL OF LADING", "SHIPPED ON BOARD", "OCEAN TRANSPORT", "NON-NEGOTIABLE"),
    "AIR_WAYBILL": ("AIR WAYBILL", "AWB", "IATA", "AIR CARGO"),
    "LETTER_OF_CREDIT": ("LETTER OF CREDIT", "MT 700", "IRREVOCABLE", "DOCUMENTARY CREDIT"),
    "PACKING_LIST": ("PACKING LIST", "CARTON", "CRATE", "CTN"),
    "INVOICE": ("COMMERCIAL INVOICE", "INVOICE NO", "TAX INVOICE", "TOTAL AMOUNT"),
}


def _emit(level: int, source: str, conf: float, reason: str, msg: str) -> None:
    logger.log(level, "[textract] source=%s confidence=%.2f decision_reason=%s | %s",
               source, conf, reason, msg)


def _diag(kind: str) -> None:
    with _DIAG_LOCK:
        _DIAG[kind] = _DIAG.get(kind, 0) + 1


def get_diagnostics() -> Dict[str, int]:
    with _DIAG_LOCK:
        return dict(_DIAG)


def set_shipment_deadline(deadline: Optional[float]) -> None:
    _SHIPMENT_DEADLINE.set(deadline)


def _effective_deadline(t0: float) -> float:
    hard = t0 + _HOOK_BUDGET
    sd = _SHIPMENT_DEADLINE.get()
    if sd:
        return min(hard, sd - _MIN_REMAINING)
    return hard


def _get_exec() -> ThreadPoolExecutor:
    global _EXEC, _EXEC_PID
    pid = os.getpid()
    if _EXEC is not None and _EXEC_PID == pid:
        return _EXEC
    with _EXEC_LOCK:
        if _EXEC is None or _EXEC_PID != pid:
            _EXEC = ThreadPoolExecutor(max_workers=_MAX_WORKERS, thread_name_prefix=f"ft-tex-{pid}")
            _EXEC_PID = pid
            _emit(logging.INFO, "executor", 1.0, "per-process pool ready",
                  f"pid={pid} workers={_MAX_WORKERS}")
    return _EXEC


def _features() -> List[str]:
    raw = (os.getenv("TEXTRACT_FEATURES", "TABLES,FORMS") or "TABLES,FORMS").upper()
    feats = [f.strip() for f in raw.split(",") if f.strip() in {"TABLES", "FORMS"}]
    return feats or ["TABLES"]


def canonical_field(f: str) -> str:
    k = re.sub(r"[\s\-/]+", "_", str(f or "").strip().lower())
    k = re.sub(r"[^a-z0-9_]", "", k).strip("_")
    k = re.sub(r"_+", "_", k)
    if k in _CANON_SET:
        return k
    return _ALIASES.get(k, k)


def _is_missing(v: Any) -> bool:
    return str(v or "").strip().lower() in _MISSING_TOKENS


def _is_noise(text: str) -> bool:
    t = text.strip()
    if not t:
        return True
    return any(r.search(t) for r in _NOISE_RES)


def _is_boilerplate(val: str) -> bool:
    return val.strip().lower() in _BOILERPLATE


def _compute_robust_conf(confs: List[float]) -> float:
    if not confs:
        return 0.0
    confs = sorted(c for c in confs if c > 0.0)
    if not confs:
        return 0.0
    if len(confs) >= 5:
        idx = int(len(confs) * 0.25)
        val = confs[idx]
    else:
        val = statistics.mean(confs)
    return max(0.0, min(0.96, val))


def _client() -> Any:
    global _CLIENT, _CLIENT_ERR, _CLIENT_ERR_AT
    if _CLIENT is not None:
        return _CLIENT
    if _CLIENT_ERR and (time.monotonic() - _CLIENT_ERR_AT) < _CLIENT_ERR_TTL:
        return None
    with _CLIENT_LOCK:
        if _CLIENT is None and (not _CLIENT_ERR or (time.monotonic() - _CLIENT_ERR_AT) >= _CLIENT_ERR_TTL):
            try:
                import boto3
                from botocore.config import Config
                region = os.getenv("AWS_REGION") or os.getenv("AWS_DEFAULT_REGION") or "us-east-1"
                _CLIENT = boto3.client(
                    "textract", region_name=region,
                    config=Config(retries={"total_max_attempts": 1, "mode": "standard"},
                                  connect_timeout=_CONNECT_TIMEOUT, read_timeout=_PAGE_TIMEOUT))
                _CLIENT_ERR, _CLIENT_ERR_AT = "", 0.0
                _emit(logging.INFO, "aws_textract", 1.0, "client initialised",
                      f"region={region} features={_features()}")
            except Exception as e:
                _CLIENT_ERR, _CLIENT_ERR_AT = str(e), time.monotonic()
                _diag("no_creds")
                _emit(logging.ERROR, "aws_textract", 0.0, f"client init failed: {e}",
                      f"queue; retry init after {_CLIENT_ERR_TTL:.0f}s")
    return _CLIENT


def _preprocess(img_bytes: bytes) -> bytes:
    try:
        import cv2
        import numpy as np
    except Exception:
        return img_bytes
    try:
        arr = np.frombuffer(img_bytes, dtype=np.uint8)
        img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
        if img is None:
            return img_bytes
        h, w = img.shape[:2]
        scale = 2000.0 / max(h, w)
        if scale < 1.0:
            img = cv2.resize(img, (int(w * scale), int(h * scale)), interpolation=cv2.INTER_AREA)
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        gray = cv2.medianBlur(gray, 3)
        thr = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV | cv2.THRESH_OTSU)[1]
        coords = cv2.findNonZero(thr)
        if coords is not None:
            angle = cv2.minAreaRect(coords)[-1]
            angle = -(90 + angle) if angle < -45 else -angle
            if 0.3 < abs(angle) < 15.0:
                hh, ww = img.shape[:2]
                m = cv2.getRotationMatrix2D((ww // 2, hh // 2), angle, 1.0)
                img = cv2.warpAffine(img, m, (ww, hh), flags=cv2.INTER_CUBIC,
                                     borderMode=cv2.BORDER_REPLICATE)
        ok, buf = cv2.imencode(".jpg", img, [int(cv2.IMWRITE_JPEG_QUALITY), 88])
        return buf.tobytes() if ok else img_bytes
    except Exception as e:
        _emit(logging.WARNING, "opencv", 0.0, f"preprocess skipped: {e}", "using original bytes")
        return img_bytes


def _pdf_pages(file_bytes: bytes, deadline: float) -> List[bytes]:
    pages: List[bytes] = []
    doc = None
    try:
        import fitz
        doc = fitz.open(stream=file_bytes, filetype="pdf")
        for i in range(min(len(doc), _MAX_PAGES)):
            if time.monotonic() >= deadline - _MIN_REMAINING:
                _emit(logging.WARNING, "aws_textract", 0.0, "page budget exhausted", f"page={i}")
                break
            page = doc[i]
            try:
                pix = page.get_pixmap(dpi=170)
            except TypeError:
                pix = page.get_pixmap(matrix=fitz.Matrix(2.0, 2.0))
            raw_bytes = pix.tobytes("jpeg")
            pages.append(_preprocess(raw_bytes))
            pix = None
    except Exception as e:
        _emit(logging.WARNING, "aws_textract", 0.0, f"pdf render failed: {e}", "no pages")
    finally:
        try:
            if doc is not None:
                doc.close()
        except Exception:
            pass
    return pages


def _textract_page(img_bytes: bytes, deadline: float) -> Optional[List[Dict[str, Any]]]:
    client = _client()
    if client is None:
        _diag("no_creds")
        _emit(logging.ERROR, "aws_textract", 0.0, "no AWS client/creds; immediate queue", "no retry")
        return None
    remaining = deadline - time.monotonic()
    if remaining < _MIN_REMAINING:
        _emit(logging.WARNING, "aws_textract", 0.0, "budget exhausted before call", "skip page")
        return None
    if not _SEM.acquire(timeout=min(2.0, max(0.1, remaining))):
        _emit(logging.WARNING, "aws_textract", 0.0, "concurrency gate busy", "skip page")
        return None
    try:
        for attempt in range(_MAX_RETRY + 1):
            if deadline - time.monotonic() < _MIN_REMAINING:
                return None
            _diag("calls")
            try:
                resp = client.analyze_document(Document={"Bytes": img_bytes}, FeatureTypes=_features())
                _diag("ok")
                return resp.get("Blocks", []) or []
            except Exception as e:
                meta = getattr(e, "response", None)
                code, http_code = "", 0
                if isinstance(meta, dict):
                    code = str(meta.get("Error", {}).get("Code", ""))
                    http_code = int(meta.get("ResponseMetadata", {}).get("HTTPStatusCode", 0) or 0)
                if code in _THROTTLE_CODES and attempt < _MAX_RETRY:
                    backoff = min(1.5, 0.4 * (2 ** attempt))
                    _diag("throttled")
                    if deadline - time.monotonic() - backoff < _MIN_REMAINING:
                        return None
                    _emit(logging.WARNING, "aws_textract", 0.0,
                          f"throttled ({code}); retry {attempt + 1}", f"backoff={backoff:.1f}s")
                    time.sleep(backoff)
                    continue
                if code in _FATAL_CODES or http_code in (400, 403, 404):
                    _diag("fatal")
                    _emit(logging.ERROR, "aws_textract", 0.0,
                          f"fatal {code or http_code}; no retry", "queue")
                    return None
                _diag("other_fail")
                _emit(logging.ERROR, "aws_textract", 0.0, f"call failed: {e}", "queue")
                return None
        return None
    finally:
        _SEM.release()


def _merge_page_blocks(page_results: List[Tuple[int, List[Dict[str, Any]]]]) -> List[Dict[str, Any]]:
    merged: List[Dict[str, Any]] = []
    for idx, blocks in page_results:
        for b in blocks or []:
            if isinstance(b, dict):
                b["Page"] = idx
                merged.append(b)
    return merged


def _block_text(block: Dict[str, Any], by_id: Dict[str, Dict[str, Any]]) -> str:
    parts: List[str] = []
    for rel in block.get("Relationships", []) or []:
        if rel.get("Type") != "CHILD":
            continue
        for cid in rel.get("Ids", []) or []:
            child = by_id.get(cid)
            if not child:
                continue
            if child.get("BlockType") == "WORD":
                parts.append(str(child.get("Text", "")))
            elif child.get("BlockType") == "SELECTION_ELEMENT" and child.get("SelectionStatus") == "SELECTED":
                parts.append("[X]")
    return " ".join(p for p in parts if p).strip()


def _index_tables(blocks: List[Dict[str, Any]], by_id: Dict[str, Dict[str, Any]]
                  ) -> List[Dict[str, Any]]:
    owner: Dict[str, str] = {}
    for b in blocks:
        if b.get("BlockType") != "TABLE":
            continue
        tid = str(b.get("Id", ""))
        for rel in b.get("Relationships", []) or []:
            if rel.get("Type") == "CHILD":
                for cid in rel.get("Ids", []) or []:
                    owner[cid] = tid
    tables: Dict[str, Dict[str, Any]] = {}
    for b in blocks:
        if b.get("BlockType") != "CELL":
            continue
        tid = owner.get(str(b.get("Id", "")), f"p{b.get('Page', 1)}")
        t = tables.setdefault(tid, {"page": int(b.get("Page", 1) or 1), "cells": {}})
        r, c = int(b.get("RowIndex", 0) or 0), int(b.get("ColumnIndex", 0) or 0)
        conf = float(b.get("Confidence", 0.0) or 0.0) / 100.0
        t["cells"][(r, c)] = (_block_text(b, by_id), conf)
    return sorted(tables.values(), key=lambda t: t["page"])


def _blocks_to_text(blocks: List[Dict[str, Any]]) -> Tuple[str, List[Tuple[str, str, float]], float, int]:
    by_id = {b.get("Id"): b for b in blocks if b.get("Id")}
    lines: List[Tuple[float, float, str, float]] = []
    confs: List[float] = []
    kv: List[Tuple[str, str, float]] = []
    noise_ignored = 0
    for b in blocks:
        bt = b.get("BlockType")
        conf = float(b.get("Confidence", 0.0) or 0.0) / 100.0
        geo = (b.get("Geometry", {}) or {}).get("BoundingBox", {}) or {}
        top = float(geo.get("Top", 0.0))
        page = float(b.get("Page", 1) or 1)
        if bt == "LINE" and b.get("Text"):
            text = str(b["Text"]).strip()
            if _is_noise(text):
                noise_ignored += 1
                continue
            lines.append((page, top, text, conf))
            confs.append(conf)
        elif bt == "CELL" and conf:
            confs.append(conf)
        elif bt == "KEY_VALUE_SET" and "KEY" in (b.get("EntityTypes") or []):
            key_txt = _block_text(b, by_id)
            val_txt, val_conf = "", conf
            for rel in b.get("Relationships", []) or []:
                if rel.get("Type") != "VALUE":
                    continue
                for vid in rel.get("Ids", []) or []:
                    vb = by_id.get(vid)
                    if vb:
                        val_txt = _block_text(vb, by_id)
                        val_conf = min(conf, float(vb.get("Confidence", 0.0) or 0.0) / 100.0)
            if key_txt and val_txt and not _is_noise(val_txt):
                kv.append((key_txt, val_txt, val_conf))
                confs.append(val_conf)
    lines.sort(key=lambda x: (x[0], x[1]))
    out: List[str] = [t for _, _, t, _ in lines if t]
    for t in _index_tables(blocks, by_id):
        cells = t["cells"]
        if not cells:
            continue
        max_row = max(r for r, _ in cells)
        max_col = max(c for _, c in cells)
        for r in range(1, max_row + 1):
            row = [cells.get((r, c), ("", 0.0))[0] for c in range(1, max_col + 1)]
            if any(x.strip() for x in row):
                out.append(" | ".join(x.strip() for x in row))
    for k, v, _ in kv:
        out.append(f"{k}: {v}")
    text = "\n".join(out).strip()
    text_conf = _compute_robust_conf(confs)
    return text, kv, text_conf, noise_ignored


def _numeric(s: str) -> Optional[float]:
    t = str(s or "").strip().replace(",", "")
    t = re.sub(r"(?i)\s*(kgs?|mt|tons?|cbm|units?|pcs|usd|eur)$", "", t).strip()
    if not t or not _NUM_RE.match(t):
        return None
    try:
        return float(t)
    except ValueError:
        return None


def _find_total_row(cells: Dict[Tuple[int, int], Tuple[str, float]],
                    data_rows: List[int], cols: List[int]) -> Optional[int]:
    for r in data_rows:
        first = next((cells[(r, c)][0] for c in cols if (r, c) in cells and cells[(r, c)][0]), "")
        if _TOTAL_ROW_RE.match(first):
            return r
    return None


def _fields_from_tables(blocks: List[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    by_id = {b.get("Id"): b for b in blocks if b.get("Id")}
    raw: Dict[str, Dict[str, Any]] = {}

    def put(f: str, val: str, conf: float, snippet: str) -> None:
        if f not in _CANON_SET or _is_missing(val) or _is_boilerplate(val):
            return
        conf = max(0.0, min(0.96, conf))
        if f not in raw or conf > raw[f]["confidence"]:
            raw[f] = {"value": val, "confidence": conf, "source_snippet": snippet[:120]}

    for t in _index_tables(blocks, by_id):
        cells: Dict[Tuple[int, int], Tuple[str, float]] = t["cells"]
        if not cells:
            continue
        rows = sorted({r for r, _ in cells})
        cols = sorted({c for _, c in cells})
        row_maps: Dict[int, Dict[int, str]] = {}
        row_texts: Dict[int, List[str]] = {}
        for r in rows:
            mapping: Dict[int, str] = {}
            texts: List[str] = []
            for c in cols:
                txt, _ = cells.get((r, c), ("", 0.0))
                if txt.strip():
                    texts.append(txt)
                f = canonical_field(txt)
                if txt.strip() and _ALPHA_RE.search(txt) and f in _CANON_SET:
                    mapping[c] = f
            row_maps[r], row_texts[r] = mapping, texts
        header_row: Optional[int] = None
        col_field: Dict[int, str] = {}
        for r in rows:
            if len(row_maps[r]) >= 1 and any(_ALPHA_RE.search(x) for x in row_texts[r]):
                header_row, col_field = r, row_maps[r]
                break
        if header_row is not None:
            data_rows = [r for r in rows if r > header_row]
            total_row = _find_total_row(cells, data_rows, cols)
            for c, f in col_field.items():
                if total_row is not None and (total_row, c) in cells:
                    txt, conf = cells[(total_row, c)]
                    if not _is_missing(txt) and not _is_boilerplate(txt):
                        put(f, txt, conf, f"TOTAL row {f}: {txt}")
                        continue
                vals = [(cells[(r, c)][0], cells[(r, c)][1]) for r in data_rows
                        if r != total_row and (r, c) in cells and not _is_missing(cells[(r, c)][0])
                        and not _is_boilerplate(cells[(r, c)][0])]
                if not vals:
                    continue
                nums = [(_numeric(v), cf) for v, cf in vals]
                if f in _SUMMABLE and len(nums) > 1 and all(n is not None for n, _ in nums):
                    total = sum(float(n) for n, _ in nums)
                    conf = min(cf for _, cf in nums)
                    put(f, f"{total:.2f}", conf, f"sum of {len(nums)} rows -> {f}")
                else:
                    txt, conf = vals[0]
                    put(f, txt, conf, f"column {f}: {txt}")
        for r in rows:
            present = [(c, cells[(r, c)]) for c in cols if (r, c) in cells and cells[(r, c)][0].strip()]
            if len(present) == 2:
                (c1, (t1, cf1)), (c2, (t2, cf2)) = present
                f = canonical_field(t1)
                if f in _CANON_SET and canonical_field(t2) not in _CANON_SET and not _is_missing(t2) and not _is_boilerplate(t2):
                    put(f, t2, min(cf1, cf2), f"{t1}: {t2}")
    return raw


def _iso6346_ok(cn: str) -> bool:
    cn = re.sub(r"[^A-Z0-9]", "", (cn or "").upper())
    if not _CONTAINER_RE.match(cn):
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


def _to_kg(value: Any, unit: str = "KG") -> Optional[float]:
    s = str(value or "").strip().replace(",", "")
    m = _UNIT_RE.match(s)
    if m:
        try:
            n = float(m.group(1))
        except ValueError:
            return None
        embedded = (m.group(2) or unit).upper()
    else:
        try:
            n = float(s)
        except ValueError:
            return None
        embedded = unit.upper()

    if embedded in {"MT", "MTS", "TON", "TONS", "TONNE", "TONNES", "T"}:
        return n * 1000.0
    if embedded in {"LB", "LBS", "POUND", "POUNDS"}:
        return n * 0.4536
    if embedded in {"G", "GR", "GRAM", "GRAMS"}:
        return n * 0.001
    return n


def _classify(text: str, expected: str) -> str:
    try:
        try:
            from .doc_type_detector import detect as _detect
        except ImportError:
            from doc_type_detector import detect as _detect
        res = _detect(text, expected)
        return str((res or {}).get("detected_type") or "UNKNOWN").upper()
    except Exception:
        up = re.sub(r"\s+", " ", (text or "").upper())
        best, best_hits = "UNKNOWN", 0
        for dtype, keys in _DOC_KEYS.items():
            hits = sum(1 for k in keys if k in up)
            if hits > best_hits:
                best, best_hits = dtype, hits
        return best if best_hits >= 1 else "UNKNOWN"


def _sanitize_fields(raw: Dict[str, Dict[str, Any]], text_conf: float
                     ) -> Tuple[Dict[str, Dict[str, Any]], List[str]]:
    fields: Dict[str, Dict[str, Any]] = {}
    review: List[str] = []
    for raw_key, item in (raw or {}).items():
        if not isinstance(item, dict):
            continue
        f = canonical_field(raw_key)
        if f not in _CANON_SET:
            continue
        value = item.get("value")
        if _is_missing(value) or _is_boilerplate(str(value)):
            continue
        conf = max(0.0, min(0.96, float(item.get("confidence", 0.0) or 0.0)))
        snippet = str(item.get("source_snippet", ""))[:120]
        warn: Optional[str] = None
        sv = str(value).strip()
        if f == "invoice_number" and not _INV_RE.match(sv.upper()):
            conf, warn = min(conf, 0.5), "invoice_number format"
        if f in {"total_amount", "lc_amount", "insurance_amount", "freight_amount", "unit_price", "line_amount"}:
            n = _numeric(sv)
            if n is None or not (0 < n < 100_000_000):
                conf, warn = 0.3, "amount invalid/out of range"
        if f in {"invoice_date", "bl_date", "packing_date", "lc_date", "expiry_date", "presentation_date"}:
            if not re.search(r"\d{4}|\d{1,2}[/\-.]\d{1,2}", sv):
                conf, warn = min(conf, 0.4), "date format"
        if f == "currency" and not re.fullmatch(r"[A-Z]{3}", sv.upper()):
            conf, warn = min(conf, 0.5), "currency not ISO3"
        if f == "container_number" and not _iso6346_ok(sv):
            conf, warn = min(conf, 0.5), "container ISO6346"
        if f == "hs_code":
            digits = re.sub(r"\D", "", sv)
            if not _HS_RE.match(digits):
                conf, warn = min(conf, 0.5), "hs format"
            else:
                sv = digits
        if f in {"gross_weight", "net_weight"}:
            kg = _to_kg(sv, str(item.get("unit", "KG")))
            if kg is None:
                conf, warn = 0.3, "weight not numeric"
            else:
                sv = f"{kg:.2f}"
        if f in {"port_of_loading", "port_of_discharge"}:
            sv = _PORT_CODE_RE.sub("", sv).strip(" ,")
        if f == "goods_description":
            model = _MODEL_RE.search(sv)
            sv = _HS_IN_TEXT_RE.sub("", sv)
            sv = _FREIGHT_RE.sub("", sv)
            sv = _INCOTERM_RE.sub("", sv)
            sv = re.sub(r"\s{2,}", " ", sv).strip(" ,;-")
            if model and "model_code" not in fields:
                fields["model_code"] = {"value": model.group(1), "confidence": conf,
                                        "source": "aws_textract", "source_snippet": snippet}
        if f == "marks_and_numbers":
            sv = _NON_LATIN_RE.sub("", sv.replace("/", " ").replace("|", " ")).strip()
        if f == "country_of_origin":
            if len(sv.split()) > 5 or re.search(r"(?i)subject to|goods are not", sv):
                continue
        if conf < 0.30:
            continue
        if f == "consignee":
            notify = str((raw.get("notify_party") or {}).get("value", "")).strip()
            if notify and sv.upper() == notify.upper():
                continue
            if sv.upper().startswith(("TO THE ORDER OF", "TO ORDER OF")):
                fields["consignee_to_order"] = {"value": sv, "confidence": conf,
                                                "source": "aws_textract", "source_snippet": snippet}
                bank = re.sub(r"(?i)^to\s+(the\s+)?order\s+of\s*", "", sv).strip()
                if bank and "issuing_bank" not in fields:
                    fields["issuing_bank"] = {"value": bank, "confidence": conf,
                                              "source": "aws_textract", "source_snippet": snippet}
                continue
        fields[f] = {"value": sv, "confidence": round(conf, 2), "source": "aws_textract",
                     "source_snippet": snippet, **({"validation_warning": warn} if warn else {})}
        if conf < 0.80 or warn:
            review.append(f)
    gw = fields.get("gross_weight", {}).get("value")
    nw = fields.get("net_weight", {}).get("value")
    try:
        if gw and nw and float(nw) > float(gw):
            fields["net_weight"]["validation_warning"] = "net > gross"
            fields["net_weight"]["confidence"] = 0.5
            review.append("net_weight")
    except (TypeError, ValueError):
        pass
    return fields, sorted(set(review))


def _fields_from_textract(kv: List[Tuple[str, str, float]], text: str, text_conf: float,
                          blocks: List[Dict[str, Any]],
                          missing_fields: Optional[List[str]] = None) -> Dict[str, Dict[str, Any]]:
    raw: Dict[str, Dict[str, Any]] = {}
    for k, v, conf in kv:
        f = canonical_field(k)
        if f not in _CANON_SET or _is_missing(v) or _is_boilerplate(v):
            continue
        if f not in raw or conf > raw[f]["confidence"]:
            raw[f] = {"value": v, "confidence": min(0.96, conf), "source_snippet": f"{k}: {v}"[:120]}
    for f, item in _fields_from_tables(blocks).items():
        if f not in raw or item["confidence"] > raw[f]["confidence"]:
            raw[f] = item
    cap = max(0.0, min(0.96, text_conf - 0.02))
    targets = ([canonical_field(m) for m in missing_fields] if missing_fields else list(_LINE_PATTERNS))
    for f in targets:
        pat = _LINE_PATTERNS.get(f)
        if not pat or f in raw:
            continue
        m = re.search(pat, text, re.I)
        if m:
            val = m.group(1).strip()
            if f == "incoterms" and m.lastindex >= 2 and m.group(2):
                val = f"{m.group(1).upper()} {m.group(2).strip()}"
            if f == "vessel_name":
                val = re.sub(r"(?i)^(?:MV|M/V|V\.?)\s*", "", val).strip()
            if not _is_missing(val) and not _is_boilerplate(val):
                raw[f] = {"value": val, "confidence": cap, "source_snippet": m.group(0).strip()[:120]}
    return raw


def extract_vision(file_bytes: bytes, mime_type: str, expected_doc_type: str,
                   missing_fields: Optional[List[str]] = None) -> Optional[Dict[str, Any]]:
    t0 = time.monotonic()
    deadline = _effective_deadline(t0)
    expected = (expected_doc_type or "UNKNOWN").strip().upper()
    try:
        if not file_bytes:
            _emit(logging.WARNING, "aws_textract", 0.0, "empty payload", expected)
            return None
        if len(file_bytes) > _MAX_BYTES:
            _emit(logging.WARNING, "aws_textract", 0.0,
                  f"payload {len(file_bytes)}B > {_MAX_BYTES}B; fast queue", expected)
            return None
        if deadline - t0 < _MIN_REMAINING:
            _emit(logging.WARNING, "aws_textract", 0.0, "shipment budget too small; queue", expected)
            return None
        mime = (mime_type or "").lower()
        is_pdf = mime == "application/pdf" or file_bytes[:4] == b"%PDF"
        if is_pdf:
            pages = _pdf_pages(file_bytes, deadline)
        else:
            pages = [_preprocess(file_bytes)]
        if not pages:
            _emit(logging.ERROR, "aws_textract", 0.0, "no renderable pages", expected)
            return None
        exec_ = _get_exec()
        futures: List[Tuple[int, Any]] = []
        for i, p in enumerate(pages, start=1):
            if time.monotonic() >= deadline - _MIN_REMAINING:
                break
            futures.append((i, exec_.submit(_textract_page, p, deadline)))
        page_results: List[Tuple[int, List[Dict[str, Any]]]] = []
        for idx, fut in futures:
            left = deadline - time.monotonic()
            if left <= 0.2:
                fut.cancel()
                continue
            try:
                res = fut.result(timeout=max(0.2, left))
                if res:
                    page_results.append((idx, res))
            except (FutTimeout, Exception) as e:
                fut.cancel()
                _emit(logging.WARNING, "aws_textract", 0.0, f"page {idx} failed: {e}", "partial/queue")
        blocks = _merge_page_blocks(page_results)
        if not blocks:
            _emit(logging.ERROR, "aws_textract", 0.0, "no Textract blocks; queue", expected)
            return None
        text, kv, text_conf, noise_ignored = _blocks_to_text(blocks)
        if not text.strip():
            _emit(logging.ERROR, "aws_textract", 0.0, "empty reconstructed text; queue", expected)
            return None
        raw_fields = _fields_from_textract(kv, text, text_conf, blocks, missing_fields)
        fields, review = _sanitize_fields(raw_fields, text_conf)
        detected = _classify(text, expected)
        mismatch = detected not in {"UNKNOWN", expected}
        avg = round(sum(i["confidence"] for i in fields.values()) / max(1, len(fields)), 2)
        _emit(logging.INFO, "aws_textract", text_conf, "text reconstructed",
              f"pages={len(page_results)} chars={len(text)} text_conf={text_conf} noise_ignored={noise_ignored}")
        _emit(logging.INFO, "aws_textract", avg, "fields sanitized",
              f"Fields extracted: {len(fields)} | Avg confidence: {avg}")
        _emit(logging.INFO, "aws_textract", avg, "review list",
              f"Review fields: {', '.join(review) or 'none'}")
        _emit(logging.INFO if not mismatch else logging.WARNING, "slot-guard",
              0.95 if not mismatch else 0.0, "slot guard",
              f"expected={expected}, detected={detected} -> {'OK' if not mismatch else 'FAIL'}")
        logger.info("[textract] slot=%s | elapsed=%.1fs | fields=%d | document_type=%s",
                    expected, time.monotonic() - t0, len(fields), detected)
        return {"document_type": detected, "fields": fields,
                "_slot_mismatch": {"value": mismatch, "action": "reject" if mismatch else "accept"},
                "_review_fields": review, "text": text,
                "_text_confidence": text_conf, "textract_called": True}
    except Exception as e:
        _emit(logging.ERROR, "aws_textract", 0.0, f"unexpected failure: {e}", "never-raise; queue")
        return None


def extract_fields_vision_once(path: str, file_bytes: bytes,
                               expected_doc_type: Optional[str] = None,
                               missing_fields: Optional[List[str]] = None,
                               mime_type: Optional[str] = None) -> Optional[Dict[str, Any]]:
    try:
        mime = mime_type or ("application/pdf" if (file_bytes or b"")[:4] == b"%PDF" else "")
        if not mime:
            ext = os.path.splitext(path or "")[1].lower().lstrip(".")
            mime = "image/" + (ext or "png")
        res = extract_vision(file_bytes, mime, expected_doc_type or "UNKNOWN", missing_fields)
        if not res:
            return None
        flat: Dict[str, Any] = dict(res["fields"])
        flat["document_type"] = res["document_type"]
        flat["_slot_mismatch"] = res["_slot_mismatch"]["value"]
        flat["_review_fields"] = res["_review_fields"]
        flat["_text"] = res["text"]
        flat["_text_confidence"] = res["_text_confidence"]
        flat["textract_called"] = True
        return flat
    except Exception as e:
        _emit(logging.ERROR, "aws_textract", 0.0, f"hook failure: {e}", "never-raise; queue")
        return None


def _self_test() -> None:
    assert _is_noise("http://example.com")
    assert _is_noise("Page 1 of 5")
    assert _is_noise("12/13/26, 8:54 AM")
    assert not _is_noise("Gross Weight 12400 KGS")
    assert _compute_robust_conf([0.9, 0.9, 0.9, 0.9, 0.3]) == 0.9
    assert _compute_robust_conf([0.8, 0.9]) == 0.85
    assert _to_kg("12,400.00 KGS") == 12400.0
    assert _to_kg("12.4 MT") == 12400.0
    assert abs(_to_kg("100 LBS") - 45.36) < 1e-6
    assert canonical_field("Port of Loading (POL)") == "port_of_loading"
    assert canonical_field("To Applicant Buyer") == "consignee_to_order"
    assert _is_boilerplate("HS Code")
    print("vision_extractor self-test OK")


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    _self_test()