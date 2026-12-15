# فائل: backend/services/vision_extractor.py
# مکمل فائل — Gemini (v1beta/v1 + AQ/AIza key) + Groq json_object/reasoning + OpenRouter/Mistral fallbacks

import os, re, json, base64, logging
from typing import Any, Dict, List, Optional
import httpx

logger = logging.getLogger(__name__)

GEMINI_API_KEY     = os.getenv("GEMINI_API_KEY", "")
GROQ_API_KEY       = os.getenv("GROQ_API_KEY", "")
MISTRAL_API_KEY    = os.getenv("MISTRAL_API_KEY", "")
OPENROUTER_API_KEY = os.getenv("OPENROUTER_API_KEY", "")

GEMINI_MODEL     = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
GROQ_MODEL       = os.getenv("GROQ_MODEL", "qwen/qwen3.8-27b")
MISTRAL_MODEL    = os.getenv("MISTRAL_MODEL", "mistral-medium-latest")
OPENROUTER_MODEL = os.getenv("OPENROUTER_MODEL", "google/gemini-2.5-flash")

_GEMINI_MODELS = [
    GEMINI_MODEL,
    "gemini-2.5-flash",
    "gemini-2.5-flash-lite",
    "gemini-2.0-flash",
    "gemini-2.0-flash-exp",
    "gemini-1.5-flash",
    "gemini-1.5-pro",
]
_GEMINI_API_VERSIONS = ["v1beta", "v1"]

_GROQ_MODELS = [
    GROQ_MODEL,
    "qwen/qwen3.8-27b",
    "meta-llama/llama-4-scout-17b-16e-instruct",
    "llama-3.2-90b-vision-preview",
    "llama-3.2-11b-vision-preview",
]

_OPENROUTER_MODELS = [
    OPENROUTER_MODEL,
    "google/gemini-2.5-flash",
    "google/gemini-2.0-flash-001",
    "meta-llama/llama-3.2-11b-vision-instruct:free",
    "qwen/qwen2.5-vl-72b-instruct:free",
    "qwen/qwen2.5-vl-32b-instruct:free",
    "mistralai/mistral-small-3.1-24b-instruct:free",
    "google/gemma-3-27b-it:free",
]

_MISTRAL_MODELS = [
    MISTRAL_MODEL,
    "mistral-medium-latest",
    "mistral-small-latest",
    "ministral-14b-2507",
    "pixtral-large-latest",
]

_FIELD_KEYS = [
    "invoice_number","invoice_date",
    "bl_number","bl_date","on_board_date",
    "awb_number","flight_number",
    "lc_number","po_number",
    "shipper_name","seller_name","buyer_name",
    "consignee","consignee_to_order","notify_party",
    "bank_name","issuing_bank",
    "vessel_name","voyage_number",
    "port_of_loading","port_of_discharge",
    "airport_of_departure","airport_of_destination",
    "place_of_receipt","place_of_delivery",
    "container_number","seal_number","container_type",
    "freight_terms",
    "incoterms","incoterms_rule","incoterms_named_place","incoterms_year",
    "country_of_origin","country_of_destination",
    "total_amount","currency",
    "gross_weight","gross_weight_unit",
    "net_weight","net_weight_unit",
    "chargeable_weight","chargeable_weight_unit",
    "number_of_packages","cbm",
    "hs_code","quantity","payment_terms",
    "insurance_amount","insurance_clauses","insurance_percentage",
    "marks_and_numbers",
    "goods_description","goods_model",
    "originals_count","vat_number","eori",
]

_CRITICAL_KEYS = [
    "invoice_number","invoice_date","bl_number","awb_number","lc_number",
    "total_amount","currency","gross_weight","net_weight",
    "number_of_packages","cbm","hs_code","container_number","seal_number",
    "port_of_loading","port_of_discharge","incoterms","goods_description",
    "consignee","shipper_name","vessel_name","voyage_number",
]

