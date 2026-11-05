import os
import re
import json
import logging
import concurrent.futures
from typing import Dict, Any, List, Tuple

try:
    from dateutil import parser as date_parser
    _HAS_DATEUTIL = True
except ImportError:
    _HAS_DATEUTIL = False

logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

_ai_router = None
try:
    from services import api_router as _ai_router
except ImportError:
    try:
        from . import api_router as _ai_router
    except ImportError:
        try:
            import api_router as _ai_router
        except ImportError:
            logger.warning("api_router not available; AI fallback disabled.")

CRITICAL_FIELDS = ["total_amount", "gross_weight", "buyer_name", "seller_name"]
NUMBER_FIELDS = {"total_amount", "gross_weight", "net_weight", "insurance_amount", "unit_price", "quantity", "packages"}
DATE_FIELDS = {"invoice_date", "bl_date"}

CRITICAL_KEYWORDS = {
    "total_amount": ["total", "amount", "t0tal"],
    "gross_weight": ["gross", "weight"],
    "buyer_name": ["buyer", "importer", "consignee"],
    "seller_name": ["seller", "exporter", "shipper", "vendor"]
}

PATTERNS = {
    "invoice_number": [r"(?i)(?:[1Il]NV[O0]?[1Il]CE|1NV)[\s:.\-#]*([A-Z0-9][A-Z0-9\-/]{2,24})\b"],
    "invoice_date": [
        r"(?i)(?:[1Il]NV[O0]?[1Il]CE\s*[-]*\s*DATE|DATE\s*[-]*\s*[O0]F\s*[-]*\s*[1Il]NV[O0]?[1Il]CE)[\s:.\-]*(\d{4}[-/.]\d{1,2}[-/.]\d{1,2})\b",
        r"(?i)(?:[1Il]NV[O0]?[1Il]CE\s*[-]*\s*DATE|DATE\s*[-]*\s*[O0]F\s*[-]*\s*[1Il]NV[O0]?[1Il]CE)[\s:.\-]*(\d{1,2}[-/.]\d{1,2}[-/.]\d{2,4})\b"
    ],
    "buyer_name": [r"(?i)(?:BUYER|1MP[O0]RTER|C[O0]NS[1Il]GNEE)[\s:.\-]*([A-Za-z][A-Za-z0-9\s&.,'()\-]{2,60})"],
    "seller_name": [r"(?i)(?:SELLER|EXP[O0]RTER|SH[1Il]PPER|VEND[O0]R)[\s:.\-]*([A-Za-z][A-Za-z0-9\s&.,'()\-]{2,60})"],
    "total_amount": [r"(?i)(?:T[O0]TAL|GRAND\s*T[O0]TAL)[\s:.\-]*(?:USD|EUR|GBP|AED|SAR|PKR)?[\s$€£]*([\d,]+(?:\.\d{1,2})?)\b"],
    "currency": [r"\b(USD|EUR|GBP|JPY|CNY|AED|SAR|PKR|INR|CHF|CAD|AUD|HKD|SGD)\b"],
    "hs_code": [r"(?i)(?:HS|H\.S\.|HSN|HS\s*[-]*\s*C[O0]DE|TAR[1Il]FF)[\s:.\-#]*(\d{4,10}(?:\.\d{1,4})?)\b"],
    "gross_weight": [r"(?i)GR[O0]SS\s*[-]*\s*W[E3][1Il]GHT[\s:.\-]*([\d,]+(?:\.\d{1,3})?)\b"],
    "net_weight": [r"(?i)N[E3]T\s*[-]*\s*W[E3][1Il]GHT[\s:.\-]*([\d,]+(?:\.\d{1,3})?)\b"],
    "packages": [r"(?i)(?:PACKAGES|CART[O0]NS|B[O0]XES|PALLETS|P[1Il]ECES|PCS|CTNS)[\s:.\-]*([\d,]+)\b"],
    "country_of_origin": [r"(?i)(?:C[O0]UNTRY\s*[-]*\s*[O0]F\s*[-]*\s*[O0]R[1Il]G[1Il]N|[O0]R[1Il]G[1Il]N|MADE\s*[1Il]N)[\s:.\-]*([A-Za-z][A-Za-z\s]{2,40})"],
    "incoterms": [r"\b(EXW|FCA|FAS|FOB|CFR|CIF|CPT|CIP|DAP|DPU|DDP)\b"],
    "port_of_loading": [r"(?i)(?:P[O0]RT\s*[-]*\s*[O0]F\s*[-]*\s*L[O0]AD[1Il]NG|POL|L[O0]AD[1Il]NG\s*P[O0]RT)[\s:.\-]*([A-Za-z][A-Za-z\s,.\-]{2,40})"],
    "port_of_discharge": [r"(?i)(?:P[O0]RT\s*[-]*\s*[O0]F\s*[-]*\s*(?:D[1Il]SCHARGE|DEST[1Il]NAT[1Il][O0]N)|POD|D[1Il]SCHARGE\s*P[O0]RT)[\s:.\-]*([A-Za-z][A-Za-z\s,.\-]{2,40})"],
    "container_number": [r"\b([A-Z]{4}\d{7})\b"],
    "seal_number": [r"(?i)(?:SEAL|SEAL\s*[-]*\s*N[O0])[\s:.\-#]*([A-Z0-9\-]{4,20})\b"],
    "bl_number": [r"(?i)(?:B/?L\s*(?:N[O0]|NUMBER|#)?|B[1Il]LL\s*[O0]F\s*LAD[1Il]NG)[\s:.\-#]*([A-Z0-9\-/]{5,25})\b"],
    "vessel_name": [r"(?i)(?:VESSEL|SH[1Il]P|VESSEL\s*[-]*\s*NAME)[\s:.\-]*([A-Za-z][A-Za-z0-9\s\-.,']{2,40})"],
    "vat_number": [r"(?i)(?:VAT|TAX)\s*(?:N[O0]|NUMBER|ID)?[\s:.\-#]*([A-Z]{2}[0-9A-Z]{8,14})\b"],
    "eori": [r"(?i)(?:EOR[1Il]|EOR[1Il]\s*N[O0])[\s:.\-#]*([A-Z]{2}[0-9A-Z]{12,14})\b"],
    "insurance_amount": [r"(?i)(?:[1Il]NSURANCE|[1Il]NSURED\s*AM[O0]UNT)[\s:.\-]*(?:USD|EUR|GBP)?[\s$€£]*([\d,]+(?:\.\d{1,2})?)\b"],
    "arabic_description": [r"(?i)(?:DESCR[1Il]PT[1Il][O0]N|G[O0][O0]DS|1TEM)[\s:.\-]*([\u0600-\u06FF][\u0600-\u06FF\s\d.,\-]{3,200})"],
}

