import os, re, json, base64, time, logging, shutil, subprocess, tempfile, glob
from typing import Any, Dict, List, Optional
import httpx

logger = logging.getLogger(__name__)

GEMINI_API_KEY     = (os.getenv("GEMINI_API_KEY") or "").strip()
GROQ_API_KEY       = (os.getenv("GROQ_API_KEY") or "").strip()
OPENROUTER_API_KEY = (os.getenv("OPENROUTER_API_KEY") or "").strip()

# Live-verified on this key (models list + supportedGenerationMethods)
_GEMINI_MODELS = ["gemini-3.5-flash-lite", "gemini-flash-lite-latest"]
_GEMINI_VERSIONS = ["v1beta", "v1"]
_GROQ_TEXT_MODELS = ["openai/gpt-oss-120b", "openai/gpt-oss-20b"]

_FIELD_KEYS = [
    "invoice_number","invoice_date","bl_number","bl_date","on_board_date",
    "awb_number","flight_number","lc_number","po_number",
    "shipper_name","seller_name","buyer_name","consignee","consignee_to_order",
    "notify_party","bank_name","issuing_bank","vessel_name","voyage_number",
    "port_of_loading","port_of_discharge","airport_of_departure","airport_of_destination",
    "place_of_receipt","place_of_delivery","container_number","seal_number","container_type",
    "freight_terms","incoterms","incoterms_rule","incoterms_named_place","incoterms_year",
    "country_of_origin","country_of_destination","total_amount","currency",
    "gross_weight","gross_weight_unit","net_weight","net_weight_unit",
    "chargeable_weight","chargeable_weight_unit","number_of_packages","cbm",
    "hs_code","quantity","payment_terms","insurance_amount","insurance_clauses",
    "insurance_percentage","marks_and_numbers","goods_description","goods_model",
    "originals_count","vat_number","eori",
]

_CRITICAL_KEYS = [
    "invoice_number","invoice_date","bl_number","awb_number","lc_number",
    "total_amount","currency","gross_weight","net_weight","number_of_packages",
    "cbm","hs_code","container_number","seal_number","port_of_loading",
    "port_of_discharge","incoterms","goods_description","consignee",
    "shipper_name","vessel_name","voyage_number",
]

_RULES = (
    "STRICT RULES:\n"
    "1. Absent/unreadable: value=null, confidence=0.0, source_snippet=\"\".\n"
    "2. Never guess. Copy numbers exactly (\"12,400.00\").\n"
    "3. Dates as written: \"November 15, 2026\".\n"
    "4. \"TO THE ORDER OF <BANK>\": bank -> consignee_to_order; real buyer (Notify/Buyer) -> consignee.\n"
    "5. Container = 11-char ISO 6346 (MSKU7894562). Seal is NEVER the container.\n"
    "6. goods_description excludes HS/Freight/Incoterms; goods_model = model code.\n"
    "7. Weights: numeric string in value; unit in *_unit (KG/MT/LBS).\n"
    "8. Currency: 3-letter ISO. Ports: city + country, no port code.\n"
    "9. Incoterms: \"CIF Rotterdam\"; also fill rule/place/year.\n"
    "10. Marks: slashes to spaces. Ignore non-Latin noise.\n"
    "11. source_snippet: exact 10-40 chars near the value.\n"
    "12. Return valid JSON only.\n"
)

_SCHEMA = (
    "Top-level keys:\n"
    "  document_type: INVOICE | PACKING_LIST | TRANSPORT_DOC | LETTER_OF_CREDIT | UNKNOWN\n"
    "  transport_mode: SEA | AIR | null\n"
    "  fields: object with these keys, each {value, confidence, source_snippet}:\n"
    + json.dumps(_FIELD_KEYS) + "\n\n"
)

STRICT_PROMPT = ("You are a strict trade-document extraction engine.\n"
                 "Read the attached document. Return ONLY one JSON object, no markdown.\n\n"
                 + _SCHEMA + _RULES)

TEXT_PROMPT = ("You are a strict trade-document extraction engine.\n"
               "Below is raw text of ONE trade document (may be noisy OCR).\n"
               "Return ONLY one JSON object, no markdown.\n\n"
               + _SCHEMA + _RULES +
               "\nOCR may break spacing; reconstruct labels but never invent values.\n")


