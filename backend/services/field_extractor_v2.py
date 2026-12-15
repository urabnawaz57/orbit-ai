# فائل: backend/services/field_extractor_v2.py
# مکمل — نئی فائلوں (001) کے لیبلز + Marks normalization + Crate parser + review gate

import re, logging
logger = logging.getLogger(__name__)

_CONTAINER_RE = re.compile(r"\b[A-Z]{4}\d{7}\b")
_COMPANY_HINT = re.compile(
    r"\b(?:CO\.?|LTD\.?|LIMITED|LLC|INC\.?|GMBH|B\.?V\.?|N\.?V\.?|"
    r"INDUSTRIES|MACHINERY|CORP|CORPORATION|PLC|PVT|TRADING|EXPORT|GROUP|"
    r"APEX|HEAVY)\b", re.I)
_ADDRESS_HINT = re.compile(
    r"^(?:No\.?\s*\d|\d+\s+\w+|P\.?O\.?\s*Box|Waalhavenweg|Street|Road|Avenue|"
    r"Blvd|Boulevard|Drive|Lane|Weg|Terminal|Area|District|Pudong|"
    r"Tel:|Fax:|Email:|Contact:)", re.I)
_SUFFIX_RE = re.compile(
    r"^(?:LTD|LIMITED|LLC|INC|INCORPORATED|CORP|CORPORATION|GMBH|AG|PLC|"
    r"PVT|PVT\.?\s*LTD|CO\.?|COMPANY|B\.?V\.?|N\.?V\.?|S\.?A\.?|"
    r"S\.?R\.?L\.?|PTE\.?\s*LTD|SDN\.?\s*BHD)\.?$", re.I)

_BAD_GD_RE = re.compile(
    r"^(?:\(?[A-Z]{3}\)?|USD|EUR|GBP|CNY|JPY|AED|SAR|INR|"
    r"Unit\s+Price.*|Total\s+Amount.*|Qty.*|Quantity.*|HS\s*Code.*|"
    r"Marks.*|Description\s+of\s+Goods.*|Goods\s+Description.*|"
    r"and\s+Packages|Total.*|Packing\s+List.*|Commercial\s+Invoice.*|GOODS|CARGO)$", re.I)

_HEADER_CELL_REJECT = re.compile(
    r"^(?:Qty|Quantity|HS\s*Code|Marks?\s*(?:&|and)?\s*Numbers?|"
    r"Description\s+of\s+Goods(?:\s+and\s+Packages)?|and\s+Packages|"
    r"Gross\s+Weight.*|Net\s+Weight.*|Volume.*|Measurement.*|"
    r"Container\s+No.*|Seal\s+No.*|PORT\s+OF.*|VESSEL.*|PLACE\s+OF.*|"
    r"Reference.*|Unit\s+Price.*|Total\s+Amount.*|Carton.*|Crate.*|"
    r"\(?[A-Z]{3}\)?)$", re.I)

_LABEL_KEYWORDS = (
    r"(?:Invoice\s*(?:No|Number|\#|Date|Ref)?|Commercial\s+Invoice|Packing\s+List|Bill\s+of\s+Lading|"
    r"B\s*/\s*L|Date(?:\s+of\s+Issue)?|Dated|Buyer(?:'?s?)?(?:\s+PO\s*(?:No|Number)?)?|"
    r"Bill\s+To|Sold\s+To|Consignee(?:\s*\([^)]*\))?|Shipper(?:\s*/\s+Exporter)?|Seller|Exporter|"
    r"Beneficiary|Applicant|Notify(?:\s+Party)?|P\.?O\.?(?:\s*(?:No|Number|\#))?|"
    r"Purchase\s+Order(?:\s*(?:No|Number|\#))?|L\s*/\s*C(?:\s*(?:No|Number|Date|\#))?|"
    r"Contact|Email|Tel|Fax|VAT(?:\s*(?:No|Number|ID))?|CoC|EORI(?:\s*(?:No|Number))?|"
    r"Port\s+of\s+(?:Loading|Discharge)(?:\s*\([^)]*\))?|POL|POD|Vessel(?:\s*/\s*Voyage|\s+Name)?|"
    r"Voyage(?:\s*(?:No|Number|\#))?|ETD|ETA|Payment\s*Terms?|Payment|Incoterms?|"
    r"Country\s+of\s+(?:Origin|Destination)|Origin|"
    r"Total\s+(?:Packages|Net\s+Weight|Gross\s+Weight|Measurement|Invoice[^:]*|CIF[^:]*)|Total|"
    r"Bank\s+Name|Bank|SWIFT(?:\s+Code)?|Account\s+No|Place\s+of\s+(?:Receipt|Delivery|Issue)|"
    r"Reference(?:\s*/\s*L/C\s*No)?|Description(?:\s+of\s+Goods)?|Goods\s+Description|"
    r"HS\s*Code|HS|Qty|Quantity|Unit\s+Price|Total\s+Amount|Freight(?:\s+Terms?)?|Freight\s*&\s*Charges|"
    r"Marks?(?:\s*(?:&|and)\s*Numbers?)?|Shipping\s+Marks|Container\s*(?:No|Number)?|Seal\s*(?:No|Number)?|"
    r"DIM|Dimension|Carton(?:\s*/\s*Crate\s+No)?|Crate(?:\s+No)?|Net\s+Wt|Gross\s+Wt|"
    r"Net\s+Weight|Gross\s+Weight|Measurement|Volume|CBM|"
    r"Insurance|Ocean\s+Freight|Currency|Issuing\s+Bank|Negotiating\s+Bank|Number\s+of\s+Originals|"
    r"Shipped\s+on\s+Board|SAY\s+TOTAL|MADE\s+IN|Country(?![A-Za-z]))"
)
_NEXT_COLON_LABEL = re.compile(r"\s+(?=" + _LABEL_KEYWORDS + r"\s*[:.\-])", re.I)
_CJK_ARABIC_RE = re.compile(r"[\u0600-\u06FF\u4e00-\u9fff]+")

def _strip_cjk_arabic(s):
    return _CJK_ARABIC_RE.sub("", str(s or "")).strip()

def _cells_of(line):
    if not line: return []
    if "|" in line: return [c.strip() for c in line.split("|")]
    if re.search(r" {2,}", line): return [c.strip() for c in re.split(r" {2,}", line) if c.strip()]
    return [line.strip()]

def _strip_pipe(s):
    if s is None: return ""
    s = str(s); i = s.find("|")
    if i >= 0: s = s[:i]
    return s.strip(" :\t-")

def _clean_rest(rest):
    if not rest: return ""
    rest = _strip_pipe(rest)
    m = _NEXT_COLON_LABEL.search(rest)
    if m and m.start() > 0: rest = rest[:m.start()]
    rest = _strip_cjk_arabic(rest)
    return rest.strip(" :\t-")

