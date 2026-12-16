import re
import math
import logging
from datetime import datetime, timezone

logger = logging.getLogger(__name__)

try:
    from backend.services.rules_registry import RULES as _REG, CORE_RULES
except Exception:
    _REG = []
    CORE_RULES = set()

DOC_ALIAS = {"INV": "invoice", "PL": "packing_list", "BL": "bill_of_lading"}
DOC_NAMES = {"invoice": "Commercial Invoice", "packing_list": "Packing List", "bill_of_lading": "Bill of Lading"}
ALL_DOCS = ("invoice", "packing_list", "bill_of_lading")

_FALLBACK_DOCS = {
    "DOCUMENTS_PRESENT": "INV+PL+BL",
    "PRESENCE_INVOICE": "INV", "PRESENCE_INVOICE_SECONDARY": "INV",
    "PRESENCE_PACKING_LIST": "PL", "PRESENCE_PACKING_LIST_SECONDARY": "PL",
    "PRESENCE_BILL_OF_LADING": "BL", "PRESENCE_BILL_OF_LADING_SECONDARY": "BL",
}


def _docs_for(rid):
    for entry in _REG:
        if entry[0] == rid:
            return {DOC_ALIAS[t] for t in str(entry[2]).upper().split("+") if t in DOC_ALIAS}
    return {DOC_ALIAS[t] for t in _FALLBACK_DOCS.get(rid, "INV+PL+BL").split("+") if t in DOC_ALIAS}


def gv(doc, key):
    if not doc:
        return ""
    f = doc.get(key)
    v = f.get("value") if isinstance(f, dict) else f
    return "" if v in (None, "MISSING") else str(v).strip()




def norm(s):
    return re.sub(r"\s+", " ", re.sub(r"[^A-Z0-9 ]", "", str(s).upper())).strip()




def vals(d, key, docs=ALL_DOCS):
    out = []
    for k in docs:
        if k in d:
            v = gv(d[k], key)
            if v:
                out.append((k, v))
    return out




def _presence(doc_key, keys, sev, rid):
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
    try:
        dt = datetime.strptime(s[:10], "%Y-%m-%d")
    except Exception:
        return
    age = (datetime.now(timezone.utc).replace(tzinfo=None) - dt).days
    if age > 21:
        add("X05_PRESENTATION_PERIOD", "WARNING", f"B/L is {age} days old (>21) - stale presentation risk (UCP 600 Art 14c).")
    else:
        add("X05_PRESENTATION_PERIOD", "PASS", f"B/L age {age} days within 21-day presentation window.")


def _freight(d, txt, dest, add):
    inc = norm(gv(d.get("invoice"), "incoterms"))
    fr = norm(gv(d.get("bill_of_lading"), "freight_terms"))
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
        add("X18_INCOTERMS_FREIGHT", "CRITICAL_FAIL", f"Incoterm {term} requires {expect} but B/L shows {fr}.")


def _line_math(d, txt, dest, add):
    inv = d.get("invoice")
    if not inv:
        return
    lines = inv.get("line_items") or []
    if not isinstance(lines, list) or not lines:
        return
    total = 0.0
    bad = []
    for i, ln in enumerate(lines, 1):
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
    rows = pl.get("carton_rows") or []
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
    ranges = pl.get("carton_ranges") or []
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
    rows = pl.get("carton_rows") or []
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
    vs = vals(d, "buyer_name")
    blc = gv(d.get("bill_of_lading"), "consignee")
    if blc:
        vs.append(("bill_of_lading", blc))
    if len(vs) < 2:
        return
    bk, bv = vs[0]
    for k, v in vs[1:]:
        if "TO ORDER" in norm(v) or "TO ORDER" in norm(bv):
            add("X02_CONSIGNEE", "WARNING", "To-Order L/C consignee detected - verify endorsement chain.")
        elif norm(bv) == norm(v) or similar(bv, v):
            add("X02_CONSIGNEE", "PASS", f"Consignee consistent between {DOC_NAMES[bk]} and {DOC_NAMES[k]}.")
        else:
            add("X02_CONSIGNEE", "CRITICAL_FAIL", f"Consignee conflict: {bv} vs {v}.")