def _safe_json_parse(text: str) -> Optional[Dict[str, Any]]:
    if not text: return None
    s = str(text).strip()
    s = re.sub(r"^```(?:json)?\s*", "", s, flags=re.I)
    s = re.sub(r"\s*```$", "", s)
    try:
        o = json.loads(s)
        return o if isinstance(o, dict) else None
    except Exception:
        m = re.search(r"\{[\s\S]*\}", s)
        if m:
            try:
                o = json.loads(m.group(0))
                return o if isinstance(o, dict) else None
            except Exception:
                return None
    return None


def _mime_for(path: Optional[str]) -> str:
    ext = os.path.splitext(path or "")[1].lower()
    return {".jpg":"image/jpeg",".jpeg":"image/jpeg",".png":"image/png",
            ".webp":"image/webp"}.get(ext, "application/pdf")


def _post_retry(url, headers, payload, timeout=90, tries=4):
    """404/500/502/503/504 = transient -> backoff retry. THIS WAS MISSING."""
    last = None
    for i in range(tries):
        try:
            r = httpx.post(url, headers=headers, json=payload, timeout=timeout)
            if r.status_code in (404, 500, 502, 503, 504):
                w = min(2 ** i, 8)
                logger.warning(f"transient {r.status_code} retry {i+1}/{tries} in {w}s")
                time.sleep(w); last = r; continue
            return r
        except (httpx.TimeoutException, httpx.TransportError) as e:
            w = min(2 ** i, 8)
            logger.warning(f"transport {e} retry in {w}s")
            time.sleep(w); continue
        except Exception as e:
            logger.warning(f"post failed: {e}"); return None
    return last


def _call_gemini(file_bytes: bytes, mime: str) -> Optional[Dict[str, Any]]:
    if not GEMINI_API_KEY: return None
    b64 = base64.b64encode(file_bytes).decode()
    payload = {
        "contents": [{"role":"user","parts":[
            {"text": STRICT_PROMPT},
            {"inline_data": {"mime_type": mime, "data": b64}}]}],
        "generationConfig": {"response_mime_type":"application/json",
                             "temperature":0.0,"maxOutputTokens":8192},
    }
    headers = {"x-goog-api-key": GEMINI_API_KEY, "Content-Type":"application/json"}
    for model in _GEMINI_MODELS:
        for ver in _GEMINI_VERSIONS:
            url = f"https://generativelanguage.googleapis.com/{ver}/models/{model}:generateContent"
            r = _post_retry(url, headers, payload)
            if r is None: continue
            if r.status_code == 429:
                logger.warning(f"gemini {model} quota 429 -> next"); time.sleep(5); break
            if r.status_code in (401, 403):
                logger.error(f"gemini auth rejected: {r.text[:200]}"); return None
            if r.status_code != 200:
                logger.warning(f"gemini {ver}/{model}: {r.status_code}"); continue
            try:
                parts = r.json().get("candidates",[{}])[0].get("content",{}).get("parts",[])
                parsed = _safe_json_parse("".join(p.get("text","") for p in parts))
                if parsed:
                    logger.info(f"gemini {ver}/{model}: SUCCESS"); return parsed
            except Exception as e:
                logger.warning(f"gemini parse: {e}")
    return None


def _call_groq_text(doc_text: str) -> Optional[Dict[str, Any]]:
    if not GROQ_API_KEY or not doc_text or len(doc_text.strip()) < 40: return None
    body = doc_text[:24000]
    headers = {"Authorization": f"Bearer {GROQ_API_KEY}", "Content-Type":"application/json"}
    for model in _GROQ_TEXT_MODELS:
        payload = {"model":model,
                   "messages":[{"role":"system","content":TEXT_PROMPT},
                               {"role":"user","content":"DOCUMENT TEXT:\n"+body}],
                   "temperature":0.0,"max_tokens":8192,
                   "response_format":{"type":"json_object"}}
        r = _post_retry("https://api.groq.com/openai/v1/chat/completions", headers, payload, tries=3)
        if r is None: continue
        if r.status_code == 429:
            logger.warning(f"groq {model} 429 -> wait 20s"); time.sleep(20); continue
        if r.status_code in (400, 404):
            payload.pop("response_format", None)
            r = _post_retry("https://api.groq.com/openai/v1/chat/completions", headers, payload, tries=2)
            if r is None or r.status_code != 200: continue
        if r.status_code != 200: continue
        try:
            msg = r.json().get("choices",[{}])[0].get("message",{})
            parsed = _safe_json_parse(msg.get("content") or "")
            if parsed:
                logger.info(f"groq {model}: SUCCESS (text)"); return parsed
        except Exception as e:
            logger.warning(f"groq {model}: {e}")
    return None