def clean_number(val: Any) -> str:
    if val is None: return ""
    s = str(val).strip()
    if not s: return ""
    s = s.replace(",", "").replace(" ", "")
    s = re.sub(r"[^\d.\-]", "", s)
    if s.count(".") > 1:
        parts = s.split(".")
        s = parts[0] + "." + "".join(parts[1:])
    return s.strip(".")

def clean_date(val: Any) -> str:
    if val is None: return ""
    s = str(val).strip()
    if not s: return ""
    if _HAS_DATEUTIL:
        try:
            dt = date_parser.parse(s, fuzzy=False)
            return dt.strftime("%Y-%m-%d")
        except Exception: pass
    return s

def clean_value(field: str, val: Any) -> str:
    if val is None: return ""
    s = str(val).strip().strip(".,;:")
    if not s: return ""
    if field in NUMBER_FIELDS: return clean_number(s)
    if field in DATE_FIELDS: return clean_date(s)
    if field == "hs_code":
        cleaned = s.replace(".", "").replace(" ", "")
        if cleaned.isdigit() and len(cleaned) >= 4: return cleaned
    return s

def get_source_anchor(text: str, match: re.Match, words_before: int = 10, words_after: int = 10) -> str:
    try:
        start, end = match.start(), match.end()
        before = text[:start].split()[-words_before:]
        after = text[end:].split()[:words_after]
        matched = text[start:end]
        parts = [" ".join(before), matched, " ".join(after)]
        return " ".join(p for p in parts if p).strip()
    except Exception:
        return text[max(0, match.start() - 30):match.end() + 30].strip()

def normalize_for_search(t: str) -> str:
    if not t: return ""
    return re.sub(r'[\s,]', '', str(t)).lower()

def find_normalized_pos(raw: str, val: str) -> Tuple[int, int]:
    norm_val = normalize_for_search(val)
    if not norm_val or not raw: return (-1, -1)
    norm_chars = []
    pos_map = []
    for i, ch in enumerate(raw):
        if ch in ' \t\n\r,':
            continue
        norm_chars.append(ch.lower())
        pos_map.append(i)
    norm_raw = ''.join(norm_chars)
    idx = norm_raw.find(norm_val)
    if idx == -1:
        return (-1, -1)
    return (pos_map[idx], pos_map[idx + len(norm_val) - 1] + 1)

