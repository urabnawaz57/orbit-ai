"""FalcTrust — vision_extractor.py (v5: CANONICAL FIELDS + RETRY + BUDGET, PERMANENT).

Scanned / blurry / image documents -> structured fields via Vision AI.
NO local OCR. NO deterministic extraction here. NO compliance rules here.

Chain (EXACT names, no trailing spaces):
    primary  gemini-flash-latest  (Gemini; v1beta, ONE 429/503 retry on v1)
    fallback qwen/qwen3.8-27b     (Groq, vision-capable; ONE 429/503 retry)

PERMANENT fixes in v5 (the image-upload failure chain):
  1. CANONICAL FIELD VOCABULARY: the prompt lists the exact canonical keys and
     _sanitize_vlm_json normalizes every returned key via canonical_field()
     (alias map). Vision can no longer emit gross_weight_kgs / total_packages /
     volume_cbm etc. that the pipeline silently drops -> presence rules stop
     failing on scanned docs.
  2. GROQ RETRY: fallback now gets ONE bounded retry on 429/503 (a single 429
     can no longer kill a slot).
  3. BUDGET RESERVE: primary capped to 3s, fallback reserved >=5s so a large
     image still gets a real Groq window after a fast primary fail.
  4. TRANSIENT COOLDOWN: 429/503 cooldown only 3s (transient), so the next slot
     is not blocked from a healthy provider; timeouts/auth/404 keep longer cooldowns.
  Retained: failover-safe parsing (_try_parse), lazy keys, per-model timeout,
  conf<0.30 guard before to-order/bank, semaphore(5), never-raise, circuit breaker.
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

_MODELS: List[Dict[str, Any]] = [
    {"name": "gemini-flash-latest", "api": "gemini", "timeout": 8, "cost": "free"},
    {"name": "qwen/qwen3.8-27b", "api": "groq", "timeout": 8, "cost": "free"},
]
_VERSIONS: List[str] = ["v1beta", "v1"]
_HOOK_BUDGET = 8.0
_CALL_CAP = 8.0
_PRIMARY_CALL = 3.0
_FALLBACK_RESERVE = 5.0
_CONNECT = 2.0
_MAX_BYTES = 8 * 1024 * 1024
_SEM = threading.BoundedSemaphore(5)
_CLIENT = httpx.Client(timeout=httpx.Timeout(_CALL_CAP, connect=_CONNECT),
                       limits=httpx.Limits(max_connections=20, max_keepalive_connections=10))
_NO_RETRY = (400, 401, 403, 404)
_HEALTH: Dict[str, Dict[str, Any]] = {}
_HEALTH_LOCK = threading.Lock()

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
    "amendments", "certificate_of_origin", "inspection_certificate",
    "consignee_to_order",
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


def _provider_ok(name: str) -> bool:
    with _HEALTH_LOCK:
        h = _HEALTH.get(name)
        return not h or time.monotonic() >= h.get("until", 0.0)


def _record(name: str, ok: bool, status: int = 0, timed_out: bool = False) -> None:
    with _HEALTH_LOCK:
        h = _HEALTH.setdefault(name, {"fails": 0, "until": 0.0})
        if ok:
            h["fails"] = 0
            h["until"] = 0.0
            return
        h["fails"] += 1
        if status in (429, 503):
            cd = 3.0  # transient: do not block the next slot for long
        elif timed_out or status >= 500:
            cd = min(60.0, 10.0 * h["fails"])
        elif status in (401, 403):
            cd = 120.0
        elif status in (400, 404):
            cd = 300.0
        else:
            cd = 10.0
        h["until"] = time.monotonic() + cd
    _emit(logging.WARNING, name, 0.0, f"cooldown {cd:.0f}s (fails={h['fails']}, status={status}, timeout={timed_out})",
          "provider health")


def _primary_window(left: float) -> float:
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
    return re.sub(r"\s*\([A-Z]{5}\)\s*", "", v).strip(" ,")


def _clean_goods(v: str) -> Tuple[str, Optional[str]]:
    model = re.search(r"\b([A-Z]{1,4}-?\d{3,}[A-Z0-9\-]*)\b", v)
    cleaned = re.sub(r"\bHS\s*(?:CODE)?\s*[:#]?\s*\d{4,10}\b", "", v, flags=re.I)
    cleaned = re.sub(r"\bFREIGHT\s+(PREPAID|COLLECT)\b", "", cleaned, flags=re.I)
    cleaned = re.sub(r"\b(EXW|FCA|FOB|CFR|CIF|CPT|CIP|DAP|DPU|DDP)\b", "", cleaned, flags=re.I)
    cleaned = re.sub(r"\s{2,}", " ", cleaned).strip(" ,;-")
    return cleaned, (model.group(1) if model else None)


def _clean_marks(v: str) -> str:
    return re.sub(r"[^\x00-\x7F]+", "", v.replace("/", " ").replace("|", " ")).strip()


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
        if f == "invoice_number" and not re.fullmatch(r"[A-Z0-9\-_/]{3,}", sv.upper()):
            conf, warn = 0.5, "invoice_number format"
        if f in {"total_amount", "lc_amount"}:
            try:
                n = float(sv.replace(",", ""))
                if not (0 < n < 100_000_000):
                    conf, warn = 0.3, "amount out of range"
            except ValueError:
                conf, warn = 0.3, "amount not numeric"
        if f in {"invoice_date", "bl_date", "packing_date", "lc_date", "expiry_date"} and not re.fullmatch(
                r"\d{4}-\d{2}-\d{2}|[A-Za-z]+ \d{1,2},? \d{4}", sv):
            conf, warn = 0.4, "date format"
        if f == "currency" and not re.fullmatch(r"[A-Z]{3}", sv.upper()):
            conf, warn = 0.5, "currency not ISO3"
        if f == "container_number" and not _iso6346_ok(sv):
            conf, warn = 0.5, "container ISO6346"
        if f == "hs_code" and not re.fullmatch(r"\d{4,10}", re.sub(r"\D", "", sv)):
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
    return ("You are a strict trade-document extractor. Never guess or invent. "
            "If a field is not visible return value=null confidence=0.0. Copy numbers exactly as written. "
            "Blurry/unreadable => confidence=0.3. Do not guess consignee from notify party. "
            "Container=11-char ISO6346; seal is NEVER the container. Currency=3-letter ISO. "
            "USE ONLY THESE EXACT FIELD KEYS: " + ", ".join(CANONICAL_FIELDS) + ". "
            "Return ONLY valid JSON, no markdown. Extract: " + want +
            ". Expected document type: " + expected +
            '. JSON shape: {"document_type":str,"fields":{field:{"value":str,"confidence":float,'
            '"source_snippet":str,"unit":str(optional)}}}')


def _parse_json(text: str) -> Dict[str, Any]:
    t = re.sub(r"^```(?:json)?|```$", "", text.strip(), flags=re.M).strip()
    try:
        return json.loads(t)
    except ValueError:
        a, b = t.find("{"), t.rfind("}")
        if a != -1 and b > a:
            return json.loads(t[a:b + 1])
        raise


def _try_parse(text: Optional[str]) -> Optional[Dict[str, Any]]:
    if not text:
        return None
    try:
        return _parse_json(text)
    except (ValueError, TypeError, json.JSONDecodeError):
        return None


def _timeout(to: float) -> httpx.Timeout:
    return httpx.Timeout(connect=min(_CONNECT, to), read=to, write=to, pool=2.0)


def _gemini_call(b64: str, mime: str, prompt: str, version: str, to: float) -> Tuple[int, Optional[str]]:
    name = _MODELS[0]["name"]
    if not _gemini_key():
        _emit(logging.WARNING, "gemini", 0.0, "GEMINI_API_KEY missing; immediate failover", version)
        return 401, None
    r = _CLIENT.post(f"https://generativelanguage.googleapis.com/{version}/models/" + name + ":generateContent",
                     json={"contents": [{"parts": [{"text": prompt},
                                                   {"inline_data": {"mime_type": mime, "data": b64}}]}]},
                     headers={"x-goog-api-key": _gemini_key()}, timeout=_timeout(to))
    if r.status_code != 200:
        _record(name, False, r.status_code)
        return r.status_code, None
    _record(name, True)
    try:
        return 200, r.json()["candidates"][0]["content"]["parts"][0]["text"]
    except (KeyError, IndexError, ValueError):
        return 200, None


def _groq_call(b64: str, mime: str, prompt: str, to: float) -> Tuple[int, Optional[str]]:
    name = _MODELS[1]["name"]
    if not _groq_key():
        _emit(logging.WARNING, "groq", 0.0, "GROQ_API_KEY missing; no fallback available", "groq")
        return 401, None
    r = _CLIENT.post("https://api.groq.com/openai/v1/chat/completions",
                     json={"model": name, "messages": [{"role": "user", "content": [
                         {"type": "text", "text": prompt},
                         {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}}]}]},
                     headers={"Authorization": f"Bearer {_groq_key()}"}, timeout=_timeout(to))
    if r.status_code != 200:
        _record(name, False, r.status_code)
        return r.status_code, None
    _record(name, True)
    try:
        return 200, r.json()["choices"][0]["message"]["content"]
    except (KeyError, IndexError, ValueError):
        return 200, None


def _guarded(name: str, fn, *args: Any) -> Tuple[int, Optional[str]]:
    try:
        return fn(*args)
    except httpx.TimeoutException as e:
        _record(name, False, 0, timed_out=True)
        _emit(logging.WARNING, name, 0.0, f"read/connect timeout: {e}", "provider")
        return 0, None
    except (httpx.HTTPError, KeyError, ValueError, IndexError) as e:
        _record(name, False, 0)
        _emit(logging.WARNING, name, 0.0, f"call failed: {e}", "provider")
        return 0, None


def extract_vision(file_bytes: bytes, mime_type: str, expected_doc_type: str,
                   missing_fields: Optional[List[str]] = None) -> Optional[Dict[str, Any]]:
    """Canonical + retry + reserve hardened Vision extraction; None on exhaustion."""
    t0 = time.monotonic()
    left = lambda: _HOOK_BUDGET - (time.monotonic() - t0)
    expected = (expected_doc_type or "UNKNOWN").upper()
    if len(file_bytes) > _MAX_BYTES:
        _emit(logging.WARNING, "vision", 0.0, f"payload {len(file_bytes)}B > {_MAX_BYTES}B; fast queue", expected)
        return None
    mime = _mime_of("", file_bytes, mime_type)
    b64 = base64.b64encode(file_bytes).decode()
    prompt = _prompt(expected, missing_fields)
    if not _SEM.acquire(timeout=max(0.1, left())):
        _emit(logging.WARNING, "vision-gate", 0.0, "concurrency gate busy", expected)
        return None
    raw: Optional[Dict[str, Any]] = None
    model_used = ""
    status = 0
    gname, qname = _MODELS[0]["name"], _MODELS[1]["name"]
    try:
        if _provider_ok(gname) and _gemini_key():
            pw = _primary_window(left())
            if pw >= 1.0:
                model_used = gname
                status, text = _guarded(gname, _gemini_call, b64, mime, prompt, _VERSIONS[0], pw)
                raw = _try_parse(text)
                if raw is None and status in (429, 503) and left() > _FALLBACK_RESERVE + 1.0:
                    time.sleep(min(1.0, max(0.0, left() - _FALLBACK_RESERVE - 1.0)))
                    status, text = _guarded(gname, _gemini_call, b64, mime, prompt, _VERSIONS[1],
                                            min(_CALL_CAP, left() - _FALLBACK_RESERVE))
                    raw = _try_parse(text)
            else:
                _emit(logging.INFO, gname, 0.0, "primary window too small; preserving fallback reserve", expected)
        else:
            _emit(logging.INFO, gname, 0.0, "primary skipped (cooldown or missing key)", expected)
        if raw is None and left() > 0.8:
            if _provider_ok(qname) and _groq_key():
                model_used = qname
                for attempt in range(2):  # ONE bounded retry on 429/503
                    status, text = _guarded(qname, _groq_call, b64, mime, prompt,
                                            min(_CALL_CAP, _MODELS[1]["timeout"], left()))
                    raw = _try_parse(text)
                    if raw is not None or status not in (429, 503) or attempt == 1 or left() < 1.5:
                        break
                    time.sleep(min(1.0, max(0.0, left() - 1.5)))
            else:
                _emit(logging.WARNING, qname, 0.0, "fallback skipped (cooldown or missing key)", expected)
        _emit(logging.INFO, model_used or "vision", 0.85 if raw else 0.0,
              f"status={status}", f"Model: {model_used or 'none'} | Status: {status} | Time: {time.monotonic()-t0:.1f}s")
    finally:
        _SEM.release()
    if not raw:
        return None
    fields, review, detected, mismatch = _sanitize_vlm_json(raw, expected)
    avg = round(sum(i["confidence"] for i in fields.values()) / max(1, len(fields)), 2)
    _emit(logging.INFO, "vision_ai", avg, "sanitized", f"Fields extracted: {len(fields)} | Avg confidence: {avg}")
    _emit(logging.INFO, "vision_ai", avg, "review list", f"Review fields: {', '.join(review) or 'none'}")
    _emit(logging.INFO if not mismatch else logging.WARNING, "slot-guard", 0.95 if not mismatch else 0.0,
          "slot guard", f"Slot guard: expected={expected}, detected={detected} -> {'OK' if not mismatch else 'FAIL'}")
    return {"document_type": detected, "fields": fields,
            "_slot_mismatch": {"value": mismatch, "action": "reject" if mismatch else "accept"},
            "_review_fields": review}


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


def _self_test() -> None:
    """Offline canonicalization + hardening + sanitization tests; no network."""
    for m in _MODELS:
        assert m["name"] == m["name"].strip()
    assert _MODELS[0]["name"] == "gemini-flash-latest" and _MODELS[1]["name"] == "qwen/qwen3.8-27b"
    # canonical mapping (the image-upload data-loss fix).
    assert canonical_field("gross_weight_kgs") == "gross_weight"
    assert canonical_field("Total Packages") == "number_of_packages"
    assert canonical_field("volume_cbm") == "cbm"
    assert canonical_field("seal_no") == "seal_number"
    assert canonical_field("container_no") == "container_number"
    assert canonical_field("gross_weight") == "gross_weight"
    # reserve math.
    assert _primary_window(8.0) <= 8.0 - _FALLBACK_RESERVE
    assert _primary_window(3.0) == 0.0
    # circuit breaker transient vs persistent.
    _record("t1", False, 503)
    assert _provider_ok("t1") is False
    _record("t1", True)
    assert _provider_ok("t1") is True
    # payload guard.
    assert extract_vision(b"x" * (_MAX_BYTES + 1), "image/png", "INVOICE") is None
    # parse failover-safety.
    assert _try_parse('```json\n{"document_type":"INVOICE"}\n```') == {"document_type": "INVOICE"}
    assert _try_parse("not json") is None and _try_parse(None) is None
    # sanitize with ALIAS keys must yield canonical fields (weights/packages/cbm survive).
    raw = {"document_type": "PACKING_LIST", "fields": {
        "gross_weight_kgs": {"value": "12400", "confidence": 0.9},
        "net_weight_kgs": {"value": "11800", "confidence": 0.9},
        "total_packages": {"value": "4", "confidence": 0.9},
        "volume_cbm": {"value": "47.06", "confidence": 0.9},
        "seal_no": {"value": "SL9928174", "confidence": 0.9},
        "container_no": {"value": "MSKU7894562", "confidence": 0.9}}}
    f, rev, det, mis = _sanitize_vlm_json(raw, "PACKING_LIST")
    assert {"gross_weight", "net_weight", "number_of_packages", "cbm", "seal_number", "container_number"} <= set(f)
    assert det == "PACKING_LIST" and mis is False
    # conf guard before to-order.
    low = {"document_type": "INVOICE", "fields": {
        "consignee": {"value": "TO THE ORDER OF BANK OF CHINA", "confidence": 0.2}}}
    lf, _, _, _ = _sanitize_vlm_json(low, "INVOICE")
    assert "consignee_to_order" not in lf and "issuing_bank" not in lf
    print("vision_extractor self-test OK")


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    _self_test()