def _local_text(file_bytes: bytes) -> str:
    try:
        try: import pymupdf as fitz
        except ImportError: import fitz
        with fitz.open(stream=file_bytes, filetype="pdf") as doc:
            return "\n".join(p.get_text("text") or "" for p in doc)
    except Exception:
        return ""


def _ocr_text(file_bytes: bytes) -> str:
    if not (shutil.which("tesseract") and shutil.which("pdftoppm")):
        logger.warning("OCR unavailable (tesseract/poppler missing)"); return ""
    tmp = tempfile.mkdtemp(prefix="ocr_")
    try:
        pdf = os.path.join(tmp, "in.pdf")
        with open(pdf, "wb") as f: f.write(file_bytes)
        subprocess.run(["pdftoppm","-png","-r","300",pdf,os.path.join(tmp,"pg")],
                       check=True, capture_output=True, timeout=600)
        out = []
        for img in sorted(glob.glob(os.path.join(tmp,"pg-*.png")))[:6]:
            for lang in ("eng","eng+ara"):
                try:
                    r = subprocess.run(["tesseract",img,"stdout","-l",lang],
                                       capture_output=True, text=True, timeout=300)
                    if r.returncode == 0 and r.stdout.strip():
                        out.append(r.stdout); break
                except Exception: continue
        return "\n".join(out)
    except Exception as e:
        logger.warning(f"OCR failed: {e}"); return ""
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _validate_container_iso6346(cn: str) -> bool:
    if not re.fullmatch(r"[A-Z]{4}\d{7}", cn or ""): return False
    vals = [ord(c)-55 if c.isalpha() else int(c) for c in cn[:4]]
    vals += [int(x) for x in cn[4:10]]
    w = [1,2,4,8,16,32,64,128,256,512]
    chk = sum(v*x for v,x in zip(vals,w)) % 11
    if chk == 10: chk = 0
    return chk == int(cn[10])


def _is_bank_like(s): return bool(re.search(r"\bBANK\b|TO\s+THE\s+ORDER\s+OF", str(s or ""), re.I))
def _clean_port_code(v): return re.sub(r"\s*\([A-Z]{4,5}\)\s*$", "", str(v or "")).strip()

def _to_num(v):
    if v is None or str(v).upper() in ("","MISSING","NULL","N/A"): return None
    n = re.sub(r"[^\d.]", "", str(v))
    try: return float(n) if n else None
    except Exception: return None

def _normalize_marks(s):
    s = str(s or "").replace("|"," ").replace("/"," ")
    s = re.sub(r"\bC\s*/\s*NO\.?\s*", "C/NO. ", s, flags=re.I)
    s = re.sub(r"\bDIM\s*:.*$", "", s, flags=re.I)
    s = re.sub(r"\bSeal\s*:.*$", "", s, flags=re.I)
    s = re.sub(r"[\u0600-\u06FF\u4e00-\u9fff]+", " ", s)
    return re.sub(r"\s+", " ", s).strip(" :;,-")

def _normalize_weight(val, unit):
    num = _to_num(val)
    if num is None: return "MISSING", str(unit or "").upper()
    u = str(unit or "KG").upper().replace(".","")
    if u in ("KG","KGS"): kg = num
    elif u in ("MT","TON","TONS"): kg = num*1000.0
    elif u in ("LB","LBS"): kg = num*0.45359237
    else: kg = num
    return f"{kg:.2f}".rstrip("0").rstrip("."), u or "KG"

def _has_meaningful_data(raw):
    if not isinstance(raw, dict): return False
    f = raw.get("fields") if isinstance(raw.get("fields"), dict) else raw
    for k in _CRITICAL_KEYS:
        v = f.get(k)
        if isinstance(v, dict): v = v.get("value")
        if v not in (None,"","MISSING","NULL","N/A"): return True
    return False