RULE_FNS = {
    "PRESENCE_INVOICE": _presence("invoice", ["invoice_number", "invoice_date", "seller_name", "buyer_name", "total_amount", "currency", "hs_code"], "CRITICAL_FAIL", "PRESENCE_INVOICE"),
    "PRESENCE_INVOICE_SECONDARY": _presence("invoice", ["incoterms", "country_of_origin", "port_of_loading", "port_of_discharge"], "WARNING", "PRESENCE_INVOICE_SECONDARY"),
    "PRESENCE_PACKING_LIST": _presence("packing_list", ["number_of_packages", "gross_weight", "net_weight"], "CRITICAL_FAIL", "PRESENCE_PACKING_LIST"),
    "PRESENCE_PACKING_LIST_SECONDARY": _presence("packing_list", ["mark_and_numbers", "cbm", "seller_name", "port_of_loading"], "WARNING", "PRESENCE_PACKING_LIST_SECONDARY"),
    "PRESENCE_BILL_OF_LADING": _presence("bill_of_lading", ["bl_number", "bl_date", "shipper", "consignee", "vessel_name", "port_of_loading", "port_of_discharge", "gross_weight", "freight_terms"], "CRITICAL_FAIL", "PRESENCE_BILL_OF_LADING"),
    "PRESENCE_BILL_OF_LADING_SECONDARY": _presence("bill_of_lading", ["notify_party", "voyage_number", "cbm", "container_number", "seal_number"], "WARNING", "PRESENCE_BILL_OF_LADING_SECONDARY"),
    "X05_DATE_HIERARCHY": _date_hierarchy,
    "X05_PRESENTATION_PERIOD": _presentation,
    "X08_GROSS_WEIGHT": _cross("X08_GROSS_WEIGHT", "gross_weight", "CRITICAL_FAIL", numeric=True, tol=1),
    "X09_NET_WEIGHT": _cross("X09_NET_WEIGHT", "net_weight", "CRITICAL_FAIL", numeric=True, tol=1),
    "X04_INVOICE_REF": _cross("X04_INVOICE_REF", "invoice_number", "CRITICAL_FAIL"),
    "X13_SEAL": _cross("X13_SEAL", "seal_number", "CRITICAL_FAIL"),
    "X12_CONTAINER": _cross("X12_CONTAINER", "container_number", "CRITICAL_FAIL"),
    "X16_HS_CODE": _cross("X16_HS_CODE", "hs_code", "CRITICAL_FAIL", first6=True),
    "X18_INCOTERMS_FREIGHT": _freight,
    "X21_LINE_MATH": _line_math,
    "X01_SHIPPER": _cross("X01_SHIPPER", "seller_name", "CRITICAL_FAIL", fuzzy=True),
    "X02_CONSIGNEE": _consignee,
    "X03_NOTIFY": _cross("X03_NOTIFY", "notify_party", "WARNING", fuzzy=True),
    "X06_POL": _cross("X06_POL", "port_of_loading", "CRITICAL_FAIL", fuzzy=True),
    "X07_POD": _cross("X07_POD", "port_of_discharge", "CRITICAL_FAIL", fuzzy=True),
    "X10_PACKAGE_COUNT": _cross("X10_PACKAGE_COUNT", "number_of_packages", "CRITICAL_FAIL", numeric=True),
    "X11_CBM": _cross("X11_CBM", "cbm", "WARNING", numeric=True, tol=1),
    "X11_CBM_INTERNAL": _cbm_internal,
    "X14_VESSEL": _cross("X14_VESSEL", "vessel_name", "CRITICAL_FAIL", fuzzy=True),
    "X14_VOYAGE": _cross("X14_VOYAGE", "voyage_number", "CRITICAL_FAIL"),
    "X17_MARKS": _cross("X17_MARKS", "mark_and_numbers", "WARNING", fuzzy=True),
    "X15_DESCRIPTION": _cross("X15_DESCRIPTION", "goods_description", "CRITICAL_FAIL", fuzzy=True),
    "QUANTITY_CONSISTENCY": _cross("QUANTITY_CONSISTENCY", "quantity", "CRITICAL_FAIL", numeric=True),
    "X19_SHIPPER_ADDRESS": _cross("X19_SHIPPER_ADDRESS", "seller_address", "WARNING", fuzzy=True),
    "X19_CONSIGNEE_ADDRESS": _cross("X19_CONSIGNEE_ADDRESS", "buyer_address", "WARNING", fuzzy=True),
    "X20_PARTY_CONTACT": _cross("X20_PARTY_CONTACT", "seller_contact", "WARNING", fuzzy=True),
    "X22_CARTON_RANGES": _carton_ranges,
    "X23_DIMENSIONS_CBM": _dims_cbm,
}


