import os, re, json, base64, time, logging, shutil, subprocess, tempfile, glob
from typing import Any, Dict, List, Optional
import httpx
logger = logging.getLogger(__name__)
GEMINI_API_KEY     = (os.getenv("GEMINI_API_KEY") or "").strip()
GROQ_API_KEY       = (os.getenv("GROQ_API_KEY") or "").strip()
OPENROUTER_API_KEY = (os.getenv("OPENROUTER_API_KEY") or "").strip()
_GEMINI_MODELS = ["gemini-2.5-flash", "gemini-2.0-flash", "gemini-1.5-flash", "gemini-flash-latest", "gemini-3.5-flash-lite", "gemini-flash-lite-latest"]
_GEMINI_VERSIONS = ["v1beta", "v1"]
_GROQ_TEXT_MODELS = ["llama-3.3-70b-versatile", "llama-3.1-70b-versatile", "llama-3.1-8b-instant"]
_FIELD_KEYS = [
    "invoice_number", "invoice_date", "packing_list_number", "packing_date",
    "bl_number", "bl_date", "on_board_date", "shipped_on_board_date", "date_of_issue",
    "awb_number", "flight_number", "lc_number", "lc_date", "po_number",
    "shipper_name", "seller_name", "seller_address", "seller_contact",
    "buyer_name", "buyer_address", "buyer_contact",
    "consignee", "consignee_to_order", "consignee_address",
    "notify_party", "notify_party_address", "bank_name", "issuing_bank",
    "vessel_name", "voyage_number", "port_of_loading", "port_of_discharge",
    "airport_of_departure", "airport_of_destination", "place_of_receipt", "place_of_delivery",
    "container_number", "seal_number", "container_type", "freight_terms",
    "incoterms", "incoterms_rule", "incoterms_named_place", "incoterms_year",
    "country_of_origin", "country_of_destination",
    "total_amount", "currency", "fob_value", "freight_amount", "insurance_amount",
    "payment_terms", "insurance_clauses", "insurance_percentage",
    "gross_weight", "gross_weight_unit", "gross_weight_raw",
    "net_weight", "net_weight_unit", "net_weight_raw",
    "chargeable_weight", "chargeable_weight_unit",
    "number_of_packages", "package_type", "quantity", "unit_of_measure",
    "cbm", "carton_cbm_sum", "hs_code",
    "marks_and_numbers", "goods_description", "goods_model", "originals_count",
    "vat_number", "eori",
    "line_items", "carton_rows", "carton_ranges", "dimensions",
    "pl_invoice_number", "bl_invoice_ref", "reference_number",
]
_DOC_REQUIRED = {
    "INVOICE": ["invoice_number", "invoice_date", "seller_name", "buyer_name", "total_amount", "currency", "hs_code", "incoterms", "country_of_origin", "port_of_loading", "port_of_discharge", "gross_weight", "net_weight", "number_of_packages", "goods_description"],
    "PACKING_LIST": ["packing_list_number", "invoice_number", "consignee", "number_of_packages", "gross_weight", "net_weight", "cbm", "marks_and_numbers", "seller_name", "port_of_loading"],
    "BILL_OF_LADING": ["shipper_name", "consignee", "vessel_name", "voyage_number", "port_of_loading", "port_of_discharge", "gross_weight", "freight_terms", "on_board_date", "originals_count", "cbm", "container_number", "seal_number", "notify_party"],
    "TRANSPORT_DOC": ["shipper_name", "consignee", "vessel_name", "voyage_number", "port_of_loading", "port_of_discharge", "gross_weight", "freight_terms", "on_board_date", "originals_count", "cbm", "container_number", "seal_number", "notify_party"],
}
_CRITICAL_KEYS = [
    "invoice_number", "invoice_date", "packing_list_number", "bl_number", "bl_date", "on_board_date",
    "awb_number", "lc_number", "total_amount", "currency", "gross_weight", "net_weight",
    "number_of_packages", "cbm", "hs_code", "container_number", "seal_number",
    "port_of_loading", "port_of_discharge", "incoterms", "goods_description",
    "consignee", "shipper_name", "vessel_name", "voyage_number", "freight_terms",
]
_RULES = (
    "STRICT RULES:\n"
    "1. Absent/unreadable: value=null, confidence=0.0, source_snippet=''.\n"
    "2. Never guess. Copy numbers exactly ('12,400.00').\n"
    "3. Dates as written: 'November 15, 2026'.\n"
    "4. B/L consignee 'TO THE ORDER OF <BANK>': keep full string in consignee and bank in consignee_to_order. DO NOT overwrite consignee with Notify/Buyer; Notify goes to notify_party.\n"
    "5. Container = 11-char ISO 6346 (MSKU7894562). Seal is NEVER the container.\n"
    "6. goods_description excludes HS/Freight/Incoterms; goods_model = model code (e.g. HP-5000X).\n"
    "7. Weights: numeric string in value; unit in *_unit (KG/MT/LBS). Keep *_raw too.\n"
    "8. Currency: 3-letter ISO. Ports: city + country, no port code.\n"
    "9. Incoterms: 'CIF Rotterdam'; also fill rule/place/year.\n"
    "10. Marks: slashes to spaces. Ignore non-Latin noise.\n"
    "11. source_snippet: exact 10-40 chars near the value.\n"
    "12. line_items (Invoice): array of {description, hs_code, quantity, unit_price, amount}.\n"
    "13. carton_rows (Packing List): array of {carton_no, description, quantity, length, width, height, dimensions, net_weight, gross_weight, cbm, count}.\n"
    "14. carton_ranges: array of {from, to}.\n"
    "15. Return valid JSON only.\n"
)
def _schema(expected: Optional[str] = None) -> str:
    exp = f"Expected document_type is {expected}. If content is clearly another type, still return detected document_type and set slot_mismatch=true.\n" if expected else ""
    return (
        "Top-level keys:\n"
        "  document_type: INVOICE | PACKING_LIST | BILL_OF_LADING | TRANSPORT_DOC | LETTER_OF_CREDIT | AIR_WAYBILL | UNKNOWN\n"
        "  transport_mode: SEA | AIR | null\n"
        "  fields: object with these keys, each {value, confidence, source_snippet}:\n"
        + json.dumps(_FIELD_KEYS) + "\n\n" + exp
    )