STRICT_PROMPT = (
    "You are a strict trade-document extraction engine.\n"
    "Read the attached document and return ONLY one JSON object. No markdown, no explanation.\n\n"
    "Top-level keys:\n"
    "  document_type: INVOICE | PACKING_LIST | TRANSPORT_DOC | LETTER_OF_CREDIT | UNKNOWN\n"
    "  transport_mode: SEA | AIR | null\n"
    "  fields: object containing these keys, each as {value, confidence, source_snippet}:\n"
    + json.dumps(_FIELD_KEYS) + "\n\n"
    "STRICT RULES:\n"
    "1. If a field is absent/unreadable: value = null, confidence = 0.0, source_snippet = \"\".\n"
    "2. Never guess or autocomplete. Copy numbers exactly (e.g. \"12,400.00\").\n"
    "3. Dates: \"November 15, 2026\". Never numeric.\n"
    "4. Consignee: if \"TO THE ORDER OF <BANK>\": consignee_to_order = bank; "
    "consignee = actual buyer from Notify/Buyer; never bank in consignee.\n"
    "5. Container: 11-char ISO 6346 (e.g. MSKU7894562). Seal: never container.\n"
    "6. Goods: goods_description without HS/Freight/Incoterms; goods_model = model code.\n"
    "7. Weights: value numeric string, unit in *_unit (KG/MT/LBS).\n"
    "8. Currency: 3-letter ISO.\n"
    "9. Incoterms: e.g. CIF Rotterdam; also fill rule/place/year.\n"
    "10. Ports: city + country only, no port code (e.g. Shanghai, China).\n"
    "11. Marks: normalize slashes to spaces: \"RHI ROTTERDAM C/NO. 1-4 MADE IN CHINA\".\n"
    "12. Ignore trailing non-Latin noise (Arabic/Chinese) in goods/marks.\n"
    "13. source_snippet: exact 10-40 char text seen near the value.\n"
    "14. Return valid JSON only.\n"
)

def _safe_json_parse(text: str) -> Optional[Dict[str, Any]]:
    if not text:
        return None
    s = str(text).strip()
    if s.startswith("```"):
        s = re.sub(r"^```(?:json)?\s*", "", s, flags=re.I)
        s = re.sub(r"\s*```$", "", s)
    try:
        obj = json.loads(s)
        return obj if isinstance(obj, dict) else None
    except Exception:
        m = re.search(r"\{[\s\S]*\}", s)
        if m:
            try:
                obj = json.loads(m.group(0))
                return obj if isinstance(obj, dict) else None
            except Exception:
                return None
        return None

def _mime_for(path: Optional[str]) -> str:
    ext = os.path.splitext(path or "")[1].lower()
    return {".jpg":"image/jpeg",".jpeg":"image/jpeg",".png":"image/png",
            ".webp":"image/webp"}.get(ext, "application/pdf")

def _input_to_png_b64_list(file_bytes: bytes, mime: str, max_pages: int = 3, dpi: int = 200) -> List[str]:
    if mime.startswith("image/"):
        return [base64.b64encode(file_bytes).decode("utf-8")]
    try:
        import pymupdf as fitz
    except ImportError:
        import fitz
    images = []
    with fitz.open(stream=file_bytes, filetype="pdf") as doc:
        for i in range(min(len(doc), max_pages)):
            pix = doc[i].get_pixmap(dpi=dpi)
            images.append(base64.b64encode(pix.tobytes("png")).decode("utf-8"))
    return images