# ==========================================
# DATA MASKING (PII) LAYER
# ==========================================
def _mask_pii(raw_text: str, extracted_data: dict) -> Tuple[str, dict]:
    """Masks PII and returns (masked_text, mapping_dict)"""
    if not raw_text:
        return raw_text, {}
        
    mapping = {}
    masked_text = raw_text
    
    # Extract original values if they exist
    for field, placeholder in [("buyer_name", "[BUYER_NAME]"), ("seller_name", "[SELLER_NAME]"), ("total_amount", "[AMOUNT]")]:
        data = extracted_data.get(field, {})
        if isinstance(data, dict):
            val = str(data.get("value", "")).strip()
            if val:
                mapping[placeholder] = val

    # Sort by length descending to prevent partial replacement issues (e.g. Buyer "ABC" breaking Seller "ABC Corp")
    sorted_mapping = sorted(mapping.items(), key=lambda x: len(x[1]), reverse=True)
    
    for placeholder, real_val in sorted_mapping:
        # Use regex to replace, ignoring case and allowing flexible whitespace to ensure mask hits correctly
        escaped_val = re.escape(real_val)
        masked_text = re.sub(rf'(?i)\b{escaped_val}\b', placeholder, masked_text)
        
    return masked_text, mapping

def _unmask_pii(ai_value: Any, field_name: str, mapping: dict, extracted_data: dict) -> str:
    """Restores PII or handles hallucinations based on strict rules."""
    val = str(ai_value or "").strip()
    
    placeholder_map = {
        "buyer_name": "[BUYER_NAME]",
        "seller_name": "[SELLER_NAME]",
        "total_amount": "[AMOUNT]"
    }
    ph = placeholder_map.get(field_name)
    
    if ph and ph in mapping:
        real_val = mapping[ph]
        if ph in val:
            # AI correctly used the placeholder, unmask it
            return val.replace(ph, real_val)
        else:
            # ZERO-CRASH FALLBACK: AI hallucinated or ignored placeholder.
            # Force return the original Regex value to ensure data integrity.
            logger.info(f"AI ignored placeholder for {field_name}. Falling back to Regex value.")
            return real_val
            
    return val

# ==========================================
# AI FALLBACK LAYER
# ==========================================
def _safe_call(fn, prompt):
    try:
        return fn(prompt)
    except TypeError:
        try:
            return fn(system="You are a strict data extraction assistant.", user=prompt)
        except Exception:
            return None
    except Exception:
        return None

def _call_ai_router(prompt: str) -> str:
    if _ai_router is None: return ""
    for name in ("route_ai", "call_ai", "generate", "chat", "call_llm", "route", "generate_response", "chat_completion", "ask_ai"):
        fn = getattr(_ai_router, name, None)
        if not callable(fn): continue
        try:
            with concurrent.futures.ThreadPoolExecutor(max_workers=1) as executor:
                future = executor.submit(_safe_call, fn, prompt)
                result = future.result(timeout=10)
            if result:
                return result if isinstance(result, str) else str(result)
        except concurrent.futures.TimeoutError:
            logger.warning(f"AI call '{name}' timed out after 10s.")
            return ""
        except Exception as e:
            logger.warning(f"AI call '{name}' failed: {e}")
            continue
    return ""

def _parse_json_response(raw: str) -> Dict[str, Any]:
    if not raw: return {}
    txt = re.sub(r"^```(?:json)?\s*", "", raw.strip())
    txt = re.sub(r"\s*```$", "", txt)
    try:
        data = json.loads(txt)
        return data if isinstance(data, dict) else {}
    except Exception: pass
    m = re.search(r"\{.*\}", txt, re.DOTALL)
    if m:
        try:
            data = json.loads(m.group(0))
            return data if isinstance(data, dict) else {}
        except Exception: pass
    return {}