def _build_prompt(expected: Optional[str] = None, text_mode: bool = False) -> str:
    base = ("You are a strict trade-document extraction engine.\n"
            + ("Below is raw text of ONE trade document (may be noisy OCR).\n" if text_mode else "Read the attached document.\n")
            + "Return ONLY one JSON object, no markdown.\n\n")
    return base + _schema(expected) + _RULES + ("\nOCR may break spacing; reconstruct labels but never invent values.\n" if text_mode else "")
def STRICT_PROMPT(expected: Optional[str] = None) -> str:
    return _build_prompt(expected, text_mode=False)
def TEXT_PROMPT(expected: Optional[str] = None) -> str:
    return _build_prompt(expected, text_mode=True)
def _safe_json_parse(text: str) -> Optional[Dict[str, Any]]:
    if not text:
        return None
    s = str(text).strip()
    s = re.sub(r"^`(?:json)?\s*", "", s, flags=re.I)
    s = re.sub(r"\s*`$", "", s)
    try:
        o = json.loads(s)
        return o if isinstance(o, dict) else None
    except Exception:
        m = re.search(r"{[\s\S]*}", s)
        if m:
            try:
                o = json.loads(m.group(0))
                return o if isinstance(o, dict) else None
            except Exception:
                return None
    return None
def _mime_for(path: Optional[str]) -> str:
    ext = os.path.splitext(path or "")[1].lower()
    return {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".webp": "image/webp"}.get(ext, "application/pdf")
def _post_retry(url, headers, payload, timeout=90, tries=4):
    last = None
    for i in range(tries):
        try:
            r = httpx.post(url, headers=headers, json=payload, timeout=timeout)
            if r.status_code in (404, 500, 502, 503, 504):
                w = min(2 ** i, 8)
                logger.warning(f"transient {r.status_code} retry {i+1}/{tries} in {w}s")
                time.sleep(w)
                last = r
                continue
            return r
        except (httpx.TimeoutException, httpx.TransportError) as e:
            w = min(2 ** i, 8)
            logger.warning(f"transport {e} retry in {w}s")
            time.sleep(w)
            continue
        except Exception as e:
            logger.warning(f"post failed: {e}")
            return None
    return last
