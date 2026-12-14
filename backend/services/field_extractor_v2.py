import re, logging
logger = logging.getLogger(__name__)

_HDR = r"(?:marks?\s*&?\s*numbers?|shipping\s+marks?|description\s+of\s+goods|goods\s+description|packing\s+list|commercial\s+invoice|bill\s+of\s+lading|document\s+references|shipping\s+details|transport\s*&?\s*routing|trade\s+terms|banking\s+details|total|signature|for\s+and\s+on\s+behalf|carton\s*/\s*crate)"

def _num(s):
    if s is None: return ""
    s = re.sub(r"(?i)\b(usd|eur|gbp|cny|kgs?|kg|mt|lbs?|cbm|m3|units?|crates?|cartons?|pcs|pieces|wooden)\b", "", str(s))
    s = s.replace(" ", "")
    if re.fullmatch(r"\d{1,3}(,\d{3})+(\.\d+)?", s): s = s.replace(",", "")
    elif re.fullmatch(r"\d+,\d{1,2}", s): s = s.replace(",", ".")
    else: s = s.replace(",", "")
    return s.strip()

def _lines(text): return [l.strip() for l in (text or "").splitlines()]

# ---- validators: غلط value کو مسترد کرو ----
def _v_num(v): return bool(re.fullmatch(r"\d[\d.]*", _num(v))) and len(re.sub(r"\D", "", v)) >= 1
def _v_money(v): return bool(re.fullmatch(r"\d[\d,]*\.\d{2}", v.strip())) or bool(re.fullmatch(r"\d[\d,]*", v.strip())) and len(re.sub(r"\D","",v))>=2
def _v_name(v):
    v = v.strip()
    if len(v) < 3 or re.fullmatch(r"[\W_]+", v): return False
    if re.search(r"(BENEFICIARY|APPLICANT|BUYER\s*\)|CONSIGNEE\s*\(|BANKING DETAILS|^TO\s*\(|SHIPPER\s*/|EXPORTER\s*$)", v, re.I): return False
    if v.startswith("(") and v.endswith(")"): return False
    return True
def _v_port(v):
    v = v.strip()
    if "|" in v or "(POL)" in v or "(POD)" in v or len(v) < 2 or len(v) > 60: return False
    return bool(re.search(r"[A-Za-z]", v))
def _v_code(v): return bool(re.fullmatch(r"[A-Z0-9][A-Z0-9\-/_.]{3,}", v.strip()))
def _v_date(v):
    return bool(re.search(r"(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\s+\d{1,2},?\s+\d{4}", v, re.I)) \
        or bool(re.fullmatch(r"\d{1,2}[/-]\d{1,2}[/-]\d{2,4}", v.strip()))
def _v_hs(v): return bool(re.fullmatch(r"\d{4}\.\d{2}(\.\d{2,4})?", v.strip())) or bool(re.fullmatch(r"\d{6,10}", v.strip()))
def _v_cur(v): return bool(re.fullmatch(r"[A-Z]{3}", v.strip()))
def _v_freight(v): return bool(re.search(r"(PREPAID|COLLECT|PAYABLE)", v, re.I))

def _label_value(lines, labels, validator=None, max_next=2):
    cands = []
    for i, l in enumerate(lines):
        for lab in labels:
            m = re.search(lab, l, re.I)
            if not m: continue
            rest = l[m.end():].strip(" :\t|-")
            if rest: cands.append((rest, l))
            for j in range(i + 1, min(i + 1 + max_next, len(lines))):
                if lines[j]: cands.append((lines[j], l)); break
    for val, src in cands:
        if validator is None or validator(val):
            return val, src
    return None, None

def _company_top(lines):
    for l in lines[:8]:
        if re.search(r"(CO\.?,?\s*LTD|LIMITED|LLC|INC\.?|GMBH|B\.V\.?|CORPORATION|MACHINERY|INDUSTRIES)", l, re.I) \
           and not re.search(r"(PACKING LIST|COMMERCIAL INVOICE|BILL OF LADING)", l, re.I):
            return l, l
    return None, None

def _table_totals(lines):
    res = {}
    for l in lines:
        if re.match(r"^TOTAL\b", l, re.I):
            vals = [_num(n) for n in re.findall(r"\b\d{1,3}(?:[.,]\d{3})*(?:[.,]\d{1,2})?\b", l) if _num(n)]
            if len(vals) >= 3:
                res["cbm"] = vals[-1]; res["gross_weight"] = vals[-2]; res["net_weight"] = vals[-3]
                ints = [v for v in vals if re.fullmatch(r"\d+", v)]
                if ints: res["number_of_packages"] = ints[0]
            break
    return res

def _block(text, lab):
    m = re.search(lab, text or "", re.I)
    if not m: return None, None
    rest = (text or "")[m.end():]
    s = re.search(_HDR, rest, re.I)
    body = re.sub(r"\s+", " ", rest[:s.start()] if s else rest[:220]).strip(" :\n|-")
    return (body[:220] if body and len(body) > 2 else None), m.group(0)

