"""FalcTrust — vision_extractor.py (v6: 4-PROVIDER CHAIN, RESILIENT PARSE, COMPRESSION).

Scanned / blurry / image documents -> structured fields via Vision AI.
NO local OCR. NO deterministic extraction here. NO compliance rules here.
NO file I/O except env reads. Deps: base64,json,logging,os,re,threading,time,httpx,(optional PIL).

Chain (EXACT names, no trailing spaces):
  1 primary   gemini-flash-latest   (Gemini; v1beta, ONE 429/503 retry on v1)
  2 fallback1 qwen/qwen3.8-27b      (Groq; NO retry on 429, ONE retry on 503)
  3 fallback2 gemini-2.0-flash-exp  (Gemini alt quota; skipped silently on 400/404)
  4 fallback4 openrouter qwen/qwen-2.5-vl-72b-instruct (ONLY if OPENROUTER_API_KEY set)

DIAGNOSED FAILURES FIXED (v6):
  F1 Gemini starved at 3s -> _PRIMARY_CALL=6.0, _FALLBACK_RESERVE=2.0,
     _HOOK_BUDGET=10.0, _CALL_CAP=10.0 so Gemini gets a real image window.
  F2 Groq 429 wasted 1s retry -> NO retry on 429 (per-minute limit); ONE 1s retry
     only on 503; Groq 429 cooldown 30s, 503 cooldown 5s.
  F3 Groq 200 + invalid JSON -> None -> _parse_json_resilient (7 layers) returns
     partial results instead of losing the scan; raw[:200] logged on failure.
  F4 cascade cooldowns -> per-provider, per-failure-class cooldowns + reset on success.
  F5 two providers both fail -> 3rd (Gemini alt) + optional 4th (OpenRouter).
  F6 image token cost -> PIL compression (<=1600px, JPEG q85) BEFORE base64 and
     BEFORE the 8MB guard; graceful skip when PIL absent; PDFs untouched.
  F7 no visibility -> per-provider diagnostics counters + get_diagnostics() +
     raw[:200] on parse fail + SCAN_SUMMARY per scan.

AUDIT NOTE (SEPARATE CHANGE REQUIRED):
  parser._vision call budget must be raised to >= 10s to match _HOOK_BUDGET.
  Parser's vision gate and commander's TOTAL_BUDGET must be audited:
  TOTAL_BUDGET=20s, per-slot vision must be <=5s average, so _HOOK_BUDGET=10s is
  the MAX hard cap; Gemini should target 3-5s for fast images, 5-6s for complex ones.

RETAINED: canonical field vocabulary + canonical_field() alias map; full
_sanitize_vlm_json validation; conf<0.30 guard before to-order/bank; never-raise;
exact model names; both surfaces (extract_vision nested, extract_fields_vision_once
FLAT); BoundedSemaphore(5); _MAX_BYTES=8MB guard (applied AFTER compression);
_try_parse never-raise.
ROLLBACK: restore .bak; on failure returns None so parser queues (202).
"""
from __future__ import annotations

import base64
import json
import logging
import os
import re
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

import httpx

logger = logging.getLogger(__name__)

_GEMINI = "gemini-flash-latest"
_GROQ = "qwen/qwen3.8-27b"
_ALT_GEMINI = "gemini-2.0-flash-exp"
_OPENROUTER_MODEL = "qwen/qwen-2.5-vl-72b-instruct"
_MODELS: List[Dict[str, Any]] = [
    {"name": _GEMINI, "api": "gemini", "timeout": 10, "cost": "free"},
    {"name": _GROQ, "api": "groq", "timeout": 4, "cost": "free"},
    {"name": _ALT_GEMINI, "api": "gemini", "timeout": 3, "cost": "free"},
    {"name": _OPENROUTER_MODEL, "api": "openrouter", "timeout": 3, "cost": "paid"},
]
_VERSIONS: List[str] = ["v1beta", "v1"]
_HOOK_BUDGET = 10.0
_CALL_CAP = 10.0
_PRIMARY_CALL = 6.0
_FALLBACK_RESERVE = 2.0
_GROQ_429_BACKOFF = 3.0
_CONNECT = 2.0
_MAX_BYTES = 8 * 1024 * 1024
_COMPRESS_THRESHOLD = 500 * 1024
_SEM = threading.BoundedSemaphore(5)
_CLIENT = httpx.Client(timeout=httpx.Timeout(_CALL_CAP, connect=_CONNECT),
                       limits=httpx.Limits(max_connections=20, max_keepalive_connections=10))
_HEALTH: Dict[str, Dict[str, Any]] = {}
_HEALTH_LOCK = threading.Lock()
_DIAG: Dict[str, Dict[str, int]] = {}
_DIAG_LOCK = threading.Lock()
_CALL_COUNTER = 0
_PIL_WARNED = False

