import re, logging
logger = logging.getLogger(__name__)

_PIPE = re.compile(r"\s*\|\s*")

# ---------- next-label boundary ----------
_NEXT_LABEL = re.compile(
    r"(?:\s+|^)(?=(?:Invoice\s*(?:No|Number|#|Date)?|Commercial\s+Invoice|Packing\s+List|"
    r"Bill\s+of\s+Lading|B/L|Date|Dated|Buyer|Bill\s+To|Sold\s+To|Consignee|Shipper|Seller|"
    r"Exporter|Beneficiary|Applicant|Notify|P\.?O\.?|Purchase\s+Order|L/C|LC|Credit|"
    r"Contact|Email|Tel|Fax|VAT|CoC|EORI|Port\s+of|POL|POD|Vessel|Voyage|ETD|ETA|"
    r"Payment|Incoterms?|Country|Total|Packing|Bank|SWIFT|Account|Place\s+of|Reference|"
    r"Description|HS\s*Code|Qty|Quantity|Freight|Marks?|Shipping|Container|Seal|DIM|"
    r"Dimension|Carton|Crate|Net\s+Weight|Gross\s+Weight|Measurement|Volume|CBM|"
    r"Insurance|Ocean\s+Freight|FOB|CIF|CFR|EXW|FCA|DAP|DDP|Currency|Issuing\s+Bank|"
    r"Negotiating\s+Bank|Model|Serial|Voltage|Packed\s+in|MADE\s+IN|Chargeable|VGM|"
    r"Declared\s+Value|Departure|Destination|Originals?\s+Count|On\s+Board)\b)", re.I)

# ---------- block end header (anchored where ambiguous) ----------
_HDR = re.compile(
    r"(?:marks?\s*&?\s*numbers?|shipping\s+marks?|description\s+of\s+goods|goods\s+description|"
    r"packing\s+list|commercial\s+invoice|bill\s+of\s+lading|document\s+references|"
    r"shipping\s+details|transport\s*&?\s*routing|trade\s+terms|banking\s+details|"
    r"invoice\s+details|packing\s+details|^total\b|^signature\b|for\s+and\s+on\s+behalf|"
    r"carton\s*/\s*crate|^vessel\b|^POL\b|^POD\b|^container\b|^seal\b|^DIM\b|^dimension\b|"
    r"^reference\b|^port\s+of\s+loading|^port\s+of\s+discharge|^notify\s+party|"
    r"^consignee\b|^shipper\b|^place\s+of\s+(?:receipt|delivery)|^exporter\b|"
    r"^applicant\b|^buyer\b|^marks\b|^say\s+total|^declaration|^banking|^trade\s+terms|"
    r"^shipping\s+details|^transport)", re.I | re.M)

# ---------- header reject (for name fields) ----------
_HEADER_REJECT = re.compile(
    r"(INVOICE\s+DETAILS|DOCUMENT\s+REFERENCES|NOTIFY\s+PARTY|PACKING\s+DETAILS|"
    r"PACKING\s+LIST|SHIPPING\s+DETAILS|TRANSPORT|TRADE\s+TERMS|BANKING\s+DETAILS|"
    r"TOTAL\s+PACKAGES|BANK\s+NAME|BANK\s+DETAILS|SWIFT|ACCOUNT\s+NO|BENEFICIARY\s*$|"
    r"APPLICANT\s*/\s*BUYER|SHIPPER\s*/\s*EXPORTER|CONSIGNEE\s*\(|^TO\s*\(|"
    r"^TO\s+THE\s+ORDER|^PORT\s+OF|^REFERENCE|^VESSEL|^MARKS|^SHIPPING|^POL\b|"
    r"^POD\b|^DESCRIPTION|^HS\s*CODE|^QTY\b|^TOTAL\b|^DATE\b|^INVOICE\s+NO|"
    r"^L/C\b|^SIGNATURE|FOR\s+AND\s+ON\s+BEHALF|^COMMERCIAL\s+INVOICE|"
    r"^BILL\s+OF\s+LADING|^PACKING\s+LIST|^CONTAINER\s+NO|^SEAL\s+NO|^MARKS\b|"
    r"^PLACE\s+OF|^SAY\s+TOTAL|^NOTE\b|^REMARK)", re.I)

