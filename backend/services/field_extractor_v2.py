import re, logging
logger = logging.getLogger(__name__)

# ================= basic helpers =================
_CONTAINER_RE = re.compile(r"\b[A-Z]{4}\d{7}\b")
_HEADER_CELL_REJECT = re.compile(
    r"^(?:Qty|Quantity|HS\s*Code|Marks?\s*&?\s*Numbers?|"
    r"Description\s+of\s+Goods(?:\s+and\s+Packages)?|and\s+Packages|"
    r"Gross\s+Weight.*|Net\s+Weight.*|Volume.*|Measurement.*|"
    r"Container\s+No.*|Seal\s+No.*|PORT\s+OF.*|VESSEL.*|PLACE\s+OF.*|"
    r"Reference.*|Unit\s+Price.*|Total\s+Amount.*|Carton.*|Crate.*)$", re.I)

_LABEL_KEYWORDS = (
    r"(?:Invoice|Commercial|Packing|Bill\s+of\s+Lading|B/L|Date|Dated|Buyer|Consignee|"
    r"Shipper|Seller|Exporter|Beneficiary|Notify|P\.?O\.?|Purchase|L/C|Contact|Email|"
    r"VAT|CoC|EORI|Port\s+of\s+(?:Loading|Discharge)|POL|POD|Vessel|Voyage|ETD|ETA|"
    r"Payment|Incoterms?|Country\s+of\s+(?:Origin|Destination)|Total|Bank\s+Name|SWIFT|"
    r"Account\s+No|Place\s+of|Reference|Description\s+of\s+Goods|HS\s*Code|Qty|Quantity|"
    r"Unit\s+Price|Total\s+Amount|Freight|Marks?|Shipping|Container\s+No|Seal\s+No|DIM|"
    r"Dimension|Carton|Crate|Net\s+Weight|Gross\s+Weight|Measurement|Volume|CBM|Insurance|"
    r"Ocean\s+Freight|Currency|Issuing\s+Bank|Number\s+of\s+Originals|Shipped\s+on\s+Board|"
    r"SAY\s+TOTAL|MADE\s+IN)"
)
_NEXT_COLON_LABEL = re.compile(r"\s+(?=" + _LABEL_KEYWORDS + r"\s*[:.\-])", re.I)

def _cells_of(line):
    if not line:
        return []
    if "|" in line:
        return [c.strip() for c in line.split("|")]
    if re.search(r" {2,}", line):
        return [c.strip() for c in re.split(r" {2,}", line) if c.strip()]
    return [line.strip()]

def _strip_pipe(s):
    if s is None: return ""
    s = str(s)
    i = s.find("|")
    if i >= 0: s = s[:i]
    return s.strip(" :\t-")

def _clean_rest(rest):
    if not rest: return ""
    rest = _strip_pipe(rest)
    m = _NEXT_COLON_LABEL.search(rest)
    if m and m.start() > 0:
        rest = rest[:m.start()]
    rest = rest.strip(" :\t-")
    rest = re.sub(r"[,;]+$", "", rest)  # do NOT strip ')'
    return rest.strip()