def _call_gemini(file_bytes: bytes, mime: str, expected: Optional[str] = None) -> Optional[Dict[str, Any]]:
    if not GEMINI_API_KEY:
        return None
    b64 = base64.b64encode(file_bytes).decode()
    payload = {
        "contents": [{"role": "user", "parts": [
            {"text": STRICT_PROMPT(expected)},
            {"inline_data": {"mime_type": mime, "data": b64}}
        ]}],
        "generationConfig": {"response_mime_type": "application/json", "temperature": 0.0, "maxOutputTokens": 8192},
    }
    headers = {"x-goog-api-key": GEMINI_API_KEY, "Content-Type": "application/json"}
    for model in _GEMINI_MODELS:
        for ver in _GEMINI_VERSIONS:
            url = f"https://generativelanguage.googleapis.com/{ver}/models/{model}:generateContent"
            r = _post_retry(url, headers, payload, tries=2)
            if r is None:
                continue
            if r.status_code == 429:
                logger.warning(f"gemini {model} quota 429 -> next")
                break
            if r.status_code in (401, 403):
                logger.error(f"gemini auth rejected: {r.text[:200]}")
                return None
            if r.status_code != 200:
                logger.warning(f"gemini {ver}/{model}: {r.status_code}")
                continue
            try:
                parts = r.json().get("candidates", [{}])[0].get("content", {}).get("parts", [])
                parsed = _safe_json_parse(" ".join(p.get("text", "") for p in parts))
                if parsed:
                    logger.info(f"gemini {ver}/{model}: SUCCESS")
                    return parsed
            except Exception as e:
                logger.warning(f"gemini parse: {e}")
    return None
def _call_gemini_text(doc_text: str, expected: Optional[str] = None) -> Optional[Dict[str, Any]]:
    if not GEMINI_API_KEY or not doc_text or len(doc_text.strip()) < 40:
        return None
    body = doc_text[:28000]
    payload = {
        "contents": [{"role": "user", "parts": [
            {"text": TEXT_PROMPT(expected) + "\nDOCUMENT TEXT:\n" + body}
        ]}],
        "generationConfig": {"response_mime_type": "application/json", "temperature": 0.0, "maxOutputTokens": 8192},
    }
    headers = {"x-goog-api-key": GEMINI_API_KEY, "Content-Type": "application/json"}
    for model in _GEMINI_MODELS:
        for ver in _GEMINI_VERSIONS:
            url = f"https://generativelanguage.googleapis.com/{ver}/models/{model}:generateContent"
            r = _post_retry(url, headers, payload, tries=2)
            if r is None:
                continue
            if r.status_code == 429:
                break
            if r.status_code != 200:
                continue
            try:
                parts = r.json().get("candidates", [{}])[0].get("content", {}).get("parts", [])
                parsed = _safe_json_parse(" ".join(p.get("text", "") for p in parts))
                if parsed:
                    return parsed
            except Exception:
                continue
    return None
def _call_groq_text(doc_text: str, expected: Optional[str] = None) -> Optional[Dict[str, Any]]:
    if not GROQ_API_KEY or not doc_text or len(doc_text.strip()) < 40:
        return None
    body = doc_text[:24000]
    headers = {"Authorization": f"Bearer {GROQ_API_KEY}", "Content-Type": "application/json"}
    for model in _GROQ_TEXT_MODELS:
        payload = {
            "model": model,
            "messages": [
                {"role": "system", "content": TEXT_PROMPT(expected)},
                {"role": "user", "content": "DOCUMENT TEXT:\n" + body}
            ],
            "temperature": 0.0,
            "max_tokens": 8192,
            "response_format": {"type": "json_object"},
        }
        r = _post_retry("https://api.groq.com/openai/v1/chat/completions", headers, payload, tries=2)
        if r is None:
            continue
        if r.status_code == 429:
            continue
        if r.status_code in (400, 404):
            payload.pop("response_format", None)
            r = _post_retry("https://api.groq.com/openai/v1/chat/completions", headers, payload, tries=1)
            if r is None or r.status_code != 200:
                continue
        if r.status_code != 200:
            continue
        try:
            msg = r.json().get("choices", [{}])[0].get("message", {})
            parsed = _safe_json_parse(msg.get("content") or "")
            if parsed:
                return parsed
        except Exception:
            continue
    return None