_SYSTEM = ("You are a strict trade-document extractor. Never guess or invent. "
           "If a field is not visible return value=null confidence=0.0. Copy numbers exactly as written. "
           "Blurry/unreadable => confidence=0.3 source='unclear'. Do not guess consignee from notify party. "
           "Container=11-char ISO6346; seal is NEVER the container. Currency=3-letter ISO. "
           "Return ONLY valid JSON, no markdown.")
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
    "total_packages": "number_of_packages", "package_count": "number_of_packages", "no_of_packages": "number_of_packages",
    "total_crates": "number_of_packages", "carton_count": "number_of_packages", "total_cartons": "number_of_packages",
    "packages": "number_of_packages", "no_of_cartons": "number_of_packages",
    "volume_cbm": "cbm", "total_cbm": "cbm", "measurement": "cbm", "total_measurement": "cbm", "volume": "cbm",
    "marks": "marks_and_numbers", "shipping_marks": "marks_and_numbers", "marks_numbers": "marks_and_numbers",
    "container_no": "container_number", "cntr_no": "container_number", "container": "container_number",
    "seal_no": "seal_number", "seal": "seal_number",
    "invoice_no": "invoice_number", "inv_no": "invoice_number", "invoice_num": "invoice_number",
    "date_of_invoice": "invoice_date", "shipped_on_board_date": "bl_date", "on_board_date": "bl_date",
    "vessel": "vessel_name", "vessel_voyage": "vessel_name", "voyage": "voyage_number", "voy_no": "voyage_number",
    "pol": "port_of_loading", "place_of_receipt": "port_of_loading", "pod": "port_of_discharge",
    "place_of_delivery": "port_of_discharge", "final_destination": "port_of_discharge",
    "consignee_name": "consignee", "shipper": "seller_name", "exporter": "seller_name",
    "applicant_name": "applicant", "importer": "buyer_name", "buyer": "buyer_name",
    "total_invoice_value": "total_amount", "grand_total": "total_amount", "total_cif": "total_amount",
    "invoice_total": "total_amount", "ccy": "currency", "hs": "hs_code", "hts_code": "hs_code",
    "trade_terms": "incoterms", "terms_of_delivery": "incoterms", "origin": "country_of_origin",
    "description_of_goods": "goods_description", "commodity": "goods_description", "description": "goods_description",
    "qty": "quantity", "total_qty": "quantity", "price_per_unit": "unit_price",
    "lc_no": "lc_number", "credit_no": "lc_number", "dc_no": "lc_number",
    "date_of_expiry": "expiry_date", "no_of_originals": "number_of_originals", "originals": "number_of_originals",
    "freight": "freight_terms", "signature": "signed_by", "authorized_signatory": "signed_by",
    "packing_list_no": "bl_invoice_ref", "date": "packing_date",
}


def canonical_field(f: str) -> str:
    """Map any Vision key variant to the pipeline's canonical field name."""
    k = re.sub(r"[\s\-]+", "_", str(f or "").strip().lower())
    if k in _CANON_SET:
        return k
    return _ALIASES.get(k, k)


def _emit(level: int, source: str, conf: float, reason: str, msg: str) -> None:
    logger.log(level, "[vision] source=%s confidence=%.2f decision_reason=%s | %s",
               source, conf, reason, msg)


def _gemini_key() -> str:
    return os.getenv("GEMINI_API_KEY", "") or os.getenv("GOOGLE_API_KEY", "")


def _groq_key() -> str:
    return os.getenv("GROQ_API_KEY", "")


def _openrouter_key() -> str:
    return os.getenv("OPENROUTER_API_KEY", "")


def _cooldown_for(api: str, status: int, timed_out: bool, fails: int) -> float:
    """Per-failure-class cooldown (not one-size-fits-all)."""
    if status in (401, 403):
        return 120.0
    if status in (400, 404):
        return 30.0
    if status == 429:
        return 30.0 if api in ("groq", "openrouter") else 15.0
    if status == 503:
        return 5.0 if api in ("groq", "openrouter") else min(60.0, 8.0 * fails)
    if timed_out or status >= 500:
        return min(60.0, 8.0 * fails)
    return 10.0


def _provider_ok(name: str) -> bool:
    with _HEALTH_LOCK:
        h = _HEALTH.get(name)
        return not h or time.monotonic() >= h.get("until", 0.0)


def _record(name: str, api: str, ok: bool, status: int = 0, timed_out: bool = False) -> None:
    with _HEALTH_LOCK:
        h = _HEALTH.setdefault(name, {"fails": 0, "until": 0.0, "api": api})
        if ok:
            h["fails"] = 0
            h["until"] = 0.0
            return
        h["fails"] += 1
        cd = _cooldown_for(api, status, timed_out, h["fails"])
        h["until"] = time.monotonic() + cd
        fails = h["fails"]
    _emit(logging.WARNING, name, 0.0,
          f"cooldown {cd:.0f}s (fails={fails}, status={status}, timeout={timed_out})", "provider health")


