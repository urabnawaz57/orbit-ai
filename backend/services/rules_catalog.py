import os, re, json, logging
logger = logging.getLogger(__name__)
try:
    from backend.services import rules_registry as reg
    from backend.services.rule_citations import cite_for
except ImportError:
    from services import rules_registry as reg
    from services.rule_citations import cite_for

_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "rules_master.json")

SUPERSEDED = {
    "DATE_HIERARCHY": "X05_DATE_HIERARCHY", "WEIGHT_MATCH": "X08_GROSS_WEIGHT",
    "NET_WEIGHT": "X09_NET_WEIGHT", "INVOICE_REFERENCE": "X04_INVOICE_REF",
    "SEAL_NUMBER": "X13_SEAL", "CONTAINER_NUMBER": "X12_CONTAINER",
    "HS_CODE": "X16_HS_CODE", "FREIGHT_TERMS": "X18_INCOTERMS_FREIGHT",
    "LINE_VALUE_MATH": "X21_LINE_MATH", "SHIPPER_MATCH": "X01_SHIPPER",
    "CONSIGNEE_MATCH": "X02_CONSIGNEE", "NOTIFY_PARTY": "X03_NOTIFY",
    "POL_MATCH": "X06_POL", "POD_MATCH": "X07_POD",
    "CARTON_COUNT": "X10_PACKAGE_COUNT", "CBM_VOLUME": "X11_CBM",
    "VESSEL_VOYAGE": "X14_VESSEL", "MARKS_NUMBERS": "X17_MARKS",
    "CARGO_DESCRIPTION": "X15_DESCRIPTION", "PARTY_ADDRESS": "X19_SHIPPER_ADDRESS",
    "PARTY_CONTACT": "X20_PARTY_CONTACT",
}
COVERED = {"RULE_HS_03": "X16_HS_CODE"}
EXECUTABLE_MASTER = {
    "RULE_INC_01", "RULE_INC_02", "RULE_INC_03", "RULE_INC_04", "RULE_INC_05",
    "RULE_INC_07", "RULE_INC_08", "RULE_INC_09", "RULE_INC_10",
    "RULE_MC99_01", "RULE_MC99_02", "RULE_MC99_04", "RULE_MC99_08",
    "RULE_URC_02", "RULE_URC_04", "RULE_URC_09",
    "RULE_URDG_01", "RULE_URDG_02", "RULE_URDG_03", "RULE_URDG_12", "RULE_URDG_13",
    "RULE_HS_01", "RULE_RKC_09",
}
_MOD = {"Air Transport (MC99)": "MC99", "Customs Declaration (RKC)": "RKC",
        "Rules of Origin (RKC Annex K)": "RKC", "Tariff Classification (HS)": "HS",
        "Contract Layer (UNIDROIT)": "UNIDROIT", "Sale Contract (CISG)": "CISG",
        "Trade Terms (Incoterms 2020)": "INCOTERMS", "Collections (URC 522)": "URC",
        "Guarantees (URDG 758)": "URDG"}
GATES = {
    "MC99": {"gate": "G3_AIR", "transport": "air", "lc": "any", "docs": ["air_waybill"]},
    "RKC": {"gate": "G6_CUSTOMS", "transport": "any", "lc": "any", "docs": ["goods_declaration"]},
    "HS": {"gate": "G6_CUSTOMS", "transport": "any", "lc": "any", "docs": []},
    "UNIDROIT": {"gate": "G7_CONTRACT", "transport": "any", "lc": "non_lc", "docs": ["contract"]},
    "CISG": {"gate": "G7_CONTRACT", "transport": "any", "lc": "non_lc", "docs": ["contract"]},
    "INCOTERMS": {"gate": "G8_INCOTERMS", "transport": "any", "lc": "any", "docs": []},
    "URC": {"gate": "G4_COLLECTION", "transport": "any", "lc": "collection", "docs": ["collection_instruction"]},
    "URDG": {"gate": "G5_GUARANTEE", "transport": "any", "lc": "any", "docs": ["guarantee"]},
}
_cache = None

def _master():
    global _cache
    if _cache is not None: return _cache
    try:
        with open(_PATH, "r", encoding="utf-8") as f: _cache = json.load(f)
    except Exception as e:
        logger.error(f"rules_master.json load failed: {e}"); _cache = {"meta": {}, "rules": []}
    return _cache

def gates(): return _master().get("meta", {}).get("applicability_gates", [])