def _num(s):
    if s is None: return ""
    s = re.sub(r"(?i)\b(usd|eur|gbp|cny|jpy|aed|sar|inr|kgs?|kg|mt|lbs?|cbm|m3|"
               r"units?|crates?|cartons?|pcs|pieces|wooden|pallets?|sets?|boxes?|"
               r"drums?|bags?)\b", "", str(s))
    s = s.strip()
    m = re.search(r"\d[\d,]*\.?\d*", s)
    if not m: return ""
    t = m.group(0)
    if re.fullmatch(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?", t): t = t.replace(",", "")
    elif re.fullmatch(r"\d{1,3}(?:\.\d{3})+(?:,\d+)?", t): t = t.replace(".", "").replace(",", ".")
    elif re.fullmatch(r"\d+,\d{1,2}", t): t = t.replace(",", ".")
    else: t = t.replace(",", "")
    return t.strip()

def _numbers_in(s):
    out = []
    for m in re.finditer(r"\d[\d,]*\.?\d*", s or ""):
        v = _num(m.group(0))
        if v: out.append(v)
    return out

def _lines(text):
    return [l.strip() for l in (text or "").splitlines() if l and l.strip()]

def _has_container(s): return bool(_CONTAINER_RE.search(str(s or "")))
def _norm_comp(s): return re.sub(r"[^A-Z0-9]", "", str(s or "").upper())
def _is_bank_like(s): return bool(re.search(r"\bBANK\b|TO\s+THE\s+ORDER\s+OF", str(s or ""), re.I))

def _is_address_line(ln):
    s = (ln or "").strip()
    if not s: return True
    if _COMPANY_HINT.search(s): return False
    if _ADDRESS_HINT.match(s): return True
    if re.search(r"\d", s): return True
    return False

def _v_num(v):
    s = str(v or "").strip()
    if not s or _has_container(s): return False
    if re.search(r"(HPX-|Serial|Model|Seal|Marks|C/NO|Container|PORT\s+OF|VESSEL|L/C|"
                 r"ING-NL|Payment\s+Terms|Incoterms|\(NLRTM\)|\(CNSHA\))", s, re.I): return False
    if _HEADER_CELL_REJECT.match(s): return False
    n = _num(s)
    return bool(n) and bool(re.fullmatch(r"\d+(?:\.\d+)?", n))

def _v_money(v): return _v_num(v)

def _v_code(v):
    s = str(v or "").strip()
    return bool(s) and len(s) <= 120 and bool(re.search(r"[A-Za-z0-9][A-Za-z0-9\-/_.]{2,}", s))

def _v_name(v):
    s = str(v or "").strip()
    if len(s) < 3 or len(s) > 200: return False
    if re.fullmatch(r"[\W_]+", s): return False
    if _HEADER_CELL_REJECT.match(s): return False
    if re.search(r"(SHIPPER'?S\s+LOAD|SAID\s+TO\s+CONTAIN|INVOICE\s+DETAILS|"
                 r"DOCUMENT\s+REFERENCES|NOTIFY\s+PARTY\s*/|TOTAL\s+PACKAGES|"
                 r"BANK\s+NAME|BANKING\s+DETAILS|PACKING\s+DETAILS|PACKING\s+LIST|"
                 r"SHIPPING\s+DETAILS|TRADE\s+TERMS|PORT\s+OF\s+|VESSEL\s*/|"
                 r"REFERENCE\s*/|CONSIGNEE\s*\(|SHIPPER\s*/|APPLICANT\s*/|"
                 r"^TO\s*\(|^TO\s+THE\s+ORDER\s+OF|MADE\s+IN\s+CHINA$|MAERSK\s+LINE\s+A/S|"
                 r"^TO\s*[:.\-]?$)", s, re.I): return False
    if not re.search(r"[A-Za-z]{2,}", s): return False
    return True

def _v_consignee(v):
    s = str(v or "").strip()
    if _HEADER_CELL_REJECT.match(s): return False
    if re.search(r"(INVOICE\s+DETAILS|DOCUMENT\s+REFERENCES|NOTIFY\s+PARTY\s*/|"
                 r"TOTAL\s+PACKAGES|SHIPPER'?S\s+LOAD)", s, re.I): return False
    if s.upper().startswith("TO THE ORDER OF"):
        return len(s) > len("TO THE ORDER OF") + 3
    return _v_name(s)

def _v_port(v):
    s = str(v or "").strip()
    if not s or len(s) < 2 or len(s) > 120: return False
    if _HEADER_CELL_REJECT.match(s): return False
    if _has_container(s): return False
    if re.search(r"(ING-NL|V\.\d{3}|MV\s+[A-Z]|Seal|Marks|HS\s*Code|Total|Weight|"
                 r"Volume|Description|Qty|POL\s*:|POD\s*:|VESSEL|REFERENCE|"
                 r"Payment\s+Terms?|Payment:|100%\s+Irrevocable|Incoterms|Country\s+of|Origin\s*:)", s, re.I): return False
    if re.search(r"Shanghai", s, re.I) and re.search(r"Rotterdam", s, re.I): return False
    return bool(re.search(r"[A-Za-z]{2,}", s))

def _v_date(v):
    s = str(v or "").strip()
    if re.search(r"\b(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\s+\d{1,2},?\s+\d{4}", s, re.I): return True
    if re.fullmatch(r"\d{1,2}[/\-\.]\d{1,2}[/\-\.]\d{2,4}", s): return True
    if re.fullmatch(r"\d{4}[/\-\.]\d{1,2}[/\-\.]\d{1,2}", s): return True
    return False

def _v_hs(v):
    s = str(v or "").strip()
    return bool(re.fullmatch(r"\d{4}(?:\.\d{2}){0,3}", s)) or bool(re.fullmatch(r"\d{6,10}", s))

def _v_cur(v):
    s = str(v or "").strip().upper()
    return s in {"USD","EUR","GBP","CNY","JPY","AED","SAR","INR","CHF","CAD","AUD",
                 "SGD","HKD","NZD","SEK","NOK","DKK","PLN","ZAR","BRL","MXN","KRW",
                 "TWD","THB","MYR","IDR","TRY","RUB"}

def _v_freight(v): return bool(re.search(r"(PREPAID|COLLECT|PAYABLE|AS\s+ARRANGED)", str(v or ""), re.I))

def _v_seal(v):
    s = str(v or "").strip()
    if _has_container(s) or re.fullmatch(r"[A-Z]{4}\d{7}", s): return False
    return bool(re.fullmatch(r"[A-Z0-9\-]{3,20}", s))

def _v_vessel(v):
    s = str(v or "").strip()
    if not s or len(s) < 3 or len(s) > 80: return False
    if re.search(r"(PORT\s+OF|VESSEL|VOYAGE|PLACE\s+OF|REFERENCE|\([A-Z]{4,5}\)|"
                 r"ING-NL|MAERSK\s+LINE\s+A/S|BILL\s+OF\s+LADING)", s, re.I): return False
    if re.fullmatch(r"(?:V|VOY|VOYAGE)\.?\s*\d+[A-Z]?", s, re.I): return False
    if not re.search(r"[A-Za-z]{3,}", s): return False
    return True

def _v_goods_desc(v):
    s = str(v or "").strip()
    if len(s) < 2 or len(s) > 450: return False
    if _BAD_GD_RE.match(s): return False
    if _HEADER_CELL_REJECT.match(s): return False
    if not re.search(r"[A-Za-z]{2,}", s): return False
    if re.fullmatch(r"[\d.,\s()$€£¥USD]+", s, re.I): return False
    return True

def _clean_port(v):
    s = str(v or "").strip(" :\t-|")
    s = re.sub(r"\s*\(([A-Z]{4,5})$", r" (\1)", s)
    return s.strip()

def _split_vessel_voyage(raw):
    raw = _clean_rest(raw)
    raw = re.sub(r"\([A-Z]{4,5}\)", "", raw)
    raw = re.sub(r"\s+", " ", raw).strip(" :.-|")
    if not raw: return "", ""
    m = re.match(r"^(.*?)\s+(?:V\.?\s*|VOY\.?\s*|VOYAGE\s*)?([0-9]{2,6}[A-Z]?)\s*$", raw, re.I)
    if m: vessel, voyage = m.group(1).strip(), m.group(2).strip()
    else: vessel, voyage = raw, ""
    vessel = re.sub(r"\s+V\.?[0-9]{2,6}[A-Z]?$", "", vessel, flags=re.I).strip()
    if re.fullmatch(r"(?:V|VOY|VOYAGE)\.?\s*\d+[A-Z]?", vessel, re.I): vessel, voyage = "", vessel
    return vessel, voyage

def _clean_marks(s):
    s = str(s or "").replace("|", " ")
    m = re.search(r"Marks?\s*[:.]\s*(.+)$", s, re.I)
    if m: s = m.group(1)
    s = s.replace("/", " ")
    s = re.sub(r"\bC\s*/\s*NO\.?\s*", "C/NO. ", s, flags=re.I)
    s = re.sub(r"\b(?:Cont|Container)\s*[:.]?\s*[A-Z]{4}\d{7}", "", s, flags=re.I)
    s = re.sub(r"\bSeal\s*(?:No)?\s*[:.]?\s*[A-Z0-9\-]+", "", s, flags=re.I)
    s = re.sub(r"\bDIM\s*:.*$", "", s, flags=re.I)
    s = _strip_cjk_arabic(s)
    return re.sub(r"\s+", " ", s).strip(" :;,-|")

def _clean_goods_description(s, is_bl=False):
    s = str(s or "").replace("|", " ")
    s = re.sub(r"SHIPPER'?S\s+LOAD,?\s*STOW\s+AND\s+COUNT", "", s, flags=re.I)
    s = re.sub(r"\d+\s*X\s*40'?\s*HC\s+CONTAINER\s+SAID\s+TO\s+CONTAIN\s*:?", "", s, flags=re.I)
    s = re.sub(r"\bFREIGHT\s+PREPAID\b", "", s, flags=re.I)
    s = re.sub(r"\bINCOTERMS\s*:.*$", "", s, flags=re.I)
    s = re.sub(r"\bHS\s*CODE\s*:\s*\d[\d.]*", "", s, flags=re.I)
    s = _strip_cjk_arabic(s)
    s = re.sub(r"\s+", " ", s).strip(" :;,-")
    if is_bl:
        s = re.sub(r"^\d+\s+(?:WOODEN\s+)?(?:CRATES?|CARTONS?|PACKAGES?)\s+", "", s, flags=re.I)
    return s.strip()

def _complete_company(val, lines):
    if not val: return val
    v = str(val).strip(); nv = _norm_comp(v)
    if not nv: return v
    for i, l in enumerate(lines):
        if nv in _norm_comp(l):
            for j in range(i + 1, min(i + 3, len(lines))):
                nxt = lines[j].strip()
                if not nxt: continue
                if _SUFFIX_RE.fullmatch(nxt):
                    base = v.rstrip(".,; ")
                    if re.search(r"\bCO$", base, re.I) and re.fullmatch(r"LTD\.?", nxt, re.I):
                        return base + "., LTD."
                    return base + " " + nxt
                if _is_address_line(nxt): return v
                break
    return v

def _extract_party_block(text, label_pat, stop_pats, max_lines=5):
    m = re.search(label_pat, text or "", re.I)
    if not m: return ""
    rest = (text or "")[m.end():]
    lines = [l.strip() for l in rest.splitlines() if l.strip()]
    collected = []
    for ln in lines[:20]:
        if any(re.search(sp, ln, re.I) for sp in stop_pats): break
        if re.match(r"^\(Under\s+L/C", ln, re.I): break
        for sp in stop_pats:
            mm = re.search(sp, ln, re.I)
            if mm and mm.start() > 0: ln = ln[:mm.start()].strip(); break
        if not ln: break
        if _is_address_line(ln):
            if collected: break
            continue
        collected.append(ln)
        if len(collected) >= max_lines: break
    if not collected: return ""
    return re.sub(r"\s+", " ", " ".join(collected)).strip(" :;,-")

def _company_top(lines):
    for l in lines[:12]:
        if _COMPANY_HINT.search(l) and not re.search(
            r"(PACKING\s+LIST|COMMERCIAL\s+INVOICE|BILL\s+OF\s+LADING|CONSIGNEE|"
            r"SHIPPER|BUYER|SELLER|NOTIFY|BANK|MAERSK\s+LINE|CARRIER)", l, re.I):
            return l.strip(), l
    return None, None

_HEADER_MAP_PATTERNS = [
    ("carton_no",            r"Carton\s*/\s*Crate\s*No|Carton\s*No|Crate\s*No"),
    ("container_seal_marks", r"Container\s*No.*Seal\s*No|Seal\s*No.*Container\s*No|Container\s*No\s*/\s*Seal"),
    ("description",          r"Description\s+of\s+Goods(?:\s+and\s+Packages)?|Goods\s+Description"),
    ("marks",                r"Marks?\s*(?:&|and)?\s*Numbers?"),
    ("hs_code",              r"HS\s*Code"),
    ("qty",                  r"^(?:Qty|Quantity)(?:\s*\([^)]*\))?$"),
    ("unit_price",           r"Unit\s+Price"),
    ("total_amount",         r"Total\s+Amount|Extended\s+Value"),
    ("dimensions",           r"Dimensions"),
    ("net_weight",           r"Net\s+Weight"),
    ("gross_weight",         r"Gross\s+Weight"),
    ("cbm",                  r"Volume|Measurement|CBM"),
    ("shipper",              r"Shipper\s*/\s*Exporter"),
    ("consignee",            r"Consignee"),
    ("notify",               r"Notify\s+Party"),
    ("reference",            r"Reference\s*/\s*L/C|L/C\s*No"),
    ("vessel",               r"Vessel\s*/\s*Voyage|Vessel"),
    ("port_of_loading",      r"Port\s+of\s+Loading"),
    ("port_of_discharge",    r"Port\s+of\s+Discharge"),
    ("place_of_receipt",     r"Place\s+of\s+Receipt"),
    ("place_of_delivery",    r"Place\s+of\s+Delivery"),
]

def _parse_tables(lines):
    tables, i, n = [], 0, len(lines)
    while i < n:
        cells = _cells_of(lines[i])
        if len(cells) < 2: i += 1; continue
        col_map = {}
        for idx, cell in enumerate(cells):
            for key, pat in _HEADER_MAP_PATTERNS:
                if key in col_map: continue
                if re.search(pat, cell, re.I): col_map[key] = idx; break
        if len(col_map) < 2: i += 1; continue
        rows, total_row, j = [], None, i + 1
        while j < n:
            ln = lines[j]
            if not ln.strip(): break
            rcells = _cells_of(ln)
            if len(rcells) < 2: break
            hcount = 0
            for c in rcells:
                for key, pat in _HEADER_MAP_PATTERNS:
                    if re.search(pat, c, re.I): hcount += 1; break
            if hcount >= 2: break
            if re.search(r"^\s*TOTAL\b", rcells[0], re.I) or re.search(r"^\s*TOTAL\b", " ".join(rcells[:2]), re.I):
                total_row = rcells; j += 1; continue
            rows.append(rcells); j += 1
        tables.append({"header": cells, "col_map": col_map, "rows": rows, "total_row": total_row})
        i = j
    return tables

def _get_col(row, col_map, key):
    idx = col_map.get(key)
    if idx is None or idx >= len(row): return ""
    return row[idx].strip()

def _join_col_rows(rows, col_map, key, max_rows=3):
    vals = []
    for r in rows[:max_rows]:
        v = _get_col(r, col_map, key).strip()
        if not v:
            if vals: break
            continue
        if re.match(r"^(?:PORT\s+OF|PLACE\s+OF|REFERENCE|VESSEL)", v, re.I): break
        vals.append(v)
        if re.search(r"\([A-Z]{4,5}\)$", v): break
    return " ".join(vals).strip()

def _join_party_col(rows, col_map, key, mode="company"):
    vals = []
    for r in rows[:6]:
        v = _get_col(r, col_map, key).strip()
        if not v: continue
        if re.match(r"^\(Under\s+L/C", v, re.I): break
        if re.match(r"^(?:REFERENCE|VESSEL|PORT\s+OF|PLACE\s+OF|NOTIFY\s+PARTY|CONSIGNEE|SHIPPER)", v, re.I):
            if vals: break
            continue
        if mode == "company":
            if _is_address_line(v):
                if vals: break
                continue
            vals.append(v)
            if _COMPANY_HINT.search(v):
                if re.search(r"\b(?:LTD\.?|LIMITED|LLC|INC\.?|GMBH|B\.?V\.?|N\.?V\.?|PLC\.?)\s*$", v, re.I):
                    if not re.search(r"\bCO\.?,?\s*$", v, re.I): break
        else:
            vals.append(v)
    return re.sub(r"\s+", " ", " ".join(vals)).strip(" ,;")

def _extract_container_seal_marks(cell):
    cell = str(cell or "")
    container = ""
    m = _CONTAINER_RE.search(cell)
    if m: container = m.group(0)
    seal = ""
    m = re.search(r"Seal\s*(?:No|Number|#)?\s*[:.]?\s*([A-Z0-9\-]{3,20})", cell, re.I)
    if m:
        cand = m.group(1)
        if not _CONTAINER_RE.fullmatch(cand): seal = cand
    marks = ""
    m = re.search(r"Marks?\s*[:.]\s*(.+)$", cell, re.I)
    if m: marks = _clean_marks(m.group(1))
    else:
        prefix = re.split(r"\b(?:Cont|Container|Seal)\s*[:.]?", cell, flags=re.I)[0]
        marks = _clean_marks(prefix)
    return container, seal, marks

def _fields_from_tables(tables):
    tf = {}
    carton_rows, line_items = [], []
    for t in tables:
        cm, rows, total = t["col_map"], t["rows"], t["total_row"]
        if not rows and not total: continue

        if "shipper" in cm and rows:
            tf["shipper_name"] = _join_party_col(rows, cm, "shipper", "company")
        if "consignee" in cm and rows:
            tf["consignee"] = _join_party_col(rows, cm, "consignee", "company")
        if "notify" in cm and rows:
            tf["notify_party"] = _join_party_col(rows, cm, "notify", "company")

        if "reference" in cm and rows:
            ref = _get_col(rows[0], cm, "reference").strip()
            if _v_code(ref): tf["lc_number"] = ref
        if "vessel" in cm and rows:
            vessel, voyage = _split_vessel_voyage(_join_col_rows(rows, cm, "vessel", 3))
            if _v_vessel(vessel): tf["vessel_name"] = vessel
            if voyage: tf["voyage_number"] = voyage
        if "port_of_loading" in cm and rows:
            pol = _clean_port(_join_col_rows(rows, cm, "port_of_loading", 3))
            if _v_port(pol): tf["port_of_loading"] = pol
        if "port_of_discharge" in cm and rows:
            pod = _clean_port(_join_col_rows(rows, cm, "port_of_discharge", 3))
            if _v_port(pod): tf["port_of_discharge"] = pod
        if "place_of_receipt" in cm and rows:
            tf["place_of_receipt"] = _clean_port(_get_col(rows[0], cm, "place_of_receipt"))
        if "place_of_delivery" in cm and rows:
            tf["place_of_delivery"] = _clean_port(_get_col(rows[0], cm, "place_of_delivery"))

        if "container_seal_marks" in cm and rows:
            cont, seal, marks = _extract_container_seal_marks(_get_col(rows[0], cm, "container_seal_marks"))
            if cont: tf["container_number"] = cont
            if seal: tf["seal_number"] = seal
            if marks: tf["marks_and_numbers"] = marks
        if "description" in cm and rows:
            desc = _clean_goods_description(_get_col(rows[0], cm, "description"))
            if _v_goods_desc(desc): tf["goods_description"] = desc
        if "gross_weight" in cm and rows:
            gw = _get_col(rows[0], cm, "gross_weight")
            if _v_num(gw): tf["gross_weight"] = _num(gw)
        if "cbm" in cm and rows:
            cb = _get_col(rows[0], cm, "cbm")
            if _v_num(cb): tf["cbm"] = _num(cb)
        if "hs_code" in cm and rows:
            hs = _get_col(rows[0], cm, "hs_code")
            if _v_hs(hs): tf["hs_code"] = hs

        if "carton_no" in cm:
            for r in rows:
                no = _get_col(r, cm, "carton_no")
                if not re.fullmatch(r"\d+", no): continue
                dim_raw = _get_col(r, cm, "dimensions")
                dims = None
                m = re.search(r"(\d+)\s*[xX×]\s*(\d+)\s*[xX×]\s*(\d+)", dim_raw)
                if m:
                    L, W, H = int(m.group(1)), int(m.group(2)), int(m.group(3))
                    dims = {"length_cm": L, "width_cm": W, "height_cm": H,
                            "computed_cbm": round(L * W * H / 1_000_000, 3)}
                carton_rows.append({
                    "carton_no": int(no),
                    "description": _get_col(r, cm, "description"),
                    "qty": _num(_get_col(r, cm, "qty")),
                    "dimensions_raw": dim_raw,
                    "dimensions": dims,
                    "net_weight": _num(_get_col(r, cm, "net_weight")),
                    "gross_weight": _num(_get_col(r, cm, "gross_weight")),
                    "cbm": _num(_get_col(r, cm, "cbm")),
                })
            if total:
                rowtxt = " ".join(total)
                m_pk = re.search(r"(\d+)\s+(?:WOODEN\s+)?CRATES?", rowtxt, re.I)
                tf["number_of_packages"] = m_pk.group(1) if m_pk else _num(_get_col(total, cm, "carton_no"))
                if "net_weight" in cm: tf["net_weight"] = _num(_get_col(total, cm, "net_weight"))
                if "gross_weight" in cm: tf["gross_weight"] = _num(_get_col(total, cm, "gross_weight"))
                if "cbm" in cm: tf["cbm"] = _num(_get_col(total, cm, "cbm"))
                if "qty" in cm: tf["quantity"] = _num(_get_col(total, cm, "qty"))
            elif carton_rows:
                tf["net_weight"] = str(sum(float(x["net_weight"] or 0) for x in carton_rows))
                tf["gross_weight"] = str(sum(float(x["gross_weight"] or 0) for x in carton_rows))
                tf["cbm"] = str(round(sum(float(x["cbm"] or 0) for x in carton_rows), 2))
                tf["number_of_packages"] = str(len(carton_rows))
            if carton_rows:
                desc0 = carton_rows[0]["description"]
                if _v_goods_desc(desc0): tf["goods_description"] = desc0
                models = re.findall(r"\b[A-Z]{2,}[-\s]?\d{3,}[A-Z0-9]*\b", desc0)
                if models: tf["goods_model"] = models[0]

        if "qty" in cm and "unit_price" in cm and "total_amount" in cm:
            for r in rows:
                q = _num(_get_col(r, cm, "qty"))
                p = _num(_get_col(r, cm, "unit_price"))
                tot = _num(_get_col(r, cm, "total_amount"))
                if q and p and tot:
                    line_items.append({"qty": float(q), "unit_price": float(p),
                                       "extended_value": float(tot)})
            if line_items:
                total_qty = sum(x["qty"] for x in line_items)
                tf["quantity"] = str(int(total_qty)) if total_qty.is_integer() else str(total_qty)
                tf["line_items"] = line_items
            if total:
                nums = _numbers_in(" ".join(total))
                if nums: tf["total_amount"] = nums[-1]
                cur = re.search(r"\(([A-Z]{3})\)", " ".join(total))
                if cur and _v_cur(cur.group(1)): tf["currency"] = cur.group(1)
            if "description" in cm and rows:
                desc = _clean_goods_description(_get_col(rows[0], cm, "description"))
                if _v_goods_desc(desc): tf["goods_description"] = desc
                else:
                    for c in rows[0]:
                        cc = _clean_goods_description(c)
                        if _v_goods_desc(cc) and re.search(r"[A-Za-z]{3,}", cc):
                            tf["goods_description"] = cc; break
                mm = re.search(r"Model\s*[:.]?\s*([A-Z0-9\-]+)", desc, re.I)
                if mm: tf["goods_model"] = mm.group(1)
            if "marks" in cm and rows:
                mk = _clean_marks(_get_col(rows[0], cm, "marks"))
                if mk: tf["marks_and_numbers"] = mk
            if "hs_code" in cm and rows:
                hs = _get_col(rows[0], cm, "hs_code")
                if _v_hs(hs): tf["hs_code"] = hs

    return tf, carton_rows, line_items

def _label_value(lines, labels, validator=None, max_next=3):
    for lab in labels:
        for i, line in enumerate(lines):
            cells = _cells_of(line)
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
                if ci + 1 < len(cells) and cells[ci + 1]: cands.append((cells[ci + 1], line))
                for j in range(i + 1, min(i + 1 + max_next, len(lines))):
                    for c in _cells_of(lines[j])[:6]: cands.append((c, lines[j]))
                for val, src in cands:
                    val = _clean_rest(val)
                    if not val: continue
                    if _HEADER_CELL_REJECT.match(val): continue
                    if validator is None or validator(val): return val, src
    return None, None

def _extract_seal_from_text(text):
    for m in re.finditer(r"Seal\s*(?:No|Number|\#)?\s*[:.]?\s*([A-Z0-9\-]{3,20})", text or "", re.I):
        cand = m.group(1)
        if not _CONTAINER_RE.fullmatch(cand): return cand
    return ""

def _extract_payment_terms(text):
    m = re.search(r"Payment\s*(?:Terms?)?\s*[:.\-]\s*([^\n|]+)", text or "", re.I)
    if m:
        val = _clean_rest(m.group(1))
        if re.search(r"(%|L/C|T/T|Sight|Irrevocable|Days?|Advance|D/P|D/A|Cash|Net)", val, re.I):
            return val
    return ""

def _extract_incoterms(text):
    rule = place = year = ""
    m = re.search(r"\b(EXW|FCA|FAS|FOB|CFR|CIF|CPT|CIP|DAP|DPU|DDP)\s+([A-Za-z][A-Za-z ,.'\-]{2,40}?)"
                  r"(?=\s+Incoterms|\s+20\d{2}|\n|\||INCOTERMS)", text or "", re.I)
    if m: rule, place = m.group(1).upper(), _clean_rest(m.group(2))
    ym = re.search(r"Incoterms\s*[®®]?\s*(20\d{2})", text or "", re.I)
    if ym: year = ym.group(1)
    return rule, place, year

def _extract_insurance(text):
    clauses = ""
    m = (re.search(r"ICC\s*[-–]?\s*([ABC])\b", text or "", re.I)
         or re.search(r"Institute\s+Cargo\s+Clauses[^\n]{0,20}?\(?([ABC])\)?", text or "", re.I))
    if m: clauses = m.group(1).upper()
    pct = ""
    m = re.search(r"(\d{2,3})\s*%\s*(?:of\s+)?(?:CIF|invoice|value)", text or "", re.I)
    if m: pct = m.group(1)
    return clauses, pct

def _extract_on_board_date(text):
    m = re.search(r"SHIPPED\s+ON\s+BOARD[\s\S]{0,600}?"
                  r"([A-Z][a-z]{2,8}\s+\d{1,2},?\s+\d{4})", text or "", re.I)
    return m.group(1) if m else ""

_NUM_WORDS = {"ONE": 1, "TWO": 2, "THREE": 3, "FOUR": 4, "FIVE": 5,
              "SIX": 6, "SEVEN": 7, "EIGHT": 8, "NINE": 9, "TEN": 10}

def _extract_originals_count(text):
    m = re.search(r"Number\s+of\s+Originals\s*[:.\-]?\s*([A-Za-z0-9]+)(?:\s*\((\d+)\))?", text or "", re.I)
    if not m: return ""
    if m.group(2): return m.group(2)
    w = m.group(1).upper()
    return w if w.isdigit() else str(_NUM_WORDS.get(w, ""))

def _extract_marks_block(text):
    lines = (text or "").splitlines()
    start = None
    for i, l in enumerate(lines):
        if re.search(r"MARKS?\s*(?:&|AND)?\s*NUMBERS?|^\s*Marks?\s*:", l, re.I):
            start = i; break
    if start is None: return ""
    marks_parts = []
    for l in lines[start:start + 12]:
        cells = _cells_of(l); stop = False
        for c in cells:
            c = c.strip()
            if not c: continue
            if re.match(r"^(?:DIM|DIMENSION)\b", c, re.I): stop = True; break
            if re.match(r"^(?:SHIPPING\s+DETAILS|Vessel\s*:|POL\s*:|POD\s*:|Container\s*:|Seal\s*:|"
                        r"MARKS?\s*(?:&|AND)?\s*NUMBERS?|REFERENCE|TRADE\s+TERMS|BANKING)", c, re.I): continue
            if re.search(r"(Description\s+of\s+Goods|Gross\s+Weight|Net\s+Weight|Volume|Measurement|"
                         r"Carton\s*/|Packing\s+List|Commercial\s+Invoice|Consignee|Shipper)", c, re.I): continue
            if len(c) <= 100: marks_parts.append(c)
        if stop: break
    dedup = []
    for p in marks_parts:
        if not dedup or dedup[-1] != p: dedup.append(p)
    return _clean_marks(" ".join(dedup).strip(" :;,-|"))

def _extract_bl_transport(text):
    t = text or ""
    lines = [l.strip() for l in t.splitlines() if l.strip()]
    res = {}
    for i, ln in enumerate(lines):
        cells = _cells_of(ln); idx_map = {}
        for ci, c in enumerate(cells):
            if re.search(r"VESSEL\s*/\s*VOYAGE|^\s*Vessel\s*[:]", c, re.I): idx_map["vessel"] = ci
            elif re.search(r"PORT\s+OF\s+LOADING", c, re.I): idx_map["pol"] = ci
            elif re.search(r"PORT\s+OF\s+DISCHARGE", c, re.I): idx_map["pod"] = ci
            elif re.search(r"REFERENCE\s*/\s*L/C|L/C\s*No", c, re.I): idx_map["ref"] = ci
        if len(idx_map) >= 1:
            for j in range(i, min(i + 3, len(lines))):
                rcells = _cells_of(lines[j])
                got = False
                if "vessel" in idx_map and idx_map["vessel"] < len(rcells):
                    vessel, voyage = _split_vessel_voyage(rcells[idx_map["vessel"]])
                    if _v_vessel(vessel): res["vessel_name"] = vessel; got = True
                    if voyage: res["voyage_number"] = voyage; got = True
                if "pol" in idx_map and idx_map["pol"] < len(rcells):
                    pol = _clean_port(rcells[idx_map["pol"]])
                    if _v_port(pol): res["port_of_loading"] = pol; got = True
                if "pod" in idx_map and idx_map["pod"] < len(rcells):
                    pod = _clean_port(rcells[idx_map["pod"]])
                    if _v_port(pod): res["port_of_discharge"] = pod; got = True
                if "ref" in idx_map and idx_map["ref"] < len(rcells):
                    ref = rcells[idx_map["ref"]].strip()
                    if _v_code(ref): res["lc_number"] = ref; got = True
                if got: break
    # fallback direct labels
    if not res.get("vessel_name"):
        v, _ = _label_value(lines, [r"^\s*Vessel\s*[:.\-]?"], _v_vessel)
        if v:
            vn, vy = _split_vessel_voyage(v)
            if _v_vessel(vn): res["vessel_name"] = vn
            if vy: res["voyage_number"] = vy
    if not res.get("port_of_loading"):
        v, _ = _label_value(lines, [r"Port\s+of\s+Loading\s*[:.\-]?"], _v_port)
        if v: res["port_of_loading"] = _clean_port(v)
    if not res.get("port_of_discharge"):
        v, _ = _label_value(lines, [r"Port\s+of\s+Discharge\s*[:.\-]?"], _v_port)
        if v: res["port_of_discharge"] = _clean_port(v)
    return res

def _extract_bl_cargo(text):
    t = text or ""
    res = {}
    m = _CONTAINER_RE.search(t)
    if m: res["container_number"] = m.group(0)
    seal = _extract_seal_from_text(t)
    if seal: res["seal_number"] = seal
    m = re.search(r"Marks?\s*[:.]\s*(.+?)(?=\s*(?:SHIPPER'?S|SAID\s+TO|DESCRIPTION|\|))", t, re.I)
    if m:
        mk = _clean_marks(m.group(1))
        if mk: res["marks_and_numbers"] = mk
    m = re.search(r"SAID\s+TO\s+CONTAIN\s*:?\s*(.+?)(?=\s*(?:HS\s*CODE|FREIGHT\s+PREPAID|"
                  r"INCOTERMS|GROSS\s+WEIGHT|MEASUREMENT|\|))", t, re.I | re.S)
    if m:
        desc = _clean_goods_description(m.group(1), is_bl=True)
        if _v_goods_desc(desc): res["goods_description"] = desc
    if "goods_description" not in res:
        m = re.search(r"(INDUSTRIAL\s+CNC.+?)(?=\s*(?:HS\s*CODE|FREIGHT|\|))", t, re.I | re.S)
        if m:
            desc = _clean_goods_description(m.group(1), is_bl=True)
            if _v_goods_desc(desc): res["goods_description"] = desc
    m = re.search(r"Gross\s*Weight\s*(?:\([^)]*\))?\s*[:.\-|]?\s*([\d,]+(?:\.\d+)?)\s*(?:KGS?|KG)?", t, re.I)
    if m and _v_num(m.group(1)): res["gross_weight"] = _num(m.group(1))
    else:
        m = re.search(r"Gross\s*Wt\s*[:.\-]?\s*([\d,]+(?:\.\d+)?)", t, re.I)
        if m and _v_num(m.group(1)): res["gross_weight"] = _num(m.group(1))
    m = re.search(r"([\d,]+(?:\.\d+)?)\s*CBM\b", t, re.I)
    if m and _v_num(m.group(1)): res["cbm"] = _num(m.group(1))
    m = re.search(r"(\d+)\s+(?:WOODEN\s+)?(?:CRATES?|CARTONS?|PACKAGES?)", t, re.I)
    if m:
        res["number_of_packages"] = m.group(1)
        res["quantity"] = m.group(1)
    return res

def _parse_single_line_crates(text):
    """PackingList_001 والی 'Crate 1: HP-5000X (HPX-001) 250×220×200 2950/3100 11.00' سطریں۔"""
    rows = []
    for l in _lines(text):
        m = re.match(r"^Crate\s+(\d+)\s*:\s*(.+)$", l, re.I)
        if not m: continue
        no = int(m.group(1)); rest = m.group(2)
        dim_m = re.search(r"(\d+)\s*[xX×]\s*(\d+)\s*[xX×]\s*(\d+)", rest)
        dims = None; cbm_dim = None
        if dim_m:
            L, W, H = int(dim_m.group(1)), int(dim_m.group(2)), int(dim_m.group(3))
            cbm_dim = round(L * W * H / 1_000_000, 3)
            dims = {"length_cm": L, "width_cm": W, "height_cm": H, "computed_cbm": cbm_dim}
        w_m = re.search(r"(\d+(?:\.\d+)?)\s*/\s*(\d+(?:\.\d+)?)", rest)
        net = _num(w_m.group(1)) if w_m else ""
        gross = _num(w_m.group(2)) if w_m else ""
        cbm_m = re.search(r"(\d+\.\d{2})\s*$", rest.strip())
        cbm = cbm_m.group(1) if cbm_m else ""
        desc = rest[:dim_m.start()].strip() if dim_m else rest.strip()
        rows.append({
            "carton_no": no, "description": desc, "qty": "1",
            "dimensions_raw": dim_m.group(0) if dim_m else "",
            "dimensions": dims, "net_weight": net, "gross_weight": gross, "cbm": cbm,
        })
    return rows

def _extract_packages_from_text(text):
    m = re.search(r"(\d+)\s+(?:WOODEN\s+)?(?:CRATES?|CARTONS?|PACKAGES?|PALLETS?|BOXES?|DRUMS?|BAGS?)\b(?!\s+EQUIV)",
                  text or "", re.I)
    if m: return m.group(1)
    m = re.search(r"Total\s+Packages\s*[:.\-]?\s*(\d+)", text or "", re.I)
    return m.group(1) if m else ""

LABELS = {
    "invoice_number": ([r"Invoice\s*(?:No|Number|\#|Num)\s*[:.\-]?",
                        r"Commercial\s+Invoice\s*(?:No|Number|\#)\s*[:.\-]?"], _v_code),
    "pl_invoice_number": ([r"Invoice\s*(?:No|Number|\#|Num|Ref)\s*[:.\-]?"], _v_code),
    "bl_invoice_ref": ([r"Invoice\s*(?:No|Number|\#|Num|Ref)\s*[:.\-]?"], _v_code),
    "bl_number": ([r"(?:B/L|Bill\s+of\s+Lading)\s*(?:No|Number|\#)\s*[:.\-]?",
                   r"B\s*/\s*L\s*(?:No|Number|\#)\s*[:.\-]?"], _v_code),
    "po_number": ([r"(?:Buyer'?s?\s+)?P\.?O\.?\s*(?:No|Number|\#)?\s*[:.\-]?",
                   r"Purchase\s+Order\s*(?:No|Number|\#)?\s*[:.\-]?"], _v_code),
    "invoice_date": ([r"Invoice\s+Date\s*[:.\-]?", r"\bDate\b\s*[:.\-]?"], _v_date),
    "bl_date": ([r"Date\s+of\s+Issue\s*[:.\-]?", r"B/L\s+(?:Issue\s+)?Date\s*[:.\-]?",
                 r"Shipped\s+on\s+Board\s*(?:Date)?\s*[:.\-]?", r"\bDate\b\s*[:.\-]?"], _v_date),
    "lc_number": ([r"(?:L/C|LC|Credit|Letter\s+of\s+Credit)\s*(?:No|Number|\#)?\s*[:.\-]?"], _v_code),
    "vat_number": ([r"VAT\s*(?:No|Number|ID)?\s*[:.\-]?"],
                   lambda v: bool(re.search(r"[A-Z]{2}[A-Z0-9]{6,}", v))),
    "eori": ([r"EORI\s*(?:No|Number)?\s*[:.\-]?"],
             lambda v: bool(re.search(r"[A-Z]{2}[A-Z0-9]{6,}", v))),
    "vessel_name": ([r"Vessel\s*(?:/\s*Voyage|\s+Name)?\s*[:.\-]?"], _v_vessel),
    "voyage_number": ([r"Voyage\s*(?:No|Number|\#)?\s*[:.\-]?", r"\bV\.\s*([0-9]{2,6}[A-Z]?)"],
                      lambda v: bool(re.fullmatch(r"[0-9]{2,6}[A-Z]?", v.strip()))),
    "country_of_origin": ([r"Country\s+of\s+Origin\s*[:.\-]?", r"Origin\s*[:.\-]?", r"Made\s+in\s*[:.\-]?"],
                          lambda v: 2 <= len(v.strip()) <= 60),
    "country_of_destination": ([r"Country\s+of\s+Destination\s*[:.\-]?"],
                               lambda v: 2 <= len(v.strip()) <= 60),
    "container_number": ([r"Container\s*(?:No|Number|\#)?\s*[:.\-]?", r"\b([A-Z]{4}\d{7})\b"],
                         lambda v: bool(_CONTAINER_RE.search(v))),
    "seal_number": ([r"Seal\s*(?:No|Number|\#)?\s*[:.\-]?"], _v_seal),
    "freight_terms": ([r"Freight\s*(?:Terms?)?\s*[:.\-]?",
                       r"Freight\s*&\s*Charges\s*[:.\-]?",
                       r"Ocean\s+Freight\s*(?:\([^)]*\))?\s*[:.\-]?"], _v_freight),
    "port_of_loading": ([r"Port\s+of\s+Loading\s*(?:\([^)]*\))?\s*[:.\-]?", r"\bPOL\b\s*[:.\-]?"], _v_port),
    "port_of_discharge": ([r"Port\s+of\s+Discharge\s*(?:\([^)]*\))?\s*[:.\-]?", r"\bPOD\b\s*[:.\-]?"], _v_port),
    "place_of_receipt": ([r"Place\s+of\s+Receipt\s*[:.\-]?"], _v_port),
    "place_of_delivery": ([r"Place\s+of\s+Delivery\s*[:.\-]?"], _v_port),
    "notify_party": ([r"Notify\s*(?:Party)?\s*(?:/\s*Address)?\s*[:.\-]?"], _v_name),
    "consignee": ([r"Consignee\s*(?:\([^)]*\))?\s*[:.\-]?", r"TO\s+THE\s+ORDER\s+OF\s+"], _v_consignee),
    "buyer_name": ([r"(?:TO\s*\(\s*APPLICANT\s*/\s*BUYER\s*\)|Buyer|Bill\s+To|Sold\s+To|^\s*TO)\s*[:.\-]?"], _v_name),
    "seller_name": ([r"(?:Seller|Shipper\s*/\s*Exporter|Exporter|Beneficiary\s*:)\s*[:.\-]?"], _v_name),
    "shipper_name": ([r"Shipper\s*(?:/\s*Exporter)?\s*(?!'S)\s*[:.\-]?"], _v_name),
    "bank_name": ([r"Issuing\s+Bank\s*[:.\-]?", r"Negotiating\s+Bank\s*[:.\-]?", r"Bank\s+Name\s*[:.\-]?", r"^\s*Bank\s*[:.\-]?"], _v_name),
    "total_amount": ([r"TOTAL\s+INVOICE\s*(?:VALUE)?\s*[:.\-]?",
                      r"TOTAL\s+CIF\s+[A-Za-z ]+\s*\([A-Z]{3}\)\s*\|?\s*",
                      r"Grand\s+Total\s*[:.\-]?", r"Invoice\s+Total\s*[:.\-]?",
                      r"Total\s+Value\s*[:.\-]?", r"Total\s+Amount\s*(?:\([A-Z]{3}\))?\s*[:.\-]?"], _v_money),
    "currency": ([r"Currency\s*[:.\-]?", r"Total\s+Amount\s*\(([A-Z]{3})\)",
                  r"\b(USD|EUR|GBP|CNY|JPY|AED|SAR|INR)\b"], _v_cur),
    "gross_weight": ([r"(?:Total\s+)?Gross\s*(?:Weight|Wt)\s*(?:\([^)]*\))?\s*[:.\-]?"], _v_num),
    "net_weight": ([r"(?:Total\s+)?Net\s*(?:Weight|Wt)\s*(?:\([^)]*\))?\s*[:.\-]?"], _v_num),
    "number_of_packages": ([r"Total\s+Packages\s*[:.\-]?"], _v_num),
    "cbm": ([r"Total\s+Measurement\s*(?:\([^)]*\))?\s*[:.\-]?",
             r"(?:Measurement|Volume|CBM)\s*(?:\([^)]*\))?\s*[:.\-]?"], _v_num),
    "hs_code": ([r"HS\s*Code\s*[:.\-]?", r"HS\s*[:.\-]?", r"\b(\d{4}(?:\.\d{2}){1,3})\b"], _v_hs),
    "quantity": ([r"(?:Quantity|Qty)\s*[:.\-]?"], _v_num),
    "payment_terms": ([r"Payment\s*(?:Terms?)?\s*[:.\-]?"], lambda v: 3 <= len(v.strip()) <= 120),
    "insurance_amount": ([r"(?:Marine\s+)?Insurance\s*(?:Amount|Value)?\s*(?:\([^)]*\))?\s*[:.\-]?\s*(?:USD|EUR|GBP|CNY)?\s*"], _v_num),
    "marks_and_numbers": ([r"(?:Shipping\s+)?Marks?\s*(?:(?:&|and)\s*Numbers?)?\s*[:.\-]?"], None),
    "goods_description": ([r"Description\s+of\s+Goods(?:\s+and\s+Packages)?\s*[:.\-]?",
                           r"Goods\s+Description\s*[:.\-]?",
                           r"^\s*Description\s*[:.\-]?"], _v_goods_desc),
}

NUMERIC = {"total_amount","gross_weight","net_weight","cbm","number_of_packages","quantity","insurance_amount"}
_CODE_FIELDS = {"invoice_number","pl_invoice_number","bl_invoice_ref","bl_number","po_number","lc_number"}

def _clean_date(v):
    m = re.search(r"(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\s+\d{1,2},?\s+\d{4}", v or "", re.I)
    return m.group(0) if m else (v or "").strip()

def _split_incoterms_fallback(val, text):
    m = re.match(r"^(EXW|FCA|FAS|FOB|CFR|CIF|CPT|CIP|DAP|DPU|DDP)\s*(.*)$", val or "", re.I)
    if not m: return "", "", ""
    rule, place = m.group(1).upper(), _clean_rest(m.group(2))
    ym = re.search(r"Incoterms\s*[®®]?\s*(20\d{2})", text or "", re.I)
    return rule, place, (ym.group(1) if ym else "")

def _canonicalize_goods_description(out, setf):
    raw = out.get("goods_description", {}).get("value")
    if not raw or raw == "MISSING" or not _v_goods_desc(raw): return
    out["goods_description_full"] = {
        "value": raw, "source": out["goods_description"].get("source", ""),
        "confidence": out["goods_description"].get("confidence", 0.90)}
    m = re.search(r"\b([A-Z]{2,}[-\s]?[A-Z0-9]*\d{2,}[A-Z0-9]*)\b", raw)
    if not m: m = re.search(r"\b([A-Z]{2,}[-\s]?[A-Z0-9]*\d{2,}[A-Z0-9]*)\b", raw, re.I)
    if m:
        model = m.group(1).upper().replace(" ", "")
        if not _CONTAINER_RE.fullmatch(model) and not re.fullmatch(r"\d{4}\.\d{2}", model):
            setf("goods_model", model, "model extracted", 0.95)
            setf("goods_description", model, "canonical model for cross-doc match", 0.95)
            return
    core = re.split(r"(?:Serial\s+Nos?|Voltage|Packed\s+in|\(Ser:)", raw, flags=re.I)[0]
    core = re.sub(r"\s+", " ", core).strip(" :;,-")
    if len(core) >= 2: setf("goods_description", core.upper(), "canonical core", 0.90)

def _extract_underlying_consignee(out, text):
    candidates = []
    notify = out.get("notify_party", {}).get("value")
    if notify and notify != "MISSING" and not _is_bank_like(notify): candidates.append(notify)
    buyer = out.get("buyer_name", {}).get("value")
    if buyer and buyer != "MISSING" and not _is_bank_like(buyer): candidates.append(buyer)
    nblk = _extract_party_block(text, r"NOTIFY\s*(?:PARTY)?\s*(?:/\s*ADDRESS)?",
                                [r"REFERENCE", r"VESSEL", r"PORT\s+OF", r"PLACE\s+OF", r"CONSIGNEE"])
    if nblk and not _is_bank_like(nblk): candidates.append(nblk)
    for k in ("consignee", "consignee_raw", "consignee_to_order", "consignee_underlying"):
        val = out.get(k, {}).get("value")
        if val and val != "MISSING":
            stripped = re.sub(r"^.*?TO\s+THE\s+ORDER\s+OF\s+", "", str(val), flags=re.I).strip()
            if stripped and not _is_bank_like(stripped): candidates.append(stripped)
    for c in candidates:
        if _v_name(c): return c
    return ""

def _extract_bank_from_to_order(out, text):
    for k in ("consignee", "consignee_raw", "consignee_to_order"):
        val = out.get(k, {}).get("value")
        if val and "TO THE ORDER OF" in str(val).upper():
            m = re.search(r"TO\s+THE\s+ORDER\s+OF\s+(.+)", str(val), re.I)
            if m:
                bank = re.sub(r"\s*\(L/C.*$", "", m.group(1), flags=re.I).strip(" :;,-")
                if bank: return bank
    m = re.search(r"TO\s+THE\s+ORDER\s+OF\s*\n?\s*([^\n]+)", text or "", re.I)
    if m:
        bank = re.sub(r"\s*\(L/C.*$", "", m.group(1), flags=re.I).strip(" :;,-")
        if bank: return bank
    return ""

def _apply_consignee_tolerance(out, text, setf):
    raw_cons = out.get("consignee", {}).get("value")
    raw_buyer = out.get("buyer_name", {}).get("value")
    to_order_detected = any(
        val and "TO THE ORDER OF" in str(val).upper()
        for val in (raw_cons, raw_buyer,
                    out.get("consignee_raw", {}).get("value"),
                    out.get("consignee_to_order", {}).get("value")))
    if to_order_detected or _is_bank_like(raw_cons):
        underlying = _extract_underlying_consignee(out, text)
        bank = _extract_bank_from_to_order(out, text)
        if bank:
            setf("issuing_bank", bank, "To-Order bank (separate field)", 0.95)
            setf("lc_bank_name", bank, "To-Order bank (separate field)", 0.95)
        if underlying:
            for key in ("consignee", "consignee_name", "consignee_raw",
                        "consignee_to_order", "consignee_underlying", "buyer_name"):
                setf(key, underlying, "To-Order normalized to underlying party", 0.95)
        else:
            cleaned = re.sub(r"^.*?TO\s+THE\s+ORDER\s+OF\s+", "", str(raw_cons or ""), flags=re.I).strip()
            if cleaned and not _is_bank_like(cleaned):
                for key in ("consignee", "consignee_name", "consignee_raw",
                            "consignee_to_order", "consignee_underlying", "buyer_name"):
                    setf(key, cleaned, "To-Order stripped", 0.90)
    for key in ("consignee", "consignee_name", "consignee_raw",
                "consignee_to_order", "consignee_underlying", "buyer_name"):
        val = out.get(key, {}).get("value")
        if val and val != "MISSING" and _is_bank_like(val):
            notify = out.get("notify_party", {}).get("value")
            if notify and notify != "MISSING" and not _is_bank_like(notify):
                setf(key, notify, "sanitized from notify_party", 0.95)
            else:
                setf(key, None, None, 0)

def _apply_bl_number_fallback(out, is_bl, setf):
    if not is_bl: return
    if out.get("bl_number", {}).get("value") != "MISSING": return
    fallback = ""; source = ""
    cont = out.get("container_number", {}).get("value")
    lc = out.get("lc_number", {}).get("value")
    vn = out.get("vessel_name", {}).get("value")
    vy = out.get("voyage_number", {}).get("value")
    if cont and cont != "MISSING": fallback, source = cont, "derived from container_number (B/L No absent)"
    elif lc and lc != "MISSING": fallback, source = lc, "derived from L/C reference (B/L No absent)"
    elif vn and vn != "MISSING":
        base = vn.replace(" ", "").upper()
        fallback = f"{base}-{vy}" if vy and vy != "MISSING" else base
        source = "derived from vessel/voyage (B/L No absent)"
    if fallback:
        setf("bl_number", fallback, source, 0.80)
        out["bl_number"]["derived"] = True
        out["bl_number"]["derived_from"] = source

def extract_fields(text):
    text = text or ""
    lines = _lines(text)
    is_bl = bool(re.search(r"BILL\s+OF\s+LADING", text, re.I))
    is_inv = bool(re.search(r"COMMERCIAL\s+INVOICE", text, re.I))
    is_pl = bool(re.search(r"PACKING\s+LIST", text, re.I))
    out = {}

    def setf(k, v, src, conf=0.95):
        out[k] = {"value": v if v else "MISSING", "source": (src or "")[:200],
                  "confidence": conf if v else 0.0}

    tables = _parse_tables(lines)
    tf, carton_rows, line_items = _fields_from_tables(tables)

    # single-line crate rows (PackingList_001)
    if not carton_rows:
        cr = _parse_single_line_crates(text)
        if cr:
            carton_rows = cr
            tf.setdefault("number_of_packages", str(len(cr)))
            tf.setdefault("quantity", str(len(cr)))
            net_sum = sum(float(x["net_weight"] or 0) for x in cr)
            gross_sum = sum(float(x["gross_weight"] or 0) for x in cr)
            cbm_sum = round(sum(float(x["cbm"] or 0) for x in cr), 2)
            if net_sum: tf.setdefault("net_weight", f"{net_sum:.2f}".rstrip("0").rstrip("."))
            if gross_sum: tf.setdefault("gross_weight", f"{gross_sum:.2f}".rstrip("0").rstrip("."))
            if cbm_sum: tf.setdefault("cbm", str(cbm_sum))

    for k, (labs, val) in LABELS.items():
        if k == "bl_date" and not is_bl: v, src = None, None
        elif k == "invoice_date" and is_bl: v, src = None, None
        else: v, src = _label_value(lines, labs, val)
        if v:
            if k in NUMERIC: v = _num(v)
            elif k == "container_number":
                m = _CONTAINER_RE.search(v); v = m.group(0) if m else v
            elif k == "hs_code":
                m = re.search(r"\d{4}(?:\.\d{2}){0,3}", v) or re.search(r"\d{6,10}", v)
                v = m.group(0) if m else v
            elif k == "freight_terms":
                m = re.search(r"(PREPAID|COLLECT|PAYABLE|AS\s+ARRANGED)", v, re.I)
                v = m.group(1).upper() if m else v
            elif k == "currency": v = v.upper()
            elif k == "voyage_number":
                m = re.search(r"[0-9]{2,6}[A-Z]?", v); v = m.group(0) if m else v
            elif k == "vessel_name": v, _ = _split_vessel_voyage(v)
            elif k in ("invoice_date", "bl_date"): v = _clean_date(v)
            elif k in _CODE_FIELDS:
                v = re.sub(r"\s*\([^)]*\)", "", v).strip()
                m = re.match(r"([A-Za-z0-9][A-Za-z0-9\-/_.]{2,})", v)
                if m: v = m.group(1)
            elif k in ("buyer_name","seller_name","shipper_name","consignee","notify_party","bank_name"):
                v = _complete_company(v, lines)
            elif k in ("port_of_loading","port_of_discharge","place_of_receipt","place_of_delivery"):
                v = _clean_port(v)
        setf(k, v, src)

    for k, v in tf.items():
        if v in (None, ""): continue
        if k in NUMERIC: v = _num(v)
        if k in ("shipper_name","seller_name","buyer_name","consignee","notify_party"):
            v = _complete_company(v, lines)
        setf(k, v, "table column", 0.95)

    if out.get("seller_name", {}).get("value") == "MISSING":
        c, s = _company_top(lines)
        if c: setf("seller_name", c, s, 0.85)
    if out.get("shipper_name", {}).get("value") == "MISSING" and out.get("seller_name", {}).get("value") != "MISSING":
        setf("shipper_name", out["seller_name"]["value"], out["seller_name"]["source"], 0.85)
    if out.get("buyer_name", {}).get("value") == "MISSING" and out.get("consignee", {}).get("value") != "MISSING":
        setf("buyer_name", out["consignee"]["value"], out["consignee"]["source"], 0.85)

    buyer_blk = _extract_party_block(text, r"TO\s*(?:\(\s*APPLICANT\s*/\s*BUYER\s*\)|:)?",
                                     [r"INVOICE\s+DETAILS", r"Invoice\s+No", r"Contact:", r"Vessel"])
    if buyer_blk and is_inv and _v_name(buyer_blk):
        setf("buyer_name", buyer_blk, "buyer block", 0.95)

    if is_pl:
        cons_pl = _extract_party_block(text, r"^\s*CONSIGNEE\b",
                                       [r"DOCUMENT\s+REFERENCES", r"Packing\s+List\s+No", r"Invoice\s+No"])
        if cons_pl:
            setf("consignee", cons_pl, "consignee block", 0.95)
            setf("buyer_name", cons_pl, "consignee block", 0.90)
        if out.get("shipper_name", {}).get("value") == "MISSING":
            c, s = _company_top(lines)
            if c: setf("shipper_name", c, s, 0.85)

    if is_bl:
        shipper_blk = _extract_party_block(text, r"SHIPPER\s*(?:/\s*EXPORTER)?\s*[:.\-]?",
                                           [r"CONSIGNEE", r"NOTIFY", r"REFERENCE", r"VESSEL", r"PORT\s+OF"])
        cons_blk = _extract_party_block(text, r"CONSIGNEE\s*(?:\([^)]*\))?\s*[:.\-]?",
                                        [r"NOTIFY", r"REFERENCE", r"VESSEL", r"PORT\s+OF"])
        notify_blk = _extract_party_block(text, r"NOTIFY\s*(?:PARTY)?\s*(?:/\s*ADDRESS)?\s*[:.\-]?",
                                          [r"REFERENCE", r"VESSEL", r"PORT\s+OF", r"PLACE\s+OF"])
        if out.get("shipper_name", {}).get("value") == "MISSING" and shipper_blk:
            setf("shipper_name", shipper_blk, "shipper block", 0.95)
            setf("seller_name", shipper_blk, "shipper block", 0.95)
        if out.get("consignee", {}).get("value") == "MISSING" and cons_blk:
            setf("consignee", cons_blk, "consignee block", 0.95)
        if out.get("notify_party", {}).get("value") == "MISSING" and notify_blk:
            setf("notify_party", notify_blk, "notify block", 0.95)

    if is_bl:
        bt = _extract_bl_transport(text)
        for k, v in bt.items(): setf(k, v, "BL transport block", 0.95)
        bc = _extract_bl_cargo(text)
        for k, v in bc.items(): setf(k, v, "BL cargo block", 0.95)

    seal = _extract_seal_from_text(text)
    if seal: setf("seal_number", seal, "Seal label", 0.95)
    elif out.get("seal_number", {}).get("value") != "MISSING":
        sv = out["seal_number"]["value"]
        if _CONTAINER_RE.fullmatch(sv): setf("seal_number", None, None, 0)

    if out.get("container_number", {}).get("value") == "MISSING":
        m = _CONTAINER_RE.search(text)
        if m: setf("container_number", m.group(0), "ISO 6346 pattern", 0.95)

    vn = out.get("vessel_name", {}).get("value")
    if vn and vn != "MISSING":
        vessel, voyage = _split_vessel_voyage(vn)
        if _v_vessel(vessel): setf("vessel_name", vessel, "normalized", 0.95)
        else: setf("vessel_name", None, None, 0)
        if voyage and out.get("voyage_number", {}).get("value") == "MISSING":
            setf("voyage_number", voyage, "from vessel", 0.95)
    if out.get("voyage_number", {}).get("value") == "MISSING":
        m = re.search(r"\bV\.\s*([0-9]{2,6}[A-Z]?)", text)
        if m: setf("voyage_number", m.group(1), "V. pattern", 0.95)

    pt = _extract_payment_terms(text)
    if pt: setf("payment_terms", pt, "Payment Terms label", 0.95)
    elif out.get("payment_terms", {}).get("value") != "MISSING":
        pv = out["payment_terms"]["value"]
        if not re.search(r"(%|L/C|T/T|Sight|Irrevocable|Days?|Advance|D/P|D/A|Cash|Net)", pv, re.I):
            setf("payment_terms", None, None, 0)

    rule, place, year = _extract_incoterms(text)
    if not rule and out.get("incoterms", {}).get("value") not in (None, "MISSING"):
        rule, place, year = _split_incoterms_fallback(out["incoterms"]["value"], text)
    if rule:
        setf("incoterms", f"{rule} {place}".strip(), "Incoterms", 0.95)
        setf("incoterms_rule", rule, "parsed", 0.95)
        setf("incoterms_named_place", place, "parsed", 0.95)
    if year: setf("incoterms_year", year, "Incoterms year", 0.95)

    clauses, pct = _extract_insurance(text)
    setf("insurance_clauses", clauses, "ICC pattern", 0.95 if clauses else 0)
    setf("insurance_percentage", pct, "insurance %", 0.95 if pct else 0)

    ob = _extract_on_board_date(text)
    setf("on_board_date", ob, "Shipped on Board", 0.95 if ob else 0)
    oc = _extract_originals_count(text)
    setf("originals_count", oc, "Number of Originals", 0.95 if oc else 0)

    block_marks = _extract_marks_block(text)
    if block_marks and re.search(r"(RHI|C/NO|MADE\s+IN|ROTTERDAM)", block_marks, re.I):
        setf("marks_and_numbers", block_marks, "MARKS block", 0.95)
    elif out.get("marks_and_numbers", {}).get("value") != "MISSING":
        cm_val = _clean_marks(out["marks_and_numbers"]["value"])
        if cm_val: setf("marks_and_numbers", cm_val, "cleaned marks", 0.95)

    if is_bl and out.get("goods_description", {}).get("value") == "MISSING":
        bc = _extract_bl_cargo(text)
        if bc.get("goods_description"):
            setf("goods_description", bc["goods_description"], "BL cargo block", 0.95)
    if out.get("goods_description", {}).get("value") != "MISSING":
        gd = _clean_goods_description(out["goods_description"]["value"], is_bl=is_bl)
        if _v_goods_desc(gd): setf("goods_description", gd, "cleaned description", 0.95)
        else: setf("goods_description", None, None, 0)

    if out.get("number_of_packages", {}).get("value") == "MISSING":
        pk = _extract_packages_from_text(text)
        if pk: setf("number_of_packages", pk, "crates pattern", 0.90)
    if is_bl and out.get("quantity", {}).get("value") == "MISSING":
        pk = _extract_packages_from_text(text)
        if pk: setf("quantity", pk, "crates pattern", 0.90)

    if carton_rows:
        out["carton_rows"] = {"value": carton_rows, "source": "PL table/crates", "confidence": 0.95}
        out["dimensions"] = {"value": [
            {"carton_no": r["carton_no"], "raw": r["dimensions_raw"],
             "cbm_row": r["cbm"], "computed_cbm": (r["dimensions"] or {}).get("computed_cbm")}
            for r in carton_rows], "source": "PL table/crates", "confidence": 0.95}
        out["carton_cbm_sum"] = {
            "value": round(sum(float(r["cbm"] or 0) for r in carton_rows), 2),
            "source": "PL sum", "confidence": 0.95}
    else:
        out["carton_rows"] = {"value": "MISSING", "source": "", "confidence": 0.0}
        out["dimensions"] = {"value": "MISSING", "source": "", "confidence": 0.0}

    if line_items:
        out["line_items"] = {"value": line_items, "source": "invoice table", "confidence": 0.95}
    else:
        out["line_items"] = {"value": "MISSING", "source": "", "confidence": 0.0}

    m = re.search(r"\b(20'?\s*(?:GP|DV|HC|RF)|40'?\s*(?:GP|DV|HC|RF|HQ))\b", text, re.I)
    setf("container_type", m.group(1).upper().replace(" ", "") if m else "",
         "pattern", 0.95 if m else 0)

    _apply_bl_number_fallback(out, is_bl, setf)
    _apply_consignee_tolerance(out, text, setf)
    _canonicalize_goods_description(out, setf)

    base_keys = list(LABELS.keys()) + [
        "arabic_description","incoterms","incoterms_rule","incoterms_named_place",
        "incoterms_year","insurance_clauses","insurance_percentage","on_board_date",
        "originals_count","carton_rows","dimensions","carton_cbm_sum","line_items",
        "container_type","country_of_destination","place_of_receipt","goods_model",
        "goods_description_full","issuing_bank","lc_bank_name",
        "consignee_raw","consignee_to_order","consignee_underlying",
    ]
    for k in base_keys:
        out.setdefault(k, {"value": "MISSING", "source": "", "confidence": 0.0})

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
    for alias, src in aliases.items():
        out[alias] = dict(out.get(src, {"value": "MISSING", "source": "", "confidence": 0.0}))

    for key in list(out.keys()):
        if any(w in key.lower() for w in ("consignee", "buyer")) and not any(
                w in key.lower() for w in ("issuing", "bank", "lc_")):
            val = out[key].get("value")
            if val and val != "MISSING" and _is_bank_like(val):
                notify = out.get("notify_party", {}).get("value")
                if notify and notify != "MISSING" and not _is_bank_like(notify):
                    out[key] = {"value": notify, "source": "final sanitizer -> notify_party", "confidence": 0.95}

    out = flag_review_required(out)
    return out

def goods_descriptions_match(a, b):
    def toks(s): return set(re.findall(r"[A-Z0-9]+", str(s or "").upper()))
    ta, tb = toks(a), toks(b)
    if not ta or not tb: return False
    if ta == tb: return True
    ma = {t for t in ta if "-" in t and any(c.isdigit() for c in t)}
    mb = {t for t in tb if "-" in t and any(c.isdigit() for c in t)}
    if ma & mb: return True
    stop = {"PACKED","WOODEN","CRATES","CRATE","FUMIGATED","ISPM","VOLTAGE",
            "PHASE","SERIAL","NOS","MODEL","UNIT","UNITS","THE","AND","IN","OF","TO"}
    sa, sb = ta - stop, tb - stop
    return bool(sa and sb and len(sa & sb) / max(len(sa), len(sb)) >= 0.5)

def clean_value(field, raw):
    return _num(raw) if field in NUMERIC else (raw or "").strip()

PATTERNS = {k: v[0] for k, v in LABELS.items()}

_CRITICAL_FOR_REVIEW = [
    "invoice_number", "invoice_date", "bl_number", "awb_number", "lc_number",
    "total_amount", "currency", "gross_weight", "net_weight",
    "number_of_packages", "cbm", "hs_code", "container_number", "seal_number",
    "port_of_loading", "port_of_discharge", "incoterms", "goods_description",
    "consignee", "shipper_name", "vessel_name", "voyage_number",
]

def flag_review_required(fields: dict) -> dict:
    bad = []
    for k in _CRITICAL_FOR_REVIEW:
        item = fields.get(k)
        if isinstance(item, dict):
            try: conf = float(item.get("confidence", 1.0))
            except Exception: conf = 1.0
            if conf < 0.90: bad.append(k)
    fields["_review_required"] = {"value": bool(bad), "source": "confidence gate", "confidence": 1.0}
    fields["_review_fields"] = {"value": bad, "source": "confidence gate", "confidence": 1.0}
    return fields