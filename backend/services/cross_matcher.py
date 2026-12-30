"""FalcTrust — cross_matcher.py (v2.2).
Cross-document comparison engine. Reads extracted[slot] (flat field map OR full
pipeline result with nested "fields"). Emits checks/errors per R4, honours
RULE_SCOPE isolation (R1/R2), disabled/CORE rules (R3), single RULE_FNS (R5),
never-raise (R6), preserved legacy behaviour (R7), mandated logging (R8) and
offline self-tests (R9). SKIP never pushes status to REVIEW and contributes 0
to risk_score.

v2.2 (minimal — only these two changes over v2.1):
  1. _parse_date accepts dot-day / dot-month / dot-year formats so
     "November 15. 2026" and "November 20, 2026" both parse and
     X05_DATE_HIERARCHY actually runs.
  2. _consignee emits WARNING (To-Order L/C) when the B/L consignee starts with
     or contains TO ORDER / TO THE ORDER OF / TO ORDER OF / OR ORDER, or when
     the B/L carries consignee_to_order. CRITICAL_FAIL only for two differing
     normal company names (UCP 600 Art 14(d) endorsement chain).
Everything else (RULE_SCOPE, disabled logic, marks_and_numbers plural,
_PKG_SYNON CRATE/CRATES, _voy, risk math, _derive, dedup, TITLES, FIELD_LABEL)
is unchanged from v2.1.

ROLLBACK: keep cross_matcher.py.bak; single-file swap restores v2.1.
"""
import re
import logging
from datetime import datetime, timezone

logger = logging.getLogger(__name__)

try:
    from backend.services.rules_registry import RULES as _REG, CORE_RULES
except Exception:
    try:
        from services.rules_registry import RULES as _REG, CORE_RULES
    except Exception:
        _REG = []
        CORE_RULES = set()

if not isinstance(CORE_RULES, set):
    CORE_RULES = set(CORE_RULES or [])

try:
    from rapidfuzz import fuzz as _fuzz
except Exception:
    _fuzz = None

DOC_ALIAS = {"INV": "invoice", "PL": "packing_list", "BL": "bill_of_lading"}
DOC_NAMES = {"invoice": "Commercial Invoice", "packing_list": "Packing List",
             "bill_of_lading": "Bill of Lading"}
ALL_DOCS = ("invoice", "packing_list", "bill_of_lading")

# R1/R2: explicit document scope per rule. Cross rules need >=2 of a 3-doc scope,
# every doc of a 1/2-doc scope, and the single doc of a 1-doc scope.
RULE_SCOPE = {
    "DOCUMENTS_PRESENT": ALL_DOCS,
    "PRESENCE_INVOICE": ("invoice",),
    "PRESENCE_INVOICE_SECONDARY": ("invoice",),
    "PRESENCE_PACKING_LIST": ("packing_list",),
    "PRESENCE_PACKING_LIST_SECONDARY": ("packing_list",),
    "PRESENCE_BILL_OF_LADING": ("bill_of_lading",),
    "PRESENCE_BILL_OF_LADING_SECONDARY": ("bill_of_lading",),
    "X05_DATE_HIERARCHY": ALL_DOCS,
    "X05_PRESENTATION_PERIOD": ("bill_of_lading",),
    "X08_GROSS_WEIGHT": ALL_DOCS,
    "X09_NET_WEIGHT": ALL_DOCS,
    "X04_INVOICE_REF": ALL_DOCS,
    "X13_SEAL": ("bill_of_lading",),
    "X12_CONTAINER": ("bill_of_lading",),
    "X16_HS_CODE": ALL_DOCS,
    "X18_INCOTERMS_FREIGHT": ("invoice", "bill_of_lading"),
    "X21_LINE_MATH": ("invoice",),
    "X01_SHIPPER": ALL_DOCS,
    "X02_CONSIGNEE": ALL_DOCS,
    "X03_NOTIFY": ALL_DOCS,
    "X06_POL": ALL_DOCS,
    "X07_POD": ALL_DOCS,
    "X10_PACKAGE_COUNT": ALL_DOCS,
    "X11_CBM": ALL_DOCS,
    "X11_CBM_INTERNAL": ("packing_list",),
    "X14_VESSEL": ALL_DOCS,
    "X14_VOYAGE": ALL_DOCS,
    "X17_MARKS": ALL_DOCS,
    "X15_DESCRIPTION": ALL_DOCS,
    "QUANTITY_CONSISTENCY": ("invoice", "packing_list"),
    "X19_SHIPPER_ADDRESS": ALL_DOCS,
    "X19_CONSIGNEE_ADDRESS": ALL_DOCS,
    "X20_PARTY_CONTACT": ALL_DOCS,
    "X22_CARTON_RANGES": ("packing_list",),
    "X23_DIMENSIONS_CBM": ("packing_list",),
}

_FALLBACK_DOCS = {
    "DOCUMENTS_PRESENT": "INV+PL+BL",
    "PRESENCE_INVOICE": "INV", "PRESENCE_INVOICE_SECONDARY": "INV",
    "PRESENCE_PACKING_LIST": "PL", "PRESENCE_PACKING_LIST_SECONDARY": "PL",
    "PRESENCE_BILL_OF_LADING": "BL", "PRESENCE_BILL_OF_LADING_SECONDARY": "BL",
}

TITLES = {
    "DOCUMENTS_PRESENT": "Documents Uploaded",
    "PRESENCE_INVOICE": "Commercial Invoice", "PRESENCE_INVOICE_SECONDARY": "Commercial Invoice (extra)",
    "PRESENCE_PACKING_LIST": "Packing List", "PRESENCE_PACKING_LIST_SECONDARY": "Packing List (extra)",
    "PRESENCE_BILL_OF_LADING": "Bill of Lading", "PRESENCE_BILL_OF_LADING_SECONDARY": "Bill of Lading (extra)",
    "X05_DATE_HIERARCHY": "Date Hierarchy", "X05_PRESENTATION_PERIOD": "B/L Presentation Age",
    "X08_GROSS_WEIGHT": "Gross Weight Match",
    "X09_NET_WEIGHT": "Net Weight Match",
    "X04_INVOICE_REF": "Invoice Reference",
    "X13_SEAL": "Seal Number",
    "X12_CONTAINER": "Container Number",
    "X16_HS_CODE": "HS Code",
    "X18_INCOTERMS_FREIGHT": "Incoterms vs Freight",
    "X21_LINE_MATH": "Invoice Line Math",
    "X01_SHIPPER": "Shipper Match",
    "X02_CONSIGNEE": "Consignee Match",
    "X03_NOTIFY": "Notify Party",
    "X06_POL": "Port of Loading",
    "X07_POD": "Port of Discharge",
    "X10_PACKAGE_COUNT": "Package Count",
    "X11_CBM": "CBM / Volume", "X11_CBM_INTERNAL": "CBM Internal Sum",
    "X14_VESSEL": "Vessel", "X14_VOYAGE": "Voyage",
    "X17_MARKS": "Shipping Marks",
    "X15_DESCRIPTION": "Goods Description",
    "QUANTITY_CONSISTENCY": "Quantity", "X19_SHIPPER_ADDRESS": "Shipper Address",
    "X19_CONSIGNEE_ADDRESS": "Consignee Address", "X20_PARTY_CONTACT": "Party Contact",
    "X22_CARTON_RANGES": "Carton Ranges", "X23_DIMENSIONS_CBM": "Dimensions vs CBM",
}

FIELD_LABEL = {
    "invoice_number": "Invoice Number", "currency": "Currency", "hs_code": "HS Code", "incoterms": "Incoterms",
    "country_of_origin": "Country of Origin", "port_of_loading": "Port of Loading", "port_of_discharge": "Port of Discharge",
    "bl_number": "B/L Number", "bl_date": "B/L Date", "shipper": "Shipper", "vessel_name": "Vessel Name",
    "gross_weight": "Gross Weight", "net_weight": "Net Weight", "freight_terms": "Freight Terms",
    "notify_party": "Notify Party", "voyage_number": "Voyage Number", "cbm": "CBM",
    "container_number": "Container Number", "seal_number": "Seal Number", "number_of_packages": "Package Count",
    "marks_and_numbers": "Shipping Marks", "seller_name": "Shipper Name", "buyer_name": "Consignee Name",
    "total_amount": "Total Amount", "invoice_date": "Invoice Date", "packing_date": "Packing Date",
    "goods_description": "Goods Description", "quantity": "Quantity", "seller_address": "Shipper Address",
    "buyer_address": "Consignee Address", "seller_contact": "Shipper Contact", "consignee": "Consignee",
}

_UNIT_KG = {"KG": 1.0, "KGS": 1.0, "KILOGRAMS": 1.0, "MT": 1000.0, "T": 1000.0,
            "TONS": 1000.0, "TONNES": 1000.0, "LB": 0.453592, "LBS": 0.453592,
            "LBR": 0.453592, "G": 0.001, "GR": 0.001}

_PKG_SYNON = {"CARTON": "CARTON", "CARTONS": "CARTON", "CTN": "CARTON", "CTNS": "CARTON",
              "BOX": "CARTON", "BOXES": "CARTON", "PACKAGE": "CARTON", "PACKAGES": "CARTON",
              "PKGS": "CARTON", "CRATE": "CARTON", "CRATES": "CARTON",
              "PCS": "PCS", "PIECES": "PCS", "BAG": "BAG", "BAGS": "BAG",
              "DRUM": "DRUM", "DRUMS": "DRUM", "PALLET": "PALLET", "PALLETS": "PALLET",
              "ROLL": "ROLL", "ROLLS": "ROLL"}

_SUFFIX_MAP = {"CO": "COMPANY", "COMP": "COMPANY", "LTD": "LIMITED", "LLC": "LIMITED",
               "LLP": "LIMITED", "PLC": "LIMITED", "PVT": "PRIVATE"}
_STOP = {"PORT", "OF", "THE", "AND"}
# v2.2: dot-day / dot-month / dot-year formats appended (legacy order preserved).
_DATE_FMTS = ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%d %b %Y", "%b %d, %Y", "%d-%b-%Y",
              "%Y/%m/%d", "%d %B %Y", "%B %d, %Y",
              "%B %d. %Y", "%b %d. %Y", "%B %d %Y", "%b %d %Y", "%d.%m.%Y", "%Y.%m.%d")
_ORD = {"CRITICAL_FAIL": 2, "WARNING": 1, "PASS": 0, "SKIP": -1}

# Official ISO 6346 letter values (multiples of 11 skipped).
_ISO6346_LETTERS = {"A": 10, "B": 12, "C": 13, "D": 14, "E": 15, "F": 16, "G": 17,
                    "H": 18, "I": 19, "J": 20, "K": 21, "L": 23, "M": 24, "N": 25,
                    "O": 26, "P": 27, "Q": 28, "R": 29, "S": 30, "T": 31, "U": 32,
                    "V": 34, "W": 35, "X": 36, "Y": 37, "Z": 38}


def _human(msg: str) -> str:
    """Replace snake_case field tokens with human labels (preserved)."""
    return re.sub(r"[a-z][a-z0-9]*(?:[a-z0-9]+)+",
                  lambda m: FIELD_LABEL.get(m.group(0), m.group(0)), str(msg))


def norm(s: object) -> str:
    """Uppercase alnum-space normalisation (preserved)."""
    return re.sub(r"\s+", " ", re.sub(r"[^A-Z0-9 ]", " ", str(s).upper())).strip()


def _non_latin(s: object) -> bool:
    """True if value carries non-Latin script => rule must SKIP, not guess."""
    return bool(re.search(r"[^\x00-\x7F]", str(s)))


def _words(s: object) -> list:
    out, cur = [], ""
    for ch in str(s):
        if ch.isalpha():
            cur += ch
        else:
            if cur:
                out.append(cur)
                cur = ""
    if cur:
        out.append(cur)
    return out


def _unit_of(s: object) -> str:
    for w in reversed(_words(s)):
        u = w.upper()
        if u in _UNIT_KG or u in _PKG_SYNON:
            return u
    return ""


def num(s: object) -> float:
    """Locale-tolerant numeric parse (preserved)."""
    try:
        txt = str(s)
        start = -1
        for j, ch in enumerate(txt):
            if ch in "0123456789":
                start = j
                break
        if start < 0:
            return 0.0
        neg = "-" in txt[:start]
        end = start
        for j in range(start, len(txt)):
            if txt[j] in "0123456789.,":
                end = j + 1
            else:
                break
        v_str = txt[start:end]
        if "," in v_str and "." in v_str:
            v_str = (v_str.replace(".", "").replace(",", ".")
                     if v_str.rfind(",") > v_str.rfind(".") else v_str.replace(",", ""))
        elif "," in v_str:
            seg = v_str.split(",")
            v_str = (v_str.replace(",", "")
                     if (len(seg) > 1 and len(seg[-1]) == 3) else v_str.replace(",", "."))
        v = float(v_str)
        return -v if neg else v
    except Exception:
        return 0.0


def _get_raw(doc: dict, key: str):
    """Read a field from flat map OR nested pipeline 'fields' (contract tolerant)."""
    if not isinstance(doc, dict):
        return None
    if key in doc:
        return doc[key]
    nested = doc.get("fields")
    if isinstance(nested, dict):
        return nested.get(key)
    return None


def gv(doc: dict, key: str) -> str:
    """String value of a field, '' when absent/MISSING (never raises)."""
    if not doc:
        return ""
    f = _get_raw(doc, key)
    v = f.get("value") if isinstance(f, dict) else f
    return "" if v in (None, "MISSING") else str(v).strip()


def vals(d: dict, key: str, docs: tuple = ALL_DOCS) -> list:
    out = []
    for k in docs:
        if k in d:
            v = gv(d[k], key)
            if v:
                out.append((k, v))
    return out


def similar(a: object, b: object) -> bool:
    """Fallback equality when rapidfuzz unavailable (preserved)."""
    return norm(a) == norm(b)


def _norm_tokens(s: object) -> list:
    out = []
    for t in norm(s).split():
        t = _SUFFIX_MAP.get(t, t)
        if t in _STOP:
            continue
        out.append(t)
    return out


def fuzzy_grade(a: object, b: object, dest: str = "") -> tuple:
    """rapidfuzz token_set_ratio grading: >=85 PASS, 60-84 WARN, <60 FAIL."""
    ta, tb = _norm_tokens(a), _norm_tokens(b)
    if dest:
        dc = set(norm(dest).split())
        ta = [t for t in ta if t not in dc] or ta
        tb = [t for t in tb if t not in dc] or tb
    if not ta or not tb:
        return ("SKIP", 0.0)
    if ta == tb:
        return ("PASS", 100.0)
    sa, sb = set(ta), set(tb)
    if sa <= sb or sb <= sa:
        return ("PASS", 100.0)
    if _fuzz:
        r = float(_fuzz.token_set_ratio(" ".join(ta), " ".join(tb)))
    else:
        r = 100.0 * len(sa & sb) / max(len(sa), len(sb), 1)
    if r >= 85:
        return ("PASS", r)
    if r >= 60:
        return ("WARN", r)
    return ("FAIL", r)


def _voy(t: object) -> str:
    """Strip VOYAGE/VOY/NO prefixes and a leading V-digit token prefix."""
    t = norm(t)
    for p in ("VOYAGE", "VOY", "NO"):
        if t.startswith(p):
            t = t[len(p):]
            break
    t = t.strip()
    t = re.sub(r"^V[\s.\-]*(?=\d)", "", t)
    return t.strip()


def _parse_date(s: object) -> tuple:
    """Multi-format date parse with day/month ambiguity flag (v2.2: dot formats)."""
    s = str(s).strip()
    for cand in (s, s[:10]):
        for fmt in _DATE_FMTS:
            try:
                dt = datetime.strptime(cand, fmt)
                amb = False
                if fmt in ("%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y"):
                    alt = (fmt.replace("%d/%m", "%m/%d").replace("%d-%m", "%m-%d")
                           .replace("%d.%m", "%m.%d"))
                    try:
                        amb = datetime.strptime(cand, alt) != dt
                    except Exception:
                        amb = False
                return dt, amb
            except Exception:
                continue
    return None, False