def call_gemini_text(doc_text: str, expected: Optional[str] = None) -> Optional[Dict[str, Any]]:
    res = _call_groq_text(doc_text, expected)
    if res:
        return res
    return _call_gemini_text(doc_text, expected)
def _local_text(file_bytes: bytes) -> str:
    try:
        try:
            import pymupdf as fitz
        except ImportError:
            import fitz
        with fitz.open(stream=file_bytes, filetype="pdf") as doc:
            return "\n".join(p.get_text("text") or "" for p in doc)
    except Exception:
        return ""
def _ocr_text(file_bytes: bytes) -> str:
    if not (shutil.which("tesseract") and shutil.which("pdftoppm")):
        return ""
    tmp = tempfile.mkdtemp(prefix="ocr")
    try:
        pdf = os.path.join(tmp, "in.pdf")
        with open(pdf, "wb") as f:
            f.write(file_bytes)
        subprocess.run(["pdftoppm", "-png", "-r", "200", pdf, os.path.join(tmp, "pg")],
                       check=True, capture_output=True, timeout=300)
        out = []
        for img in sorted(glob.glob(os.path.join(tmp, "pg-*.png")))[:6]:
            for lang in ("eng", "eng+ara"):
                try:
                    r = subprocess.run(["tesseract", img, "stdout", "-l", lang],
                                       capture_output=True, text=True, timeout=120)
                    if r.returncode == 0 and r.stdout.strip():
                        out.append(r.stdout)
                        break
                except Exception:
                    continue
        return "\n".join(out)
    except Exception as e:
        logger.warning(f"OCR failed: {e}")
        return ""
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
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
def _is_bank_like(s) -> bool:
    return bool(re.search(r"\bBANK\b|TO\s+THE\s+ORDER\s+OF", str(s or ""), re.I))
def _clean_port_code(v) -> str:
    return re.sub(r"\s*([A-Z]{4,5})\s*$", "", str(v or "")).strip()
def _to_num(v):
    if v is None or str(v).upper() in ("", "MISSING", "NULL", "N/A"):
        return None
    n = re.sub(r"[^\d.]", "", str(v))
    try:
        return float(n) if n else None
    except Exception:
        return None
def _normalize_marks(s) -> str:
    s = str(s or "").replace("|", " ").replace("/", " ")
    s = re.sub(r"\bC\s*/\s*NO.?\s*", "C/NO. ", s, flags=re.I)
    s = re.sub(r"\bDIM\s*:.*$", " ", s, flags=re.I)
    s = re.sub(r"\bSeal\s*:.*$", " ", s, flags=re.I)
    s = re.sub(r"[\u0600-\u06FF\u4e00-\u9fff]+", " ", s)
    return re.sub(r"\s+", " ", s).strip(" :;,-")
def _normalize_weight(val, unit):
    num = _to_num(val)
    if num is None:
        return "MISSING", str(unit or "").upper()
    u = str(unit or "KG").upper().replace(".", "")
    if u in ("KG", "KGS"):
        kg = num
    elif u in ("MT", "TON", "TONS", "TONNES"):
        kg = num * 1000.0
    elif u in ("LB", "LBS"):
        kg = num * 0.45359237
    else:
        kg = num
    return f"{kg:.2f}".rstrip("0").rstrip("."), u or "KG"
def _has_meaningful_data(raw) -> bool:
    if not isinstance(raw, dict):
        return False
    f = raw.get("fields") if isinstance(raw.get("fields"), dict) else raw
    for k in _CRITICAL_KEYS:
        v = f.get(k)
        if isinstance(v, dict):
            v = v.get("value")
        if v not in (None, "", "MISSING", "NULL", "N/A", [], {}):
            return True
    return False
def _norm_doc_type(raw_type: str) -> str:
    t = str(raw_type or "UNKNOWN").upper().strip()
    if t in ("TRANSPORT_DOC", "BILL_OF_LADING", "BILL OF LADING", "B/L", "BL"):
        return "BILL_OF_LADING"
    if t in ("INVOICE", "COMMERCIAL_INVOICE", "COMMERCIAL INVOICE"):
        return "INVOICE"
    if t in ("PACKING_LIST", "PACKING LIST", "PL"):
        return "PACKING_LIST"
    if t in ("LETTER_OF_CREDIT", "L/C"):
        return "LETTER_OF_CREDIT"
    if t in ("AIR_WAYBILL", "AWB", "AIR WAYBILL"):
        return "AIR_WAYBILL"
    return t or "UNKNOWN"