def catalog_list(disabled=None):
    disabled = set(disabled or [])
    out = []
    for r in reg.registry_list():
        rid = r["rule_id"]
        if rid in SUPERSEDED: continue
        c = r.get("cite") or cite_for(rid)
        locked = bool(r.get("core"))
        out.append({**r, "module": c.get("module", "CORE"), "cite": c,
                    "executable": True, "locked": locked, "status": "active",
                    "enabled": True if locked else (rid not in disabled)})
    for m in _master().get("rules", []):
        rid = m["rule_id"]
        mod = _MOD.get(m.get("category", ""), "CORE")
        g = GATES.get(mod, {})
        exe = rid in EXECUTABLE_MASTER
        locked = (m.get("severity") == "CRITICAL_FAIL")
        out.append({"rule_id": rid, "title": m.get("rule_name", rid), "docs": "INV",
                    "severity": "critical" if locked else "warning",
                    "core": False, "locked": locked,
                    "enabled": True if locked else (rid not in disabled),
                    "desc": m.get("user_error_message", ""), "module": mod,
                    "cite": {"type": "law", "ref": m.get("legal_reference", ""), "quote": m.get("legal_quote", ""),
                             "module": mod, "lc_only": g.get("lc") == "lc_only"},
                    "executable": exe, "status": "active" if exe else "gated",
                    "gate": g.get("gate", ""), "transport": g.get("transport", "any"),
                    "lc_scope": g.get("lc", "any"), "required_docs": g.get("docs", []),
                    "covered_by": COVERED.get(rid),
                    "validation_logic": m.get("validation_logic", "")})
    return out

def library_list():
    out = []
    for m in _master().get("rules", []):
        rid = m["rule_id"]
        if rid in EXECUTABLE_MASTER: continue
        mod = _MOD.get(m.get("category", ""), "CORE")
        out.append({"rule_id": rid, "title": m.get("rule_name", rid), "module": mod,
                    "severity": "critical" if m.get("severity") == "CRITICAL_FAIL" else "warning",
                    "desc": m.get("user_error_message", ""),
                    "cite": {"type": "law", "ref": m.get("legal_reference", ""), "quote": m.get("legal_quote", ""), "module": mod},
                    "validation_logic": m.get("validation_logic", ""),
                    "covered_by": COVERED.get(rid), "status": "library"})
    return out

def library_count(): return len(library_list())

def _gv(doc, key):
    f = (doc or {}).get(key)
    v = f.get("value") if isinstance(f, dict) else f
    return "" if v in (None, "MISSING") else str(v).strip()