_HEADER_VALUE_REJECT = re.compile(
    r"^(?:PORT\s+OF\s+(?:LOADING|DISCHARGE)|PLACE\s+OF\s+(?:DELIVERY|RECEIPT)|"
    r"NOTIFY\s+PARTY|CONSIGNEE|SHIPPER|REFERENCE|VESSEL|CONTAINER\s+NO|"
    r"SEAL\s+NO|MARKS|DIMENSION|DESCRIPTION|HS\s*CODE|QTY\b|TOTAL\b|"
    r"PACKING\s+LIST|COMMERCIAL\s+INVOICE|BILL\s+OF\s+LADING|FREIGHT|"
    r"MARKS\s*(?:&|and)\s*NUMBERS|POL\b|POD\b)\s*$", re.I)

# ---------- helpers ----------
def _strip_pipe(s):
    if s is None: return ""
    s = str(s); i = s.find("|")
    if i >= 0: s = s[:i]
    return s.strip(" :\t|-")

def _clean_rest(rest):
    if not rest: return ""
    rest = _strip_pipe(rest)
    m = _NEXT_LABEL.search(rest)
    if m and m.start() > 0:
        rest = rest[:m.start()]
    rest = re.sub(r"[)\]},;]+$", "", rest)
    return rest.strip(" :\t|-")