def _diag(name: str, kind: str) -> None:
    global _CALL_COUNTER
    with _DIAG_LOCK:
        d = _DIAG.setdefault(name, {"calls": 0, "ok": 0, "parse_fail": 0,
                                    "rate_limit": 0, "timeout": 0, "other_fail": 0})
        if kind == "call":
            d["calls"] += 1
            _CALL_COUNTER += 1
            n = _CALL_COUNTER
        else:
            d[kind] = d.get(kind, 0) + 1
            n = _CALL_COUNTER
    if kind == "call" and n % 100 == 0:
        _emit(logging.INFO, "diagnostics", 1.0, "summary", json.dumps(get_diagnostics()))


def get_diagnostics() -> Dict[str, Dict[str, int]]:
    """Per-provider counters for monitoring endpoints."""
    with _DIAG_LOCK:
        return {k: dict(v) for k, v in _DIAG.items()}


def _primary_window(left: float) -> float:
    """Reserve _FALLBACK_RESERVE for fallbacks; skip primary when window too small."""
    if left <= _FALLBACK_RESERVE + 1.0:
        return 0.0
    return max(0.0, min(_CALL_CAP, _MODELS[0]["timeout"], _PRIMARY_CALL, left - _FALLBACK_RESERVE))


def _mime_of(path: str, b: bytes, mime: Optional[str]) -> str:
    if mime:
        return mime
    if b[:4] == b"%PDF":
        return "application/pdf"
    if b[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if b[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    return "image/" + (path.rsplit(".", 1)[-1].lower() if "." in path else "png")


def _compress_image(file_bytes: bytes, mime: str) -> Tuple[bytes, str]:
    """F6: downscale large images BEFORE base64/guard; PDFs untouched; PIL optional."""
    global _PIL_WARNED
    if not mime.startswith("image/") or len(file_bytes) <= _COMPRESS_THRESHOLD:
        return file_bytes, mime
    try:
        import io
        from PIL import Image
    except ImportError:
        if not _PIL_WARNED:
            _PIL_WARNED = True
            _emit(logging.INFO, "compress", 1.0, "PIL absent; skipping compression", "optional dependency")
        return file_bytes, mime
    try:
        import io
        from PIL import Image
        img = Image.open(io.BytesIO(file_bytes))
        img.thumbnail((1600, 1600))
        if img.mode not in ("RGB", "L"):
            img = img.convert("RGB")
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=85)
        return buf.getvalue(), "image/jpeg"
    except Exception as e:
        _emit(logging.WARNING, "compress", 0.0, f"compression failed: {e}", "keeping original")
        return file_bytes, mime


def _iso6346_ok(cn: str) -> bool:
    cn = re.sub(r"[^A-Z0-9]", "", (cn or "").upper())
    if not _CONTAINER_RE.match(cn):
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


def _to_kg(value: Any, unit: str) -> Optional[float]:
    try:
        n = float(str(value).replace(",", ""))
    except (TypeError, ValueError):
        return None
    u = (unit or "KG").upper()
    if u in {"MT", "TON", "TONS", "T"}:
        return n * 1000.0
    if u in {"LB", "LBS"}:
        return n * 0.4536
    return n


def _clean_port(v: str) -> str:
    return _PORT_CODE_RE.sub("", v).strip(" ,")


def _clean_goods(v: str) -> Tuple[str, Optional[str]]:
    model = _MODEL_RE.search(v)
    cleaned = _HS_IN_TEXT_RE.sub("", v)
    cleaned = _FREIGHT_RE.sub("", cleaned)
    cleaned = _INCOTERM_RE.sub("", cleaned)
    cleaned = re.sub(r"\s{2,}", " ", cleaned).strip(" ,;-")
    return cleaned, (model.group(1) if model else None)


def _clean_marks(v: str) -> str:
    return _NON_LATIN_RE.sub("", v.replace("/", " ").replace("|", " ")).strip()


def _sanitize_vlm_json(raw: Dict[str, Any], expected: str
                       ) -> Tuple[Dict[str, Dict[str, Any]], List[str], str, bool]:
    """Canonicalize keys + validate/guard EVERY AI value."""
    fields: Dict[str, Dict[str, Any]] = {}
    review: List[str] = []
    body = raw.get("fields") if isinstance(raw.get("fields"), dict) else raw
    detected = str(raw.get("document_type") or "UNKNOWN").upper()
    for raw_f, item in (body or {}).items():
        f = canonical_field(raw_f)
        if not isinstance(item, dict) or f in {"document_type", "_slot_mismatch", "_review_fields"}:
            continue
        value = item.get("value")
        if value is None:
            continue
        conf = float(item.get("confidence", 0.85) or 0.85)
        snippet = str(item.get("source_snippet", ""))[:120]
        warn: Optional[str] = None
        sv = str(value).strip()
        if f == "invoice_number" and not _INV_RE.match(sv.upper()):
            conf, warn = 0.5, "invoice_number format"
        if f in {"total_amount", "lc_amount"}:
            try:
                n = float(sv.replace(",", ""))
                if not (0 < n < 100_000_000):
                    conf, warn = 0.3, "amount out of range"
            except ValueError:
                conf, warn = 0.3, "amount not numeric"
        if f in {"invoice_date", "bl_date", "packing_date", "lc_date", "expiry_date"} and not _DATE_RE.match(sv):
            conf, warn = 0.4, "date format"
        if f == "currency" and not re.fullmatch(r"[A-Z]{3}", sv.upper()):
            conf, warn = 0.5, "currency not ISO3"
        if f == "container_number" and not _iso6346_ok(sv):
            conf, warn = 0.5, "container ISO6346"
        if f == "hs_code" and not _HS_RE.match(re.sub(r"\D", "", sv)):
            conf, warn = 0.5, "hs format"
        if f in {"gross_weight", "net_weight"}:
            kg = _to_kg(sv, str(item.get("unit", "KG")))
            if kg is None:
                conf, warn = 0.3, "weight not numeric"
            else:
                sv = f"{kg:.2f}"
        if f in {"port_of_loading", "port_of_discharge"}:
            sv = _clean_port(sv)
        if f == "goods_description":
            sv, model = _clean_goods(sv)
            if model and "model_code" not in fields:
                fields["model_code"] = {"value": model, "confidence": 0.85, "source_snippet": snippet}
        if f == "marks_and_numbers":
            sv = _clean_marks(sv)
        if conf < 0.30:
            continue
        if f == "consignee":
            notify = str((body.get("notify_party") or {}).get("value", "")).strip()
            if notify and sv.upper() == notify.upper():
                continue
            if sv.upper().startswith("TO THE ORDER OF"):
                fields["consignee_to_order"] = {"value": sv, "confidence": conf, "source_snippet": snippet}
                bank = sv[len("TO THE ORDER OF"):].strip()
                if bank and "issuing_bank" not in fields:
                    fields["issuing_bank"] = {"value": bank, "confidence": conf, "source_snippet": snippet}
                continue
        fields[f] = {"value": sv, "confidence": round(conf, 2), "source_snippet": snippet,
                     **({"validation_warning": warn} if warn else {})}
        if conf < 0.80 or warn:
            review.append(f)
    gw = fields.get("gross_weight", {}).get("value")
    nw = fields.get("net_weight", {}).get("value")
    if gw and nw and float(nw) > float(gw):
        review.append("net_weight")
        fields["net_weight"]["validation_warning"] = "net > gross"
        fields["net_weight"]["confidence"] = 0.5
    mismatch = detected not in {"UNKNOWN", expected}
    return fields, sorted(set(review)), detected, mismatch


def _prompt(expected: str, missing: Optional[List[str]]) -> str:
    want = ", ".join(missing) if missing else ", ".join(CANONICAL_FIELDS)
    return (_SYSTEM + " USE ONLY THESE EXACT FIELD KEYS: " + ", ".join(CANONICAL_FIELDS) +
            ". Return ONLY valid JSON, no markdown. Extract: " + want +
            ". Expected document type: " + expected +
            '. JSON shape: {"document_type":str,"fields":{field:{"value":str,"confidence":float,'
            '"source_snippet":str,"unit":str(optional)}}}')


def _brace_balanced(text: str) -> Optional[str]:
    """Layer 6: walk from first '{' tracking depth, ignoring braces inside strings."""
    start = text.find("{")
    if start == -1:
        return None
    depth, in_str, esc = 0, False, False
    for i in range(start, len(text)):
        ch = text[i]
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return text[start:i + 1]
    return None


def _manual_extract(text: str) -> Optional[Dict[str, Any]]:
    """Layer 7: last-resort key/value salvage; partial result beats None."""
    fields: Dict[str, Dict[str, Any]] = {}
    for m in re.finditer(r'"(\w+)"\s*:\s*\{\s*"value"\s*:\s*"?([^",}]+)"?\s*,\s*"confidence"\s*:\s*([\d.]+)', text):
        fields[m.group(1)] = {"value": m.group(2).strip(), "confidence": float(m.group(3))}
    if not fields:
        return None
    dt = re.search(r'"document_type"\s*:\s*"([^"]+)"', text)
    return {"document_type": dt.group(1) if dt else "UNKNOWN", "fields": fields}


def _parse_json_resilient(text: Optional[str], provider: str = "vision") -> Optional[Dict[str, Any]]:
    """F3: 7-layer never-raise parser; logs raw[:200] when every layer fails."""
    if not text:
        return None
    cleaned = re.sub(r"^```(?:json)?|```$", "", text.strip(), flags=re.M).strip()
    attempts: List[Any] = []
    try:
        attempts.append(json.loads(cleaned))
    except Exception:
        pass
    if not attempts:
        a, b = cleaned.find("{"), cleaned.rfind("}")
        if a != -1 and b > a:
            try:
                attempts.append(json.loads(cleaned[a:b + 1]))
            except Exception:
                pass
    if not attempts:
        try:
            import json5  # type: ignore
            attempts.append(json5.loads(cleaned))
        except Exception:
            pass
    if not attempts:
        try:
            import ast
            val = ast.literal_eval(cleaned)
            if isinstance(val, dict):
                attempts.append(val)
        except Exception:
            pass
    if not attempts:
        bb = _brace_balanced(cleaned)
        if bb:
            try:
                attempts.append(json.loads(bb))
            except Exception:
                pass
    if not attempts:
        man = _manual_extract(cleaned)
        if man:
            attempts.append(man)
    for val in attempts:
        if isinstance(val, dict):
            return val
    _diag(provider, "parse_fail")
    _emit(logging.WARNING, provider, 0.0, "parse_failed", f"raw[:200]={text[:200]!r}")
    return None


def _try_parse(text: Optional[str]) -> Optional[Dict[str, Any]]:
    """Never-raise wrapper kept for contract compatibility."""
    return _parse_json_resilient(text)


def _timeout(to: float) -> httpx.Timeout:
    return httpx.Timeout(connect=min(_CONNECT, to), read=to, write=to, pool=2.0)


def _gemini_call(model: str, b64: str, mime: str, prompt: str, version: str, to: float) -> Tuple[int, Optional[str]]:
    if not _gemini_key():
        _emit(logging.WARNING, "gemini", 0.0, "GEMINI_API_KEY missing; immediate failover", version)
        return 401, None
    r = _CLIENT.post(f"https://generativelanguage.googleapis.com/{version}/models/" + model + ":generateContent",
                     json={"contents": [{"parts": [{"text": prompt},
                                                   {"inline_data": {"mime_type": mime, "data": b64}}]}]},
                     headers={"x-goog-api-key": _gemini_key()}, timeout=_timeout(to))
    if r.status_code != 200:
        return r.status_code, None
    try:
        return 200, r.json()["candidates"][0]["content"]["parts"][0]["text"]
    except (KeyError, IndexError, ValueError):
        return 200, None


def _groq_call(b64: str, mime: str, prompt: str, to: float) -> Tuple[int, Optional[str]]:
    if not _groq_key():
        _emit(logging.WARNING, "groq", 0.0, "GROQ_API_KEY missing; no fallback available", "groq")
        return 401, None
    r = _CLIENT.post("https://api.groq.com/openai/v1/chat/completions",
                     json={"model": _GROQ, "messages": [{"role": "user", "content": [
                         {"type": "text", "text": prompt},
                         {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}}]}]},
                     headers={"Authorization": f"Bearer {_groq_key()}"}, timeout=_timeout(to))
    if r.status_code != 200:
        return r.status_code, None
    try:
        return 200, r.json()["choices"][0]["message"]["content"]
    except (KeyError, IndexError, ValueError):
        return 200, None


