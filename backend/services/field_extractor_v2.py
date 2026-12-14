import re, logging
logger = logging.getLogger(__name__)

# ---------- helpers ----------
def _clean_num(s):
    if s is None: return ""
    s = str(s).strip()
    s = re.sub(r"(?i)\b(usd|eur|gbp|cny|rs|pk|kgs?|kg|mt|lbs?|cbm|m3|units?|crates?|cartons?|pcs|pieces)\b", "", s)
    s = s.replace(" ", "")
    # European decimal comma: 1234,56 -> 1234.56 ; thousands: 12,400.00 -> 12400.00
    if re.fullmatch(r"\d{1,3}(,\d{3})+(.\d+)?", s):
        s = s.replace(",", "")
    elif re.fullmatch(r"\d+,\d{1,2}", s):
        s = s.replace(",", ".")
    else:
        s = s.replace(",", "")
    return s.strip()

def _snippet(text, m, width=90):
    a = max(0, m.start() - 20); b = min(len(text), m.end() + width)
    return re.sub(r"\s+", " ", text[a:b]).strip()

def _first(patterns, text):
    for pat in patterns:
        m = re.search(pat, text, re.I | re.S)
        if m:
            val = (m.group(1) or "").strip()
            if val:
                return val, _snippet(text, m)
    return None, None