def _sanitize_vlm_json(raw: Dict[str, Any]) -> Dict[str, Any]:
    doc_type = str(raw.get("document_type") or "UNKNOWN").upper()
    tmode = raw.get("transport_mode")
    tmode = str(tmode).upper() if tmode else None
    fr = raw.get("fields") if isinstance(raw.get("fields"), dict) else raw

    out: Dict[str, Any] = {}
    for k in _FIELD_KEYS:
        item = fr.get(k)
        if isinstance(item, dict):
            val, conf, snip = item.get("value"), item.get("confidence"), item.get("source_snippet","")
        else:
            val, conf, snip = item, None, ""
        if val is None: val = "MISSING"
        val = str(val).strip()
        if val.upper() in ("","NULL","N/A","NONE","UNKNOWN","UNDEFINED"): val = "MISSING"
        try: conf = float(conf) if conf is not None else (0.90 if val != "MISSING" else 0.0)
        except Exception: conf = 0.90 if val != "MISSING" else 0.0
        out[k] = {"value": val, "source": str(snip)[:200], "confidence": conf}

    co, cons = out["consignee_to_order"]["value"], out["consignee"]["value"]
    notify, buyer = out["notify_party"]["value"], out["buyer_name"]["value"]
    if co != "MISSING" and _is_bank_like(co):
        out["issuing_bank"] = {"value": co, "source":"to-order bank","confidence":0.90}
        under = (notify if notify != "MISSING" and not _is_bank_like(notify)
                 else (buyer if buyer != "MISSING" and not _is_bank_like(buyer) else ""))
        if under: out["consignee"] = {"value": under,"source":"underlying","confidence":0.88}
    elif cons != "MISSING" and _is_bank_like(cons):
        if notify != "MISSING" and not _is_bank_like(notify):
            out["consignee"] = {"value": notify,"source":"notify","confidence":0.85}
        elif buyer != "MISSING" and not _is_bank_like(buyer):
            out["consignee"] = {"value": buyer,"source":"buyer","confidence":0.85}
        if out["issuing_bank"]["value"] == "MISSING":
            out["issuing_bank"] = {"value": cons,"source":"recovered","confidence":0.85}
        out["consignee_to_order"] = {"value": cons,"source":"bank","confidence":0.85}

    cn = out["container_number"]["value"]
    if cn != "MISSING" and not _validate_container_iso6346(cn):
        out["container_number"]["confidence"] = min(out["container_number"]["confidence"], 0.55)
        out["container_number"]["iso6346_valid"] = False

    sn = out["seal_number"]["value"]
    if sn != "MISSING" and re.fullmatch(r"[A-Z]{4}\d{7}", sn):
        out["seal_number"] = {"value":"MISSING","source":"rejected container-like","confidence":0.0}

    for base in ("gross_weight","net_weight"):
        uk = base + "_unit"
        kg, unit = _normalize_weight(out[base]["value"], out.get(uk,{}).get("value","KG"))
        out[base+"_raw"] = dict(out[base])
        out[base] = {"value": kg,"source": out[base]["source"],"confidence": out[base]["confidence"]}
        out[uk] = {"value": unit,"source":"normalized","confidence":0.9}

    gw, nw = _to_num(out["gross_weight"]["value"]), _to_num(out["net_weight"]["value"])
    if gw is not None and nw is not None and nw > gw:
        out["net_weight"]["confidence"] = min(out["net_weight"]["confidence"], 0.5)
        out["net_weight"]["sanity_warning"] = "net > gross"

    hs = out["hs_code"]["value"]
    if hs != "MISSING" and not re.fullmatch(r"\d{4}(?:\.\d{2}){0,3}", hs):
        out["hs_code"]["confidence"] = min(out["hs_code"]["confidence"], 0.55)

    cur = out["currency"]["value"]
    if cur != "MISSING" and not re.fullmatch(r"[A-Z]{3}", cur):
        m = re.search(r"\b(USD|EUR|GBP|CNY|JPY|AED|SAR|INR|CHF|CAD|AUD|SGD|HKD)\b", cur.upper())
        if m: out["currency"]["value"] = m.group(1)

    for k in ("port_of_loading","port_of_discharge","place_of_receipt","place_of_delivery",
              "airport_of_departure","airport_of_destination"):
        if out[k]["value"] != "MISSING":
            out[k]["value"] = _clean_port_code(out[k]["value"])

    if re.search(r"PORT\s+OF|VESSEL\s*/\s*VOYAGE", out["vessel_name"]["value"], re.I):
        out["vessel_name"] = {"value":"MISSING","source":"rejected header","confidence":0.0}

    if out["marks_and_numbers"]["value"] != "MISSING":
        out["marks_and_numbers"]["value"] = _normalize_marks(out["marks_and_numbers"]["value"])

    gd = out["goods_description"]["value"]
    if gd != "MISSING":
        gd = re.sub(r"\bHS\s*Code\s*:?\s*\d[\d.]*", "", gd, flags=re.I)
        gd = re.sub(r"\bFREIGHT\s+PREPAID\b", "", gd, flags=re.I)
        gd = re.sub(r"\bINCOTERMS\s*:.*$", "", gd, flags=re.I)
        gd = re.sub(r"[\u0600-\u06FF\u4e00-\u9fff]+", "", gd)
        out["goods_description"]["value"] = re.sub(r"\s+"," ",gd).strip(" :;,-") or "MISSING"

    if out["goods_model"]["value"] == "MISSING" and out["goods_description"]["value"] != "MISSING":
        m = re.search(r"\b([A-Z]{2,}[-\s]?[A-Z0-9]*\d{2,}[A-Z0-9]*)\b", out["goods_description"]["value"])
        if m:
            mdl = m.group(1).upper().replace(" ","")
            if not re.fullmatch(r"[A-Z]{4}\d{7}", mdl) and not re.fullmatch(r"\d{4}\.\d{2}", mdl):
                out["goods_model"] = {"value": mdl,"source":"from description","confidence":0.85}

    aliases = {"invoice_no":"invoice_number","bl_no":"bl_number","po":"po_number",
        "lc_no":"lc_number","shipper":"shipper_name","seller":"seller_name","buyer":"buyer_name",
        "consignee_name":"consignee","notify":"notify_party","vessel":"vessel_name",
        "voyage":"voyage_number","pol":"port_of_loading","pod":"port_of_discharge",
        "gross_wt":"gross_weight","net_wt":"net_weight","packages":"number_of_packages",
        "marks":"marks_and_numbers","shipping_marks":"marks_and_numbers",
        "mark_and_numbers":"marks_and_numbers","description":"goods_description","goods":"goods_description"}
    for a, s in aliases.items():
        out[a] = dict(out.get(s, {"value":"MISSING","source":"","confidence":0.0}))

    out["_document_type"] = {"value": doc_type,"source":"vision-ai",
                             "confidence": 0.95 if doc_type != "UNKNOWN" else 0.0}
    if tmode:
        out["_transport_mode"] = {"value": tmode,"source":"vision-ai","confidence":0.95}
    review = [k for k in _CRITICAL_KEYS if out.get(k,{}).get("confidence",1.0) < 0.90]
    out["_review_required"] = {"value": bool(review),"source":"confidence gate","confidence":1.0}
    out["_review_fields"] = {"value": review,"source":"confidence gate","confidence":1.0}
    return out