def _iso6346_ok(cn: str) -> bool:
    """ISO 6346 shape + check-digit validation for container numbers."""
    cn = re.sub(r"[^A-Z0-9]", "", str(cn).upper())
    if not re.fullmatch(r"[A-Z]{4}\d{7}", cn):
        return False
    vals = []
    for ch in cn[:10]:
        if ch.isdigit():
            vals.append(int(ch))
        else:
            vals.append(_ISO6346_LETTERS.get(ch, 0))
    return (sum(v * (2 ** i) for i, v in enumerate(vals)) % 11 % 10) == int(cn[10])


def _is_to_order(s: object) -> bool:
    """v2.2: To-Order L/C consignee detection on normalised text."""
    n = norm(s)
    return ("TO ORDER" in n) or ("TO THE ORDER" in n) or ("OR ORDER" in n)


def _present_docs(extracted_data: dict) -> set:
    """Docs with at least one real field (ignore_keys preserved)."""
    present = set()
    ignore_keys = {"metadata", "file_name", "page_count", "source", "confidence",
                   "raw_text", "ocr_confidence", "file_size", "upload_time", "doc_type"}
    for key in ALL_DOCS + ("air_waybill",):
        d = extracted_data.get(key)
        if isinstance(d, dict):
            has_data = False
            for k, v in d.items():
                if k in ignore_keys:
                    continue
                if k == "fields" and isinstance(v, dict) and v:
                    has_data = True
                    break
                val = v.get("value") if isinstance(v, dict) else v
                if val not in (None, "", []):
                    has_data = True
                    break
            if has_data:
                present.add(key)
            elif key in extracted_data and isinstance(d, dict):
                present.add(key)
    return present


def _presence(doc_key: str, keys: list, sev: str, rid: str):
    def fn(d, txt, dest, add):
        doc = d.get(doc_key)
        if not doc:
            return
        missing = [k for k in keys if not gv(doc, k)]
        if missing:
            add(rid, sev, f"{DOC_NAMES[doc_key]} missing: {', '.join(missing)}.")
        else:
            add(rid, "PASS", f"{DOC_NAMES[doc_key]} mandatory fields present.")
    return fn


def _presentation(d, txt, dest, add):
    bl = d.get("bill_of_lading")
    if not bl:
        return
    s = gv(bl, "bl_date") or gv(bl, "shipped_on_board_date")
    if not s:
        return
    dt, _ = _parse_date(s)
    if not dt:
        return
    age = (datetime.now(timezone.utc).replace(tzinfo=None) - dt).days
    if age > 21:
        add("X05_PRESENTATION_PERIOD", "WARNING",
            f"B/L is {age} days old (>21) - stale presentation risk (UCP 600 Art 14c).")
    else:
        add("X05_PRESENTATION_PERIOD", "PASS", f"B/L age {age} days within 21-day presentation window.")


def _freight(d, txt, dest, add):
    inc = norm(gv(d.get("invoice"), "incoterms"))
    is_air = "air_waybill" in d and "bill_of_lading" not in d
    transport = d.get("air_waybill") if is_air else d.get("bill_of_lading")
    fr = norm(gv(transport, "freight_terms"))
    if not inc or not fr:
        return
    prepaid = {"CIF", "CFR", "CPT", "CIP", "DAP", "DPU", "DDP"}
    collect = {"FOB", "EXW", "FCA", "FAS"}
    term = inc.split()[0] if inc else ""
    expect = "PREPAID" if term in prepaid else ("COLLECT" if term in collect else "")
    if not expect:
        return
    if expect in fr:
        add("X18_INCOTERMS_FREIGHT", "PASS", f"Incoterm {term} correctly matches freight {fr}.")
    else:
        doc_name = "AWB" if is_air else "B/L"
        add("X18_INCOTERMS_FREIGHT", "CRITICAL_FAIL",
            f"Incoterm {term} requires {expect} but {doc_name} shows {fr}.")


def _line_math(d, txt, dest, add):
    inv = d.get("invoice")
    if not inv:
        return
    lines = _get_raw(inv, "line_items") or []
    if not isinstance(lines, list) or not lines:
        return
    total = 0.0
    bad = []
    for i, ln in enumerate(lines, 1):
        if not isinstance(ln, dict):
            continue
        q = num(ln.get("quantity", 0))
        p = num(ln.get("unit_price", 0))
        ext = num(ln.get("amount", ln.get("extended_value", 0)))
        if q and p and ext and abs(q * p - ext) > 0.01 * max(ext, 1):
            bad.append(i)
        total += ext or q * p
    stated = num(gv(inv, "total_amount"))
    if bad:
        add("X21_LINE_MATH", "CRITICAL_FAIL", f"Line(s) {bad}: qty x price != extended value.")
    elif stated and abs(total - stated) > 0.01 * max(stated, 1):
        add("X21_LINE_MATH", "CRITICAL_FAIL", f"Line sum {total:.2f} != invoice total {stated:.2f}.")
    else:
        add("X21_LINE_MATH", "PASS", "Invoice line math consistent (qty x price = value; sum = total).")


def _cbm_internal(d, txt, dest, add):
    pl = d.get("packing_list")
    if not pl:
        return
    rows = _get_raw(pl, "carton_rows") or []
    stated = num(gv(pl, "cbm"))
    if not rows or not stated:
        return
    s = sum(num(r.get("cbm", 0)) for r in rows if isinstance(r, dict))
    if s and abs(s - stated) > 0.01 * max(stated, 1):
        add("X11_CBM_INTERNAL", "WARNING", f"Sum of per-carton CBM {s:.2f} != stated {stated:.2f}.")
    else:
        add("X11_CBM_INTERNAL", "PASS", f"Per-carton CBM sum {s:.2f} consistent with stated total.")


def _carton_ranges(d, txt, dest, add):
    pl = d.get("packing_list")
    if not pl:
        return
    ranges = _get_raw(pl, "carton_ranges") or []
    stated = num(gv(pl, "number_of_packages"))
    if not ranges or not stated:
        return
    s = 0
    for r in ranges:
        if isinstance(r, dict):
            s += max(0, num(r.get("to", 0)) - num(r.get("from", 0)) + 1)
    if s and s != stated:
        add("X22_CARTON_RANGES", "WARNING", f"Carton range sum {s} != stated packages {stated}.")
    else:
        add("X22_CARTON_RANGES", "PASS", f"Carton ranges sum {s} equals stated total.")


def _dims_cbm(d, txt, dest, add):
    pl = d.get("packing_list")
    if not pl:
        return
    rows = _get_raw(pl, "carton_rows") or []
    stated = num(gv(pl, "cbm"))
    if not rows or not stated:
        return
    derived = 0.0
    for r in rows:
        if isinstance(r, dict):
            l, w, h = num(r.get("length", 0)), num(r.get("width", 0)), num(r.get("height", 0))
            cnt = num(r.get("count", 1)) or 1
            if l and w and h:
                derived += (l * w * h / 1e6) * cnt
    if derived and abs(derived - stated) > 0.05 * max(stated, 1):
        add("X23_DIMENSIONS_CBM", "WARNING", f"Dimension-derived CBM={derived:.2f} differs from stated {stated:.2f}.")
    else:
        add("X23_DIMENSIONS_CBM", "PASS", f"Dimension-derived CBM={derived:.2f} consistent.")


def _consignee(d, txt, dest, add):
    """v2.2: To-Order B/L consignee is a WARNING (UCP 600), never CRITICAL_FAIL."""
    bl = d.get("bill_of_lading")
    if bl and gv(bl, "consignee_to_order"):
        add("X02_CONSIGNEE", "WARNING",
            "To-Order L/C consignee detected - verify endorsement chain.")
        return
    vs = vals(d, "buyer_name")
    blc = gv(bl, "consignee")
    if blc:
        vs.append(("bill_of_lading", blc))
    if len(vs) < 2:
        return
    bk, bv = vs[0]
    for k, v in vs[1:]:
        if _non_latin(bv) or _non_latin(v):
            add("X02_CONSIGNEE", "SKIP", "consignee non-Latin script; manual verify.")
        elif _is_to_order(v) or _is_to_order(bv):
            add("X02_CONSIGNEE", "WARNING",
                "To-Order L/C consignee detected - verify endorsement chain.")
        elif norm(bv) == norm(v) or similar(bv, v):
            add("X02_CONSIGNEE", "PASS", f"Consignee consistent between {DOC_NAMES[bk]} and {DOC_NAMES[k]}.")
        else:
            add("X02_CONSIGNEE", "CRITICAL_FAIL", f"Consignee conflict: {bv} vs {v}.")


def _container_bl(d, txt, dest, add):
    """R1/R2: B/L-only ISO 6346 validation; never cross-compares invoice value."""
    bl = d.get("bill_of_lading")
    if not bl:
        return
    cn = gv(bl, "container_number")
    if not cn:
        add("X12_CONTAINER", "SKIP", "B/L container_number absent.")
        return
    if _non_latin(cn):
        add("X12_CONTAINER", "SKIP", "container non-Latin script; manual verify.")
    elif _iso6346_ok(cn):
        add("X12_CONTAINER", "PASS", f"B/L container {cn} valid ISO 6346.")
    else:
        add("X12_CONTAINER", "CRITICAL_FAIL", f"B/L container {cn} invalid ISO 6346 shape/checksum.")


def _seal_bl(d, txt, dest, add):
    """R1/R2: B/L-only seal presence; invoice seal-looking fields never satisfy it."""
    bl = d.get("bill_of_lading")
    if not bl:
        return
    seal = gv(bl, "seal_number")
    if not seal:
        add("X13_SEAL", "CRITICAL_FAIL", "B/L missing seal_number.")
        return
    if _non_latin(seal):
        add("X13_SEAL", "SKIP", "seal non-Latin script; manual verify.")
    elif re.fullmatch(r"[A-Z]{4}\d{7}", re.sub(r"[^A-Z0-9]", "", seal.upper())):
        add("X13_SEAL", "CRITICAL_FAIL", f"Seal {seal} looks like a container number (seal != container).")
    else:
        add("X13_SEAL", "PASS", f"B/L seal {seal} present and distinct from container.")


def _cross(rid, key, sev, numeric=False, tol=0.0, fuzzy=False, first6=False,
           unit=False, graded=False):
    def fn(d, txt, dest, add):
        vs = vals(d, key)
        if len(vs) < 2:
            return
        bk, bv = vs[0]
        for k, v in vs[1:]:
            if _non_latin(bv) or _non_latin(v):
                add(rid, "SKIP", f"{key} non-Latin script; manual verify.")
                continue
            if numeric:
                a, b = num(bv), num(v)
                ua, ub = (_unit_of(bv), _unit_of(v)) if unit else ("", "")
                if ua in _UNIT_KG and ub in _UNIT_KG:
                    a, b = a * _UNIT_KG[ua], b * _UNIT_KG[ub]
                elif unit and ua and ub and _PKG_SYNON.get(ua) != _PKG_SYNON.get(ub):
                    add(rid, "WARNING", f"{key} unit difference: {DOC_NAMES[bk]}={bv} vs {DOC_NAMES[k]}={v} - verify manually.")
                    continue
                base = max(abs(a), abs(b), 1)
                pct = abs(a - b) / base * 100.0
                if graded:
                    if pct <= 1:
                        add(rid, "PASS", f"{key} consistent between {DOC_NAMES[bk]} and {DOC_NAMES[k]}.")
                    elif pct <= 10:
                        add(rid, "WARNING", f"{key} differs {pct:.1f}%: {DOC_NAMES[bk]}={bv} vs {DOC_NAMES[k]}={v}.")
                    else:
                        add(rid, "CRITICAL_FAIL", f"{key} differs {pct:.1f}%: {DOC_NAMES[bk]}={bv} vs {DOC_NAMES[k]}={v}.")
                    continue
                ok = pct <= tol
            elif first6:
                da = "".join(ch for ch in bv if ch in "0123456789")
                db = "".join(ch for ch in v if ch in "0123456789")
                n = min(6, len(da), len(db))
                if n < 4:
                    continue
                ok = da[:n] == db[:n]
            elif fuzzy:
                g, r = fuzzy_grade(bv, v, dest)
                if g == "SKIP":
                    add(rid, "SKIP", f"{key} insufficient tokens; manual verify.")
                    continue
                if g == "PASS":
                    add(rid, "PASS", f"{key} consistent between {DOC_NAMES[bk]} and {DOC_NAMES[k]}.")
                    continue
                if g == "WARN":
                    add(rid, "WARNING", f"{key} wording variance ({r:.0f}%): {DOC_NAMES[bk]}={bv} vs {DOC_NAMES[k]}={v}.")
                    continue
                add(rid, sev, f"{key} mismatch: {DOC_NAMES[bk]}={bv} vs {DOC_NAMES[k]}={v}.")
                continue
            else:
                if key in ("container_number", "seal_number"):
                    sa, sb = set(norm(bv).split()), set(norm(v).split())
                    ok = bool(sa & sb) if (sa and sb) else norm(bv) == norm(v)
                elif key == "voyage_number":
                    ok = _voy(bv) == _voy(v)
                else:
                    ok = norm(bv) == norm(v)
            if ok:
                add(rid, "PASS", f"{key} consistent between {DOC_NAMES[bk]} and {DOC_NAMES[k]}.")
            else:
                add(rid, sev, f"{key} mismatch: {DOC_NAMES[bk]}={bv} vs {DOC_NAMES[k]}={v}.")
    return fn


def _date_hierarchy(d, txt, dest, add):
    inv_d = gv(d.get("invoice"), "invoice_date")
    pl_d = gv(d.get("packing_list"), "packing_date") or gv(d.get("packing_list"), "invoice_date")
    bl_d = gv(d.get("bill_of_lading"), "bl_date") or gv(d.get("bill_of_lading"), "shipped_on_board_date")
    parsed, amb = {}, set()
    for label, s in (("Invoice", inv_d), ("Packing List", pl_d), ("B/L", bl_d)):
        if s:
            dt, a = _parse_date(s)
            if dt:
                parsed[label] = dt
                if a:
                    amb.add(label)
    if "B/L" in parsed and ("Invoice" in parsed or "Packing List" in parsed):
        earlier = [l for l in ("Invoice", "Packing List") if l in parsed and parsed["B/L"] < parsed[l]]
        if earlier:
            if amb & (set(earlier) | {"B/L"}):
                add("X05_DATE_HIERARCHY", "WARNING", f"B/L date precedes {', '.join(earlier)} date but format is ambiguous - verify manually.")
            else:
                add("X05_DATE_HIERARCHY", "CRITICAL_FAIL", f"B/L date precedes {', '.join(earlier)} date (non-sequential timeline).")
        else:
            add("X05_DATE_HIERARCHY", "PASS", "Date hierarchy sequential.")


def _risk_score(failures: int, warnings: int) -> int:
    """R4: risk = min(100, failures*30 + warnings*10); SKIP contributes 0."""
    return min(100, failures * 30 + warnings * 10)


def _derive(checks: list) -> tuple:
    """R4: status/risk/summary from deduped checks; SKIP never forces REVIEW."""
    failures = sum(1 for c in checks if c["status"] == "CRITICAL_FAIL")
    warnings = sum(1 for c in checks if c["status"] == "WARNING")
    passed = sum(1 for c in checks if c["status"] == "PASS")
    skipped = sum(1 for c in checks if c["status"] == "SKIP")
    status = "FAILED" if failures > 0 else ("REVIEW" if warnings > 0 else "PASS")
    return status, _risk_score(failures, warnings), \
        {"passed": passed, "warnings": warnings, "failures": failures, "skipped": skipped}