def _present_docs(extracted_data: dict) -> set:
    present = set()
    for key in ALL_DOCS:
        d = extracted_data.get(key)
        if isinstance(d, dict) and any(
            (v.get("value") if isinstance(v, dict) else v) not in (None, "", [])
            for v in d.values()
        ):
            present.add(key)
    return present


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
    "mark_and_numbers": "Shipping Marks", "seller_name": "Shipper Name", "buyer_name": "Consignee Name",
    "total_amount": "Total Amount", "invoice_date": "Invoice Date", "packing_date": "Packing Date",
    "goods_description": "Goods Description", "quantity": "Quantity", "seller_address": "Shipper Address",
    "buyer_address": "Consignee Address", "seller_contact": "Shipper Contact", "consignee": "Consignee",
}
def _human(msg):
    return re.sub(r"[a-z][a-z0-9]*(?:_[a-z0-9]+)+", lambda m: FIELD_LABEL.get(m.group(0), m.group(0)), str(msg))



# --- INJECTED BY AST PATCHER ---
import re
from datetime import datetime

_UNIT_KG = {"KG": 1.0, "KGS": 1.0, "KILOGRAMS": 1.0, "MT": 1000.0, "T": 1000.0,
            "TONS": 1000.0, "TONNES": 1000.0, "LB": 0.453592, "LBS": 0.453592,
            "LBR": 0.453592, "G": 0.001, "GR": 0.001}
_PKG_SYNON = {"CARTON": "CARTON", "CARTONS": "CARTON", "CTN": "CARTON", "CTNS": "CARTON",
              "BOX": "CARTON", "BOXES": "CARTON", "PACKAGE": "CARTON", "PACKAGES": "CARTON",
              "PKGS": "CARTON", "PCS": "PCS", "PIECES": "PCS", "BAG": "BAG", "BAGS": "BAG",
              "DRUM": "DRUM", "DRUMS": "DRUM", "PALLET": "PALLET", "PALLETS": "PALLET",
              "ROLL": "ROLL", "ROLLS": "ROLL"}

def _words(s):
    out, cur = [], ""
    for ch in str(s):
        if ch.isalpha(): cur += ch
        else:
            if cur: out.append(cur); cur = ""
    if cur: out.append(cur)
    return out

def _unit_of(s):
    for w in reversed(_words(s)):
        u = w.upper()
        if u in _UNIT_KG or u in _PKG_SYNON: return u
    return ""

def num(s):
    try:
        txt = str(s)
        start = -1
        for j, ch in enumerate(txt):
            if ch in "0123456789": start = j; break
        if start < 0: return 0.0
        neg = "-" in txt[:start]
        end = start
        for j in range(start, len(txt)):
            if txt[j] in "0123456789.,": end = j + 1
            else: break
        v_str = txt[start:end]
        if "," in v_str and "." in v_str:
            v_str = v_str.replace(".", "").replace(",", ".") if v_str.rfind(",") > v_str.rfind(".") else v_str.replace(",", "")
        elif "," in v_str:
            seg = v_str.split(",")
            v_str = v_str.replace(",", "") if (len(seg) > 1 and len(seg[-1]) == 3) else v_str.replace(",", ".")
        v = float(v_str)
        return -v if neg else v
    except Exception:
        return 0.0

try:
    from rapidfuzz import fuzz as _fuzz
except Exception:
    _fuzz = None