def _openrouter_call(b64: str, mime: str, prompt: str, to: float) -> Tuple[int, Optional[str]]:
    if not _openrouter_key():
        return 401, None
    r = _CLIENT.post("https://openrouter.ai/api/v1/chat/completions",
                     json={"model": _OPENROUTER_MODEL, "messages": [{"role": "user", "content": [
                         {"type": "text", "text": prompt},
                         {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}}]}]},
                     headers={"Authorization": f"Bearer {_openrouter_key()}"}, timeout=_timeout(to))
    if r.status_code != 200:
        return r.status_code, None
    try:
        return 200, r.json()["choices"][0]["message"]["content"]
    except (KeyError, IndexError, ValueError):
        return 200, None


def _guarded(name: str, api: str, fn, *args: Any) -> Tuple[int, Optional[str]]:
    """Never-raise provider wrapper; records health + diagnostics per outcome."""
    _diag(name, "call")
    try:
        status, text = fn(*args)
    except httpx.TimeoutException as e:
        _record(name, api, False, 0, timed_out=True)
        _diag(name, "timeout")
        _emit(logging.WARNING, name, 0.0, f"read/connect timeout: {e}", "provider")
        return 0, None
    except (httpx.HTTPError, KeyError, ValueError, IndexError) as e:
        _record(name, api, False, 0)
        _diag(name, "other_fail")
        _emit(logging.WARNING, name, 0.0, f"call failed: {e}", "provider")
        return 0, None
    if status == 200:
        _record(name, api, True)
        _diag(name, "ok")
    elif status == 429:
        _record(name, api, False, status)
        _diag(name, "rate_limit")
    else:
        _record(name, api, False, status)
        _diag(name, "other_fail")
    return status, text