def _call_gemini(file_bytes: bytes, mime: str) -> Optional[Dict[str, Any]]:
    if not GEMINI_API_KEY:
        return None
    b64 = base64.b64encode(file_bytes).decode("utf-8")
    payload = {
        "contents": [{"role": "user", "parts": [
            {"text": STRICT_PROMPT},
            {"inline_data": {"mime_type": mime, "data": b64}},
        ]}],
        "generationConfig": {
            "response_mime_type": "application/json",
            "temperature": 0.0,
            "maxOutputTokens": 4096,
        },
    }
    tried = set()
    for model in _GEMINI_MODELS:
        if not model or model in tried:
            continue
        tried.add(model)
        for api_ver in _GEMINI_API_VERSIONS:
            url_q = f"https://generativelanguage.googleapis.com/{api_ver}/models/{model}:generateContent?key={GEMINI_API_KEY}"
            url_h = f"https://generativelanguage.googleapis.com/{api_ver}/models/{model}:generateContent"
            for mode, url, headers in [
                ("query", url_q, {"Content-Type": "application/json"}),
                ("header", url_h, {"x-goog-api-key": GEMINI_API_KEY, "Content-Type": "application/json"}),
            ]:
                try:
                    r = httpx.post(url, headers=headers, json=payload, timeout=60)
                    if r.status_code == 404:
                        continue
                    if r.status_code == 400 and "API key not valid" in r.text:
                        logger.warning("gemini API key invalid for this endpoint")
                        return None
                    r.raise_for_status()
                    data = r.json()
                    text = (data.get("candidates", [{}])[0]
                                .get("content", {}).get("parts", [{}])[0]
                                .get("text", "{}"))
                    logger.info(f"gemini {api_ver}/{model} ({mode}) response: {str(text)[:300]}")
                    parsed = _safe_json_parse(text)
                    if parsed:
                        return parsed
                except Exception as e:
                    logger.warning(f"gemini {api_ver}/{model} ({mode}) failed: {e}")
    return None

def _call_openai_compatible(url: str, headers: dict, model_candidates: List[str],
                            file_bytes: bytes, mime: str) -> Optional[Dict[str, Any]]:
    imgs = _input_to_png_b64_list(file_bytes, mime)
    if not imgs:
        return None
    content = [{"type": "text", "text": STRICT_PROMPT}]
    for b64 in imgs:
        content.append({"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}"}})
    tried = set()
    for model in model_candidates:
        if not model or model in tried:
            continue
        tried.add(model)
        payload = {
            "model": model,
            "messages": [{"role": "user", "content": content}],
            "temperature": 0.0,
            "max_tokens": 4096,
            "response_format": {"type": "json_object"},
        }
        try:
            r = httpx.post(url, headers=headers, json=payload, timeout=60)
            if r.status_code in (400, 404):
                payload.pop("response_format", None)
                r = httpx.post(url, headers=headers, json=payload, timeout=60)
            if r.status_code == 404:
                logger.warning(f"model {model} not found (404), trying next")
                continue
            if r.status_code == 402:
                logger.warning(f"model {model} 402 payment required")
                return None
            r.raise_for_status()
            data = r.json()
            msg = data.get("choices", [{}])[0].get("message", {})
            text = msg.get("content") or msg.get("reasoning_content") or msg.get("reasoning") or ""
            logger.info(f"AI raw ({model}): {str(text)[:400]}")
            parsed = _safe_json_parse(text)
            if parsed:
                return parsed
        except Exception as e:
            logger.warning(f"model {model} failed: {e}")
    return None

def _call_groq(file_bytes: bytes, mime: str):
    if not GROQ_API_KEY:
        return None
    return _call_openai_compatible(
        "https://api.groq.com/openai/v1/chat/completions",
        {"Authorization": f"Bearer {GROQ_API_KEY}", "Content-Type": "application/json"},
        _GROQ_MODELS, file_bytes, mime)

def _call_mistral(file_bytes: bytes, mime: str):
    if not MISTRAL_API_KEY:
        return None
    return _call_openai_compatible(
        "https://api.mistral.ai/v1/chat/completions",
        {"Authorization": f"Bearer {MISTRAL_API_KEY}", "Content-Type": "application/json"},
        _MISTRAL_MODELS, file_bytes, mime)

def _call_openrouter(file_bytes: bytes, mime: str):
    if not OPENROUTER_API_KEY:
        return None
    return _call_openai_compatible(
        "https://openrouter.ai/api/v1/chat/completions",
        {"Authorization": f"Bearer {OPENROUTER_API_KEY}",
         "Content-Type": "application/json",
         "HTTP-Referer": "https://orbit-live.render.com",
         "X-Title": "Orbit Live Compliance"},
        _OPENROUTER_MODELS, file_bytes, mime)

