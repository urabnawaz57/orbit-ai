import re, unicodedata, logging
from typing import Any, Dict, Optional
logger = logging.getLogger(__name__)

try:
    from backend.services import field_extractor_v2 as fe
    from backend.services import vision_extractor as ve
except ImportError:
    from services import field_extractor_v2 as fe
    from services import vision_extractor as ve

NUMERIC_KEYS = {"total_amount","gross_weight","net_weight","cbm","number_of_packages","quantity","insurance_amount"}
CODE_KEYS = {"invoice_number","pl_invoice_number","bl_invoice_ref","bl_number","po_number",
             "lc_number","container_number","seal_number","hs_code","voyage_number"}

def norm_unicode(t):
    """× − – ٠١٢ ۳۴۵ full-width -> ASCII. ڈیجیٹل + OCR دونوں کے لیے لازمی۔"""
    if not t: return t or ""
    t = unicodedata.normalize("NFKC", str(t))
    t = (t.replace("\u2212","-").replace("\u2013","-").replace("\u2014","-")
          .replace("\u00d7","x").replace("\u2715","x")
          .replace("\u066b",".").replace("\u066c",","))
    for a,d in zip("\u0660\u0661\u0662\u0663\u0664\u0665\u0666\u0667\u0668\u0669","0123456789"): t = t.replace(a,d)
    for a,d in zip("\u06f0\u06f1\u06f2\u06f3\u06f4\u06f5\u06f6\u06f7\u06f8\u06f9","0123456789"): t = t.replace(a,d)
    return t

def _numv(s):
    n = re.sub(r"[^0-9.\-]", "", str(s or ""))
    try: return float(n) if n not in ("","-",".") else None
    except Exception: return None

def _cleanv(v):
    if v is None: return "MISSING"
    s = str(v).strip()
    return s if s and s.upper() not in ("NULL","N/A","NONE","MISSING") else "MISSING"

# ---------------- Layer 3: math proof ----------------
def math_checks(merged: Dict[str, Any], local: Dict[str, Any]) -> Dict[str, Any]:
    out = {"ok": True, "details": []}
    def fail(name, detail):
        out["ok"] = False; out["details"].append(f"{name}: {detail}")
    gw, nw = _numv(merged.get("gross_weight",{}).get("value")), _numv(merged.get("net_weight",{}).get("value"))
    if gw is not None and nw is not None and nw > gw:
        fail("gross>=net", f"net {nw} > gross {gw}")
    li = (local or {}).get("line_items",{})
    li = li.get("value") if isinstance(li, dict) else li
    if isinstance(li, list) and li:
        tot = _numv(merged.get("total_amount",{}).get("value"))
        s = 0.0
        for i, r in enumerate(li,1):
            q, p, e = _numv(r.get("qty")), _numv(r.get("unit_price")), _numv(r.get("extended_value"))
            if q and p and e and abs(q*p - e) > 0.01*max(e,1): fail(f"line{i}", f"{q}x{p}!={e}")
            s += e or 0
        if tot and s and abs(s-tot) > 0.01*max(tot,1):
            fail("sum==total", f"{s:.2f} != {tot:.2f}")
    cr = (local or {}).get("carton_rows",{})
    cr = cr.get("value") if isinstance(cr, dict) else cr
    stated = _numv(merged.get("cbm",{}).get("value"))
    if isinstance(cr, list) and cr and stated:
        s = sum(_numv(r.get("cbm")) or 0 for r in cr)
        if s and abs(s-stated) > 0.02*max(stated,1):
            fail("cbm_sum", f"{s:.2f} != {stated:.2f}")
    cn = merged.get("container_number",{}).get("value")
    if cn not in (None,"MISSING") and not re.fullmatch(r"[A-Z]{4}\d{7}", cn):
        fail("container_iso", cn)
    return out