def _num(s):
    if s is None: return ""
    s = re.sub(
        r"(?i)\b(usd|eur|gbp|cny|jpy|aed|sar|inr|kgs?|kg|mt|lbs?|cbm|m3|"
        r"units?|crates?|cartons?|pcs|pieces|wooden|pallets?|sets?|boxes?|"
        r"drums?|bags?)\b", "", str(s))
    s = s.strip()
    m = re.search(r"\d[\d,]*\.?\d*", s)
    if not m: return ""
    t = m.group(0)
    if re.fullmatch(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?", t):     t = t.replace(",", "")
    elif re.fullmatch(r"\d{1,3}(?:\.\d{3})+(?:,\d+)?", t):   t = t.replace(".", "").replace(",", ".")
    elif re.fullmatch(r"\d+,\d{1,2}", t):                    t = t.replace(",", ".")
    else:                                                     t = t.replace(",", "")
    return t.strip()

def _lines(text):
    return [l.strip() for l in (text or "").splitlines() if l and l.strip()]

# ---------- validators ----------
def _v_num(v):
    if v is None: return False
    n = _num(v)
    return bool(n) and bool(re.fullmatch(r"\d+(?:\.\d+)?", n))

def _v_money(v):
    if v is None or not re.search(r"\d", str(v)): return False
    n = _num(v)
    return bool(n) and bool(re.fullmatch(r"\d+(?:\.\d+)?", n))

def _v_code(v):
    if v is None: return False
    s = str(v).strip()
    return bool(s) and len(s) <= 120 and bool(re.search(r"[A-Za-z0-9][A-Za-z0-9\-/_.]{2,}", s))

def _v_name(v):
    if v is None: return False
    s = str(v).strip()
    if len(s) < 3 or len(s) > 160 or re.fullmatch(r"[\W_]+", s): return False
    if _HEADER_REJECT.search(s): return False
    if not re.search(r"[A-Za-z]{2,}", s): return False
    if re.fullmatch(r"[A-Z0-9]{2,5}", s): return False
    return True

def _v_port(v):
    if v is None: return False
    s = str(v).strip()
    if not s or len(s) < 2 or len(s) > 100: return False
    if _HEADER_VALUE_REJECT.match(s): return False
    if re.search(r"(Container\s+No|Seal\s+No|C/NO\.|HS\s*Code|Total\s+Weight|"
                 r"Gross\s+Weight|Net\s+Weight|Measurement|Volume|Pieces|"
                 r"Packing|Description|Country\s+of|REFERENCE|VESSEL|POL\s*:|POD\s*:)",
                 s, re.I): return False
    return bool(re.search(r"[A-Za-z]{2,}", s))

def _v_date(v):
    if v is None: return False
    s = str(v).strip()
    if re.search(r"\b(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\s+\d{1,2},?\s+\d{4}", s, re.I):
        return True
    if re.fullmatch(r"\d{1,2}[/\-\.]\d{1,2}[/\-\.]\d{2,4}", s): return True
    if re.fullmatch(r"\d{4}[/\-\.]\d{1,2}[/\-\.]\d{1,2}", s): return True
    return False

def _v_hs(v):
    if v is None: return False
    s = str(v).strip()
    return bool(re.fullmatch(r"\d{4}(?:\.\d{2}){0,3}", s)) or bool(re.fullmatch(r"\d{6,10}", s))

def _v_cur(v):
    if v is None: return False
    return bool(re.fullmatch(r"[A-Z]{3}", str(v).strip()))

def _v_freight(v):
    if v is None: return False
    return bool(re.search(r"(PREPAID|COLLECT|PAYABLE|AS\s+ARRANGED)", str(v), re.I))

# ---------- label/value walker ----------
def _label_value(lines, labels, validator=None, max_next=3):
    for lab in labels:
        for i, line in enumerate(lines):
            cells = [c.strip() for c in _PIPE.split(line)] if "|" in line else [line]
            for ci, cell in enumerate(cells):
                if not cell: continue
                m = re.search(lab, cell, re.I)
                if not m: continue
                cands = []
                if m.groups():
                    g = next((g for g in m.groups() if g), None)
                    if g: cands.append((g, cell))
                rest = cell[m.end():]
                if rest.strip(" :\t|-"): cands.append((rest, cell))
                if ci + 1 < len(cells) and cells[ci + 1]:
                    cands.append((cells[ci + 1], line))
                for j in range(i + 1, min(i + 1 + max_next, len(lines))):
                    nline = lines[j]
                    ncells = [c.strip() for c in _PIPE.split(nline)] if "|" in nline else [nline]
                    for c in [c for c in ncells if c][:10]:
                        cands.append((c, nline))
                for val, src in cands:
                    val = _clean_rest(val)
                    if not val: continue
                    if validator is None or validator(val):
                        return val, src
    return None, None

def _block(text, lab):
    m = re.search(lab, text or "", re.I)
    if not m: return None, None
    rest = (text or "")[m.end():]
    s = _HDR.search(rest)
    body = rest[:s.start()] if s else rest[:400]
    parts = re.split(r"\s*\|\s*", body)
    body = next((p.strip(" :\n\t-") for p in parts if p.strip(" :\n\t-")), "")
    body = re.sub(r"\s+", " ", body).strip()
    if not body or len(body) < 2: return None, None
    return body[:300], m.group(0)

def _company_top(lines):
    for l in lines[:10]:
        if re.search(
            r"(CO\.?,?\s*LTD|LIMITED|LLC|INC\.?|GMBH|B\.V\.?|CORPORATION|MACHINERY|"
            r"INDUSTRIES|TRADING|EXPORT|IMPORT|ENTERPRISE|GROUP|MANUFACTUR|"
            r"TECHNOLOG|SOLUTIONS?)", l, re.I,
        ) and not re.search(
            r"(PACKING\s+LIST|COMMERCIAL\s+INVOICE|BILL\s+OF\s+LADING|CONSIGNEE|"
            r"SHIPPER|BUYER|SELLER|NOTIFY|BANK)", l, re.I):
            return l, l
    return None, None

_COMPANY_SUFFIX = re.compile(
    r"^(?:LTD|LIMITED|LLC|INC|INCORPORATED|CORP|CORPORATION|GMBH|AG|PLC|PVT|"
    r"PVT\.?\s*LTD|CO\.?|COMPANY|B\.?V\.?|N\.?V\.?|S\.?A\.?|S\.?R\.?L\.?|"
    r"PTE\.?\s*LTD|SDN\.?\s*BHD|K\.?K\.?)(?:\.)?$", re.I)

def _complete_company(val, lines):
    """Join next line if it's a company suffix like 'LTD.'."""
    if not val: return val
    v = val.strip()
    for i, l in enumerate(lines):
        if v in l:
            for j in range(i + 1, min(i + 3, len(lines))):
                nxt = lines[j].strip()
                if not nxt: continue
                if _COMPANY_SUFFIX.fullmatch(nxt):
                    combined = v + " " + nxt
                    return combined if len(combined) <= 200 else v
                if re.search(r"\d|Street|Avenue|Road|Blvd|St\.|Ave\.|Drive|Lane|No\.", nxt, re.I):
                    return v
                break
    return v

def _table_totals(lines):
    res = {}
    for l in lines:
        if not re.match(r"^TOTAL\b", l, re.I): continue
        nums = [_num(n) for n in re.findall(r"\d[\d,]*\.?\d*", l)]
        nums = [n for n in nums if n and re.fullmatch(r"\d+(?:\.\d+)?", n)]
        if len(nums) >= 3:
            res["cbm"]           = nums[-1]
            res["gross_weight"]  = nums[-2]
            res["net_weight"]    = nums[-3]
            ints = [n for n in nums if re.fullmatch(r"\d+", n)]
            if ints: res["number_of_packages"] = ints[0]
            return res
    return res

# ---------- extra parsers for rules' fields ----------
def _split_incoterms(val, text):
    rule, place, year = "", "", ""
    if val:
        m = re.match(r"^(EXW|FCA|FAS|FOB|CFR|CIF|CPT|CIP|DAP|DPU|DDP)\s*(.*)$", val, re.I)
        if m:
            rule = m.group(1).upper()
            place = _clean_rest(m.group(2))
    ym = re.search(r"Incoterms\s*[®®]?\s*(19|20)(\d{2})", text or "", re.I)
    if ym: year = ym.group(1) + ym.group(2)
    return rule, place, year

def _insurance_clauses(text):
    m = re.search(r"(?:Institute\s+Cargo\s+Clauses|ICC|Clauses?)\s*[\(\s]\s*([ABC])\s*[\)\s]",
                  text or "", re.I)
    return m.group(1).upper() if m else ""

def _insurance_pct(text):
    m = re.search(r"(\d{2,3})\s*%\s*(?:of\s+)?(?:CIF|invoice|value)", text or "", re.I)
    return m.group(1) if m else ""

def _on_board_date(text):
    m = re.search(
        r"SHIPPED\s+ON\s+BOARD[^\n]{0,240}?"
        r"((?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\s+\d{1,2},?\s+\d{4})",
        text or "", re.I)
    return m.group(1) if m else ""

_NUM_WORDS = {"ONE": 1, "TWO": 2, "THREE": 3, "FOUR": 4, "FIVE": 5,
              "SIX": 6, "SEVEN": 7, "EIGHT": 8, "NINE": 9, "TEN": 10}

def _originals_count(text):
    m = re.search(
        r"(?:Number\s+of\s+Originals|Originals?\s*(?:Count)?\s*[:.\-]?|"
        r"B/L\s+Originals?\s*[:.\-]?)\s*(\w+(?:\s*\(\d+\))?)",
        text or "", re.I)
    if not m: return ""
    val = m.group(1).strip()
    nm = re.search(r"(\d+)", val)
    if nm: return nm.group(1)
    wm = re.search(r"\b(ONE|TWO|THREE|FOUR|FIVE|SIX|SEVEN|EIGHT|NINE|TEN)\b", val, re.I)
    if wm: return str(_NUM_WORDS.get(wm.group(1).upper(), ""))
    return ""

def _carton_ranges(text):
    out = []
    for m in re.finditer(r"C/NO\.?\s*(\d+)\s*[-–]\s*(\d+)", text or "", re.I):
        out.append({"from": int(m.group(1)), "to": int(m.group(2)),
                    "count": int(m.group(2)) - int(m.group(1)) + 1})
    return out

def _dimensions(text):
    out = []
    seen = set()
    for m in re.finditer(r"(\d{2,4})\s*[xX×]\s*(\d{2,4})\s*[xX×]\s*(\d{2,4})\s*(?:CM|cm)?", text or ""):
        L, W, H = int(m.group(1)), int(m.group(2)), int(m.group(3))
        key = (L, W, H)
        if key in seen: continue
        seen.add(key)
        out.append({"length_cm": L, "width_cm": W, "height_cm": H,
                    "cbm": round(L * W * H / 1_000_000, 3)})
    return out

def _vgm_weight(text):
    m = re.search(r"VGM[^\n]{0,60}?(\d[\d,.]*)\s*(?:KGS?|KG|MT|T)\b", text or "", re.I)
    return m.group(1) if m else ""

def _container_type(text):
    m = re.search(r"\b(20'?\s*(?:GP|DV|HC|RF)|40'?\s*(?:GP|DV|HC|RF|HQ))\b", text or "", re.I)
    return m.group(1).upper().replace(" ", "") if m else ""

def _line_items(lines):
    items = []
    for l in lines:
        if "|" not in l: continue
        cells = [c.strip() for c in l.split("|")]
        num_cells = []
        for idx, c in enumerate(cells):
            if re.fullmatch(r"[$€£¥]?\s*\d[\d,]*\.\d{2}", c):
                v = float(_num(c) or 0)
                if v > 0: num_cells.append((idx, v))
                continue
            m = re.fullmatch(r"(\d+(?:\.\d+)?)\s*(?:UNITS?|PCS|PIECES|SETS?|"
                             r"CARTONS?|CRATES?|PACKAGES?|KGS?|KG|MT)", c, re.I)
            if m: num_cells.append((idx, float(m.group(1))))
        if len(num_cells) >= 3:
            (qi, qty), (pi, price), (ti, total) = num_cells[-3], num_cells[-2], num_cells[-1]
            if qi + 1 == pi and pi + 1 == ti:
                if abs(qty * price - total) < max(total * 0.01, 0.01):
                    items.append({"qty": qty, "unit_price": price,
                                  "extended_value": total, "line": l[:200]})
    return items

# ---------- LABELS ----------
LABELS = {
    "invoice_number": ([
        r"Invoice\s*(?:No|Number|#|Num)\s*[:.\-]?",
        r"Commercial\s+Invoice\s*(?:No|Number|#)\s*[:.\-]?",
        r"Inv\.?\s*No\.?\s*[:.\-]?",
    ], _v_code),
    "pl_invoice_number": ([r"Invoice\s*(?:No|Number|#|Num)\s*[:.\-]?"], _v_code),
    "bl_invoice_ref":    ([r"Invoice\s*(?:No|Number|#|Num)\s*[:.\-]?"], _v_code),
    "bl_number": ([
        r"(?:B/L|Bill\s+of\s+Lading)\s*(?:No|Number|#)\s*[:.\-]?",
        r"B\s*/\s*L\s*(?:No|Number|#)\s*[:.\-]?",
    ], _v_code),
    "po_number": ([
        r"(?:Buyer'?s?\s+)?P\.?O\.?\s*(?:No|Number|#)\s*[:.\-]?",
        r"Purchase\s+Order\s*(?:No|Number|#)?\s*[:.\-]?",
    ], _v_code),
    "invoice_date": ([
        r"\bInvoice\s+Date\b\s*[:.\-]?",
        r"\bDate\b\s*[:.\-]?",
        r"\bDated\b\s*[:.\-]?",
    ], _v_date),
    "bl_date": ([
        r"Date\s+of\s+Issue\s*[:.\-]?",
        r"B/L\s+(?:Issue\s+)?Date\s*[:.\-]?",
        r"Shipped\s+on\s+Board\s*(?:Date)?\s*[:.\-]?",
        r"\bDate\b\s*[:.\-]?",
    ], _v_date),
    "lc_number": ([
        r"(?:L/C|LC|Credit|Letter\s+of\s+Credit)\s*(?:No|Number|#)?\s*[:.\-]?",
    ], _v_code),
    "vat_number": ([
        r"VAT\s*(?:No|Number|ID)?\s*[:.\-]?",
        r"V\.A\.T\.?\s*(?:No|Number)?\s*[:.\-]?",
    ], lambda v: bool(re.search(r"[A-Z]{2}[A-Z0-9]{6,}", v)) or bool(re.search(r"[A-Z0-9]{6,}", v))),
    "eori": ([r"EORI\s*(?:No|Number)?\s*[:.\-]?"],
             lambda v: bool(re.search(r"[A-Z]{2}[A-Z0-9]{6,}", v))),
    "vessel_name": ([
        r"Vessel\s*(?:/\s*Voyage|\s+Name)?\s*[:.\-]?",
        r"Ocean\s+Vessel\s*[:.\-]?",
    ], lambda v: bool(re.search(r"[A-Za-z]{2,}", v)) and len(v) < 80),
    "voyage_number": ([
        r"Voyage\s*(?:No|Number|#)?\s*[:.\-]?",
        r"\bV\.\s*([0-9]{2,6}[A-Z]?)",
    ], lambda v: bool(re.fullmatch(r"[0-9]{2,6}[A-Z]?", v.strip()))),
    "country_of_origin": ([
        r"Country\s+of\s+Origin\s*[:.\-]?",
        r"Made\s+in\s*[:.\-]?",
    ], lambda v: 2 <= len(v.strip()) <= 60),
    "country_of_destination": ([r"Country\s+of\s+Destination\s*[:.\-]?"],
                              lambda v: 2 <= len(v.strip()) <= 60),
    "container_number": ([
        r"Container\s*(?:No|Number|#)?\s*[:.\-]?",
        r"\b([A-Z]{4}\d{7})\b",
    ], lambda v: bool(re.search(r"[A-Z]{4}\d{7}", v))),
    "seal_number": ([r"Seal\s*(?:No|Number|#)?\s*[:.\-]?"],
                    lambda v: bool(re.fullmatch(r"[A-Z0-9\-]{3,20}", v.strip()))),
    "freight_terms": ([
        r"Freight\s*(?:Terms?)?\s*[:.\-]?",
        r"Ocean\s+Freight\s*(?:\([^)]*\))?\s*[:.\-]?",
    ], _v_freight),
    "port_of_loading": ([
        r"Port\s+of\s+Loading\s*(?:\([^)]*\))?\s*[:.\-]?",
        r"\bPOL\b\s*[:.\-]?",
    ], _v_port),
    "port_of_discharge": ([
        r"Port\s+of\s+Discharge\s*(?:\([^)]*\))?\s*[:.\-]?",
        r"\bPOD\b\s*[:.\-]?",
    ], _v_port),
    "place_of_delivery": ([
        r"Place\s+of\s+Delivery\s*[:.\-]?",
        r"Final\s+Destination\s*[:.\-]?",
    ], _v_port),
    "notify_party": ([r"Notify\s*(?:Party)?\s*(?:/\s*Address)?\s*[:.\-]?"], _v_name),
    "consignee": ([
        r"Consignee\s*(?:\([^)]*\))?\s*[:.\-]?",
        r"TO\s+THE\s+ORDER\s+OF\s+",
    ], _v_name),
    "buyer_name": ([
        r"(?:TO\s*\(\s*APPLICANT\s*/\s*BUYER\s*\)|TO\s*\(\s*BUYER\s*\)|"
        r"Buyer|Bill\s+To|Sold\s+To)\s*[:.\-]?",
    ], _v_name),
    "seller_name": ([
        r"(?:Seller|Shipper\s*/\s*Exporter|Exporter|Beneficiary\s*:)\s*[:.\-]?",
    ], _v_name),
    "shipper_name": ([r"Shipper\s*(?:/\s*Exporter)?\s*[:.\-]?"], _v_name),
    "bank_name": ([
        r"Issuing\s+Bank\s*[:.\-]?",
        r"Negotiating\s+Bank\s*[:.\-]?",
        r"Bank\s+Name\s*[:.\-]?",
    ], _v_name),
    "total_amount": ([
        r"TOTAL\s+INVOICE\s+VALUE\s*[:.\-]?",
        r"TOTAL\s+CIF\s+[A-Za-z ]+\s*\([A-Z]{3}\)\s*\|?\s*",
        r"Grand\s+Total\s*[:.\-]?",
        r"Invoice\s+Total\s*[:.\-]?",
        r"Total\s+Value\s*[:.\-]?",
        r"Total\s+Amount\s*(?:\([A-Z]{3}\))?\s*[:.\-]?",
    ], _v_money),
    "currency": ([
        r"Currency\s*[:.\-]?",
        r"Total\s+Amount\s*\(([A-Z]{3})\)",
        r"\(([A-Z]{3})\)",
        r"\b(USD|EUR|GBP|CNY|JPY|AED|SAR|INR)\b",
    ], _v_cur),
    "gross_weight": ([
        r"(?:Total\s+)?Gross\s*Weight\s*(?:\([^)]*\))?\s*[:.\-]?",
        r"Gross\s*Wt\s*[:.\-]?",
    ], _v_num),
    "net_weight": ([
        r"(?:Total\s+)?Net\s*Weight\s*(?:\([^)]*\))?\s*[:.\-]?",
        r"Net\s*Wt\s*[:.\-]?",
    ], _v_num),
    "number_of_packages": ([
        r"Total\s+Packages\s*[:.\-]?",
        r"(?:Number\s+of\s+)?Packages\s*[:.\-]?",
        r"Total\s+Crates?\s*[:.\-]?",
        r"No\.\s+of\s+Packages\s*[:.\-]?",
        r"(\d+)\s+(?:WOODEN\s+)?(?:CRATES?|CARTONS?|PACKAGES?|PALLETS?|BOXES?|DRUMS?|BAGS?)\b",
    ], _v_num),
    "cbm": ([
        r"Total\s+Measurement\s*(?:\([^)]*\))?\s*[:.\-]?",
        r"(?:Measurement|Volume|CBM)\s*(?:\([^)]*\))?\s*[:.\-]?",
    ], _v_num),
    "hs_code": ([
        r"HS\s*Code\s*[:.\-]?",
        r"HS\s*[:.\-]?",
        r"Tariff\s*(?:Code|No)?\s*[:.\-]?",
        r"Commodity\s+Code\s*[:.\-]?",
        r"\b(\d{4}(?:\.\d{2}){1,3})\b",
    ], _v_hs),
    "quantity": ([r"(?:Quantity|Qty)\s*[:.\-]?"], _v_num),
    "payment_terms": ([r"Payment\s*(?:Terms?)?\s*[:.\-]?"],
                      lambda v: 3 <= len(v.strip()) <= 120),
    "insurance_amount": ([
        r"(?:Marine\s+)?Insurance\s*(?:Amount|Value)?\s*(?:\([^)]*\))?\s*[:.\-]?\s*"
        r"(?:USD|EUR|GBP|CNY)?\s*",
        r"Insured\s*(?:Amount|Value)\s*[:.\-]?",
    ], _v_num),
    "marks_and_numbers": ([
        r"(?:Shipping\s+)?Marks?\s*(?:(?:&|and)\s*Numbers?)?\s*[:.\-]?",
    ], None),
    "goods_description": ([
        r"Description\s+of\s+Goods\s*[:.\-]?",
        r"Goods\s+Description\s*[:.\-]?",
    ], None),
}

NUMERIC = {"total_amount","gross_weight","net_weight","cbm","number_of_packages",
           "quantity","insurance_amount"}
_CODE_FIELDS = {"invoice_number","pl_invoice_number","bl_invoice_ref",
                "bl_number","po_number","lc_number"}

def _clean_date(v):
    m = re.search(r"(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\s+\d{1,2},?\s+\d{4}",
                  v, re.I)
    return m.group(0) if m else v.strip()

def _clean_vessel(v):
    toks = v.split()
    while len(toks) > 2 and re.fullmatch(r"[A-Z]{2,6}", toks[-1]):
        if re.fullmatch(r"V\.\d+[A-Z]?", toks[-1]): break
        toks.pop()
    return " ".join(toks)

# ---------- public API ----------
def extract_fields(text):
    text  = text or ""
    lines = _lines(text)
    flat  = re.sub(r"\s+", " ", text)
    out   = {}

    def setf(k, v, src, conf=0.95):
        out[k] = {"value": v if v else "MISSING",
                  "source": (src or "")[:200],
                  "confidence": conf if v else 0.0}

    for k, (labs, val) in LABELS.items():
        v, src = _label_value(lines, labs, val)
        if v:
            if   k in NUMERIC:          v = _num(v)
            elif k == "container_number":
                m = re.search(r"[A-Z]{4}\d{7}", v); v = m.group(0) if m else v
            elif k == "hs_code":
                m = (re.search(r"\d{4}(?:\.\d{2}){0,3}", v) or re.search(r"\d{6,10}", v))
                v = m.group(0) if m else v
            elif k == "freight_terms":
                m = re.search(r"(PREPAID|COLLECT|PAYABLE|AS\s+ARRANGED)", v, re.I)
                v = m.group(1).upper() if m else v
            elif k == "currency":
                m = re.search(r"\b(USD|EUR|GBP|CNY|JPY|AED|SAR|INR)\b", v, re.I)
                v = m.group(1).upper() if m else v
            elif k == "voyage_number":
                m = re.search(r"[0-9]{2,6}[A-Z]?", v); v = m.group(0) if m else v
            elif k == "vessel_name":     v = _clean_vessel(v)
            elif k in ("invoice_date","bl_date"): v = _clean_date(v)
            elif k in _CODE_FIELDS:
                v = re.sub(r"\s*\([^)]*\)", "", v).strip()
                m = re.match(r"([A-Za-z0-9][A-Za-z0-9\-/_.]{2,})", v)
                if m: v = m.group(1)
            elif k in ("buyer_name","seller_name","shipper_name","consignee",
                       "notify_party","bank_name"):
                v = _complete_company(v, lines)
        setf(k, v, src)

    # TOTAL-row fallback
    tt = _table_totals(lines)
    for k in ("net_weight","gross_weight","cbm","number_of_packages"):
        if out.get(k, {}).get("value") == "MISSING" and k in tt:
            setf(k, tt[k], "TOTAL row", 0.90)

    # company fallbacks
    if out.get("seller_name", {}).get("value") == "MISSING":
        c, s = _company_top(lines)
        if c: setf("seller_name", c, s, 0.85)
    if out.get("shipper_name", {}).get("value") == "MISSING" and \
       out.get("seller_name", {}).get("value") != "MISSING":
        setf("shipper_name", out["seller_name"]["value"],
             out["seller_name"]["source"], 0.85)
    if out.get("buyer_name", {}).get("value") == "MISSING" and \
       out.get("consignee", {}).get("value") != "MISSING":
        setf("buyer_name", out["consignee"]["value"],
             out["consignee"]["source"], 0.85)

    # POL | POD inline
    m = re.search(r"\bPOL\s*[:.]\s*([^|\n]+?)\s*\|\s*POD\s*[:.]\s*([^\n|]+)", flat, re.I)
    if m:
        if out.get("port_of_loading", {}).get("value") == "MISSING":
            val = _clean_rest(m.group(1))
            if _v_port(val): setf("port_of_loading", val, m.group(0), 0.90)
        if out.get("port_of_discharge", {}).get("value") == "MISSING":
            val = _clean_rest(m.group(2))
            if _v_port(val): setf("port_of_discharge", val, m.group(0), 0.90)

    # ---- incoterms breakdown ----
    inc_rule, inc_place, inc_year = _split_incoterms(
        out.get("incoterms", {}).get("value") if out.get("incoterms") else None, text)
    if not inc_rule:
        m = re.search(r"\b(EXW|FCA|FAS|FOB|CFR|CIF|CPT|CIP|DAP|DPU|DDP)\s+"
                      r"([A-Za-z][A-Za-z ,.'\-]{2,40}?)"
                      r"(?=\s+Incoterms|\s+20\d{2}|\n|\||$)", flat, re.I)
        if m:
            inc_rule  = m.group(1).upper()
            inc_place = _clean_rest(m.group(2))
            setf("incoterms", f"{inc_rule} {inc_place}".strip(), m.group(0), 0.92)
    setf("incoterms_rule", inc_rule, "parsed", 0.95 if inc_rule else 0)
    setf("incoterms_named_place", inc_place, "parsed", 0.95 if inc_place else 0)
    setf("incoterms_year", inc_year, "parsed", 0.95 if inc_year else 0)

    # ---- insurance ----
    setf("insurance_clauses", _insurance_clauses(text), "pattern",
         0.95 if _insurance_clauses(text) else 0)
    setf("insurance_percentage", _insurance_pct(text), "pattern",
         0.95 if _insurance_pct(text) else 0)

    # ---- BL on-board date / originals count ----
    setf("on_board_date", _on_board_date(text), "pattern",
         0.95 if _on_board_date(text) else 0)
    setf("originals_count", _originals_count(text), "pattern",
         0.95 if _originals_count(text) else 0)

    # ---- PL geometry ----
    cr = _carton_ranges(text)
    if cr:
        out["carton_ranges"] = {"value": cr, "source": "C/NO pattern", "confidence": 0.92}
    else:
        out["carton_ranges"] = {"value": "MISSING", "source": "", "confidence": 0.0}
    dims = _dimensions(text)
    if dims:
        out["dimensions"] = {"value": dims, "source": "DIM pattern", "confidence": 0.92}
    else:
        out["dimensions"] = {"value": "MISSING", "source": "", "confidence": 0.0}

    # ---- invoice line items ----
    li = _line_items(lines)
    if li:
        out["line_items"] = {"value": li, "source": "table rows", "confidence": 0.90}
    else:
        out["line_items"] = {"value": "MISSING", "source": "", "confidence": 0.0}

    # ---- container type / VGM ----
    setf("container_type", _container_type(text), "pattern",
         0.95 if _container_type(text) else 0)
    setf("vgm_weight", _vgm_weight(text), "pattern",
         0.95 if _vgm_weight(text) else 0)

    # ---- marks & goods description (block) ----
    for k, lab in (
        ("marks_and_numbers", r"(?:shipping\s+)?marks?\s*(?:(?:&|and)\s*numbers?)?\s*[:\n|]"),
        ("goods_description", r"description\s+of\s+goods\s*[:\n|]"),
    ):
        if out.get(k, {}).get("value") == "MISSING":
            v, s = _block(text, lab)
            if v: setf(k, v, s, 0.85)

    # ---- arabic description ----
    if out.get("arabic_description", {}).get("value") == "MISSING":
        m = re.search(r"([\u0600-\u06FF][\u0600-\u06FF\s،.]{4,80})", text)
        if m: setf("arabic_description", m.group(1), m.group(0), 0.85)

    # ---- ensure all keys exist ----
    for k in list(LABELS.keys()) + [
        "arabic_description","incoterms","country_of_destination",
        "incoterms_rule","incoterms_named_place","incoterms_year",
        "insurance_clauses","insurance_percentage","on_board_date",
        "originals_count","carton_ranges","dimensions","line_items",
        "container_type","vgm_weight",
    ]:
        out.setdefault(k, {"value": "MISSING", "source": "", "confidence": 0.0})

    return out

def clean_value(field, raw):
    return _num(raw) if field in NUMERIC else (raw or "").strip()

PATTERNS = {k: v[0] for k, v in LABELS.items()}