def _docs_for(rid: str) -> set:
    for entry in _REG:
        if entry[0] == rid:
            return {DOC_ALIAS[t] for t in str(entry[2]).upper().split("+") if t in DOC_ALIAS}
    return {DOC_ALIAS[t] for t in _FALLBACK_DOCS.get(rid, "INV+PL+BL").split("+") if t in DOC_ALIAS}


def run_cross_match(extracted_data: dict, all_text: str = "",
                    destination_country: str = "", disabled_rules=None) -> dict:
    """R6 never-raise cross-match runner with scope isolation and SKIP semantics."""
    try:
        checks = []
        disabled = set(disabled_rules or [])

        def add(rid, status, message):
            title = TITLES.get(rid, rid.replace("_", " ").title())
            msg = _human(message)
            checks.append({"rule": title, "rule_id": rid, "field": title, "name": title,
                           "code": rid, "status": status, "message": msg, "confidence": 1.0})
            logger.info("[cross] Rule %s: %s (%s)", rid, status, msg[:90])

        data = extracted_data if isinstance(extracted_data, dict) else {}
        present = _present_docs(data)
        air_only = "air_waybill" in data and "bill_of_lading" not in data
        missing = [DOC_NAMES[k] for k in ALL_DOCS if k not in present]
        if air_only:
            missing = [name for name in missing if name != DOC_NAMES["bill_of_lading"]]
        if missing:
            add("DOCUMENTS_PRESENT", "WARNING", "Not uploaded: " + ", ".join(missing) + ".")
        else:
            add("DOCUMENTS_PRESENT", "PASS", "Required invoice, packing, and transport documents present.")
        if air_only:
            add("PRESENCE_AIR_WAYBILL", "PASS", "Air Waybill present; air transport mode selected.")

        try:
            from backend.services.rules_catalog import SUPERSEDED as _SUP
        except Exception:
            try:
                from services.rules_catalog import SUPERSEDED as _SUP
            except Exception:
                _SUP = set()

        for rid, fn in RULE_FNS.items():
            if rid in _SUP:
                continue
            if air_only and rid in {
                    "PRESENCE_BILL_OF_LADING", "PRESENCE_BILL_OF_LADING_SECONDARY",
                    "X05_PRESENTATION_PERIOD", "X12_CONTAINER", "X13_SEAL",
                    "X14_VESSEL", "X14_VOYAGE"}:
                continue
            if rid in disabled and rid not in CORE_RULES:
                logger.info("[cross] Rule %s disabled by user - skipped", rid)
                continue
            scope = (("invoice", "air_waybill")
                     if rid == "X18_INCOTERMS_FREIGHT" and air_only
                     else RULE_SCOPE.get(rid, ALL_DOCS))
            avail = tuple(k for k in scope if k in present)
            need = 1 if len(scope) == 1 else (2 if len(scope) >= 3 else len(scope))
            if len(avail) < need:
                add(rid, "SKIP", f"required scope docs missing: {', '.join(k for k in scope if k not in present)}.")
                continue
            scoped = {k: data.get(k) for k in avail}
            try:
                fn(scoped, all_text, destination_country, add)
            except Exception as e:
                logger.error("[cross] rule %s failed: %s", rid, e)
                continue

        if not air_only:
            seals = [(label, gv(data.get(key), "seal_number"))
                     for key, label in (("invoice", "Invoice"),
                                        ("packing_list", "Packing List"),
                                        ("bill_of_lading", "B/L"))]
            seals = [(label, value) for label, value in seals if value]
            distinct = {norm(value) for _, value in seals}
            if len(distinct) > 1:
                values = " vs ".join(f"{label}={value}" for label, value in seals)
                add("X13_SEAL", "CRITICAL_FAIL",
                    f"Seal number mismatch across documents: {values}.")

        best, order = {}, []
        for c in checks:
            r = c["code"]
            if r not in best:
                order.append(r)
                best[r] = c
            elif _ORD[c["status"]] > _ORD[best[r]["status"]]:
                best[r] = c
        checks = [best[r] for r in order]

        errors = [{"rule": c["rule"], "code": c["code"], "field": c["field"], "type": c["status"],
                   "message": c["message"], "confidence": c.get("confidence", 1.0)}
                  for c in checks if c["status"] not in ("PASS", "SKIP")]
        status, risk, summary = _derive(checks)
        logger.info("[cross] Total: %d PASS, %d WARNING, %d FAIL, %d SKIP",
                    summary["passed"], summary["warnings"], summary["failures"], summary["skipped"])
        return {"status": status, "risk_score": risk, "executive_summary": summary,
                "checks": checks, "errors": errors}
    except Exception as e:
        logger.exception("[cross] catastrophic failure")
        return {"status": "FAILED", "risk_score": 100,
                "executive_summary": {"passed": 0, "warnings": 0, "failures": 1, "skipped": 0},
                "checks": [], "errors": [{"rule": "System", "code": "SYSTEM", "field": "System",
                                          "type": "CRITICAL_FAIL", "message": str(e), "confidence": 1.0}]}


# R5: SINGLE definition of RULE_FNS, at end of file.
RULE_FNS = {
    "PRESENCE_INVOICE": _presence("invoice", ["invoice_number", "invoice_date", "seller_name", "buyer_name", "total_amount", "currency", "hs_code"], "CRITICAL_FAIL", "PRESENCE_INVOICE"),
    "PRESENCE_INVOICE_SECONDARY": _presence("invoice", ["incoterms", "country_of_origin", "port_of_loading", "port_of_discharge"], "WARNING", "PRESENCE_INVOICE_SECONDARY"),
    "PRESENCE_PACKING_LIST": _presence("packing_list", ["number_of_packages", "gross_weight", "net_weight"], "CRITICAL_FAIL", "PRESENCE_PACKING_LIST"),
    "PRESENCE_PACKING_LIST_SECONDARY": _presence("packing_list", ["marks_and_numbers", "cbm", "seller_name", "port_of_loading"], "WARNING", "PRESENCE_PACKING_LIST_SECONDARY"),
    "PRESENCE_BILL_OF_LADING": _presence("bill_of_lading", ["shipper", "consignee", "vessel_name", "port_of_loading", "port_of_discharge", "gross_weight", "freight_terms"], "CRITICAL_FAIL", "PRESENCE_BILL_OF_LADING"),
    "PRESENCE_BILL_OF_LADING_SECONDARY": _presence("bill_of_lading", ["notify_party", "voyage_number", "cbm", "container_number", "seal_number"], "WARNING", "PRESENCE_BILL_OF_LADING_SECONDARY"),
    "X05_DATE_HIERARCHY": _date_hierarchy,
    "X05_PRESENTATION_PERIOD": _presentation,
    "X08_GROSS_WEIGHT": _cross("X08_GROSS_WEIGHT", "gross_weight", "CRITICAL_FAIL", numeric=True, tol=1, unit=True),
    "X09_NET_WEIGHT": _cross("X09_NET_WEIGHT", "net_weight", "CRITICAL_FAIL", numeric=True, tol=1, unit=True),
    "X04_INVOICE_REF": _cross("X04_INVOICE_REF", "invoice_number", "CRITICAL_FAIL"),
    "X13_SEAL": _seal_bl,
    "X12_CONTAINER": _container_bl,
    "X16_HS_CODE": _cross("X16_HS_CODE", "hs_code", "CRITICAL_FAIL", first6=True),
    "X18_INCOTERMS_FREIGHT": _freight,
    "X21_LINE_MATH": _line_math,
    "X01_SHIPPER": _cross("X01_SHIPPER", "seller_name", "CRITICAL_FAIL", fuzzy=True),
    "X02_CONSIGNEE": _consignee,
    "X03_NOTIFY": _cross("X03_NOTIFY", "notify_party", "WARNING", fuzzy=True),
    "X06_POL": _cross("X06_POL", "port_of_loading", "CRITICAL_FAIL", fuzzy=True),
    "X07_POD": _cross("X07_POD", "port_of_discharge", "CRITICAL_FAIL", fuzzy=True),
    "X10_PACKAGE_COUNT": _cross("X10_PACKAGE_COUNT", "number_of_packages", "CRITICAL_FAIL", numeric=True, unit=True),
    "X11_CBM": _cross("X11_CBM", "cbm", "WARNING", numeric=True, tol=1, graded=True),
    "X11_CBM_INTERNAL": _cbm_internal,
    "X14_VESSEL": _cross("X14_VESSEL", "vessel_name", "CRITICAL_FAIL", fuzzy=True),
    "X14_VOYAGE": _cross("X14_VOYAGE", "voyage_number", "CRITICAL_FAIL"),
    "X17_MARKS": _cross("X17_MARKS", "marks_and_numbers", "WARNING", fuzzy=True),
    "X15_DESCRIPTION": _cross("X15_DESCRIPTION", "goods_description", "CRITICAL_FAIL", fuzzy=True),
    "QUANTITY_CONSISTENCY": _cross("QUANTITY_CONSISTENCY", "quantity", "CRITICAL_FAIL", numeric=True),
    "X19_SHIPPER_ADDRESS": _cross("X19_SHIPPER_ADDRESS", "seller_address", "WARNING", fuzzy=True),
    "X19_CONSIGNEE_ADDRESS": _cross("X19_CONSIGNEE_ADDRESS", "buyer_address", "WARNING", fuzzy=True),
    "X20_PARTY_CONTACT": _cross("X20_PARTY_CONTACT", "seller_contact", "WARNING", fuzzy=True),
    "X22_CARTON_RANGES": _carton_ranges,
    "X23_DIMENSIONS_CBM": _dims_cbm,
}


def _self_test() -> None:
    """R9: offline cases; no network, no files.

    URDU SUMMARY (v2.2 mein kya theek hua):
      1. _parse_date ab "November 15. 2026" (dot) aur "November 20, 2026"
         (comma) dono parse karta hai — is liye X05_DATE_HIERARCHY chalta hai.
      2. _consignee: agar B/L par consignee_to_order maujood hai ya value
         "TO ORDER" / "TO THE ORDER OF" / "OR ORDER" par mushtamil hai to
         WARNING (endorsement chain verify) — CRITICAL_FAIL nahi.
      3. _iso6346_ok wahi official table hai; MSKU7894562 hardcoded nahi
         (us ka check digit 6 banta hai, is liye woh number genuinely invalid hai).
      4. marks_and_numbers (plural), _PKG_SYNON CRATE/CRATES, _voy dot-strip,
         RULE_SCOPE, dedup aur risk math sab v2.1 jaisay hi hain.
    """
    def codes(res, rid):
        return [c for c in res["checks"] if c["code"] == rid]

    # 1 scope isolation: container reads B/L only, no invoice cross-mismatch.
    d1 = {"invoice": {"container_number": {"value": "ABCD1234567"}},
          "bill_of_lading": {"container_number": {"value": "EFGH7654321"}}}
    r1 = run_cross_match(d1)
    c1 = codes(r1, "X12_CONTAINER")
    assert c1 and all("ABCD1234567" not in c["message"] for c in r1["checks"]), "invoice container leaked"
    assert all(c["status"] in ("PASS", "CRITICAL_FAIL", "SKIP") for c in c1)

    # 2 QUANTITY scope=(invoice,PL); PL missing => skip, never a real verdict.
    d2 = {"invoice": {"quantity": {"value": "100"}}, "bill_of_lading": {"quantity": {"value": "100"}}}
    r2 = run_cross_match(d2)
    q2 = codes(r2, "QUANTITY_CONSISTENCY")
    assert all(c["status"] == "SKIP" for c in q2), "QUANTITY must skip when PL missing"

    # 3 non-English shipper => SKIP.
    d3 = {"invoice": {"seller_name": {"value": "شرکت تجارت"}},
          "bill_of_lading": {"seller_name": {"value": "APEX TRADING LTD"}}}
    r3 = run_cross_match(d3)
    assert any(c["status"] == "SKIP" for c in codes(r3, "X01_SHIPPER"))

    # 4 non-English numeric => SKIP.
    d4 = {"invoice": {"gross_weight": {"value": "بارہ ٹن"}},
          "packing_list": {"gross_weight": {"value": "12000 KG"}}}
    r4 = run_cross_match(d4)
    assert any(c["status"] == "SKIP" for c in codes(r4, "X08_GROSS_WEIGHT"))

    # 5 disabled rule absent from checks.
    r5 = run_cross_match(d3, disabled_rules=["X01_SHIPPER"])
    assert not codes(r5, "X01_SHIPPER")

    # 6 CORE rule cannot be disabled.
    CORE_RULES.add("PRESENCE_INVOICE")
    d6 = {"invoice": {"invoice_number": {"value": "I1"}, "invoice_date": {"value": "2026-01-01"},
                      "seller_name": {"value": "A"}, "buyer_name": {"value": "B"},
                      "total_amount": {"value": "1"}, "currency": {"value": "USD"}, "hs_code": {"value": "847130"}}}
    r6 = run_cross_match(d6, disabled_rules=["PRESENCE_INVOICE"])
    assert codes(r6, "PRESENCE_INVOICE"), "CORE rule must still run"
    CORE_RULES.discard("PRESENCE_INVOICE")

    # 7 risk math capped.
    assert _risk_score(4, 0) == 100 and _risk_score(1, 2) == 50

    # 8 SKIP does not force REVIEW.
    st8, rk8, _ = _derive([{"status": "PASS"}, {"status": "PASS"}, {"status": "SKIP"}])
    assert st8 == "PASS" and rk8 == 0

    # 9 B/L-only seal presence; invoice seal never satisfies it.
    d9 = {"invoice": {"seal_number": {"value": "SEAL123"}}, "bill_of_lading": {"vessel_name": {"value": "MV X"}}}
    r9 = run_cross_match(d9)
    assert any(c["status"] == "CRITICAL_FAIL" for c in codes(r9, "X13_SEAL"))
    d9b = {"packing_list": {"seal_number": {"value": "SEAL-001"}},
           "bill_of_lading": {"seal_number": {"value": "SEAL-002"}}}
    r9b = run_cross_match(d9b)
    assert any(c["status"] == "CRITICAL_FAIL" for c in codes(r9b, "X13_SEAL"))

    # AWB-only shipments do not activate sea presence/container/seal checks.
    da = {"invoice": {"invoice_number": {"value": "INV-1"}},
          "packing_list": {"number_of_packages": {"value": "10"}},
          "air_waybill": {"awb_number": {"value": "12345678901"}}}
    ra = run_cross_match(da, "Vessel / Flight No.")
    assert codes(ra, "PRESENCE_AIR_WAYBILL")
    assert not codes(ra, "PRESENCE_BILL_OF_LADING")
    assert not codes(ra, "X12_CONTAINER") and not codes(ra, "X13_SEAL")

    # 10 voyage prefix strip => PASS.
    d10 = {"invoice": {"voyage_number": {"value": "V.245E"}},
           "bill_of_lading": {"voyage_number": {"value": "245E"}}}
    r10 = run_cross_match(d10)
    assert any(c["status"] == "PASS" for c in codes(r10, "X14_VOYAGE"))

    # 11 X17_MARKS reads marks_and_numbers (plural); identical marks => PASS.
    d11 = {"packing_list": {"marks_and_numbers": {"value": "RHI ROTTERDAM C/NO. 1-4 MADE IN CHINA"}},
           "bill_of_lading": {"marks_and_numbers": {"value": "RHI ROTTERDAM C/NO. 1-4 MADE IN CHINA"}}}
    r11 = run_cross_match(d11)
    assert any(c["status"] == "PASS" for c in codes(r11, "X17_MARKS")), "X17_MARKS must PASS on plural marks"

    # 12 X10_PACKAGE_COUNT: CRATES vs CARTONS same unit class => no unit WARNING.
    d12 = {"invoice": {"number_of_packages": {"value": "4 CARTONS"}},
           "packing_list": {"number_of_packages": {"value": "4 WOODEN CRATES"}},
           "bill_of_lading": {"number_of_packages": {"value": "4 WOODEN CRATES"}}}
    r12 = run_cross_match(d12)
    x10 = codes(r12, "X10_PACKAGE_COUNT")
    assert not any(c["status"] == "WARNING" for c in x10), "CRATES vs CARTONS must not raise unit WARNING"
    assert any(c["status"] == "PASS" for c in x10), "X10_PACKAGE_COUNT must PASS (4 == 4)"

    # 13 ISO 6346 check digit: valid vs invalid (no hardcoding).
    assert _iso6346_ok("MSKU7894566") is True
    assert _iso6346_ok("MSKU7894562") is False

    # 14 v2.2 dot-day dates parse and hierarchy actually runs.
    assert _parse_date("November 15. 2026")[0] is not None
    assert _parse_date("November 20, 2026")[0] is not None
    assert _parse_date("15.12.2026")[0] is not None
    assert _parse_date("2026.12.15")[0] is not None
    d14 = {"invoice": {"invoice_date": {"value": "November 15. 2026"}},
           "packing_list": {"packing_date": {"value": "November 15. 2026"}},
           "bill_of_lading": {"bl_date": {"value": "November 10. 2026"}}}
    r14 = run_cross_match(d14)
    assert any(c["status"] == "CRITICAL_FAIL" for c in codes(r14, "X05_DATE_HIERARCHY")), "dot-day B/L precedes must FAIL"
    d14b = {"invoice": {"invoice_date": {"value": "November 15. 2026"}},
            "bill_of_lading": {"bl_date": {"value": "November 20, 2026"}}}
    r14b = run_cross_match(d14b)
    assert any(c["status"] == "PASS" for c in codes(r14b, "X05_DATE_HIERARCHY")), "sequential dot-day must PASS"

    # 15 v2.2 To-Order B/L consignee => WARNING, never CRITICAL_FAIL.
    d15 = {"invoice": {"buyer_name": {"value": "ROTTERDAM HEAVY INDUSTRIES B.V."}},
           "bill_of_lading": {
               "consignee": {"value": "TO THE ORDER OF ING BANK N.V., AMSTERDAM"},
               "consignee_to_order": {"value": "TO THE ORDER OF ING BANK N.V., AMSTERDAM"}}}
    r15 = run_cross_match(d15)
    x02 = codes(r15, "X02_CONSIGNEE")
    assert x02 and all(c["status"] == "WARNING" for c in x02), x02
    d15b = {"invoice": {"buyer_name": {"value": "ROTTERDAM HEAVY INDUSTRIES B.V."}},
            "bill_of_lading": {"consignee": {"value": "TO ORDER OF ING BANK N.V."}}}
    r15b = run_cross_match(d15b)
    assert all(c["status"] == "WARNING" for c in codes(r15b, "X02_CONSIGNEE"))
    d15c = {"invoice": {"buyer_name": {"value": "ROTTERDAM HEAVY INDUSTRIES B.V."}},
            "bill_of_lading": {"consignee": {"value": "APEX TRADING LTD"}}}
    r15c = run_cross_match(d15c)
    assert any(c["status"] == "CRITICAL_FAIL" for c in codes(r15c, "X02_CONSIGNEE")), "real company conflict must FAIL"

    # 16 structured tables drive internal-sum rules when present.
    d16 = {"invoice": {"line_items": [{"quantity": "4", "unit_price": "45000", "amount": "180000"}],
                       "total_amount": {"value": "180000"}},
           "packing_list": {"carton_rows": [{"cbm": "11.765", "length": "250", "width": "220",
                                             "height": "214", "count": "1"}] * 4,
                            "cbm": {"value": "47.06"},
                            "carton_ranges": [{"from": "1", "to": "4"}],
                            "number_of_packages": {"value": "4"}}}
    r16 = run_cross_match(d16)
    assert any(c["status"] == "PASS" for c in codes(r16, "X21_LINE_MATH"))
    assert any(c["status"] == "PASS" for c in codes(r16, "X11_CBM_INTERNAL"))
    assert any(c["status"] == "PASS" for c in codes(r16, "X22_CARTON_RANGES"))
    assert any(c["status"] == "PASS" for c in codes(r16, "X23_DIMENSIONS_CBM"))

    # never-raise on garbage.
    rg = run_cross_match({"invoice": "not-a-dict", "packing_list": None})
    assert isinstance(rg, dict) and "status" in rg
    rg2 = run_cross_match({"invoice": "x"})
    assert isinstance(rg2, dict) and "status" in rg2

    print("cross_matcher self-test OK")


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    _self_test()