_SUFFIX_MAP = {"CO": "COMPANY", "COMP": "COMPANY", "LTD": "LIMITED", "LLC": "LIMITED",
               "LLP": "LIMITED", "PLC": "LIMITED", "PVT": "PRIVATE"}
_STOP = {"PORT", "OF", "THE", "AND"}

def _norm_tokens(s):
    out = []
    for t in norm(s).split():
        t = _SUFFIX_MAP.get(t, t)
        if t in _STOP: continue
        out.append(t)
    return out

def fuzzy_grade(a, b, dest=""):
    ta, tb = _norm_tokens(a), _norm_tokens(b)
    if dest:
        dc = set(norm(dest).split())
        ta = [t for t in ta if t not in dc] or ta
        tb = [t for t in tb if t not in dc] or tb
    if not ta or not tb: return ("SKIP", 0.0)
    if ta == tb: return ("PASS", 100.0)
    sa, sb = set(ta), set(tb)
    if sa <= sb or sb <= sa: return ("PASS", 100.0)
    if _fuzz: r = float(_fuzz.token_set_ratio(" ".join(ta), " ".join(tb)))
    else: r = 100.0 * len(sa & sb) / max(len(sa), len(sb), 1)
    if r >= 85: return ("PASS", r)
    if r >= 60: return ("WARN", r)
    return ("FAIL", r)

def _voy(t):
    t = norm(t)
    for p in ("VOYAGE ", "VOY ", "NO "):
        if t.startswith(p): t = t[len(p):]; break
    if t.startswith("V") and len(t) > 1 and t[1] in "0123456789": t = t[1:]
    return t.lstrip(".")

def _cross(rid, key, sev, numeric=False, tol=0.0, fuzzy=False, first6=False, unit=False, graded=False):
    def fn(d, txt, dest, add):
        vs = vals(d, key)
        if len(vs) < 2: return
        bk, bv = vs[0]
        for k, v in vs[1:]:
            if numeric:
                a, b = num(bv), num(v)
                ua, ub = (_unit_of(bv), _unit_of(v)) if unit else ("", "")
                if ua in _UNIT_KG and ub in _UNIT_KG: a, b = a * _UNIT_KG[ua], b * _UNIT_KG[ub]
                elif unit and ua and ub and _PKG_SYNON.get(ua) != _PKG_SYNON.get(ub):
                    add(rid, "WARNING", f"{key} unit difference: {DOC_NAMES[bk]}={bv} vs {DOC_NAMES[k]}={v} - verify manually.")
                    continue
                base = max(abs(a), abs(b), 1)
                pct = abs(a - b) / base * 100.0
                if graded:
                    if pct <= 1: add(rid, "PASS", f"{key} consistent between {DOC_NAMES[bk]} and {DOC_NAMES[k]}.")
                    elif pct <= 10: add(rid, "WARNING", f"{key} differs {pct:.1f}%: {DOC_NAMES[bk]}={bv} vs {DOC_NAMES[k]}={v}.")
                    else: add(rid, "CRITICAL_FAIL", f"{key} differs {pct:.1f}%: {DOC_NAMES[bk]}={bv} vs {DOC_NAMES[k]}={v}.")
                    continue
                ok = pct <= tol
            elif first6:
                da = "".join(ch for ch in bv if ch in "0123456789")
                db = "".join(ch for ch in v if ch in "0123456789")
                n = min(6, len(da), len(db))
                if n < 4: continue
                ok = da[:n] == db[:n]
            elif fuzzy:
                g, r = fuzzy_grade(bv, v, dest)
                if g == "SKIP": continue
                if g == "PASS": add(rid, "PASS", f"{key} consistent between {DOC_NAMES[bk]} and {DOC_NAMES[k]}."); continue
                if g == "WARN": add(rid, "WARNING", f"{key} wording variance ({r:.0f}%): {DOC_NAMES[bk]}={bv} vs {DOC_NAMES[k]}={v}."); continue
                add(rid, sev, f"{key} mismatch: {DOC_NAMES[bk]}={bv} vs {DOC_NAMES[k]}={v}.")
                continue
            else:
                if key in ("container_number", "seal_number"):
                    sa, sb = set(norm(bv).split()), set(norm(v).split())
                    ok = bool(sa & sb) if (sa and sb) else norm(bv) == norm(v)
                elif key == "voyage_number": ok = _voy(bv) == _voy(v)
                else: ok = norm(bv) == norm(v)
            if ok: add(rid, "PASS", f"{key} consistent between {DOC_NAMES[bk]} and {DOC_NAMES[k]}.")
            else: add(rid, sev, f"{key} mismatch: {DOC_NAMES[bk]}={bv} vs {DOC_NAMES[k]}={v}.")
    return fn