def _canonical_24_map(out: Dict[str, Any], doc_type: str):
    # Map 24-field names into canonical vision keys if present
    def put(dst, src, conf_default=0.95):
        if dst in out and out[dst].get("value") != "MISSING":
            return
        v = out.get(src)
        if isinstance(v, dict) and v.get("value") not in (None, "", "MISSING", []):
            out[dst] = {"value": v["value"], "source": v.get("source", "24-field"), "confidence": v.get("confidence", conf_default)}
    put("seller_name", "document_seller_name")
    put("seller_address", "seller_address")
    put("buyer_name", "buyer_name")
    put("buyer_address", "buyer_address")
    put("hs_code", "hs_code")
    put("quantity", "quantity")
    put("unit_of_measure", "unit_of_measure")
    put("gross_weight", "gross_weight")
    put("net_weight", "net_weight")
    put("number_of_packages", "number_of_packages")
    put("package_type", "package_type_code")
    put("incoterms", "incoterms")
    put("port_of_loading", "port_of_loading")
    put("port_of_discharge", "port_of_discharge")
    # doc-specific identifier/date/currency/total from 24-field aliases
    if out.get("document_identifier", {}).get("value") not in (None, "", "MISSING"):
        val = out["document_identifier"]
        if doc_type == "INVOICE":
            put("invoice_number", "document_identifier")
        elif doc_type == "PACKING_LIST":
            put("packing_list_number", "document_identifier")
        else:
            put("bl_number", "document_identifier")
    if out.get("document_issue_date", {}).get("value") not in (None, "", "MISSING"):
        if doc_type == "INVOICE":
            put("invoice_date", "document_issue_date")
        elif doc_type == "PACKING_LIST":
            put("packing_date", "document_issue_date")
        else:
            put("bl_date", "document_issue_date")
        put("on_board_date", "document_issue_date")
    put("currency", "document_currency_code")
    put("total_amount", "total_invoice_amount")
    put("notify_party", "notify_party_name")
    put("consignee", "consignee_name")
    if out.get("transport_mode_code", {}).get("value") not in (None, "", "MISSING") and "_transport_mode" not in out:
        out["_transport_mode"] = {"value": str(out["transport_mode_code"]["value"]).upper(), "source": "24-field", "confidence": 0.9}
