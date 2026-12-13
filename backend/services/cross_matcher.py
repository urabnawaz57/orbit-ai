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
    return "" if v is None else str(v).strip()


def num(s):
    try:
        return float(re.sub(r"[^0-9.\-]", "", str(s)) or 0)
    except Exception:
        return 0.0


def norm(s):
    return re.sub(r"\s+", " ", re.sub(r"[^A-Z0-9 ]", "", str(s).upper())).strip()


def similar(a, b):
    ta, tb = set(norm(a).split()), set(norm(b).split())
    if not ta or not tb:
        return False
    return len(ta & tb) / max(len(ta), len(tb)) >= 0.6


def vals(d, key, docs=ALL_DOCS):
    out = []
    for k in docs:
        if k in d:
            v = gv(d[k], key)
            if v:
                out.append((k, v))
    return out


def _cross(rid, key, sev, numeric=False, tol=0.0, fuzzy=False, first6=False):
    def fn(d, txt, dest, add):
        vs = vals(d, key)
        if len(vs) < 2:
            return
        bk, bv = vs[0]
        for k, v in vs[1:]:
            if numeric:
                a, b = num(bv), num(v)
                ok = abs(a - b) <= (tol / 100.0) * max(a, 1)
            elif first6:
                ok = re.sub(r"\D", "", bv)[:6] == re.sub(r"\D", "", v)[:6]
            elif fuzzy:
                ok = norm(bv) == norm(v) or similar(bv, v)
            else:
                ok = norm(bv) == norm(v)
            if ok:
                add(rid, "PASS", f"{key} consistent between {DOC_NAMES[bk]} and {DOC_NAMES[k]}.")
            else:
                add(rid, sev, f"{key} mismatch: {DOC_NAMES[bk]}={bv} vs {DOC_NAMES[k]}={v}.")
    return fn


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