_DATE_FMTS = ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%d %b %Y", "%b %d, %Y", "%d-%b-%Y", "%Y/%m/%d", "%d %B %Y", "%B %d, %Y")
def _parse_date(s):
    s = str(s).strip()
    for cand in (s, s[:10]):
        for fmt in _DATE_FMTS:
            try:
                dt = datetime.strptime(cand, fmt)
                amb = False
                if fmt in ("%d/%m/%Y", "%d-%m-%Y"):
                    alt = fmt.replace("%d/%m", "%m/%d").replace("%d-%m", "%m-%d")
                    try: amb = datetime.strptime(cand, alt) != dt
                    except Exception: amb = False
                return dt, amb
            except Exception: continue
    return None, False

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
                if a: amb.add(label)
    if "B/L" in parsed and ("Invoice" in parsed or "Packing List" in parsed):
        earlier = [l for l in ("Invoice", "Packing List") if l in parsed and parsed["B/L"] < parsed[l]]
        if earlier:
            if amb & (set(earlier) | {"B/L"}): add("X05_DATE_HIERARCHY", "WARNING", f"B/L date precedes {', '.join(earlier)} date but format is ambiguous - verify manually.")
            else: add("X05_DATE_HIERARCHY", "CRITICAL_FAIL", f"B/L date precedes {', '.join(earlier)} date (non-sequential timeline).")
        else: add("X05_DATE_HIERARCHY", "PASS", "Date hierarchy sequential.")

def run_cross_match(extracted_data: dict, all_text: str = "", destination_country: str = "", disabled_rules=None) -> dict:
    checks = []
    errors = []
    disabled = set(disabled_rules or [])
    def add(rid, status, message):
        title = TITLES.get(rid, rid.replace("_", " ").title())
        msg = _human(message)
        checks.append({"rule": title, "rule_id": rid, "field": title, "name": title, "code": rid, "status": status, "message": msg, "confidence": 1.0})
    present = _present_docs(extracted_data)
    missing = [DOC_NAMES[k] for k in ALL_DOCS if k not in present]
    if missing: add("DOCUMENTS_PRESENT", "WARNING", "Not uploaded: " + ", ".join(missing) + ".")
    else: add("DOCUMENTS_PRESENT", "PASS", "All three documents present.")
    try:
        from backend.services.rules_catalog import SUPERSEDED as _SUP
    except Exception:
        try:
            from services.rules_catalog import SUPERSEDED as _SUP
        except Exception: _SUP = set()
    for rid, fn in RULE_FNS.items():
        if rid in _SUP: continue
        if rid in disabled and rid not in CORE_RULES: continue
        req = _docs_for(rid)
        avail = req & present
        single_doc_rule = rid.startswith("PRESENCE_") or rid in ("X05_PRESENTATION_PERIOD", "X11_CBM_INTERNAL", "X22_CARTON_RANGES", "X23_DIMENSIONS_CBM", "LINE_VALUE_MATH", "X21_LINE_MATH")
        if single_doc_rule:
            if not (req & present): continue
        elif len(avail) < 2: continue
        scoped = {k: extracted_data.get(k) for k in avail}
        try: fn(scoped, all_text, destination_country, add)
        except Exception as e: logger.error(f"rule {rid} failed: {e}")
    _ORD = {"CRITICAL_FAIL": 2, "WARNING": 1, "PASS": 0}
    _best, _order = {}, []
    for c in checks:
        r = c["code"]
        if r not in _best: _order.append(r); _best[r] = c
        elif _ORD[c["status"]] > _ORD[_best[r]["status"]]: _best[r] = c
    checks = [_best[r] for r in _order]
    errors = [{"rule": c["rule"], "code": c["code"], "field": c["field"], "type": c["status"], "message": c["message"], "confidence": c.get("confidence", 1.0)} for c in checks if c["status"] != "PASS"]
    failures = sum(1 for c in checks if c["status"] == "CRITICAL_FAIL")
    warnings = sum(1 for c in checks if c["status"] == "WARNING")
    passed = sum(1 for c in checks if c["status"] == "PASS")
    status = "PASS" if failures == 0 and warnings == 0 else ("FAILED" if failures > 0 else "REVIEW")
    return {"status": status, "risk_score": min(100, failures * 30 + warnings * 10), "executive_summary": {"passed": passed, "warnings": warnings, "failures": failures}, "checks": checks, "errors": errors}

