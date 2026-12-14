import re, logging
logger = logging.getLogger(__name__)

def _num(s):
    if s is None: return ""
    s = str(s).strip()
    s = re.sub(r"(?i)\b(usd|eur|gbp|cny|kgs?|kg|mt|lbs?|cbm|m3|units?|crates?|cartons?|pcs|pieces)\b", "", s)
    s = s.replace(" ", "")
    if re.fullmatch(r"\d{1,3}(,\d{3})+(.\d+)?", s): s = s.replace(",", "")
    elif re.fullmatch(r"\d+,\d{1,2}", s): s = s.replace(",", ".")
    else: s = s.replace(",", "")
    return s.strip()

def _lines(text): return [l.strip() for l in (text or "").splitlines()]

def _label_value(lines, labels, max_next=2):
    for i, l in enumerate(lines):
        for lab in labels:
            m = re.search(lab, l, re.I)
            if m:
                rest = l[m.end():].strip(" :\t|-")
                if rest: return rest, l
                for j in range(i+1, min(i+1+max_next, len(lines))):
                    if lines[j]: return lines[j], l
    return None, None

def _company_top(lines):
    for l in lines[:6]:
        if re.search(r"(CO\.?,?\s*LTD|LIMITED|LLC|INC\.?|GMBH|B\.V|CORPORATION|MACHINERY|INDUSTRIES)", l, re.I) \
           and not re.search(r"(PACKING LIST|COMMERCIAL INVOICE|BILL OF LADING)", l, re.I):
            return l, l
    return None, None

def _table_total(lines):
    tot = None; res = {}
    for i, l in enumerate(lines):
        if re.match(r"^TOTAL\b", l, re.I): tot = l
    if tot:
        nums = re.findall(r"\b\d{1,3}(?:[.,]\d{3})*(?:[.,]\d{1,2})?\b", tot)
        vals = [_num(n) for n in nums if _num(n)]
        if len(vals) >= 3:
            res["cbm"] = vals[-1]; res["gross_weight"] = vals[-2]; res["net_weight"] = vals[-3]
            ints = [v for v in vals if re.fullmatch(r"\d+", v)]
            if ints: res["number_of_packages"] = ints[0]
    return res

def _block(text, lab, stop=r"(?:marks?\s*&?\s*numbers?|shipping\s+marks?|description\s+of\s+goods|packing\s+list|commercial\s+invoice|bill\s+of\s+lading|document\s+references|shipping\s+details|total|signature|for\s+and\s+on\s+behalf)"):
    m = re.search(lab, text or "", re.I)
    if not m: return None, None
    rest = (text or "")[m.end():]
    s = re.search(stop, rest, re.I)
    body = re.sub(r"\s+", " ", rest[:s.start()] if s else rest[:200]).strip(" :\n|-")
    return (body[:200] if body else None), m.group(0)

LABELS = {
 "invoice_number": [r"Invoice\s*(?:No|Number|#)\s*[:.]?", r"Commercial\s+Invoice\s*(?:No|Number)\s*[:.]?"],
 "pl_invoice_number": [r"Invoice\s*(?:No|Number|#)\s*[:.]?"],
 "bl_invoice_ref": [r"Invoice\s*(?:No|Number|#)\s*[:.]?"],
 "bl_number": [r"(?:B/L|Bill\s+of\s+Lading)\s*(?:No|Number|#)\s*[:.]?", r"B/L\s*[:.]"],
 "po_number": [r"(?:P\.?O\.?|Purchase\s+Order)\s*(?:No|Number|#)?\s*[:.]?"],
 "invoice_date": [r"(?:Invoice\s+)?Date\s*[:.]?", r"Dated\s*[:.]?"],
 "bl_date": [r"(?:B/L|Shipped\s+on\s+Board|On\s+Board)\s*(?:Date)?\s*[:.]?", r"Date\s+of\s+Issue\s*[:.]?"],
 "lc_number": [r"(?:L/C|LC|Credit)\s*(?:No|Number|#)?\s*[:.]?"],
 "vat_number": [r"VAT\s*(?:No|Number|ID)?\s*[:.]?"],
 "eori": [r"EORI\s*(?:No|Number)?\s*[:.]?"],
 "vessel_name": [r"Vessel\s*(?:/\s*Voyage)?\s*[:.]?", r"Vessel\s*[:.]?"],
 "voyage_number": [r"Voyage\s*(?:No|Number|#)?\s*[:.]?", r"V\.(\w+)"],
 "country_of_origin": [r"Country\s+of\s+Origin\s*[:.]?", r"Made\s+in\s*[:.]?"],
 "container_number": [r"Container\s*(?:No|Number|#)?\s*[:.]?"],
 "seal_number": [r"Seal\s*(?:No|Number|#)?\s*[:.]?"],
 "freight_terms": [r"Freight\s*[:.]?"],
 "port_of_loading": [r"Port\s+of\s+Loading\s*[:.]?", r"\bPOL\b\s*[:.]?"],
 "port_of_discharge": [r"Port\s+of\s+Discharge\s*[:.]?", r"\bPOD\b\s*[:.]?"],
 "place_of_delivery": [r"Place\s+of\s+Delivery\s*[:.]?"],
 "notify_party": [r"Notify\s*(?:Party)?\s*[:.]?"],
 "consignee": [r"Consignee\s*[:.]?"],
 "buyer_name": [r"Buyer\s*[:.]?", r"Bill\s+To\s*[:.]?", r"Consignee\s*[:.]?"],
 "seller_name": [r"Seller\s*[:.]?", r"Shipper\s*(?:/\s*Exporter)?\s*[:.]?", r"Exporter\s*[:.]?", r"Beneficiary\s*[:.]?"],
 "shipper_name": [r"Shipper\s*(?:/\s*Exporter)?\s*[:.]?"],
 "bank_name": [r"Issuing\s+Bank\s*[:.]?", r"Bank\s*[:.]?"],
 "total_amount": [r"Total\s+Amount\s*(?:\([A-Z]{3}\))?\s*[:.]?", r"Grand\s+Total\s*[:.]?", r"Invoice\s+Total\s*[:.]?", r"Total\s+Value\s*[:.]?"],
 "currency": [r"Currency\s*[:.]?", r"\(([A-Z]{3})\)"],
 "gross_weight": [r"(?:Total\s+)?Gross\s*Weight\s*(?:\([^)]*\))?\s*[:.]?", r"Gross\s*Wt\s*[:.]?"],
 "net_weight": [r"(?:Total\s+)?Net\s*Weight\s*(?:\([^)]*\))?\s*[:.]?", r"Net\s*Wt\s*[:.]?"],
 "number_of_packages": [r"(?:Total\s+)?(?:Number\s+of\s+)?Packages\s*[:.]?", r"Total\s+Packages\s*[:.]?"],
 "cbm": [r"(?:Total\s+)?(?:Measurement|Volume|CBM)\s*(?:\([^)]*\))?\s*[:.]?"],
 "hs_code": [r"HS\s*Code\s*[:.]?", r"HS\s*[:.]?", r"Tariff\s*[:.]?", r"Commodity\s*Code\s*[:.]?"],
 "quantity": [r"(?:Quantity|Qty)\s*[:.]?"],
 "payment_terms": [r"Payment\s*(?:Terms)?\s*[:.]?"],
 "insurance_amount": [r"(?:Insurance|Insured)\s*(?:Amount|Value)?\s*[:.]?"],
}
NUMERIC = {"total_amount","gross_weight","net_weight","cbm","number_of_packages","quantity","insurance_amount"}
PATTERNS = LABELS  # backward-compat alias