# label-anchored value patterns (value = group 1). Order = priority.
PATTERNS = {
 "invoice_number": [
   r"(?:commercial\s+)?invoice\s*(?:no|number|#|num)[.:\s]*([A-Z0-9][A-Z0-9\-/_.]{3,})",
   r"inv\s*(?:no|number|#)[.:\s]*([A-Z0-9][A-Z0-9\-/_.]{3,})",
   r"invoice\s*[:#]\s*([A-Z0-9][A-Z0-9\-/_.]{3,})",
 ],
 "pl_invoice_number": [
   r"invoice\s*(?:no|number|#|ref)[.:\s]*([A-Z0-9][A-Z0-9\-/_.]{3,})",
 ],
 "bl_invoice_ref": [
   r"invoice\s*(?:no|number|#|ref)[.:\s]*([A-Z0-9][A-Z0-9\-/_.]{3,})",
 ],
 "bl_number": [
   r"(?:b/l|bill\s+of\s+lading|bl)\s*(?:no|number|#)[.:\s]*([A-Z0-9][A-Z0-9\-/_.]{3,})",
   r"(?:b/l|bl)\s*[:#]\s*([A-Z0-9][A-Z0-9\-/_.]{3,})",
 ],
 "po_number": [ r"(?:p\.?o\.?|purchase\s+order)\s*(?:no|number|#)?[.:\s]*([A-Z0-9][A-Z0-9\-/_.]{3,})" ],
 "invoice_date": [
   r"(?:invoice\s+)?date\s*[:]\s*([A-Za-z0-9 ,/\-]{6,20}?)(?=\s+(?:invoice|l/c|lc|po|p\.o|payment|incoterm|vessel|port|total|gross|net|currency)|\n|$)",
   r"dated\s*[:]\s*([A-Za-z0-9 ,/\-]{6,20})",
   r"date\s*[:]\s*([0-9]{1,2}[/\-][0-9]{1,2}[/\-][0-9]{2,4})",
   r"date\s*[:]\s*([A-Za-z]+ [0-9]{1,2},? [0-9]{4})",
 ],
 "bl_date": [
   r"(?:b/l|bill\s+of\s+lading|shipped\s+on\s+board|on\s+board)\s*(?:date)?\s*[:]\s*([A-Za-z0-9 ,/\-]{6,20})",
   r"date\s+of\s+issue\s*[:]\s*([A-Za-z0-9 ,/\-]{6,20})",
 ],
 "seller_name": [
   r"(?:seller|shipper|exporter|beneficiary|sold\s+by|from)\s*(?:/[^:\n]*)?[:]\s*([A-Z][A-Za-z0-9 &.,'\-()]{3,60}?)(?=\s+(?:no\.|address|road|street|avenue|city|tel|vat|contact|\n)|$)",
   r"^([A-Z][A-Z &.,'\-()]{3,60}(?:CO|LTD|LLC|INC|GMBH|B\.V|CORP|CORPORATION|LIMITED)[.,]?)",
 ],
 "buyer_name": [
   r"(?:buyer|consignee|importer|applicant|sold\s+to|bill\s+to|to)\s*(?:/[^:\n]*)?[:]\s*([A-Z][A-Za-z0-9 &.,'\-()]{3,60}?)(?=\s+(?:no\.|address|road|street|avenue|city|tel|vat|contact|\n)|$)",
 ],
 "consignee": [
   r"consignee\s*(?:/[^:\n]*)?[:]\s*([A-Z][A-Za-z0-9 &.,'\-()]{3,60}?)(?=\s+(?:no\.|address|road|street|avenue|city|tel|vat|contact|\n)|$)",
   r"consignee\s*\n\s*([A-Z][A-Za-z0-9 &.,'\-()]{3,60})",
 ],
 "shipper_name": [
   r"shipper\s*(?:/[^:\n]*)?[:]\s*([A-Z][A-Za-z0-9 &.,'\-()]{3,60}?)(?=\s+(?:no\.|address|road|street|avenue|city|tel|vat|contact|\n)|$)",
 ],
 "notify_party": [
   r"notify\s*(?:party)?\s*(?:/[^:\n]*)?[:]\s*([A-Z][A-Za-z0-9 &.,'\-()]{3,60}?)(?=\s+(?:no\.|address|road|street|avenue|city|tel|vat|contact|\n)|$)",
 ],
 "total_amount": [
   r"(?:total\s+amount|grand\s+total|invoice\s+total|total\s+value|amount\s+due|total)\s*(?:\([A-Z]{3}\)|[A-Z]{3})?\s*[:]\s*([0-9][0-9,]*\.?[0-9]*)",
   r"(?:total|amount)\s*(?:\(([A-Z]{3})\))?\s*[:]?\s*(?:USD|EUR|GBP|CNY)?\s*([0-9][0-9,]*\.[0-9]{2})",
   r"(?:USD|EUR|GBP|CNY)\s*([0-9][0-9,]*\.[0-9]{2})\s*(?:total|grand)",
 ],
 "currency": [
   r"currency\s*[:]\s*([A-Z]{3})",
   r"\(([A-Z]{3})\)",
   r"(?:total|amount|price|value)\s*(?:\(([A-Z]{3})\))",
   r"\b(USD|EUR|GBP|CNY|AED|SAR)\b",
 ],
 "gross_weight": [
   r"(?:total\s+)?gross\s*(?:weight|wt|w\.?t\.?)\s*(?:\([^)]*\))?\s*[:]\s*([0-9][0-9,]*\.?[0-9]*)",
   r"gross\s+weight\s*(?:\(kgs?\))?\s*[:\s]*([0-9][0-9,]*\.?[0-9]*)",
   r"(?:total|grand)\s*[:\s|]*[0-9,]+\s+[0-9,]+\s+([0-9][0-9,]*\.[0-9]{2})\s+[0-9.]+\s*$",
 ],
 "net_weight": [
   r"(?:total\s+)?net\s*(?:weight|wt|w\.?t\.?)\s*(?:\([^)]*\))?\s*[:]\s*([0-9][0-9,]*\.?[0-9]*)",
   r"net\s+weight\s*(?:\(kgs?\))?\s*[:\s]*([0-9][0-9,]*\.?[0-9]*)",
 ],
 "number_of_packages": [
   r"(?:total\s+)?(?:number\s+of\s+)?packages\s*[:]\s*([0-9]+)",
   r"total\s+packages\s*[:]\s*([0-9]+)",
   r"([0-9]+)\s*(?:wooden\s+)?(?:crates?|cartons?|packages?|pallets?|units?)\b",
   r"total\s*[:\s|]*([0-9]+)\s*(?:wooden\s+)?(?:crates?|cartons?|units?)",
 ],
 "cbm": [
   r"(?:total\s+)?(?:measurement|volume|cbm|m3)\s*(?:\([^)]*\))?\s*[:]\s*([0-9][0-9,]*\.?[0-9]*)",
   r"([0-9][0-9,]*\.[0-9]{2})\s*(?:cbm|m3)",
   r"total\s+measurement\s*[:]\s*([0-9.]+)",
 ],
 "port_of_loading": [
   r"(?:port\s+of\s+loading|pol|loading\s+port|port\s+of\s+shipment)\s*[:]\s*([A-Za-z][A-Za-z ,.'\-]{2,40}?)(?=\s+(?:port|pod|vessel|country|final|\n)|$)",
   r"pol\s*[:]\s*([A-Za-z][A-Za-z ,.'\-]{2,40})",
 ],
 "port_of_discharge": [
   r"(?:port\s+of\s+discharge|pod|discharge\s+port|port\s+of\s+destination|final\s+destination)\s*[:]\s*([A-Za-z][A-Za-z ,.'\-]{2,40}?)(?=\s+(?:port|pol|vessel|country|place|\n)|$)",
   r"pod\s*[:]\s*([A-Za-z][A-Za-z ,.'\-]{2,40})",
 ],
 "place_of_delivery": [ r"(?:place\s+of\s+delivery|delivery\s+place)\s*[:]\s*([A-Za-z][A-Za-z ,.'\-]{2,40})" ],
 "vessel_name": [
   r"(?:vessel|ship)\s*(?:/[^:\n]*)?[:]\s*(?:mv|ms|mt)?\s*([A-Z][A-Za-z0-9 '\-]{2,40}?)(?=\s+(?:v\.|voy|voyage|\n|port)|$)",
   r"\b(mv|ms|mt)\s+([A-Z][A-Za-z0-9 '\-]{2,40})",
 ],
 "voyage_number": [ r"(?:voyage|voy)\s*(?:no|number|#)?[.:\s]*([A-Z0-9.\-]{2,12})", r"v\.([0-9]{3,6}[A-Z]?)" ],
 "incoterms": [
   r"incoterms?\s*(?:rule)?\s*[:]\s*(EXW|FCA|FAS|FOB|CFR|CIF|CPT|CIP|DAP|DPU|DDP)\s*([A-Za-z ,.'\-]{0,30}?)(?=\s+incoterms|\s+20\d{2}|\n|$)",
   r"\b(EXW|FCA|FAS|FOB|CFR|CIF|CPT|CIP|DAP|DPU|DDP)\s+([A-Za-z][A-Za-z ,.'\-]{2,30})",
 ],
 "country_of_origin": [
   r"(?:country\s+of\s+origin|origin|made\s+in)\s*[:]\s*([A-Za-z][A-Za-z ,.'\-]{2,30})",
   r"made\s+in\s+([A-Z][A-Z ,.'\-]{2,30})",
 ],
 "container_number": [ r"\b([A-Z]{4}[0-9]{7})\b", r"container\s*(?:no|number|#)?[.:\s]*([A-Z]{4}[0-9]{7})" ],
 "seal_number": [ r"seal\s*(?:no|number|#)?[.:\s]*([A-Z0-9\-]{4,15})", r"seal\s*[:]\s*([A-Z0-9\-]{4,15})" ],
 "freight_terms": [ r"freight\s*(prepaid|collect|payable|to\s+pay)", r"\b(prepaid|collect)\b" ],
 "hs_code": [
   r"(?:hs\s*code|hs|tariff|commodity\s+code|hts)\s*[:]\s*([0-9]{4}\.[0-9]{2}(?:\.[0-9]{2,4})?)",
   r"(?:hs\s*code|hs|tariff)\s*[:]\s*([0-9]{6,10})",
   r"\b([0-9]{4}\.[0-9]{2})\b",
 ],
 "lc_number": [ r"(?:l/c|lc|credit)\s*(?:no|number|#)?[.:\s]*([A-Z0-9][A-Z0-9\-/_.]{4,})" ],
 "bank_name": [
   r"(?:issuing\s+bank|advising\s+bank|negotiating\s+bank|bank)\s*[:]\s*([A-Z][A-Za-z0-9 &.,'\-()]{3,50}?)(?=\s+(?:swift|address|branch|\n|transport|amsterdam\s+transport)|$)",
   r"(?:to\s+the\s+order\s+of)\s+([A-Z][A-Za-z0-9 &.,'\-()]{3,50}?)(?=\s+\(|\n|$)",
 ],
 "vat_number": [ r"(?:vat|tax)\s*(?:no|number|id|#)?[.:\s]*([A-Z]{2}[A-Z0-9]{6,14})" ],
 "eori": [ r"eori\s*(?:no|number|#)?[.:\s]*([A-Z]{2}[A-Z0-9]{6,16})" ],
 "payment_terms": [ r"(?:payment\s+terms|terms\s+of\s+payment|payment)\s*[:]\s*([A-Za-z0-9 ,./\-]{3,60}?)(?=\n|$)" ],
 "quantity": [ r"(?:quantity|qty)\s*[:]\s*([0-9,]+)", r"([0-9,]+)\s*(?:units?|pcs|pieces|sets?)\b" ],
 "packaging_type": [ r"(wooden\s+crates?|cartons?|pallets?|boxes?|drums?|bags?)" ],
 "insurance_amount": [ r"(?:insurance|insured)\s*(?:amount|value)?[.:\s]*([0-9][0-9,]*\.?[0-9]*)" ],
 "mark_and_numbers": [],   # block-extracted below
 "goods_description": [],  # block-extracted below
 "arabic_description": [ r"([\u0600-\u06FF][\u0600-\u06FF\s،.]{4,80})" ],
}