_PROVIDERS = [
    ("gemini", _call_gemini, "GEMINI_API_KEY"),
    ("groq", _call_groq, "GROQ_API_KEY"),
    ("openrouter", _call_openrouter, "OPENROUTER_API_KEY"),
    ("mistral", _call_mistral, "MISTRAL_API_KEY"),
]

def _validate_container_iso6346(cn: str) -> bool:
    if not re.fullmatch(r"[A-Z]{4}\d{7}", cn or ""):
        return False
    vals = [ord(c) - 55 if c.isalpha() else int(c) for c in cn[:4]]
    vals += [int(x) for x in cn[4:10]]
    w = [1, 2, 4, 8, 16, 32, 64, 128, 256, 512]
    chk = sum(v * x for v, x in zip(vals, w)) % 11
    if chk == 10:
        chk = 0
    return chk == int(cn[10])

def _is_bank_like(s: str) -> bool:
    return bool(re.search(r"\bBANK\b|TO\s+THE\s+ORDER\s+OF", str(s or ""), re.I))

def _clean_port_code(v: str) -> str:
    return re.sub(r"\s*\([A-Z]{4,5}\)\s*$", "", str(v or "")).strip()

def _to_num(v) -> Optional[float]:
    if v is None or str(v).upper() in ("", "MISSING", "NULL", "N/A"):
        return None
    n = re.sub(r"[^\d.]", "", str(v))
    try:
        return float(n) if n else None
    except Exception:
        return None

def _normalize_marks(s: str) -> str:
    s = str(s or "").replace("|", " ").replace("/", " ")
    s = re.sub(r"\bC\s*/\s*NO\.?\s*", "C/NO. ", s, flags=re.I)
    s = re.sub(r"\bDIM\s*:.*$", "", s, flags=re.I)
    s = re.sub(r"\bCont\s*:.*$", "", s, flags=re.I)
    s = re.sub(r"\bSeal\s*:.*$", "", s, flags=re.I)
    s = re.sub(r"[\u0600-\u06FF\u4e00-\u9fff]+", "", s)
    return re.sub(r"\s+", " ", s).strip(" :;,-")

def _normalize_weight(val: Any, unit: Any):
    num = _to_num(val)
    if num is None:
        return "MISSING", str(unit or "").upper()
    u = str(unit or "KG").upper().replace(".", "")
    if u in ("KG", "KGS"):
        kg = num
    elif u in ("MT", "TON", "TONS"):
        kg = num * 1000.0
    elif u in ("LB", "LBS"):
        kg = num * 0.45359237
    else:
        kg = num
    return f"{kg:.2f}".rstrip("0").rstrip("."), u or "KG"

def _has_meaningful_data(raw: dict) -> bool:
    if not isinstance(raw, dict):
        return False
    f = raw.get("fields") if isinstance(raw.get("fields"), dict) else raw
    for k in _CRITICAL_KEYS:
        v = f.get(k)
        if isinstance(v, dict):
            v = v.get("value")
        if v not in (None, "", "MISSING", "NULL", "N/A"):
            return True
    return False