def extract_fields_vision_once(path: Optional[str] = None,
                               file_bytes: Optional[bytes] = None,
                               mime_type: Optional[str] = None) -> Dict[str, Any]:
    if file_bytes is None:
        if not path: return {}
        try:
            with open(path,"rb") as f: file_bytes = f.read()
        except Exception as e:
            logger.error(f"vision: cannot read {path}: {e}"); return {}

    mime = mime_type or _mime_for(path)

    try:
        raw = _call_gemini(file_bytes, mime)
        if raw and _has_meaningful_data(raw):
            logger.info("vision: Gemini OK"); return _sanitize_vlm_json(raw)
    except Exception as e:
        logger.warning(f"vision: Gemini {e}")

    txt = _local_text(file_bytes) if mime == "application/pdf" else ""
    if txt and len(txt.strip()) > 200:
        try:
            raw = _call_groq_text(txt)
            if raw and _has_meaningful_data(raw):
                logger.info("vision: Groq(local text) OK"); return _sanitize_vlm_json(raw)
        except Exception as e:
            logger.warning(f"vision: Groq text {e}")

    if mime == "application/pdf":
        ocr = _ocr_text(file_bytes)
        if ocr and len(ocr.strip()) > 100:
            try:
                raw = _call_groq_text(ocr)
                if raw and _has_meaningful_data(raw):
                    logger.info("vision: OCR+Groq OK"); return _sanitize_vlm_json(raw)
            except Exception as e:
                logger.warning(f"vision: OCR+Groq {e}")

    logger.warning("vision: all paths exhausted")
    return {}