def extract_vision(file_bytes: bytes, mime_type: str, expected_doc_type: str,
                   missing_fields: Optional[List[str]] = None) -> Optional[Dict[str, Any]]:
    """4-provider chained Vision extraction; compression first; None on exhaustion."""
    t0 = time.monotonic()
    left = lambda: _HOOK_BUDGET - (time.monotonic() - t0)
    expected = (expected_doc_type or "UNKNOWN").upper()
    try:
        mime = _mime_of("", file_bytes, mime_type)
        file_bytes, mime = _compress_image(file_bytes, mime)
        if len(file_bytes) > _MAX_BYTES:
            _emit(logging.WARNING, "vision", 0.0, f"payload {len(file_bytes)}B > {_MAX_BYTES}B; fast queue", expected)
            return None
        b64 = base64.b64encode(file_bytes).decode()
        prompt = _prompt(expected, missing_fields)
        if not _SEM.acquire(timeout=max(0.1, left())):
            _emit(logging.WARNING, "vision-gate", 0.0, "concurrency gate busy", expected)
            return None
        raw: Optional[Dict[str, Any]] = None
        model_used = ""
        status = 0
        ga = go = aa = ao = oa = oo = 0
        try:
            if _provider_ok(_GEMINI) and _gemini_key():
                pw = _primary_window(left())
                if pw >= 1.0:
                    model_used = _GEMINI
                    status, text = _guarded(_GEMINI, "gemini", _gemini_call, _GEMINI, b64, mime, prompt, _VERSIONS[0], pw)
                    ga += 1
                    raw = _parse_json_resilient(text, _GEMINI) if status == 200 else None
                    if raw is not None:
                        go += 1
                    if raw is None and status in (429, 503) and left() > _FALLBACK_RESERVE + 1.0:
                        time.sleep(min(1.0, max(0.0, left() - _FALLBACK_RESERVE - 1.0)))
                        status, text = _guarded(_GEMINI, "gemini", _gemini_call, _GEMINI, b64, mime, prompt,
                                                _VERSIONS[1], min(_CALL_CAP, left() - _FALLBACK_RESERVE))
                        ga += 1
                        raw = _parse_json_resilient(text, _GEMINI) if status == 200 else None
                        if raw is not None:
                            go += 1
                else:
                    _emit(logging.INFO, _GEMINI, 0.0, "primary window too small; preserving fallback reserve", expected)
            else:
                _emit(logging.INFO, _GEMINI, 0.0, "primary skipped (cooldown or missing key)", expected)
            if raw is None and left() > 0.8 and _provider_ok(_GROQ) and _groq_key():
                model_used = _GROQ
                status, text = _guarded(_GROQ, "groq", _groq_call, b64, mime, prompt,
                                        min(_CALL_CAP, _MODELS[1]["timeout"], left()))
                aa += 1
                raw = _parse_json_resilient(text, _GROQ) if status == 200 else None
                if raw is not None:
                    ao += 1
                elif status == 503 and left() > 2.0:  # ONE 503 retry; NO 429 retry
                    time.sleep(min(1.0, max(0.0, left() - 2.0)))
                    status, text = _guarded(_GROQ, "groq", _groq_call, b64, mime, prompt,
                                            min(_CALL_CAP, _MODELS[1]["timeout"], left()))
                    aa += 1
                    raw = _parse_json_resilient(text, _GROQ) if status == 200 else None
                    if raw is not None:
                        ao += 1
            if raw is None and left() > 0.8 and _provider_ok(_ALT_GEMINI) and _gemini_key():
                model_used = _ALT_GEMINI
                status, text = _guarded(_ALT_GEMINI, "gemini", _gemini_call, _ALT_GEMINI, b64, mime, prompt,
                                        _VERSIONS[0], min(_CALL_CAP, _MODELS[2]["timeout"], left()))
                ga += 1
                raw = _parse_json_resilient(text, _ALT_GEMINI) if status == 200 else None
                if raw is not None:
                    go += 1
            if raw is None and left() > 0.8 and _openrouter_key() and _provider_ok(_OPENROUTER_MODEL):
                model_used = _OPENROUTER_MODEL
                status, text = _guarded(_OPENROUTER_MODEL, "openrouter", _openrouter_call, b64, mime, prompt,
                                        min(_CALL_CAP, _MODELS[3]["timeout"], left()))
                oa += 1
                raw = _parse_json_resilient(text, _OPENROUTER_MODEL) if status == 200 else None
                if raw is not None:
                    oo += 1
            _emit(logging.INFO, model_used or "vision", 0.85 if raw else 0.0, f"status={status}",
                  f"status={status} | elapsed={time.monotonic()-t0:.1f}s | call={_CALL_COUNTER}")
            _emit(logging.INFO, "scan", 0.85 if raw else 0.0, "SCAN_SUMMARY",
                  f"SCAN_SUMMARY | gemini_attempts={ga} gemini_ok={go} | groq_attempts={aa} groq_ok={ao} | "
                  f"alt_attempts={ga} alt_ok={go} | openrouter_attempts={oa} openrouter_ok={oo} | elapsed={time.monotonic()-t0:.1f}s")
        finally:
            _SEM.release()
        if not raw:
            logger.info("[vision] slot=%s | model=%s | elapsed=%.1fs | fields=0 | document_type=UNKNOWN",
                        expected, model_used or "none", time.monotonic() - t0)
            return None
        fields, review, detected, mismatch = _sanitize_vlm_json(raw, expected)
        avg = round(sum(i["confidence"] for i in fields.values()) / max(1, len(fields)), 2)
        _emit(logging.INFO, "vision_ai", avg, "sanitized", f"Fields extracted: {len(fields)} | Avg confidence: {avg}")
        _emit(logging.INFO, "vision_ai", avg, "review list", f"Review fields: {', '.join(review) or 'none'}")
        _emit(logging.INFO if not mismatch else logging.WARNING, "slot-guard", 0.95 if not mismatch else 0.0,
              "slot guard", f"Slot guard: expected={expected}, detected={detected} -> {'OK' if not mismatch else 'FAIL'}")
        logger.info("[vision] slot=%s | model=%s | elapsed=%.1fs | fields=%d | document_type=%s",
                    expected, model_used, time.monotonic() - t0, len(fields), detected)
        return {"document_type": detected, "fields": fields,
                "_slot_mismatch": {"value": mismatch, "action": "reject" if mismatch else "accept"},
                "_review_fields": review}
    except Exception as e:
        _emit(logging.ERROR, "vision", 0.0, f"unexpected failure: {e}", expected)
        return None