def _num(s):
    if s is None: return ""
    s = re.sub(r"(?i)\b(usd|eur|gbp|cny|jpy|aed|sar|inr|kgs?|kg|mt|lbs?|cbm|m3|"
               r"units?|crates?|cartons?|pcs|pieces|wooden|pallets?|sets?|boxes?|"
               r"drums?|bags?)\b", "", str(s))
    s = s.strip()
    m = re.search(r"\d[\d,]*\.?\d*", s)
    if not m: return ""
    t = m.group(0)
    if re.fullmatch(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?", t):   t = t.replace(",", "")
    elif re.fullmatch(r"\d{1,3}(?:\.\d{3})+(?:,\d+)?", t): t = t.replace(".", "").replace(",", ".")
    elif re.fullmatch(r"\d+,\d{1,2}", t):                  t = t.replace(",", ".")
    else:                                                   t = t.replace(",", "")
    return t.strip()

def _numbers_in(s):
    out = []
    for m in re.finditer(r"\d[\d,]*\.?\d*", s or ""):
        v = _num(m.group(0))
        if v: out.append(v)
    return out

def _lines(text):
    return [l.strip() for l in (text or "").splitlines() if l and l.strip()]

def _has_container(s):
    return bool(_CONTAINER_RE.search(str(s or "")))

# ================= validators =================
def _v_num(v):
    s = str(v or "").strip()
    if not s or _has_container(s): return False
    if re.search(r"(HPX-|Serial|Model|Seal|Marks|C/NO|Container|PORT\s+OF|VESSEL|L/C)", s, re.I):
        return False
    if _HEADER_CELL_REJECT.match(s): return False
    n = _num(s)
    return bool(n) and bool(re.fullmatch(r"\d+(?:\.\d+)?", n))

def _v_money(v):
    return _v_num(v)

def _v_code(v):
    s = str(v or "").strip()
    return bool(s) and len(s) <= 120 and bool(re.search(r"[A-Za-z0-9][A-Za-z0-9\-/_.]{2,}", s))

def _v_name(v):
    s = str(v or "").strip()
    if len(s) < 3 or len(s) > 180: return False
    if re.fullmatch(r"[\W_]+", s): return False
    if _HEADER_CELL_REJECT.match(s): return False
    if re.search(r"(SHIPPER'?S\s+LOAD|SAID\s+TO\s+CONTAIN|INVOICE\s+DETAILS|"
                 r"DOCUMENT\s+REFERENCES|NOTIFY\s+PARTY\s*/|TOTAL\s+PACKAGES|"
                 r"BANK\s+NAME|BANKING\s+DETAILS|PACKING\s+DETAILS|PACKING\s+LIST|"
                 r"SHIPPING\s+DETAILS|TRADE\s+TERMS|PORT\s+OF\s+|VESSEL\s*/|"
                 r"REFERENCE\s*/|CONSIGNEE\s*\(|SHIPPER\s*/|APPLICANT\s*/|"
                 r"^TO\s+\(|MADE\s+IN\s+CHINA$)", s, re.I):
        return False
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
    if not s or len(s) < 2 or len(s) > 100: return False
    if _HEADER_CELL_REJECT.match(s): return False
    if _has_container(s): return False
    if re.search(r"(ING-NL|V\.\d{3}|MV\s+[A-Z]|Seal|Marks|HS\s*Code|Total|Weight|"
                 r"Volume|Description|Qty|POL\s*:|POD\s*:|VESSEL|REFERENCE)", s, re.I):
        return False
    if re.search(r"Shanghai", s, re.I) and re.search(r"Rotterdam", s, re.I):
        return False
    return bool(re.search(r"[A-Za-z]{2,}", s))

def _v_date(v):
    s = str(v or "").strip()
    if re.search(r"\b(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\s+\d{1,2},?\s+\d{4}", s, re.I):
        return True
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

def _v_freight(v):
    return bool(re.search(r"(PREPAID|COLLECT|PAYABLE|AS\s+ARRANGED)", str(v or ""), re.I))

def _v_seal(v):
    s = str(v or "").strip()
    if _has_container(s) or re.fullmatch(r"[A-Z]{4}\d{7}", s): return False
    return bool(re.fullmatch(r"[A-Z0-9\-]{3,20}", s))

# ================= special cleaners =================
def _clean_port(v):
    s = str(v or "").strip(" :\t-|")
    m = re.match(r"^(.*?)(?:\s+([A-Z]{3,}))$", s)
    if m and m.group(2).lower() in m.group(1).lower():
        s = m.group(1).strip()
    if s.count("(") > s.count(")") and re.search(r"\([A-Z]{4,6}$", s):
        s += ")"
    return s.strip()

def _split_vessel_voyage(raw):
    raw = _clean_rest(raw)
    m = re.match(r"^(.*?)\s+(?:V\.?\s*|VOY\.?\s*|VOYAGE\s*)?([0-9]{2,6}[A-Z]?)\s*$", raw, re.I)
    if m:
        vessel, voyage = m.group(1).strip(), m.group(2).strip()
    else:
        vessel, voyage = raw, ""
    vessel = re.sub(r"\s+V\.?[0-9]{2,6}[A-Z]?$", "", vessel).strip()
    return vessel, voyage

def _clean_marks(s):
    s = _strip_pipe(s)
    m = re.search(r"Marks?\s*[:.]\s*(.+)$", s, re.I)
    if m: s = m.group(1)
    s = re.sub(r"\b(?:Cont|Container)\s*[:.]?\s*[A-Z]{4}\d{7}", "", s, flags=re.I)
    s = re.sub(r"\bSeal\s*(?:No)?\s*[:.]?\s*[A-Z0-9\-]+", "", s, flags=re.I)
    s = re.sub(r"\bDIM\s*:.*$", "", s, flags=re.I)
    s = re.sub(r"\s+", " ", s).strip(" :;,-|")
    return s

def _clean_goods_description(s, is_bl=False):
    s = _strip_pipe(s)
    s = re.sub(r"SHIPPER'?S\s+LOAD,?\s*STOW\s+AND\s+COUNT", "", s, flags=re.I)
    s = re.sub(r"\d+\s*X\s*40'?\s*HC\s+CONTAINER\s+SAID\s+TO\s+CONTAIN\s*:?", "", s, flags=re.I)
    s = re.sub(r"\bFREIGHT\s+PREPAID\b", "", s, flags=re.I)
    s = re.sub(r"\bINCOTERMS\s*:.*$", "", s, flags=re.I)
    s = re.sub(r"\bHS\s*CODE\s*:\s*\d[\d.]*", "", s, flags=re.I)
    s = re.sub(r"\s+", " ", s).strip(" :;,-")
    return s

def _complete_company(val, lines):
    if not val: return val
    v = str(val).strip()
    for i, l in enumerate(lines):
        if v in l:
            for j in range(i + 1, min(i + 3, len(lines))):
                nxt = lines[j].strip()
                if not nxt: continue
                if re.fullmatch(r"(?:LTD|LIMITED|LLC|INC|GMBH|CORP|CO)\.?", nxt, re.I):
                    return v + " " + nxt
                if re.search(r"\d|Street|Avenue|Road|Blvd|St\.|Ave\.|Drive|Lane|No\.", nxt, re.I):
                    return v
                break
    return v

# ================= table parser (column-aware) =================
_HEADER_MAP_PATTERNS = [
    ("carton_no",           r"Carton\s*/\s*Crate\s*No|Carton\s*No|Crate\s*No"),
    ("container_seal_marks",r"Container\s*No.*Seal\s*No|Seal\s*No.*Container\s*No|Container\s*No\s*/\s*Seal"),
    ("description",         r"Description\s+of\s+Goods(?:\s+and\s+Packages)?|Goods\s+Description"),
    ("marks",               r"Marks?\s*(?:&|and)?\s*Numbers?"),
    ("hs_code",             r"HS\s*Code"),
    ("qty",                 r"^(?:Qty|Quantity)(?:\s*\([^)]*\))?$"),
    ("unit_price",          r"Unit\s+Price"),
    ("total_amount",        r"Total\s+Amount|Extended\s+Value"),
    ("dimensions",          r"Dimensions"),
    ("net_weight",          r"Net\s+Weight"),
    ("gross_weight",        r"Gross\s+Weight"),
    ("cbm",                 r"Volume|Measurement|CBM"),
    ("shipper",             r"Shipper\s*/\s*Exporter"),
    ("consignee",           r"Consignee"),
    ("notify",              r"Notify\s+Party"),
    ("reference",           r"Reference\s*/\s*L/C|L/C\s*No"),
    ("vessel",              r"Vessel\s*/\s*Voyage|Vessel"),
    ("port_of_loading",     r"Port\s+of\s+Loading"),
    ("port_of_discharge",   r"Port\s+of\s+Discharge"),
    ("place_of_receipt",    r"Place\s+of\s+Receipt"),
    ("place_of_delivery",   r"Place\s+of\s+Delivery"),
]

def _parse_tables(lines):
    tables, i, n = [], 0, len(lines)
    while i < n:
        cells = _cells_of(lines[i])
        if len(cells) < 2:
            i += 1; continue
        col_map = {}
        for idx, cell in enumerate(cells):
            for key, pat in _HEADER_MAP_PATTERNS:
                if key in col_map: continue
                if re.search(pat, cell, re.I):
                    col_map[key] = idx
                    break
        if len(col_map) < 2:
            i += 1; continue
        rows, total_row, j = [], None, i + 1
        while j < n:
            ln = lines[j]
            if not ln.strip(): break
            rcells = _cells_of(ln)
            if len(rcells) < 2: break
            hcount = 0
            for c in rcells:
                for key, pat in _HEADER_MAP_PATTERNS:
                    if re.search(pat, c, re.I):
                        hcount += 1; break
            if hcount >= 2: break
            if re.search(r"^\s*TOTAL\b", rcells[0], re.I) or re.search(r"^\s*TOTAL\b", " ".join(rcells[:2]), re.I):
                total_row = rcells
                j += 1; continue
            rows.append(rcells)
            j += 1
        tables.append({"header": cells, "col_map": col_map, "rows": rows, "total_row": total_row})
        i = j
    return tables

def _get_col(row, col_map, key):
    idx = col_map.get(key)
    if idx is None or idx >= len(row): return ""
    return row[idx].strip()

def _extract_container_seal_marks(cell):
    cell = str(cell or "")
    container = ""
    m = _CONTAINER_RE.search(cell)
    if m: container = m.group(0)
    seal = ""
    m = re.search(r"Seal\s*(?:No|Number|#)?\s*[:.]?\s*([A-Z0-9\-]{3,20})", cell, re.I)
    if m:
        cand = m.group(1)
        if not _CONTAINER_RE.fullmatch(cand):
            seal = cand
    marks = ""
    m = re.search(r"Marks?\s*[:.]\s*(.+)$", cell, re.I)
    if m:
        marks = _clean_marks(m.group(1))
    else:
        # take prefix before Cont/Seal if marks first
        prefix = re.split(r"\b(?:Cont|Container|Seal)\s*[:.]?", cell, flags=re.I)[0]
        marks = _clean_marks(prefix)
    return container, seal, marks

def _fields_from_tables(tables):
    tf = {}
    carton_rows, line_items = [], []

    for t in tables:
        cm, rows, total = t["col_map"], t["rows"], t["total_row"]
        if not rows and not total:
            continue

        # ---- BL parties ----
        if "shipper" in cm and rows:
            r0 = rows[0]
            shipper = _get_col(r0, cm, "shipper")
            if len(rows) > 1:
                nxt = _get_col(rows[1], cm, "shipper")
                if re.fullmatch(r"(?:LTD|LIMITED|LLC|INC|CO)\.?", nxt, re.I):
                    shipper = f"{shipper} {nxt}".strip()
            tf["shipper_name"] = shipper

        if "consignee" in cm and rows:
            r0 = rows[0]
            cons = _get_col(r0, cm, "consignee")
            if re.fullmatch(r"TO\s+THE\s+ORDER\s+OF", cons, re.I) and len(rows) > 1:
                nxt = _get_col(rows[1], cm, "consignee")
                if nxt and not nxt.startswith("("):
                    cons = f"TO THE ORDER OF {nxt}".strip()
            tf["consignee"] = cons

        if "notify" in cm and rows:
            tf["notify_party"] = _get_col(rows[0], cm, "notify")

        # ---- BL transport row ----
        if "vessel" in cm and rows:
            v_raw = _get_col(rows[0], cm, "vessel")
            vessel, voyage = _split_vessel_voyage(v_raw)
            if vessel: tf["vessel_name"] = vessel
            if voyage: tf["voyage_number"] = voyage
        if "port_of_loading" in cm and rows:
            tf["port_of_loading"] = _clean_port(_get_col(rows[0], cm, "port_of_loading"))
        if "port_of_discharge" in cm and rows:
            tf["port_of_discharge"] = _clean_port(_get_col(rows[0], cm, "port_of_discharge"))
        if "place_of_delivery" in cm and rows:
            tf["place_of_delivery"] = _clean_port(_get_col(rows[0], cm, "place_of_delivery"))
        if "reference" in cm and rows:
            ref = _get_col(rows[0], cm, "reference")
            if _v_code(ref): tf["lc_number"] = ref

        # ---- BL cargo row ----
        if "container_seal_marks" in cm and rows:
            cell = _get_col(rows[0], cm, "container_seal_marks")
            cont, seal, marks = _extract_container_seal_marks(cell)
            if cont: tf["container_number"] = cont
            if seal: tf["seal_number"] = seal
            if marks: tf["marks_and_numbers"] = marks
        if "description" in cm and rows:
            desc = _clean_goods_description(_get_col(rows[0], cm, "description"))
            if desc and not _HEADER_CELL_REJECT.match(desc):
                tf["goods_description"] = desc
        if "gross_weight" in cm and rows:
            gw = _get_col(rows[0], cm, "gross_weight")
            if _v_num(gw): tf["gross_weight"] = _num(gw)
        if "cbm" in cm and rows:
            cb = _get_col(rows[0], cm, "cbm")
            if _v_num(cb): tf["cbm"] = _num(cb)
        if "hs_code" in cm and rows:
            hs = _get_col(rows[0], cm, "hs_code")
            if _v_hs(hs): tf["hs_code"] = hs
        if "marks" in cm and rows:
            mk = _clean_marks(_get_col(rows[0], cm, "marks"))
            if mk: tf["marks_and_numbers"] = mk

        # ---- Invoice / PL table rows ----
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
                tf["number_of_packages"] = _num(_get_col(total, cm, "carton_no")) or \
                    (_num(re.search(r"(\d+)\s+WOODEN\s+CRATES", " ".join(total), re.I).group(1))
                     if re.search(r"(\d+)\s+WOODEN\s+CRATES", " ".join(total), re.I) else "")
                if "net_weight" in cm: tf["net_weight"] = _num(_get_col(total, cm, "net_weight"))
                if "gross_weight" in cm: tf["gross_weight"] = _num(_get_col(total, cm, "gross_weight"))
                if "cbm" in cm: tf["cbm"] = _num(_get_col(total, cm, "cbm"))
                if "qty" in cm: tf["quantity"] = _num(_get_col(total, cm, "qty"))
            else:
                if carton_rows:
                    tf["net_weight"] = str(sum(float(x["net_weight"] or 0) for x in carton_rows))
                    tf["gross_weight"] = str(sum(float(x["gross_weight"] or 0) for x in carton_rows))
                    tf["cbm"] = str(round(sum(float(x["cbm"] or 0) for x in carton_rows), 2))
                    tf["number_of_packages"] = str(len(carton_rows))
            if carton_rows:
                first_desc = carton_rows[0]["description"]
                models = sorted(set(re.findall(r"\b[A-Z]{2,}[-\s]?\d{3,}[A-Z]?\b", first_desc)))
                tf["goods_description"] = first_desc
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
                tf["quantity"] = str(int(sum(x["qty"] for x in line_items)) if all(x["qty"].is_integer() for x in line_items) else sum(x["qty"] for x in line_items))
                tf["line_items"] = line_items
            if total:
                nums = _numbers_in(" ".join(total))
                if nums: tf["total_amount"] = nums[-1]
                cur = re.search(r"\(([A-Z]{3})\)", " ".join(total))
                if cur and _v_cur(cur.group(1)): tf["currency"] = cur.group(1)
            if "description" in cm and rows:
                desc = _clean_goods_description(_get_col(rows[0], cm, "description"))
                if desc and not _HEADER_CELL_REJECT.match(desc):
                    tf["goods_description"] = desc
            if "marks" in cm and rows:
                mk = _clean_marks(_get_col(rows[0], cm, "marks"))
                if mk: tf["marks_and_numbers"] = mk
            if "hs_code" in cm and rows:
                hs = _get_col(rows[0], cm, "hs_code")
                if _v_hs(hs): tf["hs_code"] = hs

    return tf, carton_rows, line_items

# ================= label / value extraction (fallback) =================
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
                if ci + 1 < len(cells) and cells[ci + 1]:
                    cands.append((cells[ci + 1], line))
                for j in range(i + 1, min(i + 1 + max_next, len(lines))):
                    for c in _cells_of(lines[j])[:6]:
                        cands.append((c, lines[j]))
                for val, src in cands:
                    val = _clean_rest(val)
                    if not val: continue
                    if _HEADER_CELL_REJECT.match(val): continue
                    if validator is None or validator(val):
                        return val, src
    return None, None

def _block(text, lab):
    m = re.search(lab, text or "", re.I)
    if not m: return None, None
    rest = (text or "")[m.end():]
    stop = re.search(
        r"^\s*(?:DIM\b|DIMENSION\b|NOTE\b|REMARK\b|TOTAL\b|SIGNATURE\b|"
        r"FOR\s+AND\s+ON\s+BEHALF|PACKING\s+LIST|COMMERCIAL\s+INVOICE|"
        r"BILL\s+OF\s+LADING|DOCUMENT\s+REFERENCES|SHIPPING\s+DETAILS|"
        r"TRADE\s+TERMS|BANKING\s+DETAILS|CONSIGNEE|SHIPPER|NOTIFY\s+PARTY|"
        r"PORT\s+OF|VESSEL\b|CONTAINER\b|SEAL\b|CARTON\s*/|DESCRIPTION\b)",
        rest, re.I | re.M)
    body = rest[:stop.start()] if stop else rest[:300]
    body = re.sub(r"\s+", " ", body).strip(" :\n\t-|")
    return (body[:300], m.group(0)) if len(body) >= 2 else (None, None)

def _extract_seal_from_text(text):
    for m in re.finditer(r"Seal\s*(?:No|Number|#)?\s*[:.]?\s*([A-Z0-9\-]{3,20})", text or "", re.I):
        cand = m.group(1)
        if not _CONTAINER_RE.fullmatch(cand):
            return cand
    return ""

def _extract_port_from_text(text, kind):
    pats = []
    if kind == "loading":
        pats = [r"Port\s+of\s+Loading\s*(?:\([^)]*\))?\s*[:.\-]\s*([^\n|]+)",
                r"\bPOL\b\s*[:.\-]\s*([^|\n]+)"]
    else:
        pats = [r"Port\s+of\s+Discharge\s*(?:\([^)]*\))?\s*[:.\-]\s*([^\n|]+)",
                r"\bPOD\b\s*[:.\-]\s*([^|\n]+)"]
    for p in pats:
        m = re.search(p, text or "", re.I)
        if m:
            val = _clean_port(_clean_rest(m.group(1)))
            if _v_port(val): return val
    return ""

def _extract_payment_terms(text):
    m = re.search(r"Payment\s+Terms?\s*[:.\-]\s*([^\n|]+)", text or "", re.I)
    if m:
        val = _clean_rest(m.group(1))
        if re.search(r"(%|L/C|T/T|Sight|Irrevocable|Days?|Advance|D/P|D/A|Cash|Net)", val, re.I):
            return val
    return ""

def _extract_incoterms(text):
    rule = place = year = ""
    m = re.search(r"\b(EXW|FCA|FAS|FOB|CFR|CIF|CPT|CIP|DAP|DPU|DDP)\s+([A-Za-z][A-Za-z ,.'\-]{2,40}?)"
                  r"(?=\s+Incoterms|\s+20\d{2}|\n|\||INCOTERMS)", text or "", re.I)
    if m:
        rule, place = m.group(1).upper(), _clean_rest(m.group(2))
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
    m = re.search(
        r"SHIPPED\s+ON\s+BOARD[\s\S]{0,350}?"
        r"(?:Date\s*[:.\-]?\s*)?((?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\s+\d{1,2},?\s+\d{4})",
        text or "", re.I)
    return m.group(1) if m else ""

_NUM_WORDS = {"ONE": 1, "TWO": 2, "THREE": 3, "FOUR": 4, "FIVE": 5,
              "SIX": 6, "SEVEN": 7, "EIGHT": 8, "NINE": 9, "TEN": 10}

def _extract_originals_count(text):
    m = re.search(r"Number\s+of\s+Originals\s*[:.\-]?\s*([A-Za-z0-9]+)(?:\s*\((\d+)\))?", text or "", re.I)
    if not m: return ""
    if m.group(2): return m.group(2)
    w = m.group(1).upper()
    if w.isdigit(): return w
    return str(_NUM_WORDS.get(w, ""))

def _extract_country_dest_from_pod(text):
    m = re.search(r"Port\s+of\s+Discharge[^\n]*?,\s*([A-Za-z ]+?)(?:\s*\(|\s{2,}|$)", text or "", re.I)
    if m:
        c = m.group(1).strip()
        if 2 <= len(c) <= 40: return c
    m = re.search(r"\bPOD\s*[:.\-]\s*[^|\n]*?,\s*([A-Za-z ]+?)(?:\s{2,}|\||$)", text or "", re.I)
    if m:
        c = m.group(1).strip()
        if 2 <= len(c) <= 40: return c
    return ""

def _extract_packages_from_text(text):
    m = re.search(r"(\d+)\s+(?:WOODEN\s+)?(?:CRATES?|CARTONS?|PACKAGES?|PALLETS?|BOXES?|DRUMS?|BAGS?)\b",
                  text or "", re.I)
    return m.group(1) if m else ""

def _extract_marks_block(text):
    m = re.search(r"MARKS?\s*(?:&|AND)?\s*NUMBERS?\s*[\n:|-]*(.*?)(?=\n\s*(?:DIM\b|DIMENSION\b|CARTON|DESCRIPTION|TOTAL|$))",
                  text or "", re.I | re.S)
    if m:
        body = re.sub(r"\s+", " ", m.group(1)).strip(" :;,-|")
        body = _clean_marks(body)
        if body: return body
    return ""

# ================= public API =================
LABELS = {
    "invoice_number": ([
        r"Invoice\s*(?:No|Number|#|Num)\s*[:.\-]?",
        r"Commercial\s+Invoice\s*(?:No|Number|#)\s*[:.\-]?",
    ], _v_code),
    "pl_invoice_number": ([r"Invoice\s*(?:No|Number|#|Num)\s*[:.\-]?"], _v_code),
    "bl_invoice_ref": ([r"Invoice\s*(?:No|Number|#|Num)\s*[:.\-]?"], _v_code),
    "bl_number": ([
        r"(?:B/L|Bill\s+of\s+Lading)\s*(?:No|Number|#)\s*[:.\-]?",
        r"B\s*/\s*L\s*(?:No|Number|#)\s*[:.\-]?",
    ], _v_code),
    "po_number": ([
        r"(?:Buyer'?s?\s+)?P\.?O\.?\s*(?:No|Number|#)\s*[:.\-]?",
        r"Purchase\s+Order\s*(?:No|Number|#)?\s*[:.\-]?",
    ], _v_code),
    "invoice_date": ([
        r"Invoice\s+Date\s*[:.\-]?",
        r"\bDate\b\s*[:.\-]?",
    ], _v_date),
    "bl_date": ([
        r"Date\s+of\s+Issue\s*[:.\-]?",
        r"B/L\s+(?:Issue\s+)?Date\s*[:.\-]?",
        r"Shipped\s+on\s+Board\s*(?:Date)?\s*[:.\-]?",
    ], _v_date),
    "lc_number": ([r"(?:L/C|LC|Credit|Letter\s+of\s+Credit)\s*(?:No|Number|#)?\s*[:.\-]?"], _v_code),
    "vat_number": ([r"VAT\s*(?:No|Number|ID)?\s*[:.\-]?"],
                   lambda v: bool(re.search(r"[A-Z]{2}[A-Z0-9]{6,}", v))),
    "eori": ([r"EORI\s*(?:No|Number)?\s*[:.\-]?"],
             lambda v: bool(re.search(r"[A-Z]{2}[A-Z0-9]{6,}", v))),
    "vessel_name": ([r"Vessel\s*(?:/\s*Voyage|\s+Name)?\s*[:.\-]?"], lambda v: len(v) < 80 and bool(re.search(r"[A-Za-z]{2,}", v))),
    "voyage_number": ([r"Voyage\s*(?:No|Number|#)?\s*[:.\-]?", r"\bV\.\s*([0-9]{2,6}[A-Z]?)"],
                      lambda v: bool(re.fullmatch(r"[0-9]{2,6}[A-Z]?", v.strip()))),
    "country_of_origin": ([r"Country\s+of\s+Origin\s*[:.\-]?", r"Made\s+in\s*[:.\-]?"],
                          lambda v: 2 <= len(v.strip()) <= 60),
    "country_of_destination": ([r"Country\s+of\s+Destination\s*[:.\-]?"], lambda v: 2 <= len(v.strip()) <= 60),
    "container_number": ([r"Container\s*(?:No|Number|#)?\s*[:.\-]?", r"\b([A-Z]{4}\d{7})\b"],
                         lambda v: bool(_CONTAINER_RE.search(v))),
    "seal_number": ([r"Seal\s*(?:No|Number|#)?\s*[:.\-]?"], _v_seal),
    "freight_terms": ([r"Freight\s*(?:Terms?)?\s*[:.\-]?", r"Ocean\s+Freight\s*(?:\([^)]*\))?\s*[:.\-]?"], _v_freight),
    "port_of_loading": ([r"Port\s+of\s+Loading\s*(?:\([^)]*\))?\s*[:.\-]?", r"\bPOL\b\s*[:.\-]?"], _v_port),
    "port_of_discharge": ([r"Port\s+of\s+Discharge\s*(?:\([^)]*\))?\s*[:.\-]?", r"\bPOD\b\s*[:.\-]?"], _v_port),
    "place_of_delivery": ([r"Place\s+of\s+Delivery\s*[:.\-]?"], _v_port),
    "notify_party": ([r"Notify\s*(?:Party)?\s*(?:/\s*Address)?\s*[:.\-]?"], _v_name),
    "consignee": ([r"Consignee\s*(?:\([^)]*\))?\s*[:.\-]?", r"TO\s+THE\s+ORDER\s+OF\s+"], _v_consignee),
    "buyer_name": ([r"(?:TO\s*\(\s*APPLICANT\s*/\s*BUYER\s*\)|Buyer|Bill\s+To|Sold\s+To)\s*[:.\-]?"], _v_name),
    "seller_name": ([r"(?:Seller|Shipper\s*/\s*Exporter|Exporter|Beneficiary\s*:)\s*[:.\-]?"], _v_name),
    "shipper_name": ([r"Shipper\s*(?:/\s*Exporter)?\s*(?!'S)\s*[:.\-]?"], _v_name),
    "bank_name": ([r"Issuing\s+Bank\s*[:.\-]?", r"Negotiating\s+Bank\s*[:.\-]?", r"Bank\s+Name\s*[:.\-]?"], _v_name),
    "total_amount": ([
        r"TOTAL\s+INVOICE\s+VALUE\s*[:.\-]?",
        r"TOTAL\s+CIF\s+[A-Za-z ]+\s*\([A-Z]{3}\)\s*\|?\s*",
        r"Grand\s+Total\s*[:.\-]?", r"Invoice\s+Total\s*[:.\-]?", r"Total\s+Value\s*[:.\-]?",
    ], _v_money),
    "currency": ([r"Currency\s*[:.\-]?", r"Total\s+Amount\s*\(([A-Z]{3})\)", r"\b(USD|EUR|GBP|CNY|JPY|AED|SAR|INR)\b"], _v_cur),
    "gross_weight": ([r"(?:Total\s+)?Gross\s*Weight\s*(?:\([^)]*\))?\s*[:.\-]?", r"Gross\s*Wt\s*[:.\-]?"], _v_num),
    "net_weight": ([r"(?:Total\s+)?Net\s*Weight\s*(?:\([^)]*\))?\s*[:.\-]?", r"Net\s*Wt\s*[:.\-]?"], _v_num),
    "number_of_packages": ([r"Total\s+Packages\s*[:.\-]?"], _v_num),
    "cbm": ([r"Total\s+Measurement\s*(?:\([^)]*\))?\s*[:.\-]?", r"(?:Measurement|Volume|CBM)\s*(?:\([^)]*\))?\s*[:.\-]?"], _v_num),
    "hs_code": ([r"HS\s*Code\s*[:.\-]?", r"HS\s*[:.\-]?", r"\b(\d{4}(?:\.\d{2}){1,3})\b"], _v_hs),
    "quantity": ([r"(?:Quantity|Qty)\s*[:.\-]?"], _v_num),
    "payment_terms": ([r"Payment\s+Terms?\s*[:.\-]?"], lambda v: 3 <= len(v.strip()) <= 120),
    "insurance_amount": ([r"(?:Marine\s+)?Insurance\s*(?:Amount|Value)?\s*(?:\([^)]*\))?\s*[:.\-]?\s*(?:USD|EUR|GBP|CNY)?\s*"], _v_num),
    "marks_and_numbers": ([r"(?:Shipping\s+)?Marks?\s*(?:(?:&|and)\s*Numbers?)?\s*[:.\-]?"], None),
    "goods_description": ([r"Description\s+of\s+Goods\s*[:.\-]?", r"Goods\s+Description\s*[:.\-]?"], None),
}

NUMERIC = {"total_amount","gross_weight","net_weight","cbm","number_of_packages","quantity","insurance_amount"}
_CODE_FIELDS = {"invoice_number","pl_invoice_number","bl_invoice_ref","bl_number","po_number","lc_number"}

def _clean_date(v):
    m = re.search(r"(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\s+\d{1,2},?\s+\d{4}", v or "", re.I)
    return m.group(0) if m else (v or "").strip()

def extract_fields(text):
    text = text or ""
    lines = _lines(text)
    is_bl = bool(re.search(r"BILL\s+OF\s+LADING", text, re.I))
    out = {}

    def setf(k, v, src, conf=0.95):
        out[k] = {"value": v if v else "MISSING", "source": (src or "")[:200],
                  "confidence": conf if v else 0.0}

    # 1) Table-aware fields first
    tables = _parse_tables(lines)
    tf, carton_rows, line_items = _fields_from_tables(tables)

    # 2) Label fallback
    for k, (labs, val) in LABELS.items():
        if k == "bl_date" and not is_bl:
            v, src = None, None
        elif k == "invoice_date" and is_bl:
            v, src = None, None
        else:
            v, src = _label_value(lines, labs, val)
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
            elif k == "currency":
                v = v.upper()
            elif k == "voyage_number":
                m = re.search(r"[0-9]{2,6}[A-Z]?", v); v = m.group(0) if m else v
            elif k == "vessel_name":
                v, _ = _split_vessel_voyage(v)
            elif k in ("invoice_date","bl_date"):
                v = _clean_date(v)
            elif k in _CODE_FIELDS:
                v = re.sub(r"\s*\([^)]*\)", "", v).strip()
                m = re.match(r"([A-Za-z0-9][A-Za-z0-9\-/_.]{2,})", v)
                if m: v = m.group(1)
            elif k in ("buyer_name","seller_name","shipper_name","consignee","notify_party","bank_name"):
                v = _complete_company(v, lines)
            elif k in ("port_of_loading","port_of_discharge","place_of_delivery"):
                v = _clean_port(v)
        setf(k, v, src)

    # 3) Override with table values (authoritative)
    for k, v in tf.items():
        if v not in (None, ""):
            setf(k, v, "table column", 0.95)

    # 4) Specialized deterministic extractors
    # --- seal (always label-anchored, never container) ---
    seal = _extract_seal_from_text(text)
    if seal: setf("seal_number", seal, "Seal label", 0.95)
    elif out.get("seal_number", {}).get("value") != "MISSING":
        sv = out["seal_number"]["value"]
        if _CONTAINER_RE.fullmatch(sv): setf("seal_number", None, None, 0)

    # --- container number fallback ---
    if out.get("container_number", {}).get("value") == "MISSING":
        m = _CONTAINER_RE.search(text)
        if m: setf("container_number", m.group(0), "ISO 6346 pattern", 0.95)

    # --- vessel/voyage normalization across all docs ---
    vn = out.get("vessel_name", {}).get("value")
    if vn and vn != "MISSING":
        vessel, voyage = _split_vessel_voyage(vn)
        setf("vessel_name", vessel, "normalized", 0.95)
        if voyage and out.get("voyage_number", {}).get("value") == "MISSING":
            setf("voyage_number", voyage, "from vessel", 0.95)
    if out.get("voyage_number", {}).get("value") == "MISSING":
        m = re.search(r"\bV\.\s*([0-9]{2,6}[A-Z]?)", text)
        if m: setf("voyage_number", m.group(1), "V. pattern", 0.95)

    # --- ports via explicit text if table didn't ---
    if out.get("port_of_loading", {}).get("value") == "MISSING":
        p = _extract_port_from_text(text, "loading")
        if p: setf("port_of_loading", p, "Port of Loading label", 0.95)
    if out.get("port_of_discharge", {}).get("value") == "MISSING":
        p = _extract_port_from_text(text, "discharge")
        if p: setf("port_of_discharge", p, "Port of Discharge label", 0.95)
    for k in ("port_of_loading","port_of_discharge"):
        if out.get(k, {}).get("value") != "MISSING":
            out[k]["value"] = _clean_port(out[k]["value"])

    # --- payment terms strict ---
    pt = _extract_payment_terms(text)
    if pt: setf("payment_terms", pt, "Payment Terms label", 0.95)
    elif out.get("payment_terms", {}).get("value") != "MISSING":
        pv = out["payment_terms"]["value"]
        if not re.search(r"(%|L/C|T/T|Sight|Irrevocable|Days?|Advance|D/P|D/A|Cash|Net)", pv, re.I):
            setf("payment_terms", None, None, 0)

    # --- incoterms breakdown ---
    rule, place, year = _extract_incoterms(text)
    if not rule and out.get("incoterms", {}).get("value") not in (None, "MISSING"):
        rule, place, year = _split_incoterms_fallback(out["incoterms"]["value"], text)
    if rule:
        setf("incoterms", f"{rule} {place}".strip(), "Incoterms", 0.95)
        setf("incoterms_rule", rule, "parsed", 0.95)
        setf("incoterms_named_place", place, "parsed", 0.95)
    if year: setf("incoterms_year", year, "Incoterms year", 0.95)

    # --- insurance clauses/pct ---
    clauses, pct = _extract_insurance(text)
    setf("insurance_clauses", clauses, "ICC pattern", 0.95 if clauses else 0)
    setf("insurance_percentage", pct, "insurance %", 0.95 if pct else 0)

    # --- on-board date ---
    ob = _extract_on_board_date(text)
    setf("on_board_date", ob, "Shipped on Board", 0.95 if ob else 0)

    # --- originals count ---
    oc = _extract_originals_count(text)
    setf("originals_count", oc, "Number of Originals", 0.95 if oc else 0)

    # --- country of destination derive ---
    if out.get("country_of_destination", {}).get("value") == "MISSING":
        cd = _extract_country_dest_from_pod(text)
        if cd: setf("country_of_destination", cd, "from POD", 0.9)

    # --- packages from text if still missing (BL) ---
    if out.get("number_of_packages", {}).get("value") == "MISSING":
        pk = _extract_packages_from_text(text)
        if pk: setf("number_of_packages", pk, "crates pattern", 0.9)
    if out.get("quantity", {}).get("value") == "MISSING" and is_bl:
        pk = _extract_packages_from_text(text)
        if pk: setf("quantity", pk, "crates pattern", 0.9)

    # --- marks & goods description ---
    if out.get("marks_and_numbers", {}).get("value") == "MISSING":
        mk = _extract_marks_block(text)
        if mk: setf("marks_and_numbers", mk, "MARKS & NUMBERS block", 0.9)
    if out.get("marks_and_numbers", {}).get("value") != "MISSING":
        cleaned_mk = _clean_marks(out["marks_and_numbers"]["value"])
        if cleaned_mk: setf("marks_and_numbers", cleaned_mk, "cleaned marks", 0.95)

    # goods description cleanup / block fallback
    if out.get("goods_description", {}).get("value") != "MISSING":
        gd = _clean_goods_description(out["goods_description"]["value"], is_bl=is_bl)
        if gd and not _HEADER_CELL_REJECT.match(gd):
            setf("goods_description", gd, "cleaned description", 0.95)
        else:
            setf("goods_description", None, None, 0)
    if out.get("goods_description", {}).get("value") == "MISSING":
        v, s = _block(text, r"Description\s+of\s+Goods\s*[:\n|]")
        if v:
            gd = _clean_goods_description(v, is_bl=is_bl)
            if gd: setf("goods_description", gd, s, 0.85)
    if carton_rows:
        out["carton_rows"] = {"value": carton_rows, "source": "PL table", "confidence": 0.95}
        out["dimensions"] = {"value": [
            {"carton_no": r["carton_no"], "raw": r["dimensions_raw"],
             "cbm_row": r["cbm"], "computed_cbm": (r["dimensions"] or {}).get("computed_cbm")}
            for r in carton_rows], "source": "PL table", "confidence": 0.95}
        out["carton_cbm_sum"] = {"value": round(sum(float(r["cbm"] or 0) for r in carton_rows), 2),
                                 "source": "PL sum", "confidence": 0.95}
    else:
        out["carton_rows"] = {"value": "MISSING", "source": "", "confidence": 0.0}
        out["dimensions"] = {"value": "MISSING", "source": "", "confidence": 0.0}

    if line_items:
        out["line_items"] = {"value": line_items, "source": "invoice table", "confidence": 0.95}
    else:
        out["line_items"] = {"value": "MISSING", "source": "", "confidence": 0.0}

    # container type
    m = re.search(r"\b(20'?\s*(?:GP|DV|HC|RF)|40'?\s*(?:GP|DV|HC|RF|HQ))\b", text, re.I)
    setf("container_type", m.group(1).upper().replace(" ", "") if m else "", "pattern", 0.95 if m else 0)

    # ensure keys
    for k in list(LABELS.keys()) + [
        "arabic_description","incoterms","incoterms_rule","incoterms_named_place",
        "incoterms_year","insurance_clauses","insurance_percentage","on_board_date",
        "originals_count","carton_rows","dimensions","carton_cbm_sum","line_items",
        "container_type","country_of_destination"
    ]:
        out.setdefault(k, {"value": "MISSING", "source": "", "confidence": 0.0})

    return out

def _split_incoterms_fallback(val, text):
    m = re.match(r"^(EXW|FCA|FAS|FOB|CFR|CIF|CPT|CIP|DAP|DPU|DDP)\s*(.*)$", val or "", re.I)
    if not m: return "", "", ""
    rule, place = m.group(1).upper(), _clean_rest(m.group(2))
    ym = re.search(r"Incoterms\s*[®®]?\s*(20\d{2})", text or "", re.I)
    return rule, place, (ym.group(1) if ym else "")

def clean_value(field, raw):
    return _num(raw) if field in NUMERIC else (raw or "").strip()

PATTERNS = {k: v[0] for k, v in LABELS.items()}