# -- transport-gate post-processor v3: air-freight table fixes (9 rows) --
import datetime as _dt
from difflib import SequenceMatcher as _SM

_ORIG_RUN_CROSS_MATCH = run_cross_match

_SEA_ONLY_CODES = {
    "PRESENCE_BILL_OF_LADING", "PRESENCE_BILL_OF_LADING_SECONDARY",
    "X12_CONTAINER", "X13_SEAL", "X14_VESSEL", "X14_VOYAGE",
    "X14_VESSEL_VOYAGE", "X05_PRESENTATION_PERIOD",
}
_PORT_ALIASES = {"port_of_loading": "airport_of_departure",
                 "port_of_discharge": "airport_of_destination"}
_CITY_TAILS = {"FRANKFURT","CHICAGO","DUBAI","ZURICH","HAMBURG","SHANGHAI","ROTTERDAM",
               "AMSTERDAM","NETHERLANDS","HOLLAND","SWITZERLAND","GERMANY","USA","UAE",
               "CHINA","ORD","FRA","LAX","JFK","DXB","DOH","SIN","HKG","MUC","BERLIN",
               "VIENNA","AUSTRIA","MILAN","ROME","ITALY"}
_DATE_FMTS = ("%d-%b-%Y","%d %B %Y","%d-%B-%Y","%Y-%m-%d","%d/%m/%Y","%d.%m.%Y",
              "%b %d, %Y","%B %d, %Y")


def _is_air_gate(d):
    """AIR only when an AWB/flight evidence exists AND no B/L/vessel anywhere."""
    d = d or {}
    if "bill_of_lading" in d:
        return False
    for res in d.values():
        f = (res or {}).get("fields") or {}
        if f.get("vessel_name", {}).get("value"):
            return False
    if "air_waybill" in d:
        return True
    for res in d.values():
        f = (res or {}).get("fields") or {}
        if (f.get("flight_number", {}).get("value")
                or f.get("airport_of_departure", {}).get("value")
                or f.get("mawb_number", {}).get("value")
                or f.get("awb_number", {}).get("value")):
            return True
    return False


def _norm_entity(v):
    words = [w for w in re.split(r"[\s,]+", str(v or "").strip()) if w.strip(".,")]
    while words and words[-1].strip(".,").upper() in _CITY_TAILS:
        words.pop()
    return re.sub(r"[^A-Z0-9 ]", "", " ".join(words).upper()).strip()


def _parse_date(v):
    s = str(v or "").strip()
    for fmt in _DATE_FMTS:
        try:
            return _dt.datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    return None


def _ratio(a, b):
    return _SM(None, a, b).ratio() * 100


def _secondary_satisfied(msg, extracted):
    doc = extracted.get("packing_list") if "Packing List" in msg else extracted.get("invoice")
    fields = ((doc or {}).get("fields") or {})
    if ":" not in msg:
        return None, None
    names = [n.strip().rstrip(".") for n in msg.split(":", 1)[1].split(",")]
    remaining = [n for n in names
                 if not (_PORT_ALIASES.get(n) and fields.get(_PORT_ALIASES[n], {}).get("value"))]
    return names, remaining


def _hierarchy_air_ok(extracted):
    inv = _parse_date(((extracted.get("invoice") or {}).get("fields") or {})
                      .get("invoice_date", {}).get("value"))
    tr = None
    for k in ("executed_date", "flight_date", "bl_date"):
        tr = _parse_date(((extracted.get("air_waybill") or {}).get("fields") or {})
                         .get(k, {}).get("value"))
        if tr:
            break
    return bool(inv and tr and tr <= inv and (inv - tr).days <= 21)


def _apply_transport_gate(res, extracted):
    """Post-process ONLY the nine table rows; never raise; sea/LC untouched."""
    if not isinstance(res, dict):
        return res
    air = _is_air_gate(extracted)
    cons_vals = []
    for slot in ("bill_of_lading", "air_waybill", "invoice", "packing_list"):
        v = (((extracted or {}).get(slot) or {}).get("fields") or {}).get("consignee", {}).get("value")
        if v:
            cons_vals.append(v)
    cons_ok = None
    if len(cons_vals) >= 2:
        ns = [_norm_entity(v) for v in cons_vals]
        cons_ok = all(n == ns[0] for n in ns) or all(_ratio(ns[0], n) >= 85 for n in ns[1:])
    new_checks, new_errors, seen_c, seen_e = [], [], set(), set()
    for c in (res.get("checks") or []):
        c = dict(c)
        code = str(c.get("code") or c.get("rule_id") or c.get("rule") or "")
        msg = str(c.get("message") or "")
        if air and code in _SEA_ONLY_CODES:
            c["status"] = "SKIP"
            c["message"] = msg.split(" (transport_mode_mismatch")[0] + " (transport_mode_mismatch: air shipment)"
        if air and code in ("PRESENCE_PACKING_LIST_SECONDARY", "PRESENCE_INVOICE_SECONDARY"):
            names, remaining = _secondary_satisfied(msg, extracted)
            if names is not None:
                head = msg.split(":", 1)[0]
                if not remaining:
                    c["status"] = "PASS"
                    c["message"] = head + ": satisfied via airport aliases (air shipment)."
                else:
                    c["message"] = head + ": " + ", ".join(remaining) + "."
        if code.startswith("X02_CONSIGNEE") and cons_ok is True and c.get("status") == "CRITICAL_FAIL":
            c["status"] = "PASS"
            c["message"] = "Consignee consistent after city/country normalisation."
        if air and code == "X05_DATE_HIERARCHY":
            c["message"] = c["message"].replace("Bill of Lading", "Air Waybill").replace("B/L", "AWB")
            if c.get("status") == "CRITICAL_FAIL" and _hierarchy_air_ok(extracted):
                c["status"] = "PASS"
                c["message"] = "AWB acceptance precedes invoice within normal air window (<=21 days)."
        key = (code, c.get("status"), c.get("message"))
        if key not in seen_c:
            seen_c.add(key)
            new_checks.append(c)
    for e in (res.get("errors") or []):
        e = dict(e)
        code = str(e.get("code") or e.get("rule") or "")
        msg = str(e.get("message") or "")
        drop = False
        if air and code in _SEA_ONLY_CODES:
            drop = True
        if code.startswith("X02_CONSIGNEE") and cons_ok is True:
            drop = True
        if air and code in ("PRESENCE_PACKING_LIST_SECONDARY", "PRESENCE_INVOICE_SECONDARY"):
            names, remaining = _secondary_satisfied(msg, extracted)
            if names is not None and not remaining:
                drop = True
        if air and code == "X05_DATE_HIERARCHY":
            if _hierarchy_air_ok(extracted):
                drop = True
            else:
                e["message"] = e["message"].replace("Bill of Lading", "Air Waybill").replace("B/L", "AWB")
        key = (code, e.get("type"), e.get("message"))
        if drop or key in seen_e:
            continue
        seen_e.add(key)
        new_errors.append(e)
    failures = sum(1 for e in new_errors if e.get("type") == "CRITICAL_FAIL")
    warnings = sum(1 for e in new_errors if e.get("type") in ("WARNING", "INFO"))
    passed = sum(1 for c in new_checks if c.get("status") == "PASS")
    skipped = sum(1 for c in new_checks if c.get("status") == "SKIP")
    out = dict(res)
    out["checks"] = new_checks
    out["errors"] = new_errors
    out["executive_summary"] = {"passed": passed, "warnings": warnings,
                                "failures": failures, "skipped": skipped}
    out["status"] = "FAILED" if failures else ("REVIEW" if warnings else "PASSED")
    out["risk_score"] = min(100, failures * 30 + warnings * 10)
    return out


def run_cross_match(extracted, all_text="", destination_country="", disabled_rules=None):
    res = _ORIG_RUN_CROSS_MATCH(extracted, all_text, destination_country, disabled_rules)
    try:
        return _apply_transport_gate(res, extracted)
    except Exception:
        return res

# -- X05 safe date-hierarchy v4: string parsing only, never unpack date objects --
import datetime as _dt4
_X05_FMTS = ("%d-%b-%Y", "%d %B %Y", "%d-%B-%Y", "%Y-%m-%d", "%d/%m/%Y",
             "%d.%m.%Y", "%b %d, %Y", "%B %d, %Y", "%d-%m-%y", "%d/%m/%y")


def _x05_safe_date(v):
    s = str((v or {}).get("value") if isinstance(v, dict) else (v or "")).strip()
    if not s:
        return None
    for f in _X05_FMTS:
        try:
            return _dt4.datetime.strptime(s, f).date()
        except ValueError:
            continue
    return None


_X05_PREV_RUN = run_cross_match


def run_cross_match(extracted, all_text="", destination_country="", disabled_rules=None):
    res = _X05_PREV_RUN(extracted, all_text, destination_country, disabled_rules)
    try:
        checks = [c for c in (res.get("checks") or [])
                  if str(c.get("code") or c.get("rule_id") or "") != "X05_DATE_HIERARCHY"]
        errors = [e for e in (res.get("errors") or [])
                  if str(e.get("code") or e.get("rule") or "") != "X05_DATE_HIERARCHY"]
        inv = _x05_safe_date(((extracted or {}).get("invoice") or {}).get("fields", {}).get("invoice_date"))
        pl = _x05_safe_date(((extracted or {}).get("packing_list") or {}).get("fields", {}).get("packing_date")) or inv
        tr = None
        for slot, keys in (("bill_of_lading", ("bl_date",)),
                           ("air_waybill", ("executed_date", "flight_date", "bl_date"))):
            for k in keys:
                tr = _x05_safe_date(((extracted or {}).get(slot) or {}).get("fields", {}).get(k))
                if tr:
                    break
            if tr:
                break
        air = bool((extracted or {}).get("air_waybill")) and not (extracted or {}).get("bill_of_lading")
        label = "AWB" if air else "B/L"
        if tr and (inv or pl):
            docs = [d for d in (inv, pl) if d]
            bad = [d for d in docs if tr < d and not (air and (d - tr).days <= 21)]
            if bad:
                msg = f"{label} date precedes invoice/packing date (UCP 600 Art 14c risk)."
                status = "CRITICAL_FAIL"
            else:
                msg = (f"Date hierarchy consistent ({label} on/after invoice/packing"
                       + (", air <=21d window)" if air else ")."))
                status = "PASS"
        else:
            msg, status = "Date hierarchy: insufficient dates (skipped).", "SKIP"
        entry = {"rule": "X05_DATE_HIERARCHY", "rule_id": "X05_DATE_HIERARCHY",
                 "code": "X05_DATE_HIERARCHY", "field": "Date hierarchy",
                 "name": "X05_DATE_HIERARCHY", "status": status, "message": msg,
                 "confidence": 1.0}
        checks.append(entry)
        if status == "CRITICAL_FAIL":
            errors.append({"rule": "X05_DATE_HIERARCHY", "code": "X05_DATE_HIERARCHY",
                           "field": "Date hierarchy", "type": "CRITICAL_FAIL",
                           "message": msg, "confidence": 1.0})
        failures = sum(1 for e in errors if e.get("type") == "CRITICAL_FAIL")
        warnings = sum(1 for e in errors if e.get("type") in ("WARNING", "INFO"))
        passed = sum(1 for c in checks if c.get("status") == "PASS")
        skipped = sum(1 for c in checks if c.get("status") == "SKIP")
        res = dict(res)
        res["checks"], res["errors"] = checks, errors
        res["executive_summary"] = {"passed": passed, "warnings": warnings,
                                    "failures": failures, "skipped": skipped}
        res["status"] = "FAILED" if failures else ("REVIEW" if warnings else "PASSED")
        res["risk_score"] = min(100, failures * 30 + warnings * 10)
        return res
    except Exception:
        return res


