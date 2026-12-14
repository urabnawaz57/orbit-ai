import os, re, json, logging
from typing import Dict, Any, Set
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

# ALL 68 book rules executable
EXECUTABLE_MASTER = {
    "RULE_MC99_01","RULE_MC99_02","RULE_MC99_03","RULE_MC99_04","RULE_MC99_05","RULE_MC99_06","RULE_MC99_07","RULE_MC99_08",
    "RULE_RKC_01","RULE_RKC_02","RULE_RKC_03","RULE_RKC_04","RULE_RKC_05","RULE_RKC_06","RULE_RKC_07","RULE_RKC_08","RULE_RKC_09","RULE_RKC_10","RULE_RKC_11",
    "RULE_HS_01","RULE_HS_02","RULE_HS_03",
    "RULE_UNI_01","RULE_UNI_02","RULE_UNI_03","RULE_UNI_04","RULE_UNI_05","RULE_UNI_06",
    "RULE_CISG_01","RULE_CISG_02","RULE_CISG_03","RULE_CISG_04","RULE_CISG_05","RULE_CISG_06","RULE_CISG_07","RULE_CISG_08",
    "RULE_INC_01","RULE_INC_02","RULE_INC_03","RULE_INC_04","RULE_INC_05","RULE_INC_06","RULE_INC_07","RULE_INC_08","RULE_INC_09","RULE_INC_10",
    "RULE_URC_01","RULE_URC_02","RULE_URC_03","RULE_URC_04","RULE_URC_05","RULE_URC_06","RULE_URC_07","RULE_URC_08","RULE_URC_09",
    "RULE_URDG_01","RULE_URDG_02","RULE_URDG_03","RULE_URDG_04","RULE_URDG_05","RULE_URDG_06","RULE_URDG_07","RULE_URDG_08","RULE_URDG_09","RULE_URDG_10","RULE_URDG_11","RULE_URDG_12","RULE_URDG_13",
}