def _date_hierarchy(d, txt, dest, add):
    inv_d = gv(d.get("invoice"), "invoice_date")
    pl_d = gv(d.get("packing_list"), "packing_date") or gv(d.get("packing_list"), "invoice_date")
    bl_d = gv(d.get("bill_of_lading"), "bl_date") or gv(d.get("bill_of_lading"), "shipped_on_board_date")
    parsed = {}
    for label, s in (("Invoice", inv_d), ("Packing List", pl_d), ("B/L", bl_d)):
        if s:
            for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%d %b %Y", "%b %d, %Y"):
                try:
                    parsed[label] = datetime.strptime(s[:10], fmt)
                    break
                except Exception:
                    continue
    if "B/L" in parsed and ("Invoice" in parsed or "Packing List" in parsed):
        earlier = [l for l in ("Invoice", "Packing List") if l in parsed and parsed["B/L"] < parsed[l]]
        if earlier:
            add("X05_DATE_HIERARCHY", "CRITICAL_FAIL", f"B/L date precedes {', '.join(earlier)} date (non-sequential timeline).")
        else:
            add("X05_DATE_HIERARCHY", "PASS", "Date hierarchy sequential (Invoice/PL <= B/L).")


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
    "DATE_HIERARCHY": _date_hierarchy, "X05_DATE_HIERARCHY": _date_hierarchy,
    "X05_PRESENTATION_PERIOD": _presentation,
    "WEIGHT_MATCH": _cross("WEIGHT_MATCH", "gross_weight", "CRITICAL_FAIL", numeric=True, tol=1),
    "X08_GROSS_WEIGHT": _cross("X08_GROSS_WEIGHT", "gross_weight", "CRITICAL_FAIL", numeric=True, tol=1),
    "NET_WEIGHT": _cross("NET_WEIGHT", "net_weight", "CRITICAL_FAIL", numeric=True, tol=1),
    "X09_NET_WEIGHT": _cross("X09_NET_WEIGHT", "net_weight", "CRITICAL_FAIL", numeric=True, tol=1),
    "INVOICE_REFERENCE": _cross("INVOICE_REFERENCE", "invoice_number", "CRITICAL_FAIL"),
    "X04_INVOICE_REF": _cross("X04_INVOICE_REF", "invoice_number", "CRITICAL_FAIL"),
    "SEAL_NUMBER": _cross("SEAL_NUMBER", "seal_number", "CRITICAL_FAIL"),
    "X13_SEAL": _cross("X13_SEAL", "seal_number", "CRITICAL_FAIL"),
    "CONTAINER_NUMBER": _cross("CONTAINER_NUMBER", "container_number", "CRITICAL_FAIL"),
    "X12_CONTAINER": _cross("X12_CONTAINER", "container_number", "CRITICAL_FAIL"),
    "HS_CODE": _cross("HS_CODE", "hs_code", "CRITICAL_FAIL", first6=True),
    "X16_HS_CODE": _cross("X16_HS_CODE", "hs_code", "CRITICAL_FAIL", first6=True),
    "FREIGHT_TERMS": _freight, "X18_INCOTERMS_FREIGHT": _freight,
    "LINE_VALUE_MATH": _line_math, "X21_LINE_MATH": _line_math,
    "SHIPPER_MATCH": _cross("SHIPPER_MATCH", "seller_name", "CRITICAL_FAIL", fuzzy=True),
    "X01_SHIPPER": _cross("X01_SHIPPER", "seller_name", "CRITICAL_FAIL", fuzzy=True),
    "CONSIGNEE_MATCH": _consignee, "X02_CONSIGNEE": _consignee,
    "NOTIFY_PARTY": _cross("NOTIFY_PARTY", "notify_party", "WARNING", fuzzy=True),
    "X03_NOTIFY": _cross("X03_NOTIFY", "notify_party", "WARNING", fuzzy=True),
    "POL_MATCH": _cross("POL_MATCH", "port_of_loading", "CRITICAL_FAIL", fuzzy=True),
    "X06_POL": _cross("X06_POL", "port_of_loading", "CRITICAL_FAIL", fuzzy=True),
    "POD_MATCH": _cross("POD_MATCH", "port_of_discharge", "CRITICAL_FAIL", fuzzy=True),
    "X07_POD": _cross("X07_POD", "port_of_discharge", "CRITICAL_FAIL", fuzzy=True),
    "CARTON_COUNT": _cross("CARTON_COUNT", "number_of_packages", "CRITICAL_FAIL", numeric=True),
    "X10_PACKAGE_COUNT": _cross("X10_PACKAGE_COUNT", "number_of_packages", "CRITICAL_FAIL", numeric=True),
    "CBM_VOLUME": _cross("CBM_VOLUME", "cbm", "WARNING", numeric=True, tol=1),
    "X11_CBM": _cross("X11_CBM", "cbm", "WARNING", numeric=True, tol=1),
    "X11_CBM_INTERNAL": _cbm_internal,
    "VESSEL_VOYAGE": _cross("VESSEL_VOYAGE", "vessel_name", "CRITICAL_FAIL", fuzzy=True),
    "X14_VESSEL": _cross("X14_VESSEL", "vessel_name", "CRITICAL_FAIL", fuzzy=True),
    "X14_VOYAGE": _cross("X14_VOYAGE", "voyage_number", "CRITICAL_FAIL"),
    "MARKS_NUMBERS": _cross("MARKS_NUMBERS", "mark_and_numbers", "WARNING", fuzzy=True),
    "X17_MARKS": _cross("X17_MARKS", "mark_and_numbers", "WARNING", fuzzy=True),
    "CARGO_DESCRIPTION": _cross("CARGO_DESCRIPTION", "goods_description", "CRITICAL_FAIL", fuzzy=True),
    "X15_DESCRIPTION": _cross("X15_DESCRIPTION", "goods_description", "CRITICAL_FAIL", fuzzy=True),
    "QUANTITY_CONSISTENCY": _cross("QUANTITY_CONSISTENCY", "quantity", "CRITICAL_FAIL", numeric=True),
    "X19_SHIPPER_ADDRESS": _cross("X19_SHIPPER_ADDRESS", "seller_address", "WARNING", fuzzy=True),
    "X19_CONSIGNEE_ADDRESS": _cross("X19_CONSIGNEE_ADDRESS", "buyer_address", "WARNING", fuzzy=True),
    "PARTY_ADDRESS": _cross("PARTY_ADDRESS", "seller_address", "WARNING", fuzzy=True),
    "PARTY_CONTACT": _cross("PARTY_CONTACT", "seller_contact", "WARNING", fuzzy=True),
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
    "DATE_HIERARCHY": "Date Hierarchy", "X05_DATE_HIERARCHY": "Date Hierarchy", "X05_PRESENTATION_PERIOD": "B/L Presentation Age",
    "WEIGHT_MATCH": "Gross Weight Match", "X08_GROSS_WEIGHT": "Gross Weight Match",
    "NET_WEIGHT": "Net Weight Match", "X09_NET_WEIGHT": "Net Weight Match",
    "INVOICE_REFERENCE": "Invoice Reference", "X04_INVOICE_REF": "Invoice Reference",
    "SEAL_NUMBER": "Seal Number", "X13_SEAL": "Seal Number",
    "CONTAINER_NUMBER": "Container Number", "X12_CONTAINER": "Container Number",
    "HS_CODE": "HS Code", "X16_HS_CODE": "HS Code",
    "FREIGHT_TERMS": "Incoterms vs Freight", "X18_INCOTERMS_FREIGHT": "Incoterms vs Freight",
    "LINE_VALUE_MATH": "Invoice Line Math", "X21_LINE_MATH": "Invoice Line Math",
    "SHIPPER_MATCH": "Shipper Match", "X01_SHIPPER": "Shipper Match",
    "CONSIGNEE_MATCH": "Consignee Match", "X02_CONSIGNEE": "Consignee Match",
    "NOTIFY_PARTY": "Notify Party", "X03_NOTIFY": "Notify Party",
    "POL_MATCH": "Port of Loading", "X06_POL": "Port of Loading",
    "POD_MATCH": "Port of Discharge", "X07_POD": "Port of Discharge",
    "CARTON_COUNT": "Package Count", "X10_PACKAGE_COUNT": "Package Count",
    "CBM_VOLUME": "CBM / Volume", "X11_CBM": "CBM / Volume", "X11_CBM_INTERNAL": "CBM Internal Sum",
    "VESSEL_VOYAGE": "Vessel", "X14_VESSEL": "Vessel", "X14_VOYAGE": "Voyage",
    "MARKS_NUMBERS": "Shipping Marks", "X17_MARKS": "Shipping Marks",
    "CARGO_DESCRIPTION": "Goods Description", "X15_DESCRIPTION": "Goods Description",
    "QUANTITY_CONSISTENCY": "Quantity", "X19_SHIPPER_ADDRESS": "Shipper Address",
    "X19_CONSIGNEE_ADDRESS": "Consignee Address", "PARTY_ADDRESS": "Party Address",
    "PARTY_CONTACT": "Party Contact", "X20_PARTY_CONTACT": "Party Contact",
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


