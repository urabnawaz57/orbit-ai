import ast, pathlib, sys, shutil

P = pathlib.Path("backend/services/cross_matcher.py")
src = P.read_text(encoding="utf-8")
try:
    tree = ast.parse(src)
except SyntaxError as e:
    print(f"[ABORT] File has syntax errors: {e}")
    sys.exit(1)

lines = src.splitlines(keepends=True)
targets = ["num", "similar", "_cross", "_date_hierarchy", "run_cross_match"]
ranges = []

for node in ast.walk(tree):
    if isinstance(node, ast.FunctionDef) and node.name in targets:
        ranges.append((node.lineno - 1, node.end_lineno, node.name))

if not ranges:
    print("[ABORT] AST found no target functions.")
    sys.exit(1)

ranges.sort(key=lambda x: x[0], reverse=True)

for start, end, name in ranges:
    print(f"Removing old {name} (lines {start+1}-{end})")
    del lines[start:end]

NEW_CODE = """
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
"""

lines.append(NEW_CODE)
bak = pathlib.Path(str(P) + ".bak_ast")
shutil.copy2(P, bak)
P.write_text("".join(lines), encoding="utf-8")
print(f"[OK] AST patch applied; backup = {bak}")