LABELS = {
 "invoice_number": ([r"Invoice\s*(?:No|Number|#)\s*[:.]?", r"Commercial\s+Invoice\s*(?:No|Number)\s*[:.]?"], _v_code),
 "pl_invoice_number": ([r"Invoice\s*(?:No|Number|#)\s*[:.]?"], _v_code),
 "bl_invoice_ref": ([r"Invoice\s*(?:No|Number|#)\s*[:.]?"], _v_code),
 "bl_number": ([r"(?:B/L|Bill\s+of\s+Lading)\s*(?:No|Number|#)\s*[:.]?"], _v_code),
 "po_number": ([r"(?:P\.?O\.?|Purchase\s+Order)\s*(?:No|Number|#)?\s*[:.]?"], _v_code),
 "invoice_date": ([r"(?:Invoice\s+)?Date\s*[:.]?", r"Dated\s*[:.]?"], _v_date),
 "bl_date": ([r"(?:B/L\s+Date|Date\s+of\s+Issue|Shipped\s+on\s+Board)\s*[:.]?"], _v_date),
 "lc_number": ([r"(?:L/C|LC|Credit)\s*(?:No|Number|#)?\s*[:.]?"], _v_code),
 "vat_number": ([r"VAT\s*(?:No|Number|ID)?\s*[:.]?"], lambda v: bool(re.search(r"[A-Z]{2}[A-Z0-9]{6,}", v))),
 "eori": ([r"EORI\s*(?:No|Number)?\s*[:.]?"], lambda v: bool(re.search(r"[A-Z]{2}[A-Z0-9]{6,}", v))),
 "vessel_name": ([r"Vessel\s*(?:/\s*Voyage)?\s*[:.]?"], lambda v: bool(re.search(r"[A-Za-z]{2,}", v)) and not _v_port_fail(v)),
 "voyage_number": ([r"Voyage\s*(?:No|Number|#)?\s*[:.]?", r"V\.([0-9]{3,6}[A-Z]?)"], lambda v: bool(re.fullmatch(r"[0-9]{3,6}[A-Z]?", v.strip()))),
 "country_of_origin": ([r"Country\s+of\s+Origin\s*[:.]?", r"Made\s+in\s*[:.]?"], lambda v: 2 <= len(v.strip()) <= 40),
 "container_number": ([r"Container\s*(?:No|Number|#)?\s*[:.]?", r"\b([A-Z]{4}\d{7})\b"], lambda v: bool(re.search(r"[A-Z]{4}\d{7}", v))),
 "seal_number": ([r"Seal\s*(?:No|Number|#)?\s*[:.]?"], lambda v: bool(re.fullmatch(r"[A-Z0-9\-]{4,15}", v.strip()))),
 "freight_terms": ([r"Freight\s*[:.]?", r"Ocean\s+Freight\s*\(?[A-Za-z]*\)?\s*[:.]?"], _v_freight),
 "port_of_loading": ([r"Port\s+of\s+Loading\s*(?:\([^)]*\))?\s*[:.]?", r"\bPOL\b\s*[:.]?"], _v_port),
 "port_of_discharge": ([r"Port\s+of\s+Discharge\s*(?:\([^)]*\))?\s*[:.]?", r"\bPOD\b\s*[:.]?"], _v_port),
 "place_of_delivery": ([r"Place\s+of\s+Delivery\s*[:.]?"], _v_port),
 "notify_party": ([r"Notify\s*(?:Party)?\s*(?:/\s*Address)?\s*[:.]?"], _v_name),
 "consignee": ([r"Consignee\s*(?:\([^)]*\))?\s*[:.]?"], _v_name),
 "buyer_name": ([r"(?:TO\s*\(\s*APPLICANT\s*/\s*BUYER\s*\)|Buyer|Bill\s+To|Consignee)\s*[:.]?"], _v_name),
 "seller_name": ([r"(?:Seller|Shipper\s*(?:/\s*Exporter)?|Exporter|Beneficiary)\s*[:.]?"], _v_name),
 "shipper_name": ([r"Shipper\s*(?:/\s*Exporter)?\s*[:.]?"], _v_name),
 "bank_name": ([r"(?:Issuing\s+Bank|Negotiating\s+Bank|Bank)\s*[:.]?"], _v_name),
 "total_amount": ([r"Total\s+Amount\s*(?:\([A-Z]{3}\))?\s*[:.]?", r"Grand\s+Total\s*[:.]?", r"Invoice\s+Total\s*[:.]?", r"Total\s+Value\s*[:.]?"], _v_money),
 "currency": ([r"Currency\s*[:.]?", r"Total\s+Amount\s*\(([A-Z]{3})\)", r"\b(USD|EUR|GBP|CNY)\b"], _v_cur),
 "gross_weight": ([r"(?:Total\s+)?Gross\s*Weight\s*(?:\([^)]*\))?\s*[:.]?", r"Gross\s*Wt\s*[:.]?"], _v_num),
 "net_weight": ([r"(?:Total\s+)?Net\s*Weight\s*(?:\([^)]*\))?\s*[:.]?", r"Net\s*Wt\s*[:.]?"], _v_num),
 "number_of_packages": ([r"(?:Total\s+)?(?:Number\s+of\s+)?Packages\s*[:.]?", r"Total\s+Packages\s*[:.]?"], _v_num),
 "cbm": ([r"(?:Total\s+)?(?:Measurement|Volume|CBM)\s*(?:\([^)]*\))?\s*[:.]?"], _v_num),
 "hs_code": ([r"HS\s*Code\s*[:.]?", r"HS\s*[:.]?", r"Tariff\s*[:.]?", r"Commodity\s*Code\s*[:.]?", r"\b(\d{4}\.\d{2})\b"], _v_hs),
 "quantity": ([r"(?:Quantity|Qty)\s*[:.]?"], _v_num),
 "payment_terms": ([r"Payment\s*(?:Terms)?\s*[:.]?"], lambda v: 3 <= len(v.strip()) <= 80),
 "insurance_amount": ([r"(?:Marine\s+)?Insurance[^:]{0,30}:\s*(?:USD|EUR)?\s*", r"Insured\s*(?:Amount|Value)\s*[:.]?"], _v_num),
}
def _v_port_fail(v): return False
NUMERIC = {"total_amount","gross_weight","net_weight","cbm","number_of_packages","quantity","insurance_amount"}
PATTERNS = {k: v[0] for k, v in LABELS.items()}  # backward-compat alias