def _sanitize_vlm_json(raw: Dict[str, Any], expected_doc_type: Optional[str] = None) -> Dict[str, Any]:
    raw = raw or {}
    detected_raw = raw.get("document_type") or raw.get("_document_type") or "UNKNOWN"
    doc_type = _norm_doc_type(detected_raw)
    tmode = raw.get("transport_mode")
    tmode = str(tmode).upper() if tmode else None
    fr = raw.get("fields") if isinstance(raw.get("fields"), dict) else raw
    out: Dict[str, Any] = {}
    for k in _FIELD_KEYS:
        item = fr.get(k)
        if isinstance(item, dict):
            val = item.get("value")
            conf = item.get("confidence")
            snip = item.get("source_snippet") or item.get("source") or ""
        else:
            val, conf, snip = item, None, ""
        if k in ("line_items", "carton_rows", "carton_ranges"):
            if not isinstance(val, list):
                val = [] if val in (None, "MISSING", "") else val
            c = float(conf) if conf is not None else (0.95 if val else 0.0)
            out[k] = {"value": val, "source": str(snip)[:200], "confidence": c}
            continue
        if k == "dimensions":
            if isinstance(val, dict):
                out[k] = {"value": val, "source": str(snip)[:200], "confidence": float(conf or 0.9)}
            elif val not in (None, "", "MISSING"):
                out[k] = {"value": str(val), "source": str(snip)[:200], "confidence": float(conf or 0.9)}
            else:
                out[k] = {"value": "MISSING", "source": "", "confidence": 0.0}
            continue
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
    _canonical_24_map(out, doc_type)
    # --- CONSIGNEE / TO-ORDER FIX ---
    # NEVER overwrite real consignee with notify/buyer.
    co = out.get("consignee_to_order", {}).get("value", "MISSING")
    cons = out.get("consignee", {}).get("value", "MISSING")
    if co != "MISSING" and _is_bank_like(co):
        if out.get("issuing_bank", {}).get("value") == "MISSING":
            out["issuing_bank"] = {"value": co, "source": "to-order bank", "confidence": 0.90}
        # If consignee missing, use to-order string (not notify/buyer)
        if cons == "MISSING":
            out["consignee"] = {"value": "TO THE ORDER OF " + co if not re.search(r"TO\s+THE\s+ORDER", co, re.I) else co,
                                "source": "consignee_to_order", "confidence": 0.90}
    # If consignee was mistakenly replaced by notify/buyer earlier, and raw text had TO THE ORDER, keep to-order
    if cons != "MISSING" and _is_bank_like(cons) and co == "MISSING":
        out["consignee_to_order"] = {"value": cons, "source": "consignee-bank", "confidence": 0.85}
    # Container & seal validation
    cn = out["container_number"]["value"]
    if cn != "MISSING" and not _validate_container_iso6346(cn):
        out["container_number"]["confidence"] = min(out["container_number"]["confidence"], 0.55)
        out["container_number"]["iso6346_valid"] = False
    sn = out["seal_number"]["value"]
    if sn != "MISSING" and re.fullmatch(r"[A-Z]{4}\d{7}", sn):
        out["seal_number"] = {"value": "MISSING", "source": "rejected container-like", "confidence": 0.0}
    # Weights normalization
    for base in ("gross_weight", "net_weight"):
        uk = base + "_unit"
        kg, unit = _normalize_weight(out[base]["value"], out.get(uk, {}).get("value", "KG"))
        out[base + "_raw"] = dict(out[base])
        out[base] = {"value": kg, "source": out[base]["source"], "confidence": out[base]["confidence"]}
        out[uk] = {"value": unit, "source": "normalized", "confidence": 0.9}
    gw, nw = _to_num(out["gross_weight"]["value"]), _to_num(out["net_weight"]["value"])
    if gw is not None and nw is not None and nw > gw:
        out["net_weight"]["confidence"] = min(out["net_weight"]["confidence"], 0.5)
        out["net_weight"]["sanity_warning"] = "net > gross"
    # HS validation
    hs = out["hs_code"]["value"]
    if hs != "MISSING" and not re.fullmatch(r"\d{4}(?:\.\d{2}){0,3}", hs):
        out["hs_code"]["confidence"] = min(out["hs_code"]["confidence"], 0.55)
    # Currency
    cur = out["currency"]["value"]
    if cur != "MISSING" and not re.fullmatch(r"[A-Z]{3}", cur):
        m = re.search(r"\b(USD|EUR|GBP|CNY|JPY|AED|SAR|INR|CHF|CAD|AUD|SGD|HKD)\b", cur.upper())
        if m:
            out["currency"]["value"] = m.group(1)
    # Ports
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
        out["goods_description"]["value"] = re.sub(r"\s+", " ", gd).strip(" :;,-") or "MISSING"
    if out["goods_model"]["value"] == "MISSING" and out["goods_description"]["value"] != "MISSING":
        m = re.search(r"\b([A-Z]{2,}[-\s]?[A-Z0-9]*\d{2,}[A-Z0-9]*)\b", out["goods_description"]["value"])
        if m:
            mdl = m.group(1).upper().replace(" ", "")
            if not re.fullmatch(r"[A-Z]{4}\d{7}", mdl) and not re.fullmatch(r"\d{4}\.\d{2}", mdl):
                out["goods_model"] = {"value": mdl, "source": "from description", "confidence": 0.85}
    # Aliases (two-way compatibility for cross_matcher / rules / UI)
    aliases = {
        "invoice_no": "invoice_number", "bl_no": "bl_number", "po": "po_number",
        "lc_no": "lc_number", "shipper": "shipper_name", "seller": "seller_name",
        "buyer": "buyer_name", "consignee_name": "consignee", "notify": "notify_party",
        "vessel": "vessel_name", "voyage": "voyage_number", "pol": "port_of_loading",
        "pod": "port_of_discharge", "gross_wt": "gross_weight", "net_wt": "net_weight",
        "packages": "number_of_packages", "marks": "marks_and_numbers",
        "shipping_marks": "marks_and_numbers", "mark_and_numbers": "marks_and_numbers",
        "description": "goods_description", "goods": "goods_description",
    }
    for a, s in aliases.items():
        if s in out:
            out[a] = dict(out[s])
        elif a in out and s not in out:
            out[s] = dict(out[a])
    # Document type & mismatch flag
    out["_document_type"] = {"value": doc_type, "source": "vision-ai",
                             "confidence": 0.95 if doc_type != "UNKNOWN" else 0.0}
    if tmode:
        out["_transport_mode"] = {"value": tmode, "source": "vision-ai", "confidence": 0.95}
    if expected_doc_type:
        exp = _norm_doc_type(expected_doc_type)
        # Allow TRANSPORT_DOC alias handled by _norm_doc_type
        if doc_type not in (exp, "UNKNOWN") and not (exp == "BILL_OF_LADING" and doc_type == "TRANSPORT_DOC"):
            out["_slot_mismatch"] = {
                "value": True,
                "source": "slot-guard",
                "confidence": 1.0,
                "expected": exp,
                "detected": doc_type,
                "message": f"Slot expects {exp} but document looks like {doc_type}."
            }
        else:
            out["_slot_mismatch"] = {"value": False, "source": "slot-guard", "confidence": 1.0}
    # Review fields scoped to doc type (no false review for fields that don't belong to doc)
    req_keys = _DOC_REQUIRED.get(exp if expected_doc_type else doc_type, _CRITICAL_KEYS)
    review = [k for k in req_keys if out.get(k, {}).get("confidence", 1.0) < 0.90]
    # Special-case: B/L template without explicit BL No -> do not force review on bl_number
    if doc_type == "BILL_OF_LADING" and out.get("bl_number", {}).get("value") == "MISSING":
        if out.get("reference_number", {}).get("value") != "MISSING" or out.get("lc_number", {}).get("value") != "MISSING":
            if "bl_number" in review:
                review.remove("bl_number")
    out["_review_required"] = {"value": bool(review), "source": "confidence gate", "confidence": 1.0}
    out["_review_fields"] = {"value": review, "source": "confidence gate", "confidence": 1.0}
    return out