def extract_fields(text):
    text = text or ""
    lines = _lines(text); flat = re.sub(r"\s+", " ", text)
    tt = _table_total(lines)
    out = {}
    def setf(k, v, src, conf=0.95):
        out[k] = {"value": v or "MISSING", "source": src or "", "confidence": conf if v else 0.0}
    for k, labs in LABELS.items():
        v, src = _label_value(lines, labs)
        if v is None and k in ("container_number","seal_number","hs_code"):
            pat = {"container_number": r"\b([A-Z]{4}\d{7})\b", "seal_number": r"Seal\s*[:#]?\s*([A-Z0-9\-]{4,15})",
                   "hs_code": r"(?:HS\s*CODE?|TARIFF)\s*[:#]?\s*([0-9]{4}\.[0-9]{2})"}[k]
            m = re.search(pat, flat, re.I); v = m.group(1) if m else None; src = m.group(0) if m else ""
        if v and k in NUMERIC: v = _num(v)
        if v and k == "hs_code": m = re.search(r"([0-9]{4}\.[0-9]{2})", v); v = m.group(1) if m else v
        setf(k, v, src)
    for k in ("net_weight","gross_weight","cbm","number_of_packages"):
        if out[k]["value"] == "MISSING" and k in tt: setf(k, tt[k], "TOTAL row", 0.9)
    if out["seller_name"]["value"] == "MISSING":
        c, s = _company_top(lines); setf("seller_name", c, s, 0.85)
    if out["shipper_name"]["value"] == "MISSING" and out["seller_name"]["value"] != "MISSING":
        setf("shipper_name", out["seller_name"]["value"], out["seller_name"]["source"], 0.85)
    m = re.search(r"POL\s*:\s*([^|\n]+)\|\s*POD\s*:\s*([^\n]+)", flat, re.I)
    if m:
        if out["port_of_loading"]["value"] == "MISSING": setf("port_of_loading", m.group(1).strip(), m.group(0), 0.9)
        if out["port_of_discharge"]["value"] == "MISSING": setf("port_of_discharge", m.group(2).strip(), m.group(0), 0.9)
    m = re.search(r"\b(EXW|FCA|FAS|FOB|CFR|CIF|CPT|CIP|DAP|DPU|DDP)\b\s*([A-Za-z][A-Za-z ,.'\-]{2,30})?", flat, re.I)
    setf("incoterms", ((m.group(1) + " " + (m.group(2) or "")).strip() if m else None), (m.group(0) if m else ""), 0.95 if m else 0)
    for k, lab in (("mark_and_numbers", r"(?:marks?\s*&?\s*numbers?|shipping\s+marks?)\s*[:\n]"),
                   ("goods_description", r"(?:description\s+of\s+goods|goods\s+description)\s*[:\n]")):
        v, s = _block(text, lab); setf(k, v, s, 0.9 if v else 0)
    m = re.search(r"([\u0600-\u06FF][\u0600-\u06FF\s،.]{4,80})", text)
    setf("arabic_description", m.group(1) if m else None, m.group(0) if m else "", 0.9 if m else 0)
    return out

def clean_value(field, raw):
    return _num(raw) if field in NUMERIC else (raw or "").strip()