_MOD = {
    "Air Transport (MC99)": "MC99", "Customs Declaration (RKC)": "RKC",
    "Rules of Origin (RKC Annex K)": "RKC", "Tariff Classification (HS)": "HS",
    "Contract Layer (UNIDROIT)": "UNIDROIT", "Sale Contract (CISG)": "CISG",
    "Trade Terms (Incoterms 2020)": "INCOTERMS", "Collections (URC 522)": "URC",
    "Guarantees (URDG 758)": "URDG",
}
GATES = {
    "MC99":      {"gate": "G3_AIR",       "transport": "air",  "lc": "any",        "docs": ["air_waybill"]},
    "RKC":       {"gate": "G6_CUSTOMS",   "transport": "any",  "lc": "any",        "docs": ["goods_declaration"]},
    "HS":        {"gate": "G6_CUSTOMS",   "transport": "any",  "lc": "any",        "docs": []},
    "UNIDROIT":  {"gate": "G7_CONTRACT",  "transport": "any",  "lc": "non_lc",     "docs": ["contract"]},
    "CISG":      {"gate": "G7_CONTRACT",  "transport": "any",  "lc": "non_lc",     "docs": ["contract"]},
    "INCOTERMS": {"gate": "G8_INCOTERMS", "transport": "any",  "lc": "any",        "docs": []},
    "URC":       {"gate": "G4_COLLECTION","transport": "any",  "lc": "collection", "docs": ["collection_instruction"]},
    "URDG":      {"gate": "G5_GUARANTEE", "transport": "any",  "lc": "any",        "docs": ["guarantee"]},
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

def locked_master_ids() -> Set[str]:
    return {m["rule_id"] for m in _master().get("rules", []) if m.get("severity") == "CRITICAL_FAIL"}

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
        locked = (m.get("severity") == "CRITICAL_FAIL")
        out.append({"rule_id": rid, "title": m.get("rule_name", rid), "docs": "INV",
                    "severity": "critical" if locked else "warning",
                    "core": False, "locked": locked,
                    "enabled": True if locked else (rid not in disabled),
                    "desc": m.get("user_error_message", ""), "module": mod,
                    "cite": {"type": "law", "ref": m.get("legal_reference", ""), "quote": m.get("legal_quote", ""),
                             "module": mod, "lc_only": g.get("lc") == "lc_only"},
                    "executable": True, "status": "active",
                    "gate": g.get("gate", ""), "transport": g.get("transport", "any"),
                    "lc_scope": g.get("lc", "any"), "required_docs": g.get("docs", []),
                    "covered_by": COVERED.get(rid), "validation_logic": m.get("validation_logic", "")})
    return out

def library_list():
    out = []
    for m in _master().get("rules", []):
        mod = _MOD.get(m.get("category", ""), "CORE")
        out.append({"rule_id": m["rule_id"], "title": m.get("rule_name", m["rule_id"]), "module": mod,
                    "severity": "critical" if m.get("severity") == "CRITICAL_FAIL" else "warning",
                    "desc": m.get("user_error_message", ""),
                    "cite": {"type": "law", "ref": m.get("legal_reference", ""), "quote": m.get("legal_quote", ""), "module": mod},
                    "validation_logic": m.get("validation_logic", ""), "covered_by": COVERED.get(m["rule_id"]), "status": "library"})
    return out

def library_count(): return len(library_list())

def _gv(doc, key):
    f = (doc or {}).get(key)
    v = f.get("value") if isinstance(f, dict) else f
    return "" if v in (None, "MISSING") else str(v).strip()

def _detect_modes(all_text: str) -> Dict[str, bool]:
    t = all_text or ""
    return {
        "air": bool(re.search(r"AIR\s*WAYBILL|\bAWB\b|AIRPORT\s+OF\s+(DEPARTURE|DESTINATION|LOADING)|\bMAWB\b|\bHAWB\b", t, re.I)),
        "sea": bool(re.search(r"BILL\s+OF\s+LADING|\bVESSEL\b|OCEAN\s+FREIGHT|PORT\s+OF\s+(LOADING|DISCHARGE)|CONTAINER\s+NO", t, re.I)),
        "collection": bool(re.search(r"URC\s*522|COLLECTION\s+INSTRUCTION|DOCUMENTS\s+AGAINST\s+(PAYMENT|ACCEPTANCE)|\bD/P\b|\bD/A\b", t, re.I)),
        "guarantee": bool(re.search(r"URDG\s*758|BANK\s+GUARANTEE|GUARANTEE\s+NO|STAND[- ]?BY\s+LC", t, re.I)),
        "customs": bool(re.search(r"GOODS\s+DECLARATION|CUSTOMS\s+DECLARATION|BILL\s+OF\s+ENTRY", t, re.I)),
        "contract": bool(re.search(r"SALES?\s+CONTRACT|CONTRACT\s+NO|AGREEMENT", t, re.I)),
    }

def run_catalog_checks(extracted: Dict[str, Any], all_text: str = "", lc_on: bool = True, disabled: Set[str] = None):
    disabled = set(disabled or [])
    checks, errors = [], []
    master = {m["rule_id"]: m for m in _master().get("rules", [])}
    locked = locked_master_ids()
    modes = _detect_modes(all_text)
    txt = all_text or ""

    def add(rid, status, msg):
        m = master.get(rid, {})
        cite = {"type": "law", "ref": m.get("legal_reference", ""), "quote": m.get("legal_quote", ""),
                "module": _MOD.get(m.get("category", ""), "CORE"), "lc_only": False}
        title = m.get("rule_name", rid)
        checks.append({"rule": title, "rule_id": title, "field": title, "name": title,
                       "code": rid, "status": status, "message": msg, "confidence": 1.0, "cite": cite})
        if status != "PASS":
            errors.append({"rule": title, "field": title, "type": status, "message": msg, "confidence": 1.0, "cite": cite})

    def on(rid): return rid in locked or rid not in disabled

    # ===== GENERAL: INCOTERMS (runs on every scan with incoterms) =====
    inc = _gv(extracted.get("invoice"), "incoterms")
    if inc:
        term = inc.split()[0].upper()
        if on("RULE_INC_01") and not re.search(r"20\d{2}", txt):
            add("RULE_INC_01", "WARNING", f"Incoterm '{inc}' states no version year (Incoterms 2020 Intro paras 9-11).")
        if on("RULE_INC_02") and len(inc.split()) < 2:
            add("RULE_INC_02", "CRITICAL_FAIL", "Incoterms lacks specific named place (Intro paras 12-20).")
        if on("RULE_INC_03") and term in ("CFR","CIF","CPT","CIP") and re.search(r"(?i)risk\s+(passes?|transfers?).{0,60}(destination|named place)", txt):
            add("RULE_INC_03", "WARNING", "C-rule named place treated as risk point; risk passed earlier (Intro paras 12,26).")
        if on("RULE_INC_04"):
            icc = re.search(r"(?i)Institute Cargo Clauses\s*\(?([ABC])\)?", txt)
            if icc and term in ("CIF","CIP"):
                need = "C" if term == "CIF" else "A"; order = {"A":3,"B":2,"C":1}
                if order[icc.group(1).upper()] < order[need]:
                    add("RULE_INC_04", "CRITICAL_FAIL", f"Insurance ICC({icc.group(1).upper()}) below {term} default ICC({need}) (Intro para 70).")
        if on("RULE_INC_05") and term in ("FAS","FOB","CFR","CIF") and modes["air"]:
            add("RULE_INC_05", "CRITICAL_FAIL", f"Maritime rule {term} on air carriage (Intro paras 42-50).")
        if on("RULE_INC_06") and term == "FCA" and re.search(r"(?i)seller.{0,20}haulier|risk.{0,20}haulier", txt):
            add("RULE_INC_06", "WARNING", "FCA risk transfers at buyer-carrier handover, not seller haulier (Intro para 33).")
        if on("RULE_INC_07") and term == "FCA" and re.search(r"(?i)on[- ]?board", txt):
            add("RULE_INC_07", "PASS", "FCA on-board B/L via A6/B6 option - not a conflict (Intro paras 63-66).")
        if on("RULE_INC_08") and term == "DAT":
            add("RULE_INC_08", "WARNING", "DAT obsolete in Incoterms 2020, renamed DPU (Intro paras 74-75).")
        if on("RULE_INC_09"):
            v = re.search(r"(?i)\b(EXW|FCA|FAS|FOB|CFR|CIF|CPT|CIP|DAP|DPU|DDP)\s+(ex ship'?s? hold|stowed|trimmed|liner terms|free out)", txt)
            if v: add("RULE_INC_09", "CRITICAL_FAIL", f"Altered variant '{v.group(0).strip()}' without stated effect (Intro para 78).")
        if on("RULE_INC_10") and re.search(r"\bVGM\b|verified gross mass", txt, re.I):
            add("RULE_INC_10", "PASS", "VGM outside Incoterms 2020; own-means carriage permitted (Intro paras 61,71-73).")

    # ===== GENERAL: HS (runs on every scan with HS code) =====
    hs = _gv(extracted.get("invoice"), "hs_code") or _gv(extracted.get("packing_list"), "hs_code")
    if hs:
        if on("RULE_HS_01") and len(re.sub(r"\D", "", hs)) < 6:
            add("RULE_HS_01", "CRITICAL_FAIL", f"HS '{hs}' breaks 6-digit structure (HS Conv Art 3(1)(a)(i),3(3)).")
        if on("RULE_HS_02") and re.search(r"(?i)ignor(e|ing)\s+(GIR|notes|classification)", txt):
            add("RULE_HS_02", "WARNING", "Classification ignoring GIRs/Notes (HS Conv Art 3(1)(a)(ii)).")
        if on("RULE_HS_03"):
            a = re.sub(r"\D","",_gv(extracted.get("invoice"),"hs_code"))[:6]
            b = re.sub(r"\D","",_gv(extracted.get("packing_list"),"hs_code"))[:6]
            if a and b and a != b:
                add("RULE_HS_03", "CRITICAL_FAIL", "HS differs across documents (HS Conv Art 3(1)(a); RKC Annex K Rec 4).")

    # ===== AIR: MC99 (only air scans) =====
    if modes["air"]:
        if on("RULE_MC99_01"):
            miss = [l for l,p in (("departure",r"AIRPORT OF DEPARTURE"),("destination",r"AIRPORT OF DESTINATION"),("weight",r"WEIGHT")) if not re.search(p,txt,re.I)]
            if miss: add("RULE_MC99_01","WARNING",f"AWB lacks {', '.join(miss)} (MC99 Art 5).")
        if on("RULE_MC99_02"):
            if re.search(r"(?i)\b(one|two|1|2)\s*original",txt) and not re.search(r"(?i)(three|3)\s*original",txt):
                add("RULE_MC99_02","WARNING","Fewer than 3 AWB originals (MC99 Art 7(1)).")
            elif re.search(r"(?i)signature",txt) and re.search(r"(?i)printed|stamped",txt):
                add("RULE_MC99_02","PASS","Printed/stamped AWB signatures acceptable (MC99 Art 7(3)).")
        if on("RULE_MC99_03"):
            aw = re.search(r"(?i)(?:gross\s+)?weight[:\s]*([\d.]+)",txt); iv = _gv(extracted.get("invoice"),"gross_weight")
            if aw and iv:
                try:
                    if abs(float(aw.group(1))-float(re.sub(r"[^0-9.]","",iv)))>0.1:
                        add("RULE_MC99_03","CRITICAL_FAIL","AWB weight conflicts with commercial docs (MC99 Art 10).")
                except: pass
        if on("RULE_MC99_04"): add("RULE_MC99_04","PASS","Unverified AWB statements not evidence against carrier (MC99 Art 11(2)).")
        if on("RULE_MC99_05"):
            aw = re.search(r"(?i)weight[:\s]*([\d.]+)",txt); iv = _gv(extracted.get("invoice"),"total_amount")
            if aw and iv:
                try:
                    cap = 17*float(aw.group(1)); val = float(re.sub(r"[^0-9.]","",iv))
                    if val > cap and not re.search(r"(?i)special declaration|declared value",txt):
                        add("RULE_MC99_05","WARNING",f"Value {val:.0f} exceeds 17 SDR/kg cap {cap:.0f} (MC99 Art 22(3)).")
                except: pass
        if on("RULE_MC99_06"):
            if re.search(r"(?i)damage.{0,40}\b(1[5-9]|[2-9]\d)\s*days",txt): add("RULE_MC99_06","CRITICAL_FAIL","Damage complaint outside 14 days (MC99 Art 31(2)).")
            if re.search(r"(?i)delay.{0,40}\b(2[2-9]|[3-9]\d)\s*days",txt): add("RULE_MC99_06","CRITICAL_FAIL","Delay complaint outside 21 days (MC99 Art 31(3)).")
        if on("RULE_MC99_07") and re.search(r"(?i)(claim|suit|action).{0,40}(2 years|24 months|two years)",txt):
            add("RULE_MC99_07","WARNING","2-year limitation may have elapsed (MC99 Art 35(1)).")
        if on("RULE_MC99_08") and modes["sea"]:
            add("RULE_MC99_08","PASS","Combined carriage: MC99 governs air leg only (Art 38(1),18(4)).")

    # ===== COLLECTION: URC (only collection scans) =====
    if modes["collection"]:
        if on("RULE_URC_01"): add("RULE_URC_01","PASS","URC collection: no LC-style examination (Art 4(a)(2),12(c)).")
        if on("RULE_URC_02") and re.search(r"(?i)\b(first|prompt|immediate)\b",txt): add("RULE_URC_02","PASS","Vague timing disregarded (URC Art 5(b)).")
        if on("RULE_URC_03") and re.search(r"(?i)usance|tenor|days after sight",txt) and not re.search(r"(?i)\bD/[AP]\b",txt):
            add("RULE_URC_03","WARNING","Usance bill without D/A or D/P; release against payment only (URC Art 7(b)).")
        if on("RULE_URC_04"):
            cons = _gv(extracted.get("bill_of_lading"),"consignee") or _gv(extracted.get("invoice"),"buyer_name")
            if re.search(r"(?i)\bbank\b",cons) and not re.search(r"(?i)prior agreement|bank agreement",txt):
                add("RULE_URC_04","CRITICAL_FAIL","Consigned to bank without prior agreement (URC Art 10(a)).")
        if on("RULE_URC_05"): add("RULE_URC_05","WARNING","Docs must match collection instruction list (URC Art 12).")
        if on("RULE_URC_06") and re.search(r"(?i)partial payment.{0,30}release|release.{0,30}partial",txt):
            add("RULE_URC_06","CRITICAL_FAIL","Docs released against unauthorized partial payment (URC Art 19(b)).")
        if on("RULE_URC_07") and re.search(r"(?i)(interest|charges).{0,30}non[- ]?waivable",txt):
            add("RULE_URC_07","CRITICAL_FAIL","Docs delivered despite refusal of non-waivable interest/charges (URC Art 20(c),21(b)).")
        if on("RULE_URC_08") and re.search(r"(?i)acceptance.{0,30}(incomplete|incorrect)",txt):
            add("RULE_URC_08","WARNING","Acceptance form incomplete/incorrect (URC Art 22).")
        if on("RULE_URC_09") and re.search(r"(?i)case[- ]of[- ]need",txt) and not re.search(r"(?i)powers|authority",txt):
            add("RULE_URC_09","PASS","Case-of-need without powers cannot instruct banks (URC Art 25).")

    # ===== GUARANTEE: URDG (only guarantee scans) =====
    if modes["guarantee"]:
        if on("RULE_URDG_01") and not re.search(r"(?i)revocable|irrevocable",txt): add("RULE_URDG_01","PASS","Silent on revocability = irrevocable (URDG Art 4(b)).")
        if on("RULE_URDG_02") and re.search(r"(?i)condition",txt) and not re.search(r"(?i)document required|supported by document",txt): add("RULE_URDG_02","PASS","Non-documentary conditions deemed not stated (URDG Art 7).")
        if on("RULE_URDG_03"):
            miss = [l for l,p in (("amount/currency",r"AMOUNT|CURRENCY"),("expiry",r"EXPIRY|VALID UNTIL"),("demand",r"DEMAND")) if not re.search(p,txt,re.I)]
            if miss: add("RULE_URDG_03","WARNING",f"Guarantee omits {', '.join(miss)} (URDG Art 8).")
        if on("RULE_URDG_04") and re.search(r"(?i)amendment.{0,30}partial|partial.{0,30}acceptance",txt): add("RULE_URDG_04","CRITICAL_FAIL","Partial amendment acceptance = rejection (URDG Art 11(b),(e),(f)).")
        if on("RULE_URDG_05") and re.search(r"(?i)presentation.{0,30}(late|after expiry|incomplete)",txt): add("RULE_URDG_05","CRITICAL_FAIL","Presentation late/misplaced/incomplete (URDG Art 14).")
        if on("RULE_URDG_06") and re.search(r"(?i)(demand|supporting).{0,30}language",txt): add("RULE_URDG_06","WARNING","Party doc not in guarantee language (URDG Art 14(g)).")
        if on("RULE_URDG_07") and not re.search(r"(?i)breach statement|statement of breach",txt): add("RULE_URDG_07","CRITICAL_FAIL","Demand lacks breach statement (URDG Art 15(a),(c)).")
        if on("RULE_URDG_08") and re.search(r"(?i)demand.{0,30}dated before|supporting.{0,30}dated after",txt): add("RULE_URDG_08","CRITICAL_FAIL","Demand/supporting mis-dated (URDG Art 15(d)).")
        if on("RULE_URDG_09") and re.search(r"(?i)demand.{0,30}exceeds|supporting.{0,30}less than",txt): add("RULE_URDG_09","CRITICAL_FAIL","Demand exceeds available / supporting less than demand (URDG Art 17(e)).")
        if on("RULE_URDG_10") and re.search(r"(?i)conflict.{0,20}data|data.{0,20}conflict",txt): add("RULE_URDG_10","CRITICAL_FAIL","Demand package data conflict (URDG Art 19(b)).")
        if on("RULE_URDG_11") and re.search(r"(?i)rejection.{0,30}late|notice.{0,30}after 5th",txt): add("RULE_URDG_11","CRITICAL_FAIL","Rejection notice defective/late; preclusion (URDG Art 24(d)-(f)).")
        if on("RULE_URDG_12") and not re.search(r"(?i)expiry|valid until",txt): add("RULE_URDG_12","WARNING","No expiry; deemed 3 years from issue (URDG Art 25(c)).")
        if on("RULE_URDG_13") and re.search(r"(?i)transfer request",txt) and not re.search(r"(?i)transferable",txt): add("RULE_URDG_13","CRITICAL_FAIL","Not stated transferable / signed statement missing (URDG Art 33(a),(d)).")

    # ===== CUSTOMS: RKC (only customs scans) =====
    if modes["customs"]:
        if on("RULE_RKC_01"): add("RULE_RKC_01","WARNING","Declaration data should match commercial docs (RKC Std 3.8).")
        if on("RULE_RKC_02"): add("RULE_RKC_02","PASS","Format per RKC Std 3.11-3.16; surplus particulars not discrepancies.")
        if on("RULE_RKC_03") and re.search(r"(?i)incomplete declaration|provisional declaration",txt): add("RULE_RKC_03","PASS","Incomplete declaration with undertaking permitted (RKC Std 3.13-3.14).")
        if on("RULE_RKC_04") and re.search(r"(?i)inadvertent error|no fraud|no gross negligence",txt): add("RULE_RKC_04","WARNING","Inadvertent error without fraud; mitigation (RKC Std 3.39, Annex H Std 24).")
        if on("RULE_RKC_05") and re.search(r"(?i)release blocked|offence|missing permit",txt): add("RULE_RKC_05","WARNING","Release conditions not met (RKC Std 3.40,3.42).")
        if on("RULE_RKC_06") and re.search(r"(?i)wholly obtained",txt): add("RULE_RKC_06","WARNING","Wholly-obtained must fall in Annex K Ch1 Std 2 list.")
        if on("RULE_RKC_07") and re.search(r"(?i)multi[- ]?country|two or more countries",txt): add("RULE_RKC_07","WARNING","Multi-country origin via substantial transformation/HS (Annex K Ch1 Rec 3-4).")
        if on("RULE_RKC_08") and re.search(r"(?i)minimal operations|simple assembly|repack",txt): add("RULE_RKC_08","CRITICAL_FAIL","Minimal operations cannot confer origin (Annex K Ch1 Rec 6).")
        if on("RULE_RKC_09"):
            try:
                amt = float(re.sub(r"[^0-9.]","",_gv(extracted.get("invoice"),"total_amount")) or 0)
                if 0 < amt <= 300: add("RULE_RKC_09","PASS","Within Annex K Ch2 exemptions; invoice declaration suffices.")
            except: pass
        if on("RULE_RKC_10") and re.search(r"(?i)false origin|fraudulent origin",txt): add("RULE_RKC_10","CRITICAL_FAIL","False origin information (Annex K Ch2 Std 13).")
        if on("RULE_RKC_11") and re.search(r"(?i)verification request|control request",txt): add("RULE_RKC_11","PASS","Control request does not block release absent fraud (Annex K Ch3 Std 8-10).")

    # ===== NON-LC CONTRACT: CISG + UNIDROIT (only when LC off) =====
    if not lc_on:
        if on("RULE_CISG_01") and re.search(r"(?i)counter[- ]?offer|material alteration",txt): add("RULE_CISG_01","CRITICAL_FAIL","Material alteration = counter-offer (CISG Art 19(1),(3)).")
        if on("RULE_CISG_02") and re.search(r"(?i)non[- ]?material addition",txt): add("RULE_CISG_02","WARNING","Non-material additions became terms absent objection (CISG Art 19(2)).")
        if on("RULE_CISG_03") and re.search(r"(?i)hand over documents|document handover",txt): add("RULE_CISG_03","WARNING","Documents must be handed per contract time/place/form (CISG Art 34).")
        if on("RULE_CISG_04") and re.search(r"(?i)goods not identified|identification missing",txt): add("RULE_CISG_04","CRITICAL_FAIL","Goods not identified to contract; risk not passed (CISG Art 32(1),67(2)).")
        if on("RULE_CISG_05") and re.search(r"(?i)conformity|packaging adequate",txt): add("RULE_CISG_05","WARNING","Goods must conform in quantity/description/packaging (CISG Art 35).")
        if on("RULE_CISG_06"):
            g = _gv(extracted.get("invoice"),"gross_weight"); n = _gv(extracted.get("invoice"),"net_weight")
            if re.search(r"(?i)price per weight|weight[- ]?based",txt) and g and n and g != n:
                add("RULE_CISG_06","WARNING","Weight-based price must use net weight in doubt (CISG Art 56).")
        if on("RULE_CISG_07") and re.search(r"(?i)notice of non[- ]?conformity|examination window",txt): add("RULE_CISG_07","WARNING","Notice outside CISG Art 39 windows.")
        if on("RULE_CISG_08") and re.search(r"(?i)risk passage|insurance start",txt): add("RULE_CISG_08","WARNING","Risk passed at first-carrier handover; insurance must cover from then (CISG Art 67(1)).")
        if on("RULE_UNI_01") and re.search(r"(?i)unsigned|informal contract",txt): add("RULE_UNI_01","PASS","No form required; provable by any means (UNIDROIT Art 1.2).")
        if on("RULE_UNI_02") and re.search(r"(?i)language discrepancy|multilingual",txt): add("RULE_UNI_02","PASS","Original drafting version prevails (UNIDROIT Art 4.7).")
        if on("RULE_UNI_03") and re.search(r"(?i)unreasonable price|price reasonableness",txt): add("RULE_UNI_03","WARNING","Manifestly unreasonable pricing replaceable (UNIDROIT Art 5.1.7).")
        if on("RULE_UNI_04") and re.search(r"(?i)payment currency|exchange rate",txt): add("RULE_UNI_04","PASS","Place-currency payment permitted unless non-convertible/effectivo (UNIDROIT Art 6.1.9).")
        if on("RULE_UNI_05") and re.search(r"(?i)set[- ]?off notice",txt): add("RULE_UNI_05","WARNING","Set-off notice reduces payable amount (UNIDROIT Art 8.1,8.3).")
        if on("RULE_UNI_06") and re.search(r"(?i)confirmation letter|battle of forms",txt): add("RULE_UNI_06","WARNING","Added terms assessed under UNIDROIT Art 2.1.12,2.1.22.")

    return {"checks": checks, "errors": errors}