def _sanitize_vlm_json(raw: Dict[str, Any]) -> Dict[str, Any]:
    doc_type = str(raw.get("document_type") or "UNKNOWN").upper()
    tmode = raw.get("transport_mode")
    tmode = str(tmode).upper() if tmode else None

    fields_raw = raw.get("fields") if isinstance(raw.get("fields"), dict) else raw
    out: Dict[str, Any] = {}

    for k in _FIELD_KEYS:
        item = fields_raw.get(k)
        if isinstance(item, dict):
            val = item.get("value")
            conf = item.get("confidence")
            snip = item.get("source_snippet", "")
        else:
            val, conf, snip = item, None, ""
        if val is None:
            val = "MISSING"
        val = str(val).strip()
        if val.upper() in ("", "NULL", "N/A", "NONE", "UNKNOWN", "UNDEFINED"):
            val = "MISSING"
        try:
            conf = float(conf) if conf is not None else (0.90 if val != "MISSING" else 0.0)
        except Exception:
            conf = 0.90 if val != "MISSING" else 0.0
        out[k] = {"value": val, "source": str(snip)[:200], "confidence": conf}

    co = out["consignee_to_order"]["value"]
    cons = out["consignee"]["value"]
    notify = out["notify_party"]["value"]
    buyer = out["buyer_name"]["value"]
    if co != "MISSING" and _is_bank_like(co):
        out["issuing_bank"] = {"value": co, "source": "vision-ai To-Order bank", "confidence": 0.90}
        underlying = (notify if notify != "MISSING" and not _is_bank_like(notify)
                      else (buyer if buyer != "MISSING" and not _is_bank_like(buyer) else ""))
        if underlying:
            out["consignee"] = {"value": underlying, "source": "vision-ai underlying", "confidence": 0.88}
    elif cons != "MISSING" and _is_bank_like(cons):
        if notify != "MISSING" and not _is_bank_like(notify):
            out["consignee"] = {"value": notify, "source": "vision-ai notify", "confidence": 0.85}
        elif buyer != "MISSING" and not _is_bank_like(buyer):
            out["consignee"] = {"value": buyer, "source": "vision-ai buyer", "confidence": 0.85}
        if out["issuing_bank"]["value"] == "MISSING":
            out["issuing_bank"] = {"value": cons, "source": "vision-ai recovered", "confidence": 0.85}
        out["consignee_to_order"] = {"value": cons, "source": "vision-ai bank", "confidence": 0.85}

    cn = out["container_number"]["value"]
    if cn != "MISSING" and not _validate_container_iso6346(cn):
        out["container_number"]["confidence"] = min(out["container_number"]["confidence"], 0.55)
        out["container_number"]["iso6346_valid"] = False

    sn = out["seal_number"]["value"]
    if sn != "MISSING" and re.fullmatch(r"[A-Z]{4}\d{7}", sn):
        out["seal_number"] = {"value": "MISSING", "source": "rejected container-like", "confidence": 0.0}

    for base in ("gross_weight", "net_weight"):
        if base in out:
            unit_key = base + "_unit"
            unit_val = out.get(unit_key, {}).get("value", "KG")
            kg, unit = _normalize_weight(out[base]["value"], unit_val)
            out[base + "_raw"] = dict(out[base])
            out[base] = {"value": kg, "source": out[base]["source"], "confidence": out[base]["confidence"]}
            out[unit_key] = {"value": unit, "source": "normalized", "confidence": 0.9}

    gw = _to_num(out["gross_weight"]["value"])
    nw = _to_num(out["net_weight"]["value"])
    if gw is not None and nw is not None and nw > gw:
        out["net_weight"]["confidence"] = min(out["net_weight"]["confidence"], 0.5)
        out["net_weight"]["sanity_warning"] = "net > gross"

    hs = out["hs_code"]["value"]
    if hs != "MISSING" and not re.fullmatch(r"\d{4}(?:\.\d{2}){0,3}", hs):
        out["hs_code"]["confidence"] = min(out["hs_code"]["confidence"], 0.55)

    cur = out["currency"]["value"]
    if cur != "MISSING" and not re.fullmatch(r"[A-Z]{3}", cur):
        m = re.search(r"\b(USD|EUR|GBP|CNY|JPY|AED|SAR|INR|CHF|CAD|AUD|SGD|HKD)\b", cur.upper())
        if m:
            out["currency"]["value"] = m.group(1)

    for k in ("port_of_loading", "port_of_discharge", "place_of_receipt", "place_of_delivery",
              "airport_of_departure", "airport_of_destination"):
        if out[k]["value"] != "MISSING":
            out[k]["value"] = _clean_port_code(out[k]["value"])

    if re.search(r"PORT\s+OF|VESSEL\s*/\s*VOYAGE", out["vessel_name"]["value"], re.I):
        out["vessel_name"] = {"value": "MISSING", "source": "rejected header", "confidence": 0.0}

    if out["marks_and_numbers"]["value"] != "MISSING":
        out["marks_and_numbers"]["value"] = _normalize_marks(out["marks_and_numbers"]["value"])

    gd = out["goods_description"]["value"]
    if gd != "MISSING":
        gd = re.sub(r"\bHS\s*Code\s*:?\s*\d[\d.]*", "", gd, flags=re.I)
        gd = re.sub(r"\bFREIGHT\s+PREPAID\b", "", gd, flags=re.I)
        gd = re.sub(r"\bINCOTERMS\s*:.*$", "", gd, flags=re.I)
        gd = re.sub(r"[\u0600-\u06FF\u4e00-\u9fff]+", "", gd)
        gd = re.sub(r"\s+", " ", gd).strip(" :;,-")
        out["goods_description"]["value"] = gd or "MISSING"

    if out["goods_model"]["value"] == "MISSING" and out["goods_description"]["value"] != "MISSING":
        m = re.search(r"\b([A-Z]{2,}[-\s]?[A-Z0-9]*\d{2,}[A-Z0-9]*)\b", out["goods_description"]["value"])
        if m:
            model = m.group(1).upper().replace(" ", "")
            if not re.fullmatch(r"[A-Z]{4}\d{7}", model) and not re.fullmatch(r"\d{4}\.\d{2}", model):
                out["goods_model"] = {"value": model, "source": "from goods_description", "confidence": 0.85}

    aliases = {
        "invoice_no":"invoice_number","bl_no":"bl_number","po":"po_number",
        "lc_no":"lc_number","shipper":"shipper_name","seller":"seller_name",
        "buyer":"buyer_name","consignee_name":"consignee","notify":"notify_party",
        "vessel":"vessel_name","voyage":"voyage_number","pol":"port_of_loading",
        "pod":"port_of_discharge","gross_wt":"gross_weight","net_wt":"net_weight",
        "packages":"number_of_packages","marks":"marks_and_numbers",
        "shipping_marks":"marks_and_numbers","mark_and_numbers":"marks_and_numbers",
        "description":"goods_description","goods":"goods_description",
    }
    for a, s in aliases.items():
        out[a] = dict(out.get(s, {"value":"MISSING","source":"","confidence":0.0}))

    out["_document_type"] = {"value": doc_type, "source": "vision-ai",
                             "confidence": 0.95 if doc_type != "UNKNOWN" else 0.0}
    if tmode:
        out["_transport_mode"] = {"value": tmode, "source": "vision-ai", "confidence": 0.95}

    review = [k for k in _CRITICAL_KEYS if out.get(k, {}).get("confidence", 1.0) < 0.90]
    out["_review_required"] = {"value": bool(review), "source": "confidence gate", "confidence": 1.0}
    out["_review_fields"] = {"value": review, "source": "confidence gate", "confidence": 1.0}
    return out

def extract_fields_vision_once(path: Optional[str] = None,
                               file_bytes: Optional[bytes] = None,
                               mime_type: Optional[str] = None) -> Dict[str, Any]:
    if file_bytes is None:
        if not path:
            return {}
        try:
            with open(path, "rb") as f:
                file_bytes = f.read()
        except Exception as e:
            logger.error(f"vision: cannot read file {path}: {e}")
            return {}

    mime = mime_type or _mime_for(path)

    for name, fn, key_env in _PROVIDERS:
        if not os.getenv(key_env):
            logger.info(f"vision: {name} skip (no API key)")
            continue
        try:
            logger.info(f"vision: calling {name} (single attempt)")
            raw = fn(file_bytes, mime)
            if raw and isinstance(raw, dict) and _has_meaningful_data(raw):
                logger.info(f"vision: {name} succeeded — stop chain")
                return _sanitize_vlm_json(raw)
            logger.warning(f"vision: {name} returned no useful data — trying next")
        except Exception as e:
            logger.warning(f"vision: {name} failed: {e} — trying next")

    logger.warning("vision: all AIs failed")
    return {}

def list_available_providers() -> List[str]:
    return [name for name, _, env in _PROVIDERS if os.getenv(env)]