RULE_FNS = {
    "PRESENCE_INVOICE": _presence("invoice", ["invoice_number", "invoice_date", "seller_name", "buyer_name", "total_amount", "currency", "hs_code"], "CRITICAL_FAIL", "PRESENCE_INVOICE"),
    "PRESENCE_INVOICE_SECONDARY": _presence("invoice", ["incoterms", "country_of_origin", "port_of_loading", "port_of_discharge"], "WARNING", "PRESENCE_INVOICE_SECONDARY"),
    "PRESENCE_PACKING_LIST": _presence("packing_list", ["number_of_packages", "gross_weight", "net_weight"], "CRITICAL_FAIL", "PRESENCE_PACKING_LIST"),
    "PRESENCE_PACKING_LIST_SECONDARY": _presence("packing_list", ["mark_and_numbers", "cbm", "seller_name", "port_of_loading"], "WARNING", "PRESENCE_PACKING_LIST_SECONDARY"),
    "PRESENCE_BILL_OF_LADING": _presence("bill_of_lading", ["bl_number", "bl_date", "shipper", "consignee", "vessel_name", "port_of_loading", "port_of_discharge", "gross_weight", "freight_terms"], "CRITICAL_FAIL", "PRESENCE_BILL_OF_LADING"),
    "PRESENCE_BILL_OF_LADING_SECONDARY": _presence("bill_of_lading", ["notify_party", "voyage_number", "cbm", "container_number", "seal_number"], "WARNING", "PRESENCE_BILL_OF_LADING_SECONDARY"),
    "X05_DATE_HIERARCHY": _date_hierarchy,
    "X05_PRESENTATION_PERIOD": _presentation,
    "X08_GROSS_WEIGHT": _cross("X08_GROSS_WEIGHT", "gross_weight", "CRITICAL_FAIL", numeric=True, tol=1, unit=True),
    "X09_NET_WEIGHT": _cross("X09_NET_WEIGHT", "net_weight", "CRITICAL_FAIL", numeric=True, tol=1, unit=True),
    "X04_INVOICE_REF": _cross("X04_INVOICE_REF", "invoice_number", "CRITICAL_FAIL"),
    "X13_SEAL": _cross("X13_SEAL", "seal_number", "CRITICAL_FAIL"),
    "X12_CONTAINER": _cross("X12_CONTAINER", "container_number", "CRITICAL_FAIL"),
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
    "X17_MARKS": _cross("X17_MARKS", "mark_and_numbers", "WARNING", fuzzy=True),
    "X15_DESCRIPTION": _cross("X15_DESCRIPTION", "goods_description", "CRITICAL_FAIL", fuzzy=True),
    "QUANTITY_CONSISTENCY": _cross("QUANTITY_CONSISTENCY", "quantity", "CRITICAL_FAIL", numeric=True),
    "X19_SHIPPER_ADDRESS": _cross("X19_SHIPPER_ADDRESS", "seller_address", "WARNING", fuzzy=True),
    "X19_CONSIGNEE_ADDRESS": _cross("X19_CONSIGNEE_ADDRESS", "buyer_address", "WARNING", fuzzy=True),
    "X20_PARTY_CONTACT": _cross("X20_PARTY_CONTACT", "seller_contact", "WARNING", fuzzy=True),
    "X22_CARTON_RANGES": _carton_ranges,
    "X23_DIMENSIONS_CBM": _dims_cbm,
}