def extract_fields_vision_once(path: str, file_bytes: bytes,
                               expected_doc_type: Optional[str] = None,
                               missing_fields: Optional[List[str]] = None,
                               mime_type: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """Parser hook (signature unchanged). FLAT canonical map for parser/pipeline."""
    res = extract_vision(file_bytes, _mime_of(path, file_bytes, mime_type),
                         expected_doc_type or "UNKNOWN", missing_fields)
    if not res:
        return None
    flat: Dict[str, Any] = dict(res["fields"])
    flat["document_type"] = res["document_type"]
    flat["_slot_mismatch"] = res["_slot_mismatch"]["value"]
    flat["_review_fields"] = res["_review_fields"]
    return flat


def _reset_state() -> None:
    with _HEALTH_LOCK:
        _HEALTH.clear()
    with _DIAG_LOCK:
        _DIAG.clear()


def _self_test() -> None:
    """Offline 12-case suite; providers mocked; no network."""
    import ast
    valid = '{"document_type":"INVOICE","fields":{"invoice_number":{"value":"APEX-1","confidence":0.9}}}'
    os.environ["GEMINI_API_KEY"] = "test"
    os.environ["GROQ_API_KEY"] = "test"
    orig_g, orig_q, orig_o = _gemini_call, _groq_call, _openrouter_call

    # 1 primary window budget.
    assert 5.0 <= _primary_window(10.0) <= 6.0
    assert _primary_window(3.0) <= 0.0
    assert _primary_window(4.0) == 2.0

    # 2 Groq 429 -> no retry, cooldown >=30s.
    _reset_state()
    qcalls = []
    globals()["_gemini_call"] = lambda *a, **k: (400, None)
    globals()["_groq_call"] = lambda *a, **k: (qcalls.append(1), (429, None))[1]
    r = extract_vision(b"x", "image/png", "INVOICE")
    assert r is None and len(qcalls) == 1
    assert _HEALTH[_GROQ]["until"] - time.monotonic() >= 29.0

    # 3 Groq 503 -> one retry then 200.
    _reset_state()
    seq = [(503, None), (200, valid)]
    qcalls = []
    globals()["_groq_call"] = lambda *a, **k: (qcalls.append(1), seq[len(qcalls) - 1])[1]
    r = extract_vision(b"x", "image/png", "INVOICE")
    assert r is not None and len(qcalls) == 2

    # 4 resilient parse layers.
    assert _parse_json_resilient(valid)["document_type"] == "INVOICE"
    assert _parse_json_resilient("```json\n" + valid + "\n```")["document_type"] == "INVOICE"
    assert _parse_json_resilient("here you go " + valid + " thanks")["document_type"] == "INVOICE"
    assert _parse_json_resilient("{'document_type':'INVOICE','fields':{}}")["document_type"] == "INVOICE"
    assert _parse_json_resilient('{"document_type":"INVOICE","fields":{"invoice_number":{"value":"APEX-20') is None
    assert _parse_json_resilient("not json at all") is None
    assert _parse_json_resilient('prefix {"a":"x{y}z"} suffix {"b":2}') == {"a": "x{y}z"}

    # 5 third provider (alt Gemini) after primary timeout + Groq 429.
    _reset_state()
    acalls = []
    globals()["_gemini_call"] = lambda model, *a, **k: (acalls.append(model), (200, valid) if model == _ALT_GEMINI else (503, None))[1]
    globals()["_groq_call"] = lambda *a, **k: (429, None)
    r = extract_vision(b"x", "image/png", "INVOICE")
    assert r is not None and _ALT_GEMINI in acalls

    # 6 OpenRouter only when key set.
    _reset_state()
    ocalls = []
    globals()["_gemini_call"] = lambda *a, **k: (400, None)
    globals()["_groq_call"] = lambda *a, **k: (429, None)
    globals()["_openrouter_call"] = lambda *a, **k: (ocalls.append(1), (200, valid))[1]
    os.environ["OPENROUTER_API_KEY"] = "test"
    r = extract_vision(b"x", "image/png", "INVOICE")
    assert r is not None and len(ocalls) == 1
    _reset_state()
    del os.environ["OPENROUTER_API_KEY"]
    ocalls = []
    r = extract_vision(b"x", "image/png", "INVOICE")
    assert r is None and len(ocalls) == 0

    # 7 image compression (PIL optional).
    try:
        import io
        from PIL import Image
        w = h = 2000
        px = bytes(((x % 256), (y % 256), ((x + y) % 256)) for y in range(h) for x in range(w))
        img = Image.frombytes("RGB", (w, h), px)
        buf = io.BytesIO()
        img.save(buf, format="BMP")
        big = buf.getvalue()
        assert len(big) > _COMPRESS_THRESHOLD
        cb, cm = _compress_image(big, "image/bmp")
        assert len(cb) < _COMPRESS_THRESHOLD and cm == "image/jpeg"
        small, sm = _compress_image(b"tiny", "image/png")
        assert small == b"tiny" and sm == "image/png"
        pdfb, pdfm = _compress_image(b"%PDF-1.4 big" * 100000, "application/pdf")
        assert pdfm == "application/pdf"
    except ImportError:
        print("PIL absent; compression test skipped")

    # 8 health reset on success.
    _reset_state()
    for _ in range(5):
        _record(_GROQ, "groq", False, 0, timed_out=True)
    assert _provider_ok(_GROQ) is False
    _record(_GROQ, "groq", True)
    assert _provider_ok(_GROQ) is True

    # 9 cooldown durations per failure class.
    assert _cooldown_for("groq", 429, False, 1) >= 30
    assert _cooldown_for("groq", 503, False, 1) <= 5
    assert _cooldown_for("groq", 401, False, 1) >= 120
    assert _cooldown_for("groq", 0, True, 1) == 8
    assert _cooldown_for("groq", 0, True, 2) == 16
    assert _cooldown_for("groq", 0, True, 3) == 24

    # 10 full chain success: primary only, flat surface intact.
    _reset_state()
    qcalls, acalls, ocalls = [], [], []
    globals()["_gemini_call"] = lambda model, *a, **k: (200, valid) if model == _GEMINI else (acalls.append(1), (400, None))[1]
    globals()["_groq_call"] = lambda *a, **k: (qcalls.append(1), (429, None))[1]
    globals()["_openrouter_call"] = lambda *a, **k: (ocalls.append(1), (429, None))[1]
    r = extract_vision(b"x", "image/png", "INVOICE")
    assert isinstance(r, dict) and r["document_type"] == "INVOICE" and "invoice_number" in r["fields"]
    assert not qcalls and not acalls and not ocalls
    flat = extract_fields_vision_once("/tmp/x.png", b"x", "INVOICE")
    assert flat["document_type"] == "INVOICE" and "invoice_number" in flat

    # 11 full chain failure: all timeout, never raise, within budget.
    _reset_state()
    def _to(*a, **k):
        raise httpx.ConnectTimeout("simulated")
    globals()["_gemini_call"] = _to
    globals()["_groq_call"] = _to
    globals()["_openrouter_call"] = _to
    t = time.monotonic()
    r = extract_vision(b"x", "image/png", "INVOICE")
    assert r is None and (time.monotonic() - t) <= _HOOK_BUDGET + 0.5

    # 12 diagnostics counters.
    _reset_state()
    globals()["_gemini_call"] = lambda *a, **k: (200, valid)
    extract_vision(b"x", "image/png", "INVOICE")
    globals()["_gemini_call"] = lambda *a, **k: (429, None)
    extract_vision(b"x", "image/png", "INVOICE")
    d = get_diagnostics()
    assert _GEMINI in d and d[_GEMINI]["calls"] >= 2 and d[_GEMINI]["ok"] >= 1 and d[_GEMINI]["rate_limit"] >= 1

    globals()["_gemini_call"], globals()["_groq_call"], globals()["_openrouter_call"] = orig_g, orig_q, orig_o
    _reset_state()
    print("vision_extractor self-test OK")


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    _self_test()