# ---------------- Layer 1+2 merge: agreement scoring ----------------
def _merge(local: Dict[str, Any], llm_raw: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    lf = llm_raw.get("fields") if isinstance(llm_raw, dict) and isinstance(llm_raw.get("fields"), dict) else (llm_raw or {})
    fields, review = {}, []
    for k in ve._FIELD_KEYS:
        lv = _cleanv((local.get(k) or {}).get("value") if isinstance(local.get(k), dict) else local.get(k))
        lc = (local.get(k) or {}).get("confidence", 0.0) if isinstance(local.get(k), dict) else 0.0
        ti = lf.get(k)
        tv = _cleanv(ti.get("value") if isinstance(ti, dict) else ti)
        tc = (ti.get("confidence") or 0.9) if isinstance(ti, dict) and tv != "MISSING" else 0.0
        ts = (ti.get("source_snippet") or "") if isinstance(ti, dict) else ""
        if lv != "MISSING" and tv != "MISSING":
            a, b = (str(_numv(lv)), str(_numv(tv))) if k in NUMERIC_KEYS else (re.sub(r"[^A-Z0-9]","",lv.upper()), re.sub(r"[^A-Z0-9]","",tv.upper()))
            if a == b or (k not in NUMERIC_KEYS and a and b and (a in b or b in a)):
                fields[k] = {"value": lv, "confidence": min(0.99, max(lc,tc)+0.06), "source_snippet": f"agreement:{ts[:60]}"}
            else:
                pick = lv if (k in NUMERIC_KEYS or k in CODE_KEYS) else tv   # numbers/codes: exact-copy wins; names: semantic wins
                fields[k] = {"value": pick, "confidence": 0.85, "source_snippet": f"conflict local={lv[:40]} llm={tv[:40]}"}
                review.append(k)
        elif lv != "MISSING":
            fields[k] = {"value": lv, "confidence": lc or 0.9, "source_snippet": "local"}
            if lc and lc < 0.9 and k in ve._CRITICAL_KEYS: review.append(k)
        elif tv != "MISSING":
            fields[k] = {"value": tv, "confidence": min(tc,0.93), "source_snippet": f"llm:{ts[:60]}"}
            if tc < 0.9 and k in ve._CRITICAL_KEYS: review.append(k)
        else:
            fields[k] = {"value": None, "confidence": 0.0, "source_snippet": ""}
            if k in ve._CRITICAL_KEYS: review.append(k)
    raw = {"document_type": (llm_raw or {}).get("document_type") or "UNKNOWN",
           "transport_mode": (llm_raw or {}).get("transport_mode"),
           "fields": fields}
    return raw, review

# ---------------- public entry points (contract unchanged) ----------------
def extract_document(file_bytes: Optional[bytes] = None, path: Optional[str] = None,
                     mime_type: Optional[str] = None, local_text: Optional[str] = None) -> Dict[str, Any]:
    if file_bytes is None and path:
        with open(path,"rb") as f: file_bytes = f.read()
    mime = mime_type or ve._mime_for(path)
    text = norm_unicode(local_text or "")
    if not text and file_bytes is not None:
        try:
            import fitz
            with fitz.open(stream=file_bytes, filetype="pdf" if mime=="application/pdf" else None) as d:
                text = norm_unicode("\n".join(p.get_text("text") or "" for p in d))
        except Exception:
            text = ""
    meta = {"path": [], "math": None, "review": []}
    local = fe.extract_fields(text) if len(text.strip()) > 150 else {}

    if local:                                   # DIGITAL: Layer1 + Layer2 + Layer3
        meta["path"].append("digital:text")
        llm = ve.call_gemini_text(text)
        raw, review = _merge(local, llm)
        meta["path"].append("llm:text" if llm else "llm:skip")
        san = ve._sanitize_vlm_json(raw)
        m = math_checks(san, local)
        meta["math"] = m
        critical_missing = [k for k in ve._CRITICAL_KEYS if san.get(k,{}).get("value") == "MISSING"]
        if m["ok"] and not critical_missing:
            san["_pipeline"] = {"value": meta, "source": "pipeline", "confidence": 1.0}
            san["_review_fields"] = {"value": sorted(set(review)), "source": "agreement", "confidence": 1.0}
            san["_review_required"] = {"value": bool(review), "source": "agreement", "confidence": 1.0}
            for ex in ("carton_rows","dimensions","carton_cbm_sum","line_items"):
                if ex in local: san[ex] = local[ex]
            return san
        meta["path"].append("math-fail->vision")

    raw = ve._call_gemini(file_bytes, mime)     # SCANNED or math-fail: Layer3 vision
    if raw and ve._has_meaningful_data(raw):
        meta["path"].append("vision")
        san = ve._sanitize_vlm_json(raw)
        if local:
            for ex in ("carton_rows","dimensions","carton_cbm_sum","line_items"):
                if ex in local and ex not in san: san[ex] = local[ex]
        m = math_checks(san, local or {})
        meta["math"] = m
        san["_pipeline"] = {"value": meta, "source": "pipeline", "confidence": 1.0}
        return san
    meta["path"].append("vision:fail")
    if local:                                   # آخری جال: local alone + review flags
        raw2, review = _merge(local, None)
        san = ve._sanitize_vlm_json(raw2)
        san["_review_required"] = {"value": True, "source": "ai-unavailable", "confidence": 1.0}
        san["_pipeline"] = {"value": meta, "source": "pipeline", "confidence": 1.0}
        for ex in ("carton_rows","dimensions","carton_cbm_sum","line_items"):
            if ex in local: san[ex] = local[ex]
        return san
    return {}

def extract_document_text(text: str) -> Dict[str, Any]:
    return extract_document(local_text=norm_unicode(text))