def extract_fields_vision_once(path: Optional[str] = None,
                               file_bytes: Optional[bytes] = None,
                               mime_type: Optional[str] = None,
                               expected_doc_type: Optional[str] = None) -> Dict[str, Any]:
    if file_bytes is None:
        if not path:
            return {}
        try:
            with open(path, "rb") as f:
                file_bytes = f.read()
        except Exception as e:
            logger.error(f"vision: cannot read {path}: {e}")
            return {}
    mime = mime_type or _mime_for(path)
    try:
        raw = _call_gemini(file_bytes, mime, expected_doc_type)
        if raw and _has_meaningful_data(raw):
            logger.info("vision: Gemini OK")
            return _sanitize_vlm_json(raw, expected_doc_type=expected_doc_type)
    except Exception as e:
        logger.warning(f"vision: Gemini {e}")
    txt = _local_text(file_bytes) if mime == "application/pdf" else ""
    if txt and len(txt.strip()) > 200:
        try:
            raw = _call_groq_text(txt, expected_doc_type)
            if raw and _has_meaningful_data(raw):
                logger.info("vision: Groq(local text) OK")
                return _sanitize_vlm_json(raw, expected_doc_type=expected_doc_type)
        except Exception as e:
            logger.warning(f"vision: Groq text {e}")
    if mime == "application/pdf":
        ocr = _ocr_text(file_bytes)
        if ocr and len(ocr.strip()) > 100:
            try:
                raw = _call_groq_text(ocr, expected_doc_type)
                if raw and _has_meaningful_data(raw):
                    logger.info("vision: OCR+Groq OK")
                    return _sanitize_vlm_json(raw, expected_doc_type=expected_doc_type)
            except Exception as e:
                logger.warning(f"vision: OCR+Groq {e}")
    logger.warning("vision: all paths exhausted")
    return {}
def extract_fields_from_text(doc_text: str, expected_doc_type: Optional[str] = None) -> Dict[str, Any]:
    raw = call_gemini_text(doc_text, expected_doc_type)
    if raw:
        return _sanitize_vlm_json(raw, expected_doc_type=expected_doc_type)
    return {}