def extract_fields_from_text(doc_text: str) -> Dict[str, Any]:
    raw = _call_groq_text(doc_text)
    return _sanitize_vlm_json(raw) if raw and _has_meaningful_data(raw) else {}


def list_available_providers() -> List[str]:
    out = []
    if GEMINI_API_KEY: out.append("gemini")
    if GROQ_API_KEY: out.append("groq-text")
    return out
def call_gemini_text(text: str):
    if not GEMINI_API_KEY:
        return None
    import time as _t
    payload = {"contents": [{"role": "user", "parts": [{"text": STRICT_PROMPT + "\n\nDOCUMENT TEXT:\n" + text[:24000]}]}],
               "generationConfig": {"response_mime_type": "application/json", "temperature": 0.0, "maxOutputTokens": 8192}}
    for model in _GEMINI_MODELS:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        for attempt in range(3):
            try:
                r = httpx.post(url, headers={"x-goog-api-key": GEMINI_API_KEY, "Content-Type": "application/json"}, json=payload, timeout=45)
                if r.status_code in (500, 502, 503, 504):
                    _t.sleep(2 ** attempt); continue
                if r.status_code != 200:
                    break
                parts = r.json().get("candidates", [{}])[0].get("content", {}).get("parts", [])
                parsed = _safe_json_parse("".join(p.get("text", "") for p in parts))
                if parsed:
                    logger.info(f"gemini TEXT {model}: SUCCESS"); return parsed
                break
            except Exception:
                _t.sleep(2 ** attempt)
    return None

def _harden_ai_output(out):
    """AI ke raw JSON par deterministic rules. Sirf MISSING bharta hai."""
    def getv(k): return (out.get(k) or {}).get("value")
    def setv(k, v, src, conf=0.85):
        out[k] = {"value": v, "source": src, "confidence": conf}
    
    # B/L date from on-board date (UCP 600 Art 20(a)(ii))
    if getv("bl_date") in (None, "MISSING") and getv("on_board_date") not in (None, "MISSING"):
        setv("bl_date", getv("on_board_date"), "hardened: on-board", 0.90)
    
    # Invoice number from B/L reference
    if getv("invoice_number") in (None, "MISSING"):
        # B/L par aksar "Invoice No:" ya "Reference:" hota hai
        # Agar AI ne nahi nikala to hum bhi nahi kar sakte (no guess)
        pass
    
    # Shipper = Seller fallback
    if getv("shipper_name") in (None, "MISSING") and getv("seller_name") not in (None, "MISSING"):
        setv("shipper_name", getv("seller_name"), "hardened: seller", 0.85)
    
    # Buyer = Consignee fallback
    if getv("buyer_name") in (None, "MISSING") and getv("consignee") not in (None, "MISSING"):
        setv("buyer_name", getv("consignee"), "hardened: consignee", 0.85)
    
    # Voyage from vessel name (if "V.2611W" pattern)
    v = getv("voyage_number")
    if v in (None, "MISSING"):
        import re
        m = re.search(r"\bV\.?\s*([0-9]{2,6}[A-Z]?)\s*$", str(getv("vessel_name") or ""))
        if m:
            setv("voyage_number", m.group(1), "hardened: from vessel", 0.85)
    
    # Incoterms parse (rule/place/year)
    inc = getv("incoterms") or ""
    if inc not in (None, "MISSING"):
        import re
        m = re.match(r"^(EXW|FCA|FAS|FOB|CFR|CIF|CPT|CIP|DAP|DPU|DDP)\s*(.*)$", str(inc).strip(), re.I)
        if m:
            rule, rest = m.group(1).upper(), m.group(2).strip()
            if getv("incoterms_rule") in (None, "MISSING"): setv("incoterms_rule", rule, "hardened", 0.90)
            ym = re.search(r"(20\d{2})", rest)
            if ym and getv("incoterms_year") in (None, "MISSING"):
                setv("incoterms_year", ym.group(1), "hardened", 0.90)
    
    # Aliases (existing code se duplicate avoid)
    aliases = {"invoice_no":"invoice_number","bl_no":"bl_number","shipper":"shipper_name",
               "consignee_name":"consignee","voyage":"voyage_number"}
    for a, s in aliases.items():
        if s in out and a not in out:
            out[a] = dict(out[s])
    
    return out
