"""FalcTrust — vision_extractor.py (v9: AWS TEXTRACT + OPENCV ADAPTER, 3 DEFECTS FIXED).

ONLY file in the codebase that imports boto3 / parses Textract blocks.
NO Gemini, NO Groq, NO OpenAI, NO httpx, NO LLM API keys, NO generative AI.
Parser / pipeline / commander consume ONLY the canonical flat `vision_fields`
plus normalized `text` produced here (no double OCR, no double parse).

v9 FIXES (only these three; everything else identical to v8):
  D1 TABLE HEADER THRESHOLD / CARTON: header detection no longer demands >=2
     canonical columns. Pass A keeps the strong >=2 header; Pass B accepts a
     single canonical header (e.g. "Carton | Gross Weight (KGS)") when the row is
     textual and the mapped column has numeric data or a TOTAL row below it, so
     real packing lists stop losing weights. number_of_packages REMOVED from
     _SUMMABLE (carton indices 1..4 must never sum to 10); count/total fields
     without a TOTAL row are not guessed from the first data row.
  D2 WEIGHT WITH UNIT: _to_kg now strips an embedded unit suffix
     ("12,400.00 KGS", "12.4 MT", "100 LBS") and honours it, so table weights no
     longer collapse to confidence 0.3 "weight not numeric".
  D3 OPENCV ON SCANNED PDFs: rendered PDF pages now go through _preprocess too
     (deskew/denoise/downscale), each page budget-checked; when the remaining
     budget is tight the original page bytes are kept instead of dropping it.

RETAINED FROM v8: page-index stamping before merge; lazy fork-safe per-process
executor (8 workers) + BoundedSemaphore(8); set_shipment_deadline() ContextVar so
the adapter caps itself to min(12s, shipment_deadline-1.5s); TEXTRACT_FEATURES env;
botocore total_max_attempts=1 with 60s client-error TTL; one-pass cell->table map;
get_pixmap(dpi) -> Matrix fallback; missing_fields limits the regex pass.

GUARDRAILS: 12MB / 20-page caps, stop when <1.5s remains, retries ONLY on
Throttling/LimitExceeded/ProvisionedThroughputExceeded (max 2, bounded backoff),
400/BadDocument/Unsupported/InvalidParameter/403/404 => immediate fail, missing
creds => immediate None + audit log, OCR confidence never 0.97 (cap 0.96 and
text_conf-0.02 for regex), missing tokens never become fields, never-raise.

Public surfaces (UNCHANGED signatures):
    extract_vision(file_bytes, mime_type, expected_doc_type, missing_fields=None)
    extract_fields_vision_once(path, file_bytes, expected_doc_type=None,
                               missing_fields=None, mime_type=None)
Additive outputs: text / _text, _text_confidence, textract_called.

V1 LIMITATION: for hybrid PDFs every rendered page goes to Textract; the parser
only calls this adapter when deterministic text is unusable, so digital PDFs
still make ZERO AWS calls.

FUTURE AZURE MIGRATION: change ONLY `_client()` + `_textract_page()` +
`_index_tables()/_blocks_to_text()` internals; all other files/contracts stay.

ROLLBACK: keep vision_extractor.py.bak; single-file swap restores prior behaviour.
"""
from __future__ import annotations

import logging
import os
import re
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
_FATAL_CODES = {"InvalidParameterException", "InvalidParameter", "UnsupportedDocumentException",
                "BadDocumentException", "AccessDeniedException", "UnrecognizedClientException",
                "InvalidSignatureException", "ResourceNotFoundException", "ExpiredTokenException"}