def run_cross_match(extracted_data: dict, all_text: str = "", destination_country: str = "", disabled_rules=None) -> dict:
    checks = []
    errors = []
    disabled = set(disabled_rules or [])

    def add(rid, status, message):
        title = TITLES.get(rid, rid.replace("_", " ").title())
        msg = _human(message)
        checks.append({"rule": title, "rule_id": title, "field": title, "name": title,
                       "code": rid, "status": status, "message": msg, "confidence": 1.0})
        if status != "PASS":
            errors.append({"rule": title, "field": title, "type": status, "message": msg, "confidence": 1.0})

    present = _present_docs(extracted_data)

    missing = [DOC_NAMES[k] for k in ALL_DOCS if k not in present]
    if missing:
        add("DOCUMENTS_PRESENT", "WARNING",
            "Not uploaded: " + ", ".join(missing) + ". Checks involving these documents were skipped.")
    else:
        add("DOCUMENTS_PRESENT", "PASS", "All three documents (Invoice, Packing List, B/L) present.")

    try:
        from backend.services.rules_catalog import SUPERSEDED as _SUP
    except ImportError:
        from services.rules_catalog import SUPERSEDED as _SUP
    for rid, fn in RULE_FNS.items():
        if rid in _SUP: continue
        if rid in disabled and rid not in CORE_RULES:
            continue
        req = _docs_for(rid)
        avail = req & present
        single_doc_rule = rid.startswith("PRESENCE_") or rid in ("X05_PRESENTATION_PERIOD", "X11_CBM_INTERNAL", "X22_CARTON_RANGES", "X23_DIMENSIONS_CBM", "LINE_VALUE_MATH", "X21_LINE_MATH")
        if single_doc_rule:
            if not (req & present):
                continue
        elif len(avail) < 2:
            continue
        scoped = {k: extracted_data.get(k) for k in avail}
        try:
            fn(scoped, all_text, destination_country, add)
        except Exception as e:
            logger.error(f"rule {rid} failed: {e}")

    failures = sum(1 for c in checks if c["status"] == "CRITICAL_FAIL")
    warnings = sum(1 for c in checks if c["status"] == "WARNING")
    passed = sum(1 for c in checks if c["status"] == "PASS")
    status = "PASS" if failures == 0 and warnings == 0 else ("FAILED" if failures > 0 else "REVIEW")
    return {"status": status, "risk_score": min(100, failures * 30 + warnings * 10),
            "executive_summary": {"passed": passed, "warnings": warnings, "failures": failures},
            "checks": checks, "errors": errors}