_HEADERS = r"(?:marks?\s*&?\s*numbers?|shipping\s+marks?|description\s+of\s+goods|goods\s+description|packing\s+list|commercial\s+invoice|bill\s+of\s+lading|document\s+references|shipping\s+details|transport|total|signature|for\s+and\s+on\s+behalf)"

def _block(text, label_pat, stop_pat=_HEADERS):
    m = re.search(label_pat, text, re.I)
    if not m: return None, None
    rest = text[m.end():]
    stop = re.search(stop_pat, rest, re.I)
    body = rest[:stop.start()] if stop else rest[:200]
    body = re.sub(r"\s+", " ", body).strip(" :\n|-")
    if not body or len(body) < 3: return None, None
    return body[:200], _snippet(text, m)

def extract_fields(text):
    text = text or ""
    flat = re.sub(r"[ \t]+", " ", text)
    out = {}
    for field, pats in PATTERNS.items():
        if not pats:
            continue
        val, src = _first(pats, flat)
        if val is None:
            val, src = _first(pats, text)
        if val is None:
            out[field] = {"value": "MISSING", "source": "", "confidence": 0.0}
            continue
        if field in ("total_amount","gross_weight","net_weight","cbm","number_of_packages","quantity","insurance_amount"):
            val = _clean_num(val)
        if field == "incoterms":
            m = re.match(r"(EXW|FCA|FAS|FOB|CFR|CIF|CPT|CIP|DAP|DPU|DDP)\s*(.*)", val, re.I)
            if m: val = (m.group(1) + " " + m.group(2)).strip()
        if field == "vessel_name" and val.lower() in ("mv","ms","mt"):
            val, src = _first([r"\b(?:mv|ms|mt)\s+([A-Z][A-Za-z0-9 '\-]{2,40})"], flat)
        out[field] = {"value": val, "source": src or "", "confidence": 0.95}
    # block fields
    for field, lab in (("mark_and_numbers", r"(?:marks?\s*&?\s*numbers?|shipping\s+marks?)\s*[:\n]"),
                       ("goods_description", r"(?:description\s+of\s+goods|goods\s+description)\s*[:\n]")):
        val, src = _block(text, lab)
        out[field] = {"value": val or "MISSING", "source": src or "", "confidence": 0.9 if val else 0.0}
    return out

def clean_value(field, raw):
    if field in ("total_amount","gross_weight","net_weight","cbm","number_of_packages","quantity","insurance_amount"):
        return _clean_num(raw)
    return (raw or "").strip()