_MISSING_TOKENS = {"", "n/a", "na", "null", "none", "unknown", "-", "--", "nil"}
_TOTAL_ROW_RE = re.compile(r"^\s*(grand\s+)?totals?\b", re.I)
# D1: carton/package indices must NEVER be summed; only true additive measures.
_SUMMABLE = {"gross_weight", "net_weight", "cbm", "quantity", "line_amount"}
_NEEDS_TOTAL_ROW = {"number_of_packages", "total_amount"}
_ALPHA_RE = re.compile(r"[A-Za-z]")
_UNIT_SUFFIX_RE = re.compile(
    r"(?i)\s*(kgs?|kilograms?|mts?|mt|tonnes?|tons?|lbs?|pounds?|grams?|gr|g)\s*$")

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
    "buyer": "buyer_name", "to_applicant_buyer": "buyer_name",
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
    "packing_list_no": "bl_invoice_ref", "date": "packing_date",
    "dimensions_cm": "dimensions", "dimension_cm": "dimensions", "size_cm": "dimensions",
}
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$|^[A-Za-z]+ \d{1,2},? \d{4}$")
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
_NUM = r"([0-9][0-9,]*\.?[0-9]{0,2})"
_DATE = r"(\d{4}-\d{2}-\d{2}|\d{1,2}[\/\-.]\d{1,2}[\/\-.]\d{2,4}|[A-Za-z]+ \d{1,2},? \d{4})"
_LINE_PATTERNS: Dict[str, str] = {
    "invoice_number": r"INVOICE\s*(?:NO|NUMBER|NUM|#)[.:\s#]*([A-Z0-9][A-Z0-9\-_/]{2,})",
    "invoice_date": r"INVOICE\s+DATE[.:\s]*" + _DATE,
    "packing_date": r"PACKING\s+(?:LIST\s+)?DATE[.:\s]*" + _DATE,
    "bl_date": r"(?:SHIPPED\s+ON\s+BOARD|ON\s+BOARD|B/L)\s+DATE[.:\s]*" + _DATE,
    "total_amount": r"(?:TOTAL\s+(?:AMOUNT|VALUE|CIF|INVOICE\s+VALUE)|GRAND\s+TOTAL)[^\d\n]{0,20}" + _NUM,
    "gross_weight": r"GROSS\s+WEIGHT[^\d\n]{0,15}" + _NUM,
    "net_weight": r"NET\s+WEIGHT[^\d\n]{0,15}" + _NUM,
    "cbm": r"(?:CBM|MEASUREMENT|VOLUME)[^\d\n]{0,15}" + _NUM,
    "number_of_packages": r"(?:TOTAL|NUMBER|NO)\s+OF\s+(?:PACKAGES|CARTONS|CRATES|CTNS)[.:\s]*(\d+)",
    "container_number": r"(?:CONTAINER|CNTR)\s*(?:NO|NUMBER|#)?[.:\s#]*([A-Z]{4}\d{7})",
    "seal_number": r"SEAL\s*(?:NO|NUMBER|#)?[.:\s#]*([A-Z0-9\-]{3,20})",
    "hs_code": r"HS\s*(?:CODE)?[.:\s#]*(\d{4,10})",
    "currency": r"\b(USD|EUR|GBP|AED|SAR|CNY|JPY|PKR|INR|CAD|AUD|CHF)\b",
    "incoterms": r"\b(EXW|FCA|FOB|CFR|CIF|CPT|CIP|DAP|DPU|DDP)\b",
    "vessel_name": r"(?:VESSEL|M/V|MV)[.:\s]*([A-Z][A-Za-z0-9 '\-]{3,40})",
    "voyage_number": r"(?:VOYAGE|VOY)[.:\s#]*([A-Z0-9\-]{2,15})",
    "port_of_loading": r"(?:PORT\s+OF\s+LOADING|POL)[.:\s]*([A-Za-z ,'\-]{3,40})",
    "port_of_discharge": r"(?:PORT\s+OF\s+DISCHARGE|POD)[.:\s]*([A-Za-z ,'\-]{3,40})",
    "lc_number": r"(?:L/C|LC|CREDIT)\s*(?:NO|NUMBER|#)[.:\s#]*([A-Z0-9\-_/]{3,})",
    "country_of_origin": r"(?:COUNTRY\s+OF\s+ORIGIN|MADE\s+IN)[.:\s]*([A-Za-z ]{3,30})",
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
    """Mandatory audit log: source, confidence, decision_reason."""
    logger.log(level, "[textract] source=%s confidence=%.2f decision_reason=%s | %s",
               source, conf, reason, msg)


def _diag(kind: str) -> None:
    with _DIAG_LOCK:
        _DIAG[kind] = _DIAG.get(kind, 0) + 1


def get_diagnostics() -> Dict[str, int]:
    """Counters for monitoring endpoints."""
    with _DIAG_LOCK:
        return dict(_DIAG)


def set_shipment_deadline(deadline: Optional[float]) -> None:
    """Parser/commander publishes the monotonic shipment deadline (20s).

    Adapter caps itself to min(12s, deadline-1.5s). Public signatures unchanged.
    """
    _SHIPMENT_DEADLINE.set(deadline)


def _effective_deadline(t0: float) -> float:
    """min(per-slot hook budget, remaining shipment budget - safety margin)."""
    hard = t0 + _HOOK_BUDGET
    sd = _SHIPMENT_DEADLINE.get()
    if sd:
        return min(hard, sd - _MIN_REMAINING)
    return hard


def _get_exec() -> ThreadPoolExecutor:
    """Lazy, fork-safe, bounded per-process executor (no module-level pool)."""
    global _EXEC, _EXEC_PID
    pid = os.getpid()
    if _EXEC is not None and _EXEC_PID == pid:
        return _EXEC
    with _EXEC_LOCK:
        if _EXEC is None or _EXEC_PID != pid:
            _EXEC = ThreadPoolExecutor(max_workers=_MAX_WORKERS,
                                       thread_name_prefix=f"ft-tex-{pid}")
            _EXEC_PID = pid
            _emit(logging.INFO, "executor", 1.0, "per-process pool ready",
                  f"pid={pid} workers={_MAX_WORKERS}")
    return _EXEC


def _features() -> List[str]:
    """Env-configurable FeatureTypes (FORMS billed separately from TABLES)."""
    raw = (os.getenv("TEXTRACT_FEATURES", "TABLES,FORMS") or "TABLES,FORMS").upper()
    feats = [f.strip() for f in raw.split(",") if f.strip() in {"TABLES", "FORMS"}]
    return feats or ["TABLES"]


def canonical_field(f: str) -> str:
    """Map any Textract key/header variant to the canonical field name."""
    k = re.sub(r"[\s\-/]+", "_", str(f or "").strip().lower())
    k = re.sub(r"[^a-z0-9_]", "", k).strip("_")
    k = re.sub(r"_+", "_", k)
    if k in _CANON_SET:
        return k
    return _ALIASES.get(k, k)


def _is_missing(v: Any) -> bool:
    """Never fabricate: empty/N/A/null/none/unknown/dash are missing."""
    return str(v or "").strip().lower() in _MISSING_TOKENS


def _client() -> Any:
    """Lazy thread-safe singleton; SDK retries off; error TTL allows re-init."""
    global _CLIENT, _CLIENT_ERR, _CLIENT_ERR_AT
    if _CLIENT is not None:
        return _CLIENT
    if _CLIENT_ERR and (time.monotonic() - _CLIENT_ERR_AT) < _CLIENT_ERR_TTL:
        return None
    with _CLIENT_LOCK:  # lock held ONLY for construction, never during network I/O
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
    """Optional OpenCV deskew/denoise/downscale; graceful skip when unavailable."""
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
    """Render pages via fitz with dpi->Matrix fallback; capped; always closes."""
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
            pages.append(pix.tobytes("jpeg"))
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
    """One sync Textract call under the global semaphore; bounded owned retries."""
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
                resp = client.analyze_document(Document={"Bytes": img_bytes},
                                               FeatureTypes=_features())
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
    """Stamp the REAL page index before merging (each call returns Page=1)."""
    merged: List[Dict[str, Any]] = []
    for idx, blocks in page_results:
        for b in blocks or []:
            if isinstance(b, dict):
                b["Page"] = idx
                merged.append(b)
    return merged


def _block_text(block: Dict[str, Any], by_id: Dict[str, Dict[str, Any]]) -> str:
    """Join WORD / SELECTION_ELEMENT children of a block into readable text."""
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
    """ONE-PASS cell->table map; returns tables with (row,col)->(text,conf)."""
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


def _blocks_to_text(blocks: List[Dict[str, Any]]) -> Tuple[str, List[Tuple[str, str, float]], float]:
    """Normalized text (LINEs \\n + TABLE rows ' | ' + KEY/VALUE) + kv + confidence."""
    by_id = {b.get("Id"): b for b in blocks if b.get("Id")}
    lines: List[Tuple[float, float, str, float]] = []
    confs: List[float] = []
    kv: List[Tuple[str, str, float]] = []
    for b in blocks:
        bt = b.get("BlockType")
        conf = float(b.get("Confidence", 0.0) or 0.0) / 100.0
        geo = (b.get("Geometry", {}) or {}).get("BoundingBox", {}) or {}
        top = float(geo.get("Top", 0.0))
        page = float(b.get("Page", 1) or 1)
        if bt == "LINE" and b.get("Text"):
            lines.append((page, top, str(b["Text"]).strip(), conf))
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
            if key_txt and val_txt:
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
    if confs:
        avg = sum(confs) / len(confs)
        text_conf = round(min(0.96, 0.5 * avg + 0.5 * min(confs)), 3)
    else:
        text_conf = 0.0
    return text, kv, text_conf


def _numeric(s: str) -> Optional[float]:
    """Parse a table cell as a number; None when not numeric."""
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
    """Locate the TOTAL/GRAND TOTAL row inside the data rows."""
    for r in data_rows:
        first = next((cells[(r, c)][0] for c in cols if (r, c) in cells and cells[(r, c)][0]), "")
        if _TOTAL_ROW_RE.match(first):
            return r
    return None


def _fields_from_tables(blocks: List[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    """D1: header->column mapping with single-canonical-header fallback.

    Pass A: first row with >=2 canonical headers (strong header).
    Pass B: first textual row with >=1 canonical header whose mapped column has
            numeric data below OR a TOTAL row below (real PL/BL tables).
    TOTAL row wins; otherwise additive measures are summed; count/total fields
    are never guessed from the first data row (no fabricated package counts).
    """
    by_id = {b.get("Id"): b for b in blocks if b.get("Id")}
    raw: Dict[str, Dict[str, Any]] = {}

    def put(f: str, val: str, conf: float, snippet: str) -> None:
        if f not in _CANON_SET or _is_missing(val):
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
                if txt.strip() and f in _CANON_SET:
                    mapping[c] = f
            row_maps[r], row_texts[r] = mapping, texts
        header_row: Optional[int] = None
        col_field: Dict[int, str] = {}
        for r in rows:  # Pass A
            if len(row_maps[r]) >= 2:
                header_row, col_field = r, row_maps[r]
                break
        if header_row is None:  # Pass B (single canonical header)
            for r in rows:
                mapping = row_maps[r]
                texts = row_texts[r]
                if not mapping or not texts:
                    continue
                if not any(_ALPHA_RE.search(x) for x in texts):
                    continue
                if all(_numeric(x) is not None for x in texts):
                    continue
                below = [x for x in rows if x > r]
                if not below:
                    continue
                has_total = _find_total_row(cells, below, cols) is not None
                numeric_below = any(
                    _numeric(cells[(x, c)][0]) is not None
                    for c in mapping for x in below if (x, c) in cells
                )
                if has_total or numeric_below:
                    header_row, col_field = r, mapping
                    break
        if header_row is not None:
            data_rows = [r for r in rows if r > header_row]
            total_row = _find_total_row(cells, data_rows, cols)
            for c, f in col_field.items():
                if total_row is not None and (total_row, c) in cells:
                    txt, conf = cells[(total_row, c)]
                    if not _is_missing(txt):
                        put(f, txt, conf, f"TOTAL row {f}: {txt}")
                        continue
                vals = [(cells[(r, c)][0], cells[(r, c)][1]) for r in data_rows
                        if r != total_row and (r, c) in cells and not _is_missing(cells[(r, c)][0])]
                if not vals:
                    continue
                nums = [(_numeric(v), cf) for v, cf in vals]
                if f in _SUMMABLE and len(nums) > 1 and all(n is not None for n, _ in nums):
                    total = sum(float(n) for n, _ in nums)
                    conf = min(cf for _, cf in nums)
                    put(f, f"{total:.2f}", conf, f"sum of {len(nums)} rows -> {f}")
                elif f in _NEEDS_TOTAL_ROW and len(vals) > 1:
                    continue  # never guess a count/total from one line item
                else:
                    txt, conf = vals[0]
                    put(f, txt, conf, f"column {f}: {txt}")
        for r in rows:
            present = [(c, cells[(r, c)]) for c in cols if (r, c) in cells and cells[(r, c)][0].strip()]
            if len(present) == 2:
                (c1, (t1, cf1)), (c2, (t2, cf2)) = present
                f = canonical_field(t1)
                if f in _CANON_SET and canonical_field(t2) not in _CANON_SET and not _is_missing(t2):
                    put(f, t2, min(cf1, cf2), f"{t1}: {t2}")
    return raw


def _iso6346_ok(cn: str) -> bool:
    """ISO 6346 shape + check digit for container numbers."""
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


def _to_kg(value: Any, unit: str) -> Optional[float]:
    """D2: strip an embedded unit suffix and honour it (KGS/MT/LBS/G)."""
    s = str(value or "").strip().replace(",", "")
    embedded = ""
    m = _UNIT_SUFFIX_RE.search(s)
    if m:
        embedded = m.group(1).upper()
        s = s[:m.start()].strip()
    try:
        n = float(s)
    except (TypeError, ValueError):
        return None
    u = (embedded or unit or "KG").upper()
    if u in {"MT", "MTS", "TON", "TONS", "TONNE", "TONNES", "T"}:
        return n * 1000.0
    if u in {"LB", "LBS", "POUND", "POUNDS"}:
        return n * 0.4536
    if u in {"G", "GR", "GRAM", "GRAMS"}:
        return n * 0.001
    return n


def _classify(text: str, expected: str) -> str:
    """Deterministic doc-type: reuse UNCHANGED doc_type_detector, else keywords."""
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
    """Canonicalize + validate every field; never fabricate; cap OCR confidence."""
    fields: Dict[str, Dict[str, Any]] = {}
    review: List[str] = []
    for raw_key, item in (raw or {}).items():
        if not isinstance(item, dict):
            continue
        f = canonical_field(raw_key)
        if f not in _CANON_SET:
            continue
        value = item.get("value")
        if _is_missing(value):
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
        if f in {"invoice_date", "bl_date", "packing_date", "lc_date", "expiry_date", "presentation_date"} \
                and not _DATE_RE.match(sv):
            conf, warn = min(conf, 0.4), "date format"
        if f == "currency" and not re.fullmatch(r"[A-Z]{3}", sv.upper()):
            conf, warn = min(conf, 0.5), "currency not ISO3"
        if f == "container_number" and not _iso6346_ok(sv):
            conf, warn = min(conf, 0.5), "container ISO6346"
        if f == "hs_code" and not _HS_RE.match(re.sub(r"\D", "", sv)):
            conf, warn = min(conf, 0.5), "hs format"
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
    """Priority: KEY/VALUE -> table columns -> LINE regex (capped text_conf-0.02)."""
    raw: Dict[str, Dict[str, Any]] = {}
    for k, v, conf in kv:
        f = canonical_field(k)
        if f not in _CANON_SET or _is_missing(v):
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
        if m and not _is_missing(m.group(1)):
            raw[f] = {"value": m.group(1).strip(), "confidence": cap,
                      "source_snippet": m.group(0).strip()[:120]}
    return raw


def extract_vision(file_bytes: bytes, mime_type: str, expected_doc_type: str,
                   missing_fields: Optional[List[str]] = None) -> Optional[Dict[str, Any]]:
    """AWS Textract adapter (signature unchanged). Never raises; None => queue."""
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
            if pages:  # D3: OpenCV also on scanned PDF pages, budget-checked
                processed: List[bytes] = []
                for p in pages:
                    if time.monotonic() >= deadline - _MIN_REMAINING:
                        processed.append(p)
                        continue
                    processed.append(_preprocess(p))
                pages = processed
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
        text, kv, text_conf = _blocks_to_text(blocks)
        if not text.strip():
            _emit(logging.ERROR, "aws_textract", 0.0, "empty reconstructed text; queue", expected)
            return None
        raw_fields = _fields_from_textract(kv, text, text_conf, blocks, missing_fields)
        fields, review = _sanitize_fields(raw_fields, text_conf)
        detected = _classify(text, expected)
        mismatch = detected not in {"UNKNOWN", expected}
        avg = round(sum(i["confidence"] for i in fields.values()) / max(1, len(fields)), 2)
        _emit(logging.INFO, "aws_textract", text_conf, "text reconstructed",
              f"pages={len(page_results)} chars={len(text)} text_conf={text_conf}")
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
    """Parser hook (signature unchanged). FLAT canonical map + text for parser."""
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
    """Offline tests (no network): D1/D2/D3 + all retained guardrails."""
    global _CLIENT, _CLIENT_ERR, _CLIENT_ERR_AT, _EXEC_PID
    blocks = [
        {"Id": "t1", "BlockType": "TABLE", "Page": 1, "Confidence": 99.0,
         "Relationships": [{"Type": "CHILD", "Ids": ["h1", "h2", "d1", "d2", "s1", "s2"]}]},
        {"Id": "h1", "BlockType": "CELL", "Page": 1, "RowIndex": 1, "ColumnIndex": 1,
         "Confidence": 98.0, "Relationships": [{"Type": "CHILD", "Ids": ["wh1"]}]},
        {"Id": "h2", "BlockType": "CELL", "Page": 1, "RowIndex": 1, "ColumnIndex": 2,
         "Confidence": 98.0, "Relationships": [{"Type": "CHILD", "Ids": ["wh2"]}]},
        {"Id": "d1", "BlockType": "CELL", "Page": 1, "RowIndex": 2, "ColumnIndex": 1,
         "Confidence": 97.0, "Relationships": [{"Type": "CHILD", "Ids": ["wd1"]}]},
        {"Id": "d2", "BlockType": "CELL", "Page": 1, "RowIndex": 2, "ColumnIndex": 2,
         "Confidence": 97.0, "Relationships": [{"Type": "CHILD", "Ids": ["wd2"]}]},
        {"Id": "s1", "BlockType": "CELL", "Page": 1, "RowIndex": 3, "ColumnIndex": 1,
         "Confidence": 97.0, "Relationships": [{"Type": "CHILD", "Ids": ["ws1"]}]},
        {"Id": "s2", "BlockType": "CELL", "Page": 1, "RowIndex": 3, "ColumnIndex": 2,
         "Confidence": 97.0, "Relationships": [{"Type": "CHILD", "Ids": ["ws2"]}]},
        {"Id": "wh1", "BlockType": "WORD", "Text": "Carton", "Confidence": 98.0},
        {"Id": "wh2", "BlockType": "WORD", "Text": "Gross Weight (KGS)", "Confidence": 98.0},
        {"Id": "wd1", "BlockType": "WORD", "Text": "1", "Confidence": 97.0},
        {"Id": "wd2", "BlockType": "WORD", "Text": "3100.00 KGS", "Confidence": 97.0},
        {"Id": "ws1", "BlockType": "WORD", "Text": "TOTAL", "Confidence": 97.0},
        {"Id": "ws2", "BlockType": "WORD", "Text": "12,400.00 KGS", "Confidence": 97.0},
        {"Id": "l1", "BlockType": "LINE", "Page": 1, "Text": "COMMERCIAL INVOICE",
         "Confidence": 99.0, "Geometry": {"BoundingBox": {"Top": 0.01}}},
        {"Id": "l2", "BlockType": "LINE", "Page": 1, "Text": "INVOICE NO: APEX-2026-1142",
         "Confidence": 96.0, "Geometry": {"BoundingBox": {"Top": 0.05}}},
        {"Id": "k1", "BlockType": "KEY_VALUE_SET", "EntityTypes": ["KEY"], "Confidence": 97.0,
         "Relationships": [{"Type": "CHILD", "Ids": ["w3"]}, {"Type": "VALUE", "Ids": ["v1"]}]},
        {"Id": "w3", "BlockType": "WORD", "Text": "Currency", "Confidence": 97.0},
        {"Id": "v1", "BlockType": "KEY_VALUE_SET", "EntityTypes": ["VALUE"], "Confidence": 97.0,
         "Relationships": [{"Type": "CHILD", "Ids": ["w4"]}]},
        {"Id": "w4", "BlockType": "WORD", "Text": "USD", "Confidence": 97.0},
    ]
    text, kv, tc = _blocks_to_text(blocks)
    assert "Carton | Gross Weight (KGS)" in text and "Currency: USD" in text
    assert 0.0 < tc <= 0.96
    # D1: single canonical header ("Carton" is not canonical) must still map.
    tf = _fields_from_tables(blocks)
    assert tf["gross_weight"]["value"] == "12,400.00 KGS"
    assert tf["gross_weight"]["confidence"] <= 0.96
    assert "number_of_packages" not in tf, "carton indices must never be summed"
    assert "number_of_packages" not in _SUMMABLE
    # D2: unit-suffixed weights convert instead of dropping to 0.3.
    assert _to_kg("12,400.00 KGS", "KG") == 12400.0
    assert _to_kg("12.4 MT", "") == 12400.0
    assert abs(_to_kg("100 LBS", "") - 45.36) < 1e-6
    raw = _fields_from_textract(kv, text, tc, blocks)
    f, rev = _sanitize_fields(raw, tc)
    assert f["gross_weight"]["value"] == "12400.00" and f["gross_weight"]["confidence"] > 0.3
    assert f["currency"]["value"] == "USD"
    assert f["invoice_number"]["value"] == "APEX-2026-1142"
    assert all(v["confidence"] <= 0.96 for v in f.values()), "OCR must never get 0.97"
    assert f["invoice_number"]["confidence"] <= max(0.0, tc - 0.02) + 1e-9
    # D1 guard: pure label/value table must NOT be mistaken for a header table.
    kv_blocks = [
        {"Id": "kt", "BlockType": "TABLE", "Page": 1,
         "Relationships": [{"Type": "CHILD", "Ids": ["a1", "a2", "b1", "b2"]}]},
        {"Id": "a1", "BlockType": "CELL", "Page": 1, "RowIndex": 1, "ColumnIndex": 1,
         "Confidence": 97.0, "Relationships": [{"Type": "CHILD", "Ids": ["wa"]}]},
        {"Id": "a2", "BlockType": "CELL", "Page": 1, "RowIndex": 1, "ColumnIndex": 2,
         "Confidence": 97.0, "Relationships": [{"Type": "CHILD", "Ids": ["wb"]}]},
        {"Id": "b1", "BlockType": "CELL", "Page": 1, "RowIndex": 2, "ColumnIndex": 1,
         "Confidence": 97.0, "Relationships": [{"Type": "CHILD", "Ids": ["wc"]}]},
        {"Id": "b2", "BlockType": "CELL", "Page": 1, "RowIndex": 2, "ColumnIndex": 2,
         "Confidence": 97.0, "Relationships": [{"Type": "CHILD", "Ids": ["wd"]}]},
        {"Id": "wa", "BlockType": "WORD", "Text": "Currency"},
        {"Id": "wb", "BlockType": "WORD", "Text": "USD"},
        {"Id": "wc", "BlockType": "WORD", "Text": "Invoice No"},
        {"Id": "wd", "BlockType": "WORD", "Text": "APEX-1"},
    ]
    kvf = _fields_from_tables(kv_blocks)
    assert kvf["currency"]["value"] == "USD" and kvf["invoice_number"]["value"] == "APEX-1"
    # page index stamping before merge.
    merged = _merge_page_blocks([(1, [{"Id": "a", "Page": 1}]), (2, [{"Id": "b", "Page": 1}])])
    assert [b["Page"] for b in merged] == [1, 2]
    # fork-safe executor.
    e1 = _get_exec()
    assert _get_exec() is e1
    _EXEC_PID = -1
    assert _get_exec() is not e1
    # shipment deadline coordination.
    now = time.monotonic()
    set_shipment_deadline(now + 5.0)
    assert _effective_deadline(now) <= now + 5.0 - _MIN_REMAINING + 1e-6
    set_shipment_deadline(None)
    assert abs(_effective_deadline(now) - (now + _HOOK_BUDGET)) < 1e-6
    # features env.
    os.environ["TEXTRACT_FEATURES"] = "TABLES"
    assert _features() == ["TABLES"]
    os.environ.pop("TEXTRACT_FEATURES", None)
    assert set(_features()) <= {"TABLES", "FORMS"}
    # missing tokens / aliases.
    assert _is_missing("N/A") and _is_missing("-") and not _is_missing("USD")
    assert canonical_field("Measurement (CBM)") == "cbm"
    assert canonical_field("Unit Price (USD)") == "unit_price"
    # missing creds => immediate None, TTL allows re-init, never raises.
    _CLIENT, _CLIENT_ERR, _CLIENT_ERR_AT = None, "no credentials", time.monotonic()
    assert extract_vision(b"\xff\xd8\xff fake", "image/jpeg", "INVOICE") is None
    _CLIENT_ERR_AT = time.monotonic() - _CLIENT_ERR_TTL - 1
    assert extract_fields_vision_once("/tmp/x.png", b"x", "INVOICE") is None
    # mocked client: one call per page, no double call, slot guard works.
    calls: List[int] = []

    class _Fake:
        def analyze_document(self, **kwargs: Any) -> Dict[str, Any]:
            calls.append(1)
            return {"Blocks": [dict(b) for b in blocks]}

    _CLIENT, _CLIENT_ERR, _CLIENT_ERR_AT = _Fake(), "", 0.0
    res = extract_vision(b"\xff\xd8\xff fake", "image/jpeg", "INVOICE")
    assert res is not None and len(calls) == 1 and res["textract_called"] is True
    assert res["document_type"] == "INVOICE" and res["_slot_mismatch"]["value"] is False
    flat = extract_fields_vision_once("/tmp/x.jpg", b"\xff\xd8\xff fake", "INVOICE")
    assert flat["document_type"] == "INVOICE" and flat["_text"] and len(calls) == 2
    wrong = extract_vision(b"\xff\xd8\xff fake", "image/jpeg", "PACKING_LIST")
    assert wrong["_slot_mismatch"]["value"] is True
    # D3: scanned PDF pages must also pass through _preprocess.
    orig_pages, orig_pre, orig_page = _pdf_pages, _preprocess, _textract_page
    seen_pages: List[bytes] = []
    globals()["_pdf_pages"] = lambda b, d: [b"p1", b"p2"]
    globals()["_preprocess"] = lambda b: b"PRE:" + b
    globals()["_textract_page"] = lambda img, d: (seen_pages.append(img), [dict(x) for x in blocks])[1]
    pdf_res = extract_vision(b"%PDF-1.4 fake", "application/pdf", "INVOICE")
    assert pdf_res is not None and len(seen_pages) == 2
    assert all(p.startswith(b"PRE:") for p in seen_pages), "PDF pages must be preprocessed"
    globals()["_pdf_pages"], globals()["_preprocess"], globals()["_textract_page"] = orig_pages, orig_pre, orig_page
    # never-raise on garbage / caps.
    assert extract_vision(b"", "", "INVOICE") is None
    assert extract_vision(b"x" * (_MAX_BYTES + 1), "image/png", "INVOICE") is None
    _CLIENT, _CLIENT_ERR, _CLIENT_ERR_AT = None, "", 0.0
    print("vision_extractor self-test OK")


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    _self_test()