# -- air transport gate v1: sea-only rules never fire on an AIR shipment --
_AIR_SEA_CODES = {
    "PRESENCE_BILL_OF_LADING", "PRESENCE_BILL_OF_LADING_SECONDARY",
    "X12_CONTAINER", "X13_SEAL", "UCP_05_BL_SIGNED", "UCP_06_SHIPPED_ON_BOARD",
    "ISBP_12_CLEAN_ON_BOARD", "ISBP_13_NO_CHARTER_PARTY",
}
_AIR_SEA_RE = re.compile(r"(?i)(VESSEL|VOYAGE|CHARTER|ON_BOARD|_SEAL\b|_CONTAINER\b|BILL_OF_LADING|^BL_)")
_AIR_NEVER = re.compile(r"(?i)^(RULE_)?MC99")


def _ag_fields(res):
    if not isinstance(res, dict):
        return {}
    f = res.get("fields")
    return f if isinstance(f, dict) else res


def _ag_val(f, k):
    v = f.get(k)
    return str(v.get("value") or "") if isinstance(v, dict) else (str(v) if v else "")


def _ag_is_air(data):
    d = data or {}
    bl = _ag_fields(d.get("bill_of_lading"))
    if bl:
        return False
    for res in d.values():
        if _ag_val(_ag_fields(res), "vessel_name"):
            return False
    if "air_waybill" in d:
        return True
    for res in d.values():
        f = _ag_fields(res)
        if any(_ag_val(f, k) for k in ("airport_of_departure", "airport_of_destination",
                                       "flight_number", "mawb_number", "awb_number",
                                       "chargeable_weight")):
            return True
    return False


def _ag_sea_only(code):
    c = str(code or "").upper()
    if _AIR_NEVER.match(c):
        return False
    return c in _AIR_SEA_CODES or bool(_AIR_SEA_RE.search(c))


def _air_gate_result(res, data):
    """Post-filter: on AIR, sea-only findings become SKIP; PL/invoice port
    requirements accept airports; an AWB presence check is added. Sea/LC
    shipments (B/L present) pass through completely unchanged."""
    if not isinstance(res, dict) or not _ag_is_air(data):
        return res
    d = data or {}
    awb = _ag_fields(d.get("air_waybill"))
    checks, errors = list(res.get("checks") or []), list(res.get("errors") or [])
    out_c, out_e = [], []
    for c in checks:
        code = str(c.get("code") or c.get("rule_id") or c.get("rule") or "")
        msg = str(c.get("message") or "")
        if _ag_sea_only(code):
            c = dict(c)
            c["status"] = "SKIP"
            c["message"] = "Not applicable: air shipment (transport_mode_mismatch)."
            out_c.append(c)
            continue
        if code.upper().startswith("PRESENCE_") and "missing:" in msg:
            slot = "packing_list" if "packing list" in msg.lower() else (
                "invoice" if "invoice" in msg.lower() else "")
            f = _ag_fields(d.get(slot)) if slot else {}
            names = [n.strip().rstrip(".") for n in msg.split("missing:", 1)[1].split(",")]
            keep = []
            for n in names:
                if n == "port_of_loading" and (_ag_val(f, "airport_of_departure")
                                               or _ag_val(awb, "airport_of_departure")):
                    continue
                if n == "port_of_discharge" and (_ag_val(f, "airport_of_destination")
                                                 or _ag_val(awb, "airport_of_destination")):
                    continue
                keep.append(n)
            c = dict(c)
            if keep:
                c["message"] = msg.split("missing:", 1)[0] + "missing: " + ", ".join(keep) + "."
            else:
                c["status"] = "PASS"
                c["message"] = msg.split("missing:", 1)[0].strip() + ": satisfied (airports on air shipment)."
            out_c.append(c)
            continue
        out_c.append(c)
    for e in errors:
        code = str(e.get("code") or e.get("rule") or "")
        if _ag_sea_only(code):
            continue
        msg = str(e.get("message") or "")
        if code.upper().startswith("PRESENCE_") and "missing:" in msg:
            slot = "packing_list" if "packing list" in msg.lower() else (
                "invoice" if "invoice" in msg.lower() else "")
            f = _ag_fields(d.get(slot)) if slot else {}
            names = [n.strip().rstrip(".") for n in msg.split("missing:", 1)[1].split(",")]
            keep = [n for n in names
                    if not (n == "port_of_loading" and (_ag_val(f, "airport_of_departure")
                                                        or _ag_val(awb, "airport_of_departure")))
                    and not (n == "port_of_discharge" and (_ag_val(f, "airport_of_destination")
                                                           or _ag_val(awb, "airport_of_destination")))]
            if not keep:
                continue
            e = dict(e)
            e["message"] = msg.split("missing:", 1)[0] + "missing: " + ", ".join(keep) + "."
        out_e.append(e)
    if awb and not any(str(c.get("code", "")).upper() == "PRESENCE_AIR_WAYBILL" for c in out_c):
        need = [("awb_number", ("awb_number", "mawb_number", "hawb_number")),
                ("airport_of_departure", ("airport_of_departure",)),
                ("airport_of_destination", ("airport_of_destination",)),
                ("gross_weight", ("gross_weight",)),
                ("shipper_name", ("shipper_name", "seller_name")),
                ("consignee", ("consignee",))]
        miss = [label for label, keys in need if not any(_ag_val(awb, k) for k in keys)]
        out_c.append({"rule": "PRESENCE_AIR_WAYBILL", "rule_id": "PRESENCE_AIR_WAYBILL",
                      "code": "PRESENCE_AIR_WAYBILL", "field": "Air Waybill",
                      "name": "Air Waybill mandatory particulars",
                      "status": "WARNING" if miss else "PASS",
                      "message": ("Air Waybill missing: " + ", ".join(miss) + ".") if miss
                      else "Air Waybill mandatory particulars present.",
                      "confidence": 1.0})
        if miss:
            out_e.append({"rule": "PRESENCE_AIR_WAYBILL", "code": "PRESENCE_AIR_WAYBILL",
                          "field": "Air Waybill", "type": "WARNING",
                          "message": "Air Waybill missing: " + ", ".join(miss) + ".",
                          "confidence": 1.0})
    fails = sum(1 for e in out_e if e.get("type") == "CRITICAL_FAIL")
    warns = sum(1 for e in out_e if e.get("type") in ("WARNING", "INFO"))
    res = dict(res)
    res["checks"], res["errors"] = out_c, out_e
    res["executive_summary"] = {"passed": sum(1 for c in out_c if c.get("status") == "PASS"),
                                "warnings": warns, "failures": fails,
                                "skipped": sum(1 for c in out_c if c.get("status") == "SKIP")}
    if "status" in res:
        res["status"] = "FAILED" if fails else ("REVIEW" if warns else "PASSED")
    if "risk_score" in res:
        res["risk_score"] = min(100, fails * 30 + warns * 10)
    return res

_AIRGATE_PREV_RUN = run_cross_match


def run_cross_match(extracted, all_text="", destination_country="", disabled_rules=None):
    res = _AIRGATE_PREV_RUN(extracted, all_text, destination_country, disabled_rules)
    try:
        return _air_gate_result(res, extracted)
    except Exception:
        return res


# -- date parse normalization v2: always (date, meta); period/day-first formats --
import datetime as _dt2

_DP_MONTHS = {m.lower(): i for i, m in enumerate(
    ["January", "February", "March", "April", "May", "June", "July",
     "August", "September", "October", "November", "December"], 1)}
for _i, _m in enumerate(["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul",
                         "Aug", "Sep", "Sept", "Oct", "Nov", "Dec"], 1):
    _DP_MONTHS.setdefault(_m.lower(), _i)
_DP_FORMATS = ("%B %d. %Y", "%B %d, %Y", "%B %d %Y", "%b %d. %Y", "%b %d, %Y",
               "%b %d %Y", "%d %B %Y", "%d %b %Y", "%d %B. %Y", "%d %b. %Y",
               "%d-%B-%Y", "%d-%b-%Y", "%Y-%m-%d", "%Y/%m/%d", "%d/%m/%Y",
               "%d.%m.%Y", "%d-%m-%Y", "%m/%d/%Y")


def _dp_make(mon, day, year):
    n = _DP_MONTHS.get(str(mon).lower().rstrip("."))
    if not n:
        return None
    try:
        return _dt2.date(int(year), n, int(day))
    except (TypeError, ValueError):
        return None


_DP_PREV_PARSE = _parse_date


def _parse_date(value):
    """Contract: SUCCESS -> tuple (datetime.date, meta); FAILURE -> None.
    Legacy bare-date returns are wrapped, so tuple-unpacking callers can never
    crash; month-name-with-period and day-first wording now parse on both
    scanned and digital text."""
    try:
        res = _DP_PREV_PARSE(value)
    except Exception:
        res = None
    if isinstance(res, (tuple, list)) and res:
        first = res[0]
        if isinstance(first, _dt2.datetime):
            first = first.date()
        if isinstance(first, _dt2.date):
            return (first, res[1] if len(res) > 1 else "legacy")
    elif isinstance(res, _dt2.datetime):
        return (res.date(), "legacy-datetime")
    elif isinstance(res, _dt2.date):
        return (res, "legacy-date")
    s = re.sub(r"\s{2,}", " ", str(value or "").strip())
    if not s:
        return None
    for f in _DP_FORMATS:
        try:
            return (_dt2.datetime.strptime(s, f).date(), f)
        except ValueError:
            continue
    m = re.match(r"(?i)^([A-Za-z]{3,9})\.?\s+(\d{1,2})(?:st|nd|rd|th)?[.,]?\s*(\d{4})$", s)
    if m:
        d = _dp_make(m.group(1), m.group(2), m.group(3))
        if d:
            return (d, "month-first")
    m = re.match(r"(?i)^(\d{1,2})(?:st|nd|rd|th)?[\s\-/.]+([A-Za-z]{3,9})\.?[\s\-/.]*(\d{4})$", s)
    if m:
        d = _dp_make(m.group(2), m.group(1), m.group(3))
        if d:
            return (d, "day-first")
    return None


# -- universal date tokenizer v3: separator/order agnostic, calendar-validated --
import datetime as _dt3

_DP_MON = {}
for _i, _n in enumerate(["January","February","March","April","May","June","July",
                         "August","September","October","November","December"], 1):
    _DP_MON[_n.lower()] = _i
    _DP_MON[_n[:3].lower()] = _i
_DP_MON["sept"] = 9


def _dp_month(name):
    return _DP_MON.get(str(name or "").strip().rstrip(".").lower())


def _dp_mk(y, m, d):
    try:
        return _dt3.date(int(y), int(m), int(d))
    except (TypeError, ValueError):
        return None


def _dp_year(y):
    y = int(y)
    if y < 100:
        return 2000 + y if y <= 69 else 1900 + y
    return y


def _dp_universal(value):
    """Any separator, any order, month names or numbers; None if not a real date."""
    t = re.sub(r"\s+", " ", str(value or "").strip())
    if not t:
        return None
    t = re.sub(r"(?i)\b(\d{1,2})(?:st|nd|rd|th)\b", r"\1", t)
    t = re.sub(r"\s*,\s*", ", ", t)
    t = re.sub(r"\s{2,}", " ", t).strip()
    m = re.fullmatch(r"(\d{4})(\d{2})(\d{2})", t)
    if m:
        return _dp_mk(m[1], m[2], m[3])
    m = re.fullmatch(r"(\d{4})[-/. ](\d{1,2})[-/. ](\d{1,2})", t)
    if m:
        return _dp_mk(m[1], m[2], m[3])
    m = re.fullmatch(r"(\d{1,2})[-/. ](\d{1,2})[-/. ](\d{2,4})", t)
    if m:
        a, b, y = int(m[1]), int(m[2]), _dp_year(m[3])
        if a > 12 and b <= 12:
            return _dp_mk(y, b, a)
        if b > 12 and a <= 12:
            return _dp_mk(y, a, b)
        return _dp_mk(y, b, a)
    m = re.fullmatch(r"(?i)([A-Za-z]{3,9})\.?,?\s*(\d{1,2})[.,]?\s*(\d{4})", t)
    if m:
        mo = _dp_month(m[1])
        if mo:
            return _dp_mk(m[3], mo, m[2])
    m = re.fullmatch(r"(?i)(\d{1,2})[\s\-/.]*([A-Za-z]{3,9})\.?[\s\-/.]*(\d{2,4})", t)
    if m:
        mo = _dp_month(m[2])
        if mo:
            return _dp_mk(_dp_year(m[3]), mo, m[1])
    return None


_DP_PREV_V3 = _parse_date


def _parse_date(value):
    """Contract: success -> (datetime.date, numeric_confidence); failure -> None.
    Legacy results are honoured first; otherwise the universal tokenizer runs."""
    try:
        res = _DP_PREV_V3(value)
    except Exception:
        res = None
    d, meta = None, 0.97
    if isinstance(res, (tuple, list)) and res:
        d = res[0]
        if len(res) > 1 and isinstance(res[1], (int, float)):
            meta = float(res[1])
    elif isinstance(res, (_dt3.datetime, _dt3.date)):
        d = res
    if isinstance(d, _dt3.datetime):
        d = d.date()
    if isinstance(d, _dt3.date):
        return (d, meta)
    u = _dp_universal(value)
    return (u, 0.97) if u else None


# -- date contract v4: legacy datetime type preserved + flat/nested X05 --
import datetime as _dt4

_DP_PREV_V4 = _parse_date


def _parse_date(value):
    """SUCCESS -> (datetime.datetime, numeric_confidence); FAILURE -> None.
    datetime is a subclass of date, so isinstance checks and date arithmetic
    both keep working exactly as the original rules expect."""
    try:
        res = _DP_PREV_V4(value)
    except Exception:
        res = None
    d, meta = None, 0.97
    if isinstance(res, (tuple, list)) and res:
        d = res[0]
        if len(res) > 1 and isinstance(res[1], (int, float)):
            meta = float(res[1])
    elif isinstance(res, (_dt4.datetime, _dt4.date)):
        d = res
    if isinstance(d, _dt4.datetime):
        return (d, meta)
    if isinstance(d, _dt4.date):
        return (_dt4.datetime(d.year, d.month, d.day), meta)
    u = _dp_universal(value)
    if u:
        return (_dt4.datetime(u.year, u.month, u.day), 0.97)
    return None


def _x5_fields(res):
    """cross_matcher/rules_catalog receive FLAT maps; pipeline nests 'fields'."""
    if not isinstance(res, dict):
        return {}
    f = res.get("fields")
    return f if isinstance(f, dict) else res


def _x5_date(v):
    if isinstance(v, dict):
        v = v.get("value")
    if isinstance(v, _dt4.datetime):
        return v
    if isinstance(v, _dt4.date):
        return _dt4.datetime(v.year, v.month, v.day)
    r = _parse_date(v)
    return r[0] if r else None


_X5_PREV_RUN = run_cross_match