def run_catalog_checks(extracted, all_text="", lc_on=True, disabled=None):
    disabled = set(disabled or [])
    checks, errors = [], []
    master = {m["rule_id"]: m for m in _master().get("rules", [])}
    locked_master = {rid for rid, m in master.items() if m.get("severity") == "CRITICAL_FAIL"}

    def add(rid, status, msg):
        m = master.get(rid, {})
        cite = {"type": "law", "ref": m.get("legal_reference", ""), "quote": m.get("legal_quote", ""),
                "module": _MOD.get(m.get("category", ""), "CORE"), "lc_only": False}
        title = m.get("rule_name", rid)
        checks.append({"rule": title, "rule_id": title, "field": title, "name": title,
                       "code": rid, "status": status, "message": msg, "confidence": 1.0, "cite": cite})
        if status != "PASS":
            errors.append({"rule": title, "field": title, "type": status, "message": msg, "confidence": 1.0, "cite": cite})

    def on(rid):
        return rid in locked_master or rid not in disabled

    txt = all_text or ""
    air = bool(re.search(r"AIR\s*WAYBILL|\bAWB\b|AIRPORT\s+OF\s+(DEPARTURE|DESTINATION|LOADING)|\bMAWB\b|\bHAWB\b", txt, re.I))
    sea = bool(re.search(r"BILL\s+OF\s+LADING|\bVESSEL\b|OCEAN\s+FREIGHT|PORT\s+OF\s+(LOADING|DISCHARGE)|CONTAINER\s+NO", txt, re.I))
    coll = bool(re.search(r"URC\s*522|COLLECTION\s+INSTRUCTION|DOCUMENTS\s+AGAINST\s+(PAYMENT|ACCEPTANCE)|\bD/P\b|\bD/A\b", txt, re.I))
    guar = bool(re.search(r"URDG\s*758|BANK\s+GUARANTEE|GUARANTEE\s+NO|STAND[- ]?BY\s+LC", txt, re.I))
    cust = bool(re.search(r"GOODS\s+DECLARATION|CUSTOMS\s+DECLARATION|BILL\s+OF\s+ENTRY", txt, re.I))

    inc = _gv(extracted.get("invoice"), "incoterms")
    term = inc.split()[0].upper() if inc else ""
    if inc:
        m = re.search(r"\b(EXW|FCA|FAS|FOB|CFR|CIF|CPT|CIP|DAP|DPU|DDP)\b\s*([A-Za-z][A-Za-z\s,.'-]{2,50})?", txt, re.I)
        place = re.sub(r"(?i)incoterms\s*20\d{2}", "", (m.group(2) or "") if m else "").strip(" ,.-")
        yr = re.search(r"(EXW|FCA|FAS|FOB|CFR|CIF|CPT|CIP|DAP|DPU|DDP)\b[^.\n]{0,40}?\b(20\d{2})\b", txt, re.I) or re.search(r"Incoterms\s*(20\d{2})", txt, re.I)
        if on("RULE_INC_01") and not yr:
            add("RULE_INC_01", "WARNING", f"Incoterm '{inc}' states no version year - edition ambiguity (Incoterms 2020 Intro paras 9-11).")
        if on("RULE_INC_08") and term == "DAT":
            add("RULE_INC_08", "WARNING", "DAT is obsolete in Incoterms 2020 (renamed DPU, Intro paras 74-75); clarify intended rule/edition.")
        if on("RULE_INC_02") and (not place or len(place) < 3):
            add("RULE_INC_02", "CRITICAL_FAIL", "Incoterms rule lacks a specific named place; A2 delivery/risk/cost point indeterminable (Intro paras 12-20).")
        if on("RULE_INC_05") and term in ("FAS", "FOB", "CFR", "CIF") and air:
            add("RULE_INC_05", "CRITICAL_FAIL", f"Maritime rule {term} used on air carriage; use any-mode family (Incoterms 2020 Intro paras 42-50).")
        if on("RULE_INC_09"):
            v = re.search(r"(?i)\b(EXW|FCA|FAS|FOB|CFR|CIF|CPT|CIP|DAP|DPU|DDP)\b\s+(ex\s+ship'?s?\s+hold|stowed|trimmed|liner\s+terms|free\s+out|gross\s+for\s+net)", txt)
            if v:
                add("RULE_INC_09", "CRITICAL_FAIL", f"Altered Incoterms variant '{v.group(0).strip()}' without stated effect on delivery/risk (Intro para 78).")
        if on("RULE_INC_03") and term in ("CFR", "CIF", "CPT", "CIP") and re.search(r"(?i)risk\s+(passes?|transfers?)\b[^.\n]{0,60}?(destination|named\s+place)", txt):
            add("RULE_INC_03", "WARNING", "C-rule named place treated as risk/delivery point; risk passed earlier at shipment/handover (Intro paras 12, 26).")
        if on("RULE_INC_04"):
            icc = re.search(r"(?i)Institute\s+Cargo\s+Clauses\s*\(?([ABC])\)?", txt)
            if icc and term in ("CIF", "CIP"):
                need = "C" if term == "CIF" else "A"
                order = {"A": 3, "B": 2, "C": 1}
                if order[icc.group(1).upper()] < order[need]:
                    add("RULE_INC_04", "CRITICAL_FAIL", f"Insurance cover ICC({icc.group(1).upper()}) below {term} default ICC({need}) (Intro para 70).")
        if on("RULE_INC_07") and term == "FCA" and re.search(r"(?i)on\s*[- ]?board|shipped\s+on\s+board", txt) and extracted.get("bill_of_lading"):
            add("RULE_INC_07", "PASS", "FCA with on-board B/L via A6/B6 option - not a delivery-term conflict (Intro paras 63-66).")
        if on("RULE_INC_10") and re.search(r"\bVGM\b|verified\s+gross\s+mass", txt, re.I):
            add("RULE_INC_10", "PASS", "VGM allocation is outside Incoterms 2020 (Intro para 61); own-means carriage permitted (paras 71-73).")

    if air:
        if on("RULE_MC99_01"):
            miss = [l for l, pat in (("departure place", r"AIRPORT\s+OF\s+DEPARTURE|PLACE\s+OF\s+DEPARTURE"),
                                     ("destination place", r"AIRPORT\s+OF\s+DESTINATION|PLACE\s+OF\s+DESTINATION"),
                                     ("consignment weight", r"WEIGHT")) if not re.search(pat, txt, re.I)]
            if miss:
                add("RULE_MC99_01", "WARNING", f"Air waybill lacks {', '.join(miss)} (MC99 Art. 5); contract valid per Art. 9 but cross-check data incomplete.")
        if on("RULE_MC99_02"):
            if re.search(r"(?i)\b(one|two|1|2)\s*original", txt) and not re.search(r"(?i)(three|3)\s*original", txt):
                add("RULE_MC99_02", "WARNING", "Fewer than three AWB originals indicated (MC99 Art. 7(1)).")
            elif re.search(r"(?i)signature", txt) and re.search(r"(?i)printed|stamped", txt):
                add("RULE_MC99_02", "PASS", "Printed/stamped AWB signatures acceptable (MC99 Art. 7(3)).")
        if on("RULE_MC99_04"):
            add("RULE_MC99_04", "PASS", "Unverified AWB quantity/volume/condition statements are not evidence against the carrier (MC99 Art. 11(2)).")
        if on("RULE_MC99_08") and sea:
            add("RULE_MC99_08", "PASS", "Combined carriage: MC99 governs only the air leg (Art. 38(1)); unauthorized substitution deemed air (Art. 18(4)).")

    if coll:
        if on("RULE_URC_02") and re.search(r"(?i)\b(first|prompt|immediate)\b", txt):
            add("RULE_URC_02", "PASS", "Vague timing words disregarded; only exact periods bind (URC 522 Art. 5(b)).")
        if on("RULE_URC_04"):
            cons = _gv(extracted.get("bill_of_lading"), "consignee") or _gv(extracted.get("invoice"), "buyer_name")
            notify = _gv(extracted.get("bill_of_lading"), "notify_party")
            if re.search(r"(?i)\bbank\b", cons + " " + notify) and not re.search(r"(?i)prior\s+agreement|bank\s+agreement", txt):
                add("RULE_URC_04", "CRITICAL_FAIL", "Goods consigned to/to order of a bank without its prior agreement (URC 522 Art. 10(a)).")
        if on("RULE_URC_09") and re.search(r"(?i)case[- ]of[- ]need", txt) and not re.search(r"(?i)case[- ]of[- ]need[^.\n]{0,40}(powers|authority)", txt):
            add("RULE_URC_09", "PASS", "Case-of-need without stated powers cannot instruct banks (URC 522 Art. 25).")

    if guar:
        if on("RULE_URDG_01") and not re.search(r"(?i)revocable|irrevocable", txt):
            add("RULE_URDG_01", "PASS", "Guarantee silent on revocability = irrevocable on issue (URDG 758 Art. 4(b)).")
        if on("RULE_URDG_02") and re.search(r"(?i)condition", txt) and not re.search(r"(?i)document\s+required|supported\s+by\s+document", txt):
            add("RULE_URDG_02", "PASS", "Non-documentary conditions deemed not stated (URDG 758 Art. 7).")
        if on("RULE_URDG_03"):
            miss = [l for l, pat in (("amount/currency", r"AMOUNT|CURRENCY|SUM\s+OF"), ("expiry", r"EXPIRY|VALID\s+UNTIL|EXPIRE"),
                                     ("demand terms", r"DEMAND|DRAWING\s+CONDITION")) if not re.search(pat, txt, re.I)]
            if miss:
                add("RULE_URDG_03", "WARNING", f"Guarantee omits recommended content: {', '.join(miss)} (URDG 758 Art. 8).")
        if on("RULE_URDG_12") and not re.search(r"(?i)expiry|valid\s+until|expire", txt):
            add("RULE_URDG_12", "WARNING", "Guarantee states no expiry; deemed termination 3 years from issue (URDG 758 Art. 25(c)).")
        if on("RULE_URDG_13") and re.search(r"(?i)transfer\s*(request|requested|of\s+the\s+guarantee)", txt) and not re.search(r"(?i)transferable", txt):
            add("RULE_URDG_13", "CRITICAL_FAIL", "Transfer requested but guarantee not stated 'transferable' (URDG 758 Art. 33(a),(d)).")

    hs = _gv(extracted.get("invoice"), "hs_code") or _gv(extracted.get("packing_list"), "hs_code")
    if hs and on("RULE_HS_01"):
        digits = re.sub(r"\D", "", hs)
        if len(digits) < 6 or not re.fullmatch(r"\d+", re.sub(r"\s", "", hs)):
            add("RULE_HS_01", "CRITICAL_FAIL", f"HS code '{hs}' breaks the 6-digit structure (HS Convention Art. 3(1)(a)(i), 3(3)).")
    if cust and on("RULE_RKC_09"):
        try:
            amt = float(re.sub(r"[^0-9.]", "", _gv(extracted.get("invoice"), "total_amount")) or 0)
            cur = _gv(extracted.get("invoice"), "currency").upper()
            if cur == "USD" and 0 < amt <= 300:
                add("RULE_RKC_09", "PASS", "Within RKC Annex K Ch.2 exemptions no certificate of origin required; invoice declaration suffices.")
        except Exception:
            pass

    return {"checks": checks, "errors": errors}