def get_context_window(text: str, keywords: List[str], window_size: int = 500) -> str:
    for kw in keywords:
        match = re.search(rf"(?i)\b{kw}\b", text)
        if match:
            start = max(0, match.start() - window_size // 2)
            end = min(len(text), match.end() + window_size // 2)
            return text[start:end]
    return text[:window_size]

def extract_with_ai(raw_text: str, missing_fields: List[str], extracted_data: dict = None) -> Dict[str, Dict[str, Any]]:
    if extracted_data is None:
        extracted_data = {}
        
    empty = {f: {"value": "", "source": "", "confidence": 0.0} for f in missing_fields}
    if not missing_fields or _ai_router is None or not raw_text: return empty

    context_chunk = ""
    for f in missing_fields:
        kws = CRITICAL_KEYWORDS.get(f, [f])
        chunk = get_context_window(raw_text, kws)
        if chunk: context_chunk += f"\n--- Context for {f} ---\n{chunk}\n"
    if not context_chunk.strip(): context_chunk = raw_text[:500]

    # 1. MASK PII
    masked_chunk, mapping_dict = _mask_pii(context_chunk, extracted_data)

    prompt = (
        "You are a strict trade document field extractor.\n"
        f"Extract ONLY these fields: {missing_fields}\n\n"
        "Return ONLY valid JSON in this exact shape:\n"
        '{"field_name": {"value": "extracted value"}}\n\n'
        "Rules:\n"
        "- If a field is not present, use {\"value\": \"\"}\n"
        "- Do NOT hallucinate. Do NOT add extra fields. Do NOT wrap in markdown.\n"
        "- IMPORTANT: You may see placeholders like [BUYER_NAME], [SELLER_NAME], or [AMOUNT]. If you extract a value that is one of these placeholders, return the placeholder exactly as is.\n\n"
        f"CONTEXT:\n---\n{masked_chunk}\n---\n"
    )

    try:
        raw_response = _call_ai_router(prompt)
    except Exception as e:
        logger.warning(f"AI fallback failed: {e}")
        return empty

    if not raw_response: return empty

    # 2. PARSE & UNMASK PII
    parsed = _parse_json_response(raw_response)
    result = {}
    for f in missing_fields:
        entry = parsed.get(f) if isinstance(parsed, dict) else None
        if isinstance(entry, dict):
            raw_val = entry.get("value", "")
            # Unmask with strict fallback
            unmasked_val = _unmask_pii(raw_val, f, mapping_dict, extracted_data)
            
            val = clean_value(f, unmasked_val)
            if val:
                start, end = find_normalized_pos(raw_text, val)
                if start != -1:
                    snippet_start = max(0, start - 50)
                    snippet_end = min(len(raw_text), end + 50)
                    src = raw_text[snippet_start:snippet_end].replace("\n", " ").strip()
                    conf = 0.9
                else:
                    src, conf = "", 0.0
            else:
                val, src, conf = "", "", 0.0
            result[f] = {"value": val, "source": src, "confidence": conf}
        else:
            result[f] = {"value": "", "source": "", "confidence": 0.0}
    return result

def extract_fields(text: str, use_llm: bool = True) -> Dict[str, Dict[str, Any]]:
    out: Dict[str, Dict[str, Any]] = {}
    if not text or not isinstance(text, str): return out

    # 1. Regex Extraction (UNTOUCHED)
    for field, patterns in PATTERNS.items():
        for pat in patterns:
            try:
                m = re.search(pat, text, re.IGNORECASE | re.MULTILINE)
                if not m: continue
                raw_val = m.group(m.lastindex) if m.lastindex else m.group(0)
                val = clean_value(field, raw_val)
                if val:
                    out[field] = {
                        "value": val,
                        "source": get_source_anchor(text, m),
                        "confidence": 0.95,
                    }
                    break
            except Exception as e:
                logger.warning(f"Regex failed for '{field}': {e}")
                continue

    # 2. AI Fallback
    if use_llm:
        missing = [f for f in CRITICAL_FIELDS if f not in out or not out[f].get("value")]
        if missing:
            logger.info(f"AI fallback triggered for missing fields: {missing}")
            try:
                ai_result = extract_with_ai(text, missing, out)
                for f, res in ai_result.items():
                    if res.get("value") and (f not in out or not out[f].get("value")):
                        out[f] = res
            except Exception as e:
                logger.warning(f"AI stage crashed safely: {e}")

    for f in CRITICAL_FIELDS:
        if f not in out:
            out[f] = {"value": "", "source": "", "confidence": 0.0}

    return out

if __name__ == "__main__":
    dummy = """
    INVOICE NO: INV-2024-001
    Invoice Date: 2024-03-15
    Seller: Global Textiles Ltd
    Buyer: ABC Trading Co
    Total Amount: USD 12,500.00
    Gross Weight: 1,200.50 KG
    """
    result = extract_fields(dummy, use_llm=False)
    print(json.dumps(result, indent=2, ensure_ascii=False))