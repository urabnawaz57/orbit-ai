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
EXECUTABLE_MASTER = {"RULE_INC_01", "RULE_INC_08"}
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
        out.append({"rule_id": rid, "title": m.get("rule_name", rid), "docs": "INV",
                    "severity": "critical" if m.get("severity") == "CRITICAL_FAIL" else "warning",
                    "core": False, "locked": False,
                    "enabled": exe and rid not in disabled,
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
    def add(rid, status, msg):
        m = master.get(rid, {})
        cite = {"type": "law", "ref": m.get("legal_reference", ""), "quote": m.get("legal_quote", ""), "module": _MOD.get(m.get("category", ""), "CORE"), "lc_only": False}
        title = m.get("rule_name", rid)
        checks.append({"rule": title, "rule_id": title, "field": title, "name": title, "code": rid, "status": status, "message": msg, "confidence": 1.0, "cite": cite})
        if status != "PASS":
            errors.append({"rule": title, "field": title, "type": status, "message": msg, "confidence": 1.0, "cite": cite})
    inc = _gv(extracted.get("invoice"), "incoterms")
    if inc:
        if "RULE_INC_01" not in disabled and not re.search(r"20\d{2}", inc):
            add("RULE_INC_01", "WARNING", f"Incoterm '{inc}' states no version year - edition ambiguity (Incoterms 2020 Intro paras 9-11).")
        if "RULE_INC_08" not in disabled and inc.upper().startswith("DAT"):
            add("RULE_INC_08", "WARNING", "DAT is obsolete in Incoterms 2020 (renamed DPU, Intro paras 74-75); clarify intended rule/edition.")
    return {"checks": checks, "errors": errors}