def extract_fields(text):
    text = text or ""
    lines = _lines(text); flat = re.sub(r"\s+", " ", text)
    tt = _table_totals(lines)
    out = {}
    def setf(k, v, src, conf=0.95):
        out[k] = {"value": v or "MISSING", "source": (src or "")[:120], "confidence": conf if v else 0.0}
    for k, (labs, val) in LABELS.items():
        v, src = _label_value(lines, labs, val)
        if v and k in NUMERIC: v = _num(v)
        if v and k == "container_number":
            m = re.search(r"[A-Z]{4}\d{7}", v); v = m.group(0) if m else v
        if v and k == "hs_code":
            m = re.search(r"\d{4}\.\d{2}", v); v = m.group(0) if m else v
        if v and k == "freight_terms":
            m = re.search(r"(PREPAID|COLLECT|PAYABLE)", v, re.I); v = m.group(1).upper() if m else v
        setf(k, v, src)
    for k in ("net_weight","gross_weight","cbm","number_of_packages"):
        if out[k]["value"] == "MISSING" and k in tt: setf(k, tt[k], "TOTAL row", 0.9)
    if out["seller_name"]["value"] == "MISSING":
        c, s = _company_top(lines); setf("seller_name", c, s, 0.85)
    if out["shipper_name"]["value"] == "MISSING": setf("shipper_name", out["seller_name"]["value"], out["seller_name"]["source"], 0.85)
    if out["buyer_name"]["value"] == "MISSING": setf("buyer_name", out["consignee"]["value"], out["consignee"]["source"], 0.85)
    m = re.search(r"POL\s*:\s*([^|\n]+?)\s*\|\s*POD\s*:\s*([^\n|]+)", flat, re.I)
    if m:
        if out["port_of_loading"]["value"] == "MISSING" and _v_port(m.group(1)): setf("port_of_loading", m.group(1).strip(), m.group(0), 0.9)
        if out["port_of_discharge"]["value"] == "MISSING" and _v_port(m.group(2)): setf("port_of_discharge", m.group(2).strip(), m.group(0), 0.9)
    m = re.search(r"\b(EXW|FCA|FAS|FOB|CFR|CIF|CPT|CIP|DAP|DPU|DDP)\b\s*([A-Za-z][A-Za-z ,.'\-]{2,30}?)(?=\s+Incoterms|\s+20\d{2}|\n|$)", flat, re.I)
    setf("incoterms", ((m.group(1) + " " + (m.group(2) or "")).strip() if m else None), (m.group(0) if m else ""), 0.95 if m else 0)
    for k, lab in (("mark_and_numbers", r"(?:marks?\s*&?\s*numbers?|shipping\s+marks?)\s*[:\n]"),
                   ("goods_description", r"(?:description\s+of\s+goods|goods\s+description)\s*[:\n]")):
        v, s = _block(text, lab); setf(k, v, s, 0.9 if v else 0)
    m = re.search(r"([\u0600-\u06FF][\u0600-\u06FF\s،.]{4,80})", text)
    setf("arabic_description", m.group(1) if m else None, m.group(0) if m else "", 0.9 if m else 0)
    return out

def clean_value(field, raw):
    return _num(raw) if field in NUMERIC else (raw or "").strip()