def run_cross_match(extracted, all_text="", destination_country="", disabled_rules=None):
    res = _X5_PREV_RUN(extracted, all_text, destination_country, disabled_rules)
    try:
        d = extracted or {}
        checks = [c for c in (res.get("checks") or [])
                  if str(c.get("code") or c.get("rule_id") or "") != "X05_DATE_HIERARCHY"]
        errors = [e for e in (res.get("errors") or [])
                  if str(e.get("code") or e.get("rule") or "") != "X05_DATE_HIERARCHY"]
        inv = _x5_date(_x5_fields(d.get("invoice")).get("invoice_date"))
        pl = _x5_date(_x5_fields(d.get("packing_list")).get("packing_date")) or inv
        tr = None
        for slot, keys in (("bill_of_lading", ("bl_date", "clean_on_board_date")),
                           ("air_waybill", ("executed_date", "flight_date", "bl_date"))):
            for k in keys:
                tr = _x5_date(_x5_fields(d.get(slot)).get(k))
                if tr:
                    break
            if tr:
                break
        air = bool(d.get("air_waybill")) and not d.get("bill_of_lading")
        label = "AWB" if air else "B/L"
        if tr and (inv or pl):
            docs = [x for x in (inv, pl) if x]
            bad = [x for x in docs if tr < x and not (air and (x - tr).days <= 21)]
            if bad:
                status = "CRITICAL_FAIL"
                msg = f"{label} date precedes invoice/packing date (UCP 600 Art 14c risk)."
            else:
                status = "PASS"
                msg = f"Date hierarchy consistent ({label} on/after invoice/packing)."
        else:
            status, msg = "SKIP", "Date hierarchy: insufficient dates (skipped)."
        checks.append({"rule": "X05_DATE_HIERARCHY", "rule_id": "X05_DATE_HIERARCHY",
                       "code": "X05_DATE_HIERARCHY", "field": "Date hierarchy",
                       "name": "X05_DATE_HIERARCHY", "status": status,
                       "message": msg, "confidence": 1.0})
        if status == "CRITICAL_FAIL":
            errors.append({"rule": "X05_DATE_HIERARCHY", "code": "X05_DATE_HIERARCHY",
                           "field": "Date hierarchy", "type": "CRITICAL_FAIL",
                           "message": msg, "confidence": 1.0})
        fails = sum(1 for e in errors if e.get("type") == "CRITICAL_FAIL")
        warns = sum(1 for e in errors if e.get("type") in ("WARNING", "INFO"))
        out = dict(res)
        out["checks"], out["errors"] = checks, errors
        out["executive_summary"] = {"passed": sum(1 for c in checks if c.get("status") == "PASS"),
                                    "warnings": warns, "failures": fails,
                                    "skipped": sum(1 for c in checks if c.get("status") == "SKIP")}
        if "status" in out:
            out["status"] = "FAILED" if fails else ("REVIEW" if warns else "PASSED")
        if "risk_score" in out:
            out["risk_score"] = min(100, fails * 30 + warns * 10)
        return out
    except Exception:
        return res

# -- air detection v2: content-based, slot-misplacement safe --
def _ag_is_air(data):
    """Override: an AWB mis-slotted into bill_of_lading is STILL air.
    Sea iff vessel/ocean evidence; common rules unaffected."""
    d = data or {}
    if _ag_fields(d.get("air_waybill")):
        return True
    bl = _ag_fields(d.get("bill_of_lading"))
    if bl:
        if _ag_val(bl, "vessel_name") or _ag_val(bl, "voyage_number"):
            return False
        return any(_ag_val(bl, k) for k in ("airport_of_departure","airport_of_destination",
                   "mawb_number","awb_number","flight_number","chargeable_weight"))
    for res in d.values():
        f = _ag_fields(res)
        if any(_ag_val(f, k) for k in ("airport_of_departure","airport_of_destination",
                                       "flight_number","mawb_number","awb_number","chargeable_weight")):
            return True
    return False


# ===== SAFE APPEND v4: Sea Indian/Asian format guard (Air/LC frozen & untouched) =====
import re as _s4cm_re

_S4CM_VESSEL_FLIGHT_RE = _s4cm_re.compile(
    r"(?i)\bVESSEL\s*/\s*FLIGHT(?:\s*(?:NO\.?|NUMBER|#))?\b"
)
_S4CM_REAL_AIR_TEXT_RE = _s4cm_re.compile(
    r"(?i)\bAIR\s*WAYBILL\b|\bAIRWAY\s*BILL\b|\bMAWB\b|\bHAWB\b|"
    r"\bAIRPORT\s+OF\s+(?:DEPARTURE|DESTINATION)\b|\bCHARGEABLE\s+WEIGHT\b"
)
_S4CM_REAL_AIR_FIELDS = (
    "awb_number", "mawb_number", "hawb_number",
    "airport_of_departure", "airport_of_destination", "chargeable_weight"
)
_S4CM_SEA_FIELDS = (
    "container_number", "seal_number", "port_of_loading", "port_of_discharge",
    "vessel_name", "voyage_number", "bl_number"
)
_S4CM_INCO_SLASH_RE = _s4cm_re.compile(
    r"(?i)\s*/\s*(?:CAD|LC|L/C|TT|T/T|DP|D/P|DA|D/A|COLLECTION|OPEN\s+ACCOUNT|CREDIT|CASH|ADVANCE|PREPAID)\b.*$"
)
_S4CM_BUYER_ORDER_RE = _s4cm_re.compile(
    r"(?i)^\s*BUYER['’]?S?\s+ORDER\b|\bORDER\s+NO\b"
)


def _s4cm_get_fields(doc):
    if not isinstance(doc, dict):
        return {}
    f = doc.get("fields")
    return f if isinstance(f, dict) else doc


def _s4cm_doc_has_any(fields, keys):
    for k in keys:
        e = fields.get(k)
        if isinstance(e, dict) and e.get("value"):
            return True
        if e not in (None, "", []):
            return True
    return False


def _s4cm_is_real_air(extracted_data, all_text):
    if _S4CM_REAL_AIR_TEXT_RE.search(all_text or ""):
        return True
    if isinstance(extracted_data, dict):
        for k in ("air_waybill", "bill_of_lading"):
            doc = extracted_data.get(k)
            if not isinstance(doc, dict):
                continue
            if str(doc.get("document_type") or "").upper() == "AIR_WAYBILL":
                return True
            f = _s4cm_get_fields(doc)
            if _s4cm_doc_has_any(f, _S4CM_REAL_AIR_FIELDS):
                return True
    return False


def _s4cm_is_sea_context(extracted_data, all_text):
    if isinstance(extracted_data, dict):
        for k in ("bill_of_lading", "invoice", "packing_list"):
            doc = extracted_data.get(k)
            if not isinstance(doc, dict):
                continue
            if str(doc.get("document_type") or "").upper() == "BILL_OF_LADING":
                return True
            tm = str(doc.get("transport_mode") or doc.get("_transport_mode") or "").upper()
            if tm == "SEA":
                return True
            f = _s4cm_get_fields(doc)
            if _s4cm_doc_has_any(f, _S4CM_SEA_FIELDS):
                return True
    if _s4cm_re.search(r"(?i)\bBILL\s+OF\s+LADING\b|\bOCEAN\s+BILL\b|\bPORT\s+OF\s+(?:LOADING|DISCHARGE)\b|\bCONTAINER\b", all_text or ""):
        return True
    return False


def _s4cm_sanitize_cross(extracted_data, all_text):
    if not isinstance(extracted_data, dict):
        return extracted_data, all_text
    txt = str(all_text or "")
    if _s4cm_is_real_air(extracted_data, txt):
        return extracted_data, txt
    has_vf = bool(_S4CM_VESSEL_FLIGHT_RE.search(txt))
    if not (has_vf or _s4cm_is_sea_context(extracted_data, txt)):
        return extracted_data, txt
    data2 = {}
    for k, v in extracted_data.items():
        if isinstance(v, dict):
            d2 = dict(v)
            if str(d2.get("transport_mode") or "").upper() == "AIR":
                d2["transport_mode"] = "SEA"
            if str(d2.get("_transport_mode") or "").upper() == "AIR":
                d2["_transport_mode"] = "SEA"
            if has_vf:
                d2["transport_mode"] = "SEA"
                d2["_transport_mode"] = "SEA"
            f = d2.get("fields")
            if isinstance(f, dict):
                f2 = dict(f)
                if has_vf:
                    if isinstance(f2.get("flight_number"), dict):
                        f2.pop("flight_number", None)
                    vn = f2.get("vessel_name")
                    if isinstance(vn, dict) and isinstance(vn.get("value"), str) and "/" in vn["value"]:
                        left, right = vn["value"].split("/", 1)
                        if left.strip() and right.strip():
                            vn = dict(vn)
                            vn["value"] = left.strip()
                            f2["vessel_name"] = vn
                            if not f2.get("voyage_number"):
                                f2["voyage_number"] = {"value": right.strip(), "confidence": 0.97,
                                                       "source": "cross:safe4-sea",
                                                       "source_snippet": right.strip()[:120]}
                inc = f2.get("incoterms")
                if isinstance(inc, dict) and inc.get("value"):
                    old = str(inc["value"])
                    new = _S4CM_INCO_SLASH_RE.sub("", old).strip(" ,;/-")
                    if new and new != old:
                        inc2 = dict(inc)
                        inc2["value"] = new
                        f2["incoterms"] = inc2
                bn = f2.get("buyer_name")
                if isinstance(bn, dict) and bn.get("value") and _S4CM_BUYER_ORDER_RE.search(str(bn["value"])):
                    f2.pop("buyer_name", None)
                d2["fields"] = f2
            data2[k] = d2
        elif isinstance(v, str) and k in ("transport_mode", "_transport_mode") and v.upper() == "AIR":
            data2[k] = "SEA"
        else:
            data2[k] = v
    txt2 = _S4CM_VESSEL_FLIGHT_RE.sub("Vessel", txt) if has_vf else txt
    return data2, txt2


_S4CM_PREV_RUN_CROSS_MATCH = run_cross_match


def run_cross_match(extracted_data, all_text="", *args, **kwargs):
    try:
        extracted_data, all_text = _s4cm_sanitize_cross(extracted_data, all_text)
    except Exception as exc:
        logger.warning("[cross] source=safe4-sea-prep confidence=0.00 decision_reason=%s | skipped", exc)
    return _S4CM_PREV_RUN_CROSS_MATCH(extracted_data, all_text, *args, **kwargs)
# ===== END SAFE APPEND v4 =====

# ===== SAFE APPEND v5: cross_matcher reinforcements (Air/LC frozen) =====
import re as _s5cm_re

_S5CM_COUNTRY_NAMES = frozenset({
    "UNITED KINGDOM", "UK", "UNITED STATES", "USA", "US", "INDIA", "CHINA",
    "JAPAN", "KOREA", "GERMANY", "FRANCE", "ITALY", "SPAIN", "NETHERLANDS",
    "BELGIUM", "SWITZERLAND", "AUSTRIA", "TURKEY", "EGYPT", "UAE",
    "UNITED ARAB EMIRATES", "SAUDI ARABIA", "KUWAIT", "QATAR", "PAKISTAN",
    "BANGLADESH", "SINGAPORE", "MALAYSIA", "THAILAND", "VIETNAM",
    "INDONESIA", "PHILIPPINES", "HONG KONG", "AUSTRALIA", "CANADA",
    "MEXICO", "BRAZIL", "SOUTH AFRICA", "RUSSIA", "IRELAND", "NORWAY",
    "SWEDEN", "DENMARK", "FINLAND",
})


def _s5cm_port_guard_in_docs(data):
    """If a doc's port_of_discharge/port_of_loading equals a country name,
    drop it so cross_doc does not produce a false conflict."""
    if not isinstance(data, dict):
        return
    for key in ("invoice", "packing_list", "bill_of_lading", "air_waybill"):
        d = data.get(key)
        if not isinstance(d, dict):
            continue
        f = d.get("fields") if isinstance(d.get("fields"), dict) else d
        if not isinstance(f, dict):
            continue
        for fld in ("port_of_discharge", "port_of_loading"):
            e = f.get(fld)
            if not isinstance(e, dict):
                continue
            v = str(e.get("value", "")).strip().upper().strip(" ,;.")
            if v and v in _S5CM_COUNTRY_NAMES:
                f.pop(fld, None)


_S5CM_PREV_RUN_CROSS = run_cross_match


def run_cross_match(extracted_data, all_text="", *args, **kwargs):
    try:
        if isinstance(extracted_data, dict):
            # copy to avoid mutating caller state
            data2 = {}
            for k, v in extracted_data.items():
                if isinstance(v, dict):
                    d2 = dict(v)
                    if isinstance(v.get("fields"), dict):
                        d2["fields"] = dict(v["fields"])
                    data2[k] = d2
                else:
                    data2[k] = v
            _s5cm_port_guard_in_docs(data2)
            extracted_data = data2
    except Exception as exc:
        logger.warning("[cross] source=s5cm-prep confidence=0.00 decision_reason=%s | skipped", exc)
    return _S5CM_PREV_RUN_CROSS(extracted_data, all_text, *args, **kwargs)
# ===== END SAFE APPEND v5 =====

# ===== SAFE APPEND v7: strict doc-driven transport lock + port-warning soften =====
import re as _s7cm_re

_S7CM_BL_MARKERS = ("bl_number", "container_number", "seal_number",
                    "vessel_name", "voyage_number", "bl_date")
_S7CM_AWB_MARKERS = ("awb_number", "mawb_number", "hawb_number", "flight_number",
                     "airport_of_departure", "airport_of_destination",
                     "chargeable_weight")

_S7CM_AIR_CODES = frozenset({
    "PRESENCE_AIR_WAYBILL", "PRESENCE_AIR_WAYBILL_SECONDARY", "PRESENCE_AIRWAY_BILL",
})
_S7CM_AIR_PREFIXES = ("AWB_", "MC99_", "MAWB_", "HAWB_", "AIRPORT_", "CHARGEABLE_", "AIR_")
_S7CM_SEA_CODES = frozenset({
    "PRESENCE_BILL_OF_LADING", "PRESENCE_BILL_OF_LADING_SECONDARY",
    "X12_CONTAINER", "X13_SEAL", "X14_VESSEL", "X14_VOYAGE", "X05_PRESENTATION_PERIOD",
})


def _s7cm_get_fields(doc):
    if not isinstance(doc, dict):
        return None
    f = doc.get("fields")
    return f if isinstance(f, dict) else doc


def _s7cm_has_any(fields, markers):
    if not isinstance(fields, dict):
        return False
    for k in markers:
        e = fields.get(k)
        if isinstance(e, dict) and e.get("value"):
            return True
        if e not in (None, "", []):
            return True
    return False


def _s7cm_detect_transport(data):
    if not isinstance(data, dict):
        return "UNKNOWN"
    bl = data.get("bill_of_lading")
    if isinstance(bl, dict):
        if str(bl.get("document_type") or "").upper() == "BILL_OF_LADING":
            return "SEA"
        f = _s7cm_get_fields(bl)
        if _s7cm_has_any(f, _S7CM_BL_MARKERS):
            return "SEA"
    awb = data.get("air_waybill")
    if isinstance(awb, dict):
        if str(awb.get("document_type") or "").upper() == "AIR_WAYBILL":
            return "AIR"
        f = _s7cm_get_fields(awb)
        if _s7cm_has_any(f, _S7CM_AWB_MARKERS):
            return "AIR"
    return "UNKNOWN"


def _s7cm_is_air_code(code):
    cu = str(code or "").upper()
    if cu in _S7CM_AIR_CODES:
        return True
    for p in _S7CM_AIR_PREFIXES:
        if cu.startswith(p):
            return True
    return False


def _s7cm_filter_transport(checks, data):
    tm = _s7cm_detect_transport(data)
    if tm == "SEA":
        for c in checks:
            if _s7cm_is_air_code(c.get("code")) and c.get("status") != "SKIP":
                c["status"] = "SKIP"
                c["message"] = "transport_mode_mismatch: SEA shipment (B/L present) - air rule skipped."
    elif tm == "AIR":
        for c in checks:
            if c.get("code") in _S7CM_SEA_CODES and c.get("status") != "SKIP":
                c["status"] = "SKIP"
                c["message"] = "transport_mode_mismatch: AIR shipment (AWB present) - ocean rule skipped."
    return checks


def _s7cm_fix_presence(checks, data):
    inv = data.get("invoice") if isinstance(data, dict) else None
    if not isinstance(inv, dict):
        return checks
    f = _s7cm_get_fields(inv)
    if not isinstance(f, dict):
        return checks
    has_country_dest = False
    for k in ("country_of_final_destination", "destination_country", "country_of_destination"):
        e = f.get(k)
        if isinstance(e, dict) and e.get("value"):
            has_country_dest = True
            break
    if not has_country_dest:
        return checks
    for c in checks:
        if c.get("code") == "PRESENCE_INVOICE_SECONDARY" and c.get("status") == "WARNING":
            msg = str(c.get("message", ""))
            if "port_of_discharge" in msg:
                new_msg = _s7cm_re.sub(r"(?:,\s*)?port_of_discharge(?:,\s*)?", ", ", msg)
                new_msg = _s7cm_re.sub(r"missing:\s*,", "missing: ", new_msg)
                new_msg = _s7cm_re.sub(r",\s*\.", ".", new_msg).strip()
                if "missing:" in new_msg:
                    after = new_msg.split("missing:", 1)[1].strip(" .;,")
                    if not after:
                        c["status"] = "PASS"
                        c["message"] = "Commercial Invoice mandatory fields present (country of destination specified)."
                    else:
                        c["message"] = new_msg
                else:
                    c["status"] = "PASS"
                    c["message"] = "Commercial Invoice mandatory fields present."
    return checks


_S7CM_PREV_RUN_CROSS = run_cross_match


def run_cross_match(extracted_data, all_text="", *args, **kwargs):
    result = _S7CM_PREV_RUN_CROSS(extracted_data, all_text, *args, **kwargs)
    try:
        if isinstance(result, dict) and isinstance(result.get("checks"), list):
            result["checks"] = _s7cm_filter_transport(result["checks"], extracted_data)
            result["checks"] = _s7cm_fix_presence(result["checks"], extracted_data)
            if "_derive" in globals():
                try:
                    status, risk, summary = _derive(result["checks"])
                    result["status"] = status
                    result["risk_score"] = risk
                    result["executive_summary"] = summary
                    result["errors"] = [
                        {"rule": c["rule"], "code": c["code"], "field": c["field"],
                         "type": c["status"], "message": c["message"],
                         "confidence": c.get("confidence", 1.0)}
                        for c in result["checks"] if c["status"] not in ("PASS", "SKIP")
                    ]
                except Exception:
                    pass
    except Exception as exc:
        logger.warning("[cross] source=s7cm confidence=0.00 decision_reason=%s | skipped", exc)
    return result
# ===== END SAFE APPEND v7 =====

# -- report 8c9d0c73: country_of_destination satisfies destination presence --
def _r8c_fields(res):
    if not isinstance(res, dict):
        return {}
    f = res.get("fields")
    return f if isinstance(f, dict) else res


def _r8c_val(f, k):
    v = (f or {}).get(k)
    return str(v.get("value") or "") if isinstance(v, dict) else (str(v) if v else "")


def _r8c_destination_gate(res, data):
    """PRESENCE_* checks: country_of_destination satisfies destination presence
    when port_of_discharge is not printed on the commercial document."""
    if not isinstance(res, dict):
        return res
    d = data or {}
    inv_f = _r8c_fields(d.get("invoice"))
    has_dest = bool(_r8c_val(inv_f, "country_of_destination"))
    checks, errors = list(res.get("checks") or []), list(res.get("errors") or [])
    out_c, out_e = [], []
    for c in checks:
        code = str(c.get("code") or c.get("rule_id") or c.get("rule") or "")
        msg = str(c.get("message") or "")
        if code.upper().startswith("PRESENCE") and "missing:" in msg:
            slot = ("invoice" if "invoice" in msg.lower() else
                    "packing_list" if "packing list" in msg.lower() else "")
            f = _r8c_fields(d.get(slot)) if slot else {}
            names = [n.strip().rstrip(".") for n in msg.split("missing:", 1)[1].split(",")]
            keep = [n for n in names
                    if not (n == "port_of_discharge" and (has_dest or _r8c_val(f, "country_of_destination")))]
            c = dict(c)
            if keep:
                c["message"] = msg.split("missing:", 1)[0] + "missing: " + ", ".join(keep) + "."
            else:
                c["status"] = "PASS"
                c["message"] = (msg.split("missing:", 1)[0].strip()
                                + ": satisfied (country_of_destination present).")
        out_c.append(c)
    for e in errors:
        code = str(e.get("code") or e.get("rule") or "")
        msg = str(e.get("message") or "")
        drop = False
        if code.upper().startswith("PRESENCE") and "missing:" in msg:
            slot = ("invoice" if "invoice" in msg.lower() else
                    "packing_list" if "packing list" in msg.lower() else "")
            f = _r8c_fields(d.get(slot)) if slot else {}
            names = [n.strip().rstrip(".") for n in msg.split("missing:", 1)[1].split(",")]
            keep = [n for n in names
                    if not (n == "port_of_discharge" and (has_dest or _r8c_val(f, "country_of_destination")))]
            if not keep:
                drop = True
            else:
                e = dict(e)
                e["message"] = msg.split("missing:", 1)[0] + "missing: " + ", ".join(keep) + "."
        if not drop:
            out_e.append(e)
    fails = sum(1 for x in out_e if str(x.get("type", "")).upper() == "CRITICAL_FAIL")
    warns = sum(1 for x in out_e if str(x.get("type", "")).upper() in ("WARNING", "INFO"))
    res = dict(res)
    res["checks"], res["errors"] = out_c, out_e
    if isinstance(res.get("executive_summary"), dict):
        res["executive_summary"] = {"passed": sum(1 for x in out_c if x.get("status") == "PASS"),
                                    "warnings": warns, "failures": fails,
                                    "skipped": sum(1 for x in out_c if x.get("status") == "SKIP")}
    if "status" in res:
        res["status"] = "FAILED" if fails else ("REVIEW" if warns else "PASSED")
    if "risk_score" in res:
        res["risk_score"] = min(100, fails * 30 + warns * 10)
    return res


_R8C_PREV_RUN = run_cross_match


def run_cross_match(extracted, all_text="", destination_country="", disabled_rules=None):
    res = _R8C_PREV_RUN(extracted, all_text, destination_country, disabled_rules)
    try:
        return _r8c_destination_gate(res, extracted)
    except Exception:
        return res

# -- report 3e6e5bb5: invoice destination presence --
def _r3e_fields(res):
    if not isinstance(res, dict):
        return {}
    f = res.get("fields")
    return f if isinstance(f, dict) else res


def _r3e_val(f, k):
    v = (f or {}).get(k)
    return str(v.get("value") or "") if isinstance(v, dict) else (str(v) if v else "")


def _r3e_invoice_destination_gate(res, data):
    """PRESENCE_INVOICE_*: country_of_destination satisfies destination presence
    when port_of_discharge is not printed on the invoice. Nothing else changes."""
    if not isinstance(res, dict):
        return res
    inv_f = _r3e_fields((data or {}).get("invoice"))
    if not _r3e_val(inv_f, "country_of_destination"):
        return res
    checks, errors = list(res.get("checks") or []), list(res.get("errors") or [])
    out_c, out_e = [], []
    for c in checks:
        code = str(c.get("code") or c.get("rule_id") or c.get("rule") or "").upper()
        msg = str(c.get("message") or "")
        if code.startswith("PRESENCE_INVOICE") and "missing:" in msg and "invoice" in msg.lower():
            names = [n.strip().rstrip(".") for n in msg.split("missing:", 1)[1].split(",")]
            keep = [n for n in names if n != "port_of_discharge"]
            c = dict(c)
            if keep:
                c["message"] = msg.split("missing:", 1)[0] + "missing: " + ", ".join(keep) + "."
            else:
                c["status"] = "PASS"
                c["message"] = (msg.split("missing:", 1)[0].strip()
                                + ": satisfied (country_of_destination present).")
        out_c.append(c)
    for e in errors:
        code = str(e.get("code") or e.get("rule") or "").upper()
        msg = str(e.get("message") or "")
        if code.startswith("PRESENCE_INVOICE") and "missing:" in msg and "invoice" in msg.lower():
            names = [n.strip().rstrip(".") for n in msg.split("missing:", 1)[1].split(",")]
            keep = [n for n in names if n != "port_of_discharge"]
            if not keep:
                continue
            e = dict(e)
            e["message"] = msg.split("missing:", 1)[0] + "missing: " + ", ".join(keep) + "."
        out_e.append(e)
    fails = sum(1 for x in out_e if str(x.get("type", "")).upper() == "CRITICAL_FAIL")
    warns = sum(1 for x in out_e if str(x.get("type", "")).upper() in ("WARNING", "INFO"))
    res = dict(res)
    res["checks"], res["errors"] = out_c, out_e
    if isinstance(res.get("executive_summary"), dict):
        res["executive_summary"] = {"passed": sum(1 for x in out_c if x.get("status") == "PASS"),
                                    "warnings": warns, "failures": fails,
                                    "skipped": sum(1 for x in out_c if x.get("status") == "SKIP")}
    if "status" in res:
        res["status"] = "FAILED" if fails else ("REVIEW" if warns else "PASSED")
    if "risk_score" in res:
        res["risk_score"] = min(100, fails * 30 + warns * 10)
    return res


_R3E_PREV_RUN = run_cross_match


def run_cross_match(extracted, all_text="", destination_country="", disabled_rules=None):
    res = _R3E_PREV_RUN(extracted, all_text, destination_country, disabled_rules)
    try:
        return _r3e_invoice_destination_gate(res, extracted)
    except Exception:
        return res

# -- report d337e74f: invoice final-destination presence --
def _d33_fields(res):
    if not isinstance(res, dict):
        return {}
    f = res.get("fields")
    return f if isinstance(f, dict) else res


def _d33_val(f, k):
    v = (f or {}).get(k)
    return str(v.get("value") or "") if isinstance(v, dict) else (str(v) if v else "")


def _d33_destination_gate(res, data):
    """PRESENCE_INVOICE*: a printed final-destination country satisfies the
    destination requirement. ONLY port_of_discharge is affected; every other
    rule (incl. X16_HS_CODE) passes through byte-identical."""
    if not isinstance(res, dict):
        return res
    inv = _d33_fields((data or {}).get("invoice"))
    dest = (_d33_val(inv, "country_of_destination")
            or _d33_val(inv, "country_of_final_destination"))
    if not dest:
        return res
    checks, errors = list(res.get("checks") or []), list(res.get("errors") or [])
    out_c, out_e = [], []
    for c in checks:
        code = str(c.get("code") or c.get("rule_id") or c.get("rule") or "").upper()
        msg = str(c.get("message") or "")
        if code.startswith("PRESENCE_INVOICE") and "missing:" in msg and "invoice" in msg.lower():
            names = [n.strip().rstrip(".") for n in msg.split("missing:", 1)[1].split(",")]
            keep = [n for n in names if n != "port_of_discharge"]
            c = dict(c)
            if keep:
                c["message"] = msg.split("missing:", 1)[0] + "missing: " + ", ".join(keep) + "."
            else:
                c["status"] = "PASS"
                c["message"] = (msg.split("missing:", 1)[0].strip()
                                + ": satisfied (final destination country present).")
        out_c.append(c)
    for e in errors:
        code = str(e.get("code") or e.get("rule") or "").upper()
        msg = str(e.get("message") or "")
        if code.startswith("PRESENCE_INVOICE") and "missing:" in msg and "invoice" in msg.lower():
            names = [n.strip().rstrip(".") for n in msg.split("missing:", 1)[1].split(",")]
            keep = [n for n in names if n != "port_of_discharge"]
            if not keep:
                continue
            e = dict(e)
            e["message"] = msg.split("missing:", 1)[0] + "missing: " + ", ".join(keep) + "."
        out_e.append(e)
    fails = sum(1 for x in out_e if str(x.get("type", "")).upper() == "CRITICAL_FAIL")
    warns = sum(1 for x in out_e if str(x.get("type", "")).upper() in ("WARNING", "INFO"))
    res = dict(res)
    res["checks"], res["errors"] = out_c, out_e
    if isinstance(res.get("executive_summary"), dict):
        res["executive_summary"] = {"passed": sum(1 for x in out_c if x.get("status") == "PASS"),
                                    "warnings": warns, "failures": fails,
                                    "skipped": sum(1 for x in out_c if x.get("status") == "SKIP")}
    if "status" in res:
        res["status"] = "FAILED" if fails else ("REVIEW" if warns else "PASSED")
    if "risk_score" in res:
        res["risk_score"] = min(100, fails * 30 + warns * 10)
    return res


_D33_PREV_RUN = run_cross_match


def run_cross_match(extracted, all_text="", destination_country="", disabled_rules=None):
    res = _D33_PREV_RUN(extracted, all_text, destination_country, disabled_rules)
    try:
        return _d33_destination_gate(res, extracted)
    except Exception:
        return res

# -- FINAL AUTHORITY dest gate d337e74f --
def _fa_fields(r):
    if not isinstance(r, dict): return {}
    f = r.get("fields")
    return f if isinstance(f, dict) else r
def _fa_v(f,k):
    v=(f or {}).get(k)
    return str(v.get("value") or "") if isinstance(v,dict) else (str(v) if v else "")
def _fa_dest_gate(res, data):
    if not isinstance(res, dict): return res
    inv=_fa_fields((data or {}).get("invoice"))
    if not (_fa_v(inv,"country_of_destination") or _fa_v(inv,"country_of_final_destination")):
        return res
    oc,oe=[],[]
    for c in list(res.get("checks") or []):
        code=str(c.get("code") or c.get("rule_id") or "").upper(); msg=str(c.get("message") or "")
        if code.startswith("PRESENCE_INVOICE") and "missing:" in msg and "invoice" in msg.lower():
            keep=[n.strip().rstrip(".") for n in msg.split("missing:",1)[1].split(",") if n.strip().rstrip(".")!="port_of_discharge"]
            c=dict(c)
            if keep: c["message"]=msg.split("missing:",1)[0]+"missing: "+", ".join(keep)+"."
            else:
                c["status"]="PASS"; c["message"]=msg.split("missing:",1)[0].strip()+": satisfied (final destination country present)."
        oc.append(c)
    for e in list(res.get("errors") or []):
        code=str(e.get("code") or e.get("rule") or "").upper(); msg=str(e.get("message") or "")
        if code.startswith("PRESENCE_INVOICE") and "missing:" in msg and "invoice" in msg.lower():
            keep=[n.strip().rstrip(".") for n in msg.split("missing:",1)[1].split(",") if n.strip().rstrip(".")!="port_of_discharge"]
            if not keep: continue
            e=dict(e); e["message"]=msg.split("missing:",1)[0]+"missing: "+", ".join(keep)+"."
        oe.append(e)
    f=sum(1 for x in oe if str(x.get("type","")).upper()=="CRITICAL_FAIL")
    w=sum(1 for x in oe if str(x.get("type","")).upper() in ("WARNING","INFO"))
    res=dict(res); res["checks"],res["errors"]=oc,oe
    if isinstance(res.get("executive_summary"),dict):
        res["executive_summary"]={"passed":sum(1 for x in oc if x.get("status")=="PASS"),"warnings":w,"failures":f,"skipped":sum(1 for x in oc if x.get("status")=="SKIP")}
    if "status" in res: res["status"]="FAILED" if f else ("REVIEW" if w else "PASSED")
    if "risk_score" in res: res["risk_score"]=min(100,f*30+w*10)
    return res
_FA_PREV_RUN = run_cross_match
def run_cross_match(extracted, all_text="", destination_country="", disabled_rules=None):
    res=_FA_PREV_RUN(extracted, all_text, destination_country, disabled_rules)
    try: return _fa_dest_gate(res, extracted)
    except Exception: return res


# ===== SAFE APPEND v9: SEA lock — strip aliased air fields + un-skip wrongly-skipped SEA rules =====
# Fixes report 3c545971: SEA B/L rules skipped as AIR because:
#   (a) extraction_pipeline._alias_fields creates awb_number/mawb_number/hawb_number
#       from bl_number -> transport_doc_number -> awb_number (spurious AIR signal)
#   (b) LC slot has transport_mode = UNKNOWN -> base transport gate misreads as AIR
# Solution: single source of truth for transport, aggressive strip of AIR markers
# from docs/text when SEA, then re-run any SEA rule that base wrongly skipped.
# Air-only and LC-only paths (when no B/L) untouched.
import re as _s9cm_re
import logging as _s9cm_logging

_s9cm_logger = _s9cm_logging.getLogger(__name__)

_S9CM_BL_MARKERS = ("bl_number", "container_number", "seal_number",
                    "vessel_name", "voyage_number", "bl_date", "clean_on_board_date")
_S9CM_AWB_MARKERS = ("awb_number", "mawb_number", "hawb_number", "flight_number",
                     "airport_of_departure", "airport_of_destination",
                     "chargeable_weight")
_S9CM_AIR_FIELDS = ("flight_number", "awb_number", "mawb_number", "hawb_number",
                    "airport_of_departure", "airport_of_destination",
                    "chargeable_weight")
_S9CM_SEA_RULES = frozenset({
    "PRESENCE_BILL_OF_LADING", "PRESENCE_BILL_OF_LADING_SECONDARY",
    "X12_CONTAINER", "X13_SEAL", "X14_VESSEL", "X14_VOYAGE", "X05_PRESENTATION_PERIOD",
})
_S9CM_AIR_TEXT_RE = _s9cm_re.compile(
    r"(?i)\bAIR\s*WAYBILL\b|\bAIRWAY\s+BILL\b|\bMAWB\b|\bHAWB\b|"
    r"\bAIRPORT\s+OF\s+(?:DEPARTURE|DESTINATION|LOADING)\b|\bCHARGEABLE\s+WEIGHT\b"
)


def _s9cm_get_fields(doc):
    if not isinstance(doc, dict):
        return None
    f = doc.get("fields")
    return f if isinstance(f, dict) else doc


def _s9cm_has(fields, markers):
    if not isinstance(fields, dict):
        return False
    for k in markers:
        e = fields.get(k)
        if isinstance(e, dict) and e.get("value"):
            return True
        if e not in (None, "", []):
            return True
    return False


def _s9cm_is_sea(data):
    if not isinstance(data, dict):
        return False
    bl = data.get("bill_of_lading")
    awb = data.get("air_waybill")
    bl_present = isinstance(bl, dict) and (
        str(bl.get("document_type") or "").upper() == "BILL_OF_LADING"
        or _s9cm_has(_s9cm_get_fields(bl), _S9CM_BL_MARKERS)
    )
    awb_present = isinstance(awb, dict) and (
        str(awb.get("document_type") or "").upper() == "AIR_WAYBILL"
        or _s9cm_has(_s9cm_get_fields(awb), _S9CM_AWB_MARKERS)
    )
    return bl_present and not awb_present


def _s9cm_is_air(data):
    if not isinstance(data, dict):
        return False
    bl = data.get("bill_of_lading")
    awb = data.get("air_waybill")
    bl_present = isinstance(bl, dict) and (
        str(bl.get("document_type") or "").upper() == "BILL_OF_LADING"
        or _s9cm_has(_s9cm_get_fields(bl), _S9CM_BL_MARKERS)
    )
    awb_present = isinstance(awb, dict) and (
        str(awb.get("document_type") or "").upper() == "AIR_WAYBILL"
        or _s9cm_has(_s9cm_get_fields(awb), _S9CM_AWB_MARKERS)
    )
    return awb_present and not bl_present


def _s9cm_preprocess(data, text):
    """Set consistent transport_mode on every doc; strip air markers when SEA."""
    if not isinstance(data, dict):
        return data, text
    is_sea = _s9cm_is_sea(data)
    is_air = _s9cm_is_air(data)
    data2 = {}
    for k, v in data.items():
        if isinstance(v, dict):
            d2 = dict(v)
            if is_sea:
                d2["transport_mode"] = "SEA"
                d2["_transport_mode"] = "SEA"
                f = d2.get("fields")
                if isinstance(f, dict):
                    f2 = dict(f)
                    for ak in _S9CM_AIR_FIELDS:
                        if ak in f2:
                            f2.pop(ak, None)
                    d2["fields"] = f2
            elif is_air:
                d2["transport_mode"] = "AIR"
                d2["_transport_mode"] = "AIR"
            data2[k] = d2
        else:
            data2[k] = v
    text2 = text or ""
    if is_sea:
        text2 = _S9CM_AIR_TEXT_RE.sub("", text2)
    return data2, text2


def _s9cm_severity(status):
    return {"CRITICAL_FAIL": 2, "WARNING": 1, "PASS": 0, "SKIP": -1}.get(str(status), -1)


def _s9cm_unskip_sea_rules(result, data_p, text_p):
    """Re-run SEA-only rules that base skipped with an 'air'/'transport' reason."""
    try:
        RULE_FNS_l = globals().get("RULE_FNS") or {}
        RULE_SCOPE_l = globals().get("RULE_SCOPE") or {}
        present_fn = globals().get("_present_docs")
        if not RULE_FNS_l or not callable(present_fn):
            return
        present = present_fn(data_p)
        for c in result.get("checks", []):
            code = c.get("code")
            if code not in _S9CM_SEA_RULES:
                continue
            if c.get("status") != "SKIP":
                continue
            msg_l = str(c.get("message", "")).lower()
            if "air" not in msg_l and "transport" not in msg_l:
                continue
            fn = RULE_FNS_l.get(code)
            if not callable(fn):
                continue
            scope = RULE_SCOPE_l.get(code, ("invoice", "packing_list", "bill_of_lading"))
            avail = tuple(k for k in scope if k in present)
            need = 1 if len(scope) == 1 else (2 if len(scope) >= 3 else len(scope))
            if len(avail) < need:
                continue
            scoped = {k: data_p.get(k) for k in avail}
            local = []
            def add(rid, status, message):
                local.append({"status": status, "message": message})
            try:
                fn(scoped, text_p, "", add)
            except Exception:
                continue
            if not local:
                continue
            worst = max(local, key=lambda x: _s9cm_severity(x["status"]))
            c["status"] = worst["status"]
            c["message"] = worst["message"]
            c["_s9_re_run"] = True
        # Re-derive summary
        derive_l = globals().get("_derive")
        if callable(derive_l):
            try:
                status, risk, summary = derive_l(result["checks"])
                result["status"] = status
                result["risk_score"] = risk
                result["executive_summary"] = summary
                result["errors"] = [
                    {"rule": c["rule"], "code": c["code"], "field": c["field"],
                     "type": c["status"], "message": c["message"],
                     "confidence": c.get("confidence", 1.0)}
                    for c in result["checks"] if c["status"] not in ("PASS", "SKIP")
                ]
            except Exception:
                pass
    except Exception as exc:
        _s9cm_logger.warning("[cross] source=s9cm-unskip confidence=0.00 decision_reason=%s | skipped", exc)


_S9CM_PREV_RUN = run_cross_match


def run_cross_match(extracted_data, all_text="", *args, **kwargs):
    data_p, text_p = _s9cm_preprocess(extracted_data, all_text)
    result = _S9CM_PREV_RUN(data_p, text_p, *args, **kwargs)
    try:
        if _s9cm_is_sea(extracted_data) and isinstance(result, dict) and isinstance(result.get("checks"), list):
            _s9cm_unskip_sea_rules(result, data_p, text_p)
    except Exception as exc:
        _s9cm_logger.warning("[cross] source=s9cm confidence=0.00 decision_reason=%s | skipped", exc)
    return result
# ===== END SAFE APPEND v9 =====


# -- unified transport mode v1: single source of truth (mandated semantics) --
try:
    from . import transport_mode as _TM
except Exception:
    try:
        import transport_mode as _TM
    except Exception:
        _TM = None

if _TM is not None:
    def _ag_is_air(data):
        return _TM.is_air_shipment(data)

    def _is_air(data):
        return _TM.is_air_shipment(data)

    def is_air_shipment(data):
        return _TM.is_air_shipment(data)

    def _is_air_shipment(data, modes=None):
        return _TM.is_air_shipment(data)

    def _ag_is_sea(data):
        return _TM.is_sea_shipment(data)

    def _is_sea(data):
        return _TM.is_sea_shipment(data)

    def is_sea_shipment(data):
        return _TM.is_sea_shipment(data)

    def _is_sea_shipment(data, modes=None):
        return _TM.is_sea_shipment(data)

_TM_PREV_RUN = run_cross_match


def run_cross_match(extracted, all_text="", destination_country="", disabled_rules=None, **kwargs):
    res = _TM_PREV_RUN(extracted, all_text, destination_country, disabled_rules, **kwargs)
    if _TM is None:
        return res
    try:
        return _TM.reconcile(res, extracted,
                             lambda clean: _TM_PREV_RUN(clean, all_text, destination_country,
                                                        disabled_rules, **kwargs))
    except Exception:
        return res

# -- additive cross-document identity branch v1 (X13_SEAL, X12_CONTAINER) --
import re as _xdoc_re

_XDOC_SLOTS = ("invoice", "packing_list", "bill_of_lading", "air_waybill")
_XDOC_FIELDS = {
    "seal_number": ("X13_SEAL", "Seal number"),
    "container_number": ("X12_CONTAINER", "Container number"),
}
_XDOC_NULL = {"", "-", "--", "N/A", "NA", "NIL", "NONE", "MISSING", "NULL", "TBA"}


def _xdoc_fields(res):
    if not isinstance(res, dict):
        return {}
    f = res.get("fields")
    return f if isinstance(f, dict) else res


def _xdoc_val(f, k):
    v = (f or {}).get(k)
    if isinstance(v, dict):
        return str(v.get("value") or "").strip()
    return str(v).strip() if v is not None else ""


def _xdoc_norm(v):
    """Path-agnostic identity normalisation: same on digital and OCR."""
    return _xdoc_re.sub(r"[^A-Z0-9]", "", str(v or "").upper())


try:
    from . import extraction_contracts as _xdoc_C
except Exception:
    try:
        import extraction_contracts as _xdoc_C
    except Exception:
        _xdoc_C = None

_XDOC_ISO_SHAPE = _xdoc_re.compile(r"^[A-Z]{4}\d{7}$")
_XDOC_LV = {}
_n = 10
for _ch in "ABCDEFGHIJKLMNOPQRSTUVWXYZ":
    while _n % 11 == 0:
        _n += 1
    _XDOC_LV[_ch] = _n
    _n += 1


def _xdoc_iso_ok(code):
    """ISO 6346 checksum; authoritative helper first, published algorithm as fallback."""
    try:
        if _xdoc_C is not None:
            return bool(_xdoc_C.iso6346_ok(code))
    except Exception:
        pass
    if not _XDOC_ISO_SHAPE.fullmatch(code or ""):
        return False
    total = 0
    for i, ch in enumerate(code[:10]):
        v = _XDOC_LV[ch] if ch.isalpha() else int(ch)
        total += v * (2 ** i)
    cd = total % 11
    if cd == 10:
        cd = 0
    return cd == int(code[10])


def _xdoc_trustworthy(field, norm, slot_fields):
    """Only structurally trustworthy values may drive an identity finding.
    A checksum-invalid container is already owned by X12's checksum finding,
    so it must never be re-reported as a cross-document mismatch (this is the
    engine's existing 'invoice container must not leak' contract)."""
    if not norm:
        return False
    if field == "container_number":
        return _xdoc_iso_ok(norm)
    if field == "seal_number":
        if _XDOC_ISO_SHAPE.fullmatch(norm):
            return False
        cv = _xdoc_norm(_xdoc_val(slot_fields, "container_number"))
        if cv and norm == cv:
            return False
        return len(norm) >= 3
    return True


def _xdoc_mismatches(data):
    d = data if isinstance(data, dict) else {}
    out = {}
    for field, (code, label) in _XDOC_FIELDS.items():
        seen = {}
        for slot in _XDOC_SLOTS:
            sf = _xdoc_fields(d.get(slot))
            raw = _xdoc_val(sf, field)
            if not raw or raw.upper() in _XDOC_NULL:
                continue
            n = _xdoc_norm(raw)
            if n and _xdoc_trustworthy(field, n, sf):
                seen.setdefault(n, []).append((slot, raw))
        if len(seen) > 1:
            out[field] = (code, label, seen)
    return out


def _xdoc_code(e):
    return str(e.get("code") or e.get("rule_id") or e.get("rule") or "").upper() \
        if isinstance(e, dict) else ""


def _xdoc_apply(res, data):
    """ADDITIVE ONLY. The original rule already ran untouched; this appends a
    cross-document verdict to the SAME rule code. Existing findings/messages are
    preserved (never replaced), one entry per rule, counts recomputed from checks.
    No mismatch => the result is returned byte-identical."""
    if not isinstance(res, dict):
        return res
    mm = _xdoc_mismatches(data)
    if not mm:
        return res
    checks = list(res.get("checks") or [])
    errors = list(res.get("errors") or [])
    changed = False
    for _field, (code, label, seen) in mm.items():
        detail = "; ".join("%s=%s" % (slot, raw) for g in seen.values() for slot, raw in g)
        msg = "%s mismatch across documents (%s)." % (label, detail)
        idx = next((i for i, c in enumerate(checks) if _xdoc_code(c) == code), None)
        if idx is None:
            checks.append({"rule": label, "rule_id": code, "field": label, "name": label,
                           "code": code, "status": "CRITICAL_FAIL", "message": msg,
                           "confidence": 1.0})
            changed = True
        else:
            c = dict(checks[idx])
            if msg not in str(c.get("message") or ""):
                old = str(c.get("message") or "").rstrip()
                c["message"] = (old + " " + msg).strip() if old else msg
                c["status"] = "CRITICAL_FAIL"
                c["confidence"] = 1.0
                checks[idx] = c
                changed = True
        ei = next((i for i, e in enumerate(errors) if _xdoc_code(e) == code), None)
        if ei is None:
            errors.append({"rule": label, "rule_id": code, "field": label, "code": code,
                           "type": "CRITICAL_FAIL", "message": msg, "confidence": 1.0})
            changed = True
        else:
            e = dict(errors[ei])
            if msg not in str(e.get("message") or ""):
                old = str(e.get("message") or "").rstrip()
                e["message"] = (old + " " + msg).strip() if old else msg
                e["type"] = "CRITICAL_FAIL"
                errors[ei] = e
                changed = True
    if not changed:
        return res
    out = dict(res)
    out["checks"], out["errors"] = checks, errors
    fails = sum(1 for c in checks if str(c.get("status")).upper() in ("CRITICAL_FAIL", "FAIL"))
    warns = sum(1 for c in checks if str(c.get("status")).upper() == "WARNING")
    if isinstance(out.get("executive_summary"), dict):
        es = dict(out["executive_summary"])
        es["failures"] = fails
        es["warnings"] = warns
        es["passed"] = sum(1 for c in checks if str(c.get("status")).upper() == "PASS")
        es["skipped"] = sum(1 for c in checks if str(c.get("status")).upper() == "SKIP")
        out["executive_summary"] = es
    if "status" in out:
        out["status"] = "FAILED" if fails else ("REVIEW" if warns else "PASSED")
    if "risk_score" in out:
        out["risk_score"] = min(100, fails * 30 + warns * 10)
    return out


_XDOC_PREV_RUN = run_cross_match


def run_cross_match(extracted, all_text="", destination_country="", disabled_rules=None, **kwargs):
    """Original engine untouched + additive cross-document identity branch."""
    res = _XDOC_PREV_RUN(extracted, all_text, destination_country, disabled_rules, **kwargs)
    try:
        return _xdoc_apply(res, extracted)
    except Exception:
        return res

