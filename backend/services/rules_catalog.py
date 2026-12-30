"""FalcTrust — rules_catalog.py (REWRITTEN, R1–R12 COMPLIANT).

Deterministic book-rule engine (MC99, RKC, HS, UNIDROIT, CISG, INCOTERMS, URC,
URDG) plus LC-only UCP 600 / ISBP 745 additions. NO AI, NO OCR, NO network; the
only file I/O is the cached rules_master.json read. Document-scoped text access
(_doc_text), English-only SKIP semantics, COVERED-rule de-duplication against
cross_matcher, preserved admin surface, mandated logging, never-raise, and
offline self-tests.
"""
import os
import re
import json
import logging
from typing import Any, Dict, List, Optional, Set

logger = logging.getLogger(__name__)

try:
    from backend.services import rules_registry as reg
    from backend.services.rule_citations import cite_for
except ImportError:
    try:
        from services import rules_registry as reg
        from services.rule_citations import cite_for
    except Exception:
        reg = None
        cite_for = None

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

# R1/R6: rules already implemented by cross_matcher must NEVER fire here.
COVERED = {
    "RULE_HS_03": "X16_HS_CODE",
    "UCP_04_FREIGHT_PREPAID": "X18_INCOTERMS_FREIGHT",
    "UCP_07_PRESENTATION": "X05_PRESENTATION_PERIOD",
    "UCP_08_CONFLICT": "X_ALL",
    "ISBP_07_DESC": "X15_DESCRIPTION",
    "ISBP_08_MARKS": "X17_MARKS",
    "ISBP_10_CONTAINER": "X12_CONTAINER",
    "ISBP_11_SEAL": "X13_SEAL",
    "ISBP_17_PL": "X08_GROSS_WEIGHT",
    "ISBP_18_STALE": "X05_PRESENTATION_PERIOD",
}

EXECUTABLE_MASTER = {
    "RULE_MC99_01", "RULE_MC99_02", "RULE_MC99_03", "RULE_MC99_04", "RULE_MC99_05", "RULE_MC99_06", "RULE_MC99_07", "RULE_MC99_08",
    "RULE_RKC_01", "RULE_RKC_02", "RULE_RKC_03", "RULE_RKC_04", "RULE_RKC_05", "RULE_RKC_06", "RULE_RKC_07", "RULE_RKC_08", "RULE_RKC_09", "RULE_RKC_10", "RULE_RKC_11",
    "RULE_HS_01", "RULE_HS_02", "RULE_HS_03",
    "RULE_UNI_01", "RULE_UNI_02", "RULE_UNI_03", "RULE_UNI_04", "RULE_UNI_05", "RULE_UNI_06",
    "RULE_CISG_01", "RULE_CISG_02", "RULE_CISG_03", "RULE_CISG_04", "RULE_CISG_05", "RULE_CISG_06", "RULE_CISG_07", "RULE_CISG_08",
    "RULE_INC_01", "RULE_INC_02", "RULE_INC_03", "RULE_INC_04", "RULE_INC_05", "RULE_INC_06", "RULE_INC_07", "RULE_INC_08", "RULE_INC_09", "RULE_INC_10",
    "RULE_URC_01", "RULE_URC_02", "RULE_URC_03", "RULE_URC_04", "RULE_URC_05", "RULE_URC_06", "RULE_URC_07", "RULE_URC_08", "RULE_URC_09",
    "RULE_URDG_01", "RULE_URDG_02", "RULE_URDG_03", "RULE_URDG_04", "RULE_URDG_05", "RULE_URDG_06", "RULE_URDG_07", "RULE_URDG_08", "RULE_URDG_09", "RULE_URDG_10", "RULE_URDG_11", "RULE_URDG_12", "RULE_URDG_13",
}

_MOD = {
    "Air Transport (MC99)": "MC99", "Customs Declaration (RKC)": "RKC",
    "Rules of Origin (RKC Annex K)": "RKC", "Tariff Classification (HS)": "HS",
    "Contract Layer (UNIDROIT)": "UNIDROIT", "Sale Contract (CISG)": "CISG",
    "Trade Terms (Incoterms 2020)": "INCOTERMS", "Collections (URC 522)": "URC",
    "Guarantees (URDG 758)": "URDG",
}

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

_NON_ASCII_RE = re.compile(r"[^\x00-\x7F]")
_DATE_FMTS = ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%d %b %Y", "%b %d, %Y", "%d-%b-%Y",
              "%Y/%m/%d", "%d %B %Y", "%B %d, %Y")
_cache = None


def _master() -> Dict[str, Any]:
    """Cached rules_master.json loader (preserved)."""
    global _cache
    if _cache is not None:
        return _cache
    try:
        with open(_PATH, "r", encoding="utf-8") as f:
            _cache = json.load(f)
    except Exception as e:
        logger.error("rules_master.json load failed: %s", e)
        _cache = {"meta": {}, "rules": []}
    return _cache


def gates() -> List[Any]:
    return _master().get("meta", {}).get("applicability_gates", [])


def locked_master_ids() -> Set[str]:
    """CRITICAL_FAIL-severity master rules cannot be disabled (preserved)."""
    return {m["rule_id"] for m in _master().get("rules", []) if m.get("severity") == "CRITICAL_FAIL"}


def catalog_list(disabled=None) -> List[Dict[str, Any]]:
    """Admin UI catalog (preserved)."""
    disabled = set(disabled or [])
    out = []
    if reg is not None:
        for r in reg.registry_list():
            rid = r["rule_id"]
            if rid in SUPERSEDED:
                continue
            c = r.get("cite") or (cite_for(rid) if cite_for else {})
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
                    "severity": "critical" if locked else "warning", "core": False, "locked": locked,
                    "enabled": True if locked else (rid not in disabled),
                    "desc": m.get("user_error_message", ""), "module": mod,
                    "cite": {"type": "law", "ref": m.get("legal_reference", ""), "quote": m.get("legal_quote", ""),
                             "module": mod, "lc_only": g.get("lc") == "lc_only"},
                    "executable": True, "status": "active",
                    "gate": g.get("gate", ""), "transport": g.get("transport", "any"),
                    "lc_scope": g.get("lc", "any"), "required_docs": g.get("docs", []),
                    "covered_by": COVERED.get(rid), "validation_logic": m.get("validation_logic", "")})
    return out


def library_list() -> List[Dict[str, Any]]:
    """Admin UI library (preserved)."""
    out = []
    for m in _master().get("rules", []):
        mod = _MOD.get(m.get("category", ""), "CORE")
        out.append({"rule_id": m["rule_id"], "title": m.get("rule_name", m["rule_id"]), "module": mod,
                    "severity": "critical" if m.get("severity") == "CRITICAL_FAIL" else "warning",
                    "desc": m.get("user_error_message", ""),
                    "cite": {"type": "law", "ref": m.get("legal_reference", ""), "quote": m.get("legal_quote", ""), "module": mod},
                    "validation_logic": m.get("validation_logic", ""), "covered_by": COVERED.get(m["rule_id"]), "status": "library"})
    return out


def library_count() -> int:
    return len(library_list())


def _gv(doc: Optional[Dict[str, Any]], key: str) -> str:
    """Field value, '' when absent; tolerates flat map OR nested pipeline fields."""
    if not isinstance(doc, dict):
        return ""
    f = doc.get(key)
    if f is None and isinstance(doc.get("fields"), dict):
        f = doc["fields"].get(key)
    v = f.get("value") if isinstance(f, dict) else f
    return "" if v in (None, "MISSING") else str(v).strip()


def _doc_text(extracted: Dict[str, Any], doc_key: str) -> str:
    """R2: only that document's field text joined; '' if absent (no cross-doc leak)."""
    doc = extracted.get(doc_key) or {}
    if not isinstance(doc, dict):
        return ""
    parts: List[str] = []

    def emit(k: str, v: Any) -> None:
        val = v.get("value") if isinstance(v, dict) else v
        if val not in (None, "", []):
            parts.append(f"{k}: {val}")

    for k, v in doc.items():
        if k == "fields" and isinstance(v, dict):
            for fk, fv in v.items():
                emit(fk, fv)
        else:
            emit(k, v)
    return " ".join(parts)


def _is_english(s: str) -> bool:
    """R3: English-only gate."""
    return not _NON_ASCII_RE.search(str(s or ""))


def _english_or_skip(values: List[Any], add, rid: str) -> bool:
    """R3: True if any value non-English; caller MUST return early (SKIP only)."""
    for v in values:
        if v and not _is_english(v):
            add(rid, "SKIP", "non-English text; English-only mode")
            return True
    return False


def _norm(s: Any) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^A-Z0-9 ]", "", str(s).upper())).strip()


def _num(s: Any) -> float:
    try:
        return float(re.sub(r"[^0-9.\-]", "", str(s)) or 0)
    except Exception:
        return 0.0


def _parse_date(s: Any):
    s = str(s or "").strip()
    for cand in (s, s[:10]):
        for fmt in _DATE_FMTS:
            try:
                from datetime import datetime
                return datetime.strptime(cand, fmt)
            except Exception:
                continue
    return None


def _detect_modes(all_text: str, extracted: Optional[Dict[str, Any]] = None) -> Dict[str, bool]:
    """Prefer uploaded transport-document slots over incidental body wording."""
    t = all_text or ""
    data = extracted if isinstance(extracted, dict) else {}
    sea_document = "bill_of_lading" in data
    air_document = "air_waybill" in data
    return {
        "air": air_document and not sea_document,
        "sea": sea_document,
        "collection": bool(re.search(r"URC\s*522|COLLECTION\s+INSTRUCTION|DOCUMENTS\s+AGAINST\s+(PAYMENT|ACCEPTANCE)|\bD/P\b|\bD/A\b", t, re.I)),
        "guarantee": bool(re.search(r"URDG\s*758|BANK\s+GUARANTEE|GUARANTEE\s+NO|STAND[- ]?BY\s+LC", t, re.I)),
        "customs": "customs_declaration" in data or bool(
            re.search(r"GOODS\s+DECLARATION|CUSTOMS\s+DECLARATION|BILL\s+OF\s+ENTRY", t, re.I)),
        "contract": bool(re.search(r"SALES?\s+CONTRACT|CONTRACT\s+NO|AGREEMENT", t, re.I)),
    }


def _base_run_catalog_checks(extracted: Dict[str, Any], all_text: str = "",
                       lc_on: bool = True, disabled: Optional[Set[str]] = None) -> Dict[str, Any]:
    """R8 contract: {"checks", "errors", "skipped"}; never raises (R11)."""
    try:
        checks: List[Dict[str, Any]] = []
        errors: List[Dict[str, Any]] = []
        disabled = set(disabled or [])
        master = {m["rule_id"]: m for m in _master().get("rules", [])}
        locked = locked_master_ids()
        data = extracted if isinstance(extracted, dict) else {}
        modes = _detect_modes(all_text, data)

        inv_txt = _doc_text(data, "invoice")
        bl_txt = _doc_text(data, "bill_of_lading")
        pl_txt = _doc_text(data, "packing_list")
        lc_txt = _doc_text(data, "letter_of_credit")
        awb_text = _doc_text(data, "air_waybill")
        inc_txt = inv_txt + " " + bl_txt
        contract_txt = inv_txt + " " + bl_txt
        customs_txt = " ".join((inv_txt, pl_txt,
                                _doc_text(data, "customs_declaration"),
                                _doc_text(data, "certificate_of_origin")))
        coll_txt = inv_txt + " " + bl_txt
        guar_txt = lc_txt if lc_txt else inv_txt

        def add(rid: str, status: str, msg: str) -> None:
            m = master.get(rid, {})
            cite = {"type": "law", "ref": m.get("legal_reference", ""), "quote": m.get("legal_quote", ""),
                    "module": _MOD.get(m.get("category", ""), "CORE"), "lc_only": False}
            title = m.get("rule_name", rid)
            checks.append({"rule": title, "rule_id": rid, "field": title, "name": title,
                           "code": rid, "status": status, "message": msg, "confidence": 1.0, "cite": cite})
            if status in ("WARNING", "CRITICAL_FAIL"):
                errors.append({"rule": title, "field": title, "type": status, "message": msg,
                               "confidence": 1.0, "cite": cite})
            logger.info("[catalog] Rule %s: %s (%s)", rid, status, msg[:90])

        def on(rid: str) -> bool:
            """R1/R7: COVERED never executes; locked cannot be disabled."""
            if rid in COVERED:
                logger.info("[catalog] Rule %s covered by %s — skipped (no duplicate)", rid, COVERED[rid])
                return False
            if rid in disabled and rid not in locked:
                logger.info("[catalog] Rule %s disabled by user — skipped", rid)
                return False
            return True

        def rule(rid: str, fn) -> None:
            if not on(rid):
                return
            try:
                fn()
            except Exception as e:
                logger.error("[catalog] rule %s failed: %s", rid, e)

        def eng(rid: str, *vals: Any) -> bool:
            return _english_or_skip(list(vals), add, rid)

        # ===== INCOTERMS (invoice-scoped) =====
        inc = _gv(data.get("invoice"), "incoterms")
        if inc:
            term = inc.split()[0].upper()

            def inc01():
                if eng("RULE_INC_01", inc, inv_txt):
                    return
                if not re.search(r"20\d{2}", inv_txt):
                    add("RULE_INC_01", "WARNING", f"Incoterm '{inc}' states no version year (Incoterms 2020 Intro paras 9-11).")
            rule("RULE_INC_01", inc01)

            def inc02():
                if eng("RULE_INC_02", inc):
                    return
                if len(inc.split()) < 2:
                    add("RULE_INC_02", "CRITICAL_FAIL", "Incoterms lacks specific named place (Intro paras 12-20).")
            rule("RULE_INC_02", inc02)

            def inc03():
                if eng("RULE_INC_03", inc, inc_txt):
                    return
                if term in ("CFR", "CIF", "CPT", "CIP") and re.search(r"(?i)risk\s+(passes?|transfers?).{0,60}(destination|named place)", inc_txt):
                    add("RULE_INC_03", "WARNING", "C-rule named place treated as risk point; risk passed earlier (Intro paras 12,26).")
            rule("RULE_INC_03", inc03)

            def inc04():
                if eng("RULE_INC_04", inc, inc_txt):
                    return
                icc = re.search(r"(?i)Institute Cargo Clauses\s*\(?([ABC])\)?", inc_txt)
                if icc and term in ("CIF", "CIP"):
                    need = "C" if term == "CIF" else "A"
                    order = {"A": 3, "B": 2, "C": 1}
                    if order[icc.group(1).upper()] < order[need]:
                        add("RULE_INC_04", "CRITICAL_FAIL", f"Insurance ICC({icc.group(1).upper()}) below {term} default ICC({need}) (Intro para 70).")
            rule("RULE_INC_04", inc04)

            def inc05():
                if eng("RULE_INC_05", inc):
                    return
                if term in ("FAS", "FOB", "CFR", "CIF") and modes["air"]:
                    add("RULE_INC_05", "CRITICAL_FAIL", f"Maritime rule {term} on air carriage (Intro paras 42-50).")
            rule("RULE_INC_05", inc05)

            def inc06():
                if eng("RULE_INC_06", inc, inc_txt):
                    return
                if term == "FCA" and re.search(r"(?i)seller.{0,20}haulier|risk.{0,20}haulier", inc_txt):
                    add("RULE_INC_06", "WARNING", "FCA risk transfers at buyer-carrier handover, not seller haulier (Intro para 33).")
            rule("RULE_INC_06", inc06)

            def inc07():
                if eng("RULE_INC_07", inc, inc_txt):
                    return
                if term == "FCA" and re.search(r"(?i)on[- ]?board", inc_txt):
                    add("RULE_INC_07", "PASS", "FCA on-board B/L via A6/B6 option - not a conflict (Intro paras 63-66).")
            rule("RULE_INC_07", inc07)

            def inc08():
                if eng("RULE_INC_08", inc):
                    return
                if term == "DAT":
                    add("RULE_INC_08", "WARNING", "DAT obsolete in Incoterms 2020, renamed DPU (Intro paras 74-75).")
            rule("RULE_INC_08", inc08)

            def inc09():
                if eng("RULE_INC_09", inc, inv_txt):
                    return
                v = re.search(r"(?i)\b(EXW|FCA|FAS|FOB|CFR|CIF|CPT|CIP|DAP|DPU|DDP)\s+(ex ship'?s? hold|stowed|trimmed|liner terms|free out)", inv_txt)
                if v:
                    add("RULE_INC_09", "CRITICAL_FAIL", f"Altered variant '{v.group(0).strip()}' without stated effect (Intro para 78).")
            rule("RULE_INC_09", inc09)

            def inc10():
                if eng("RULE_INC_10", inc_txt):
                    return
                if re.search(r"\bVGM\b|verified gross mass", inc_txt, re.I):
                    add("RULE_INC_10", "PASS", "VGM outside Incoterms 2020; own-means carriage permitted (Intro paras 61,71-73).")
            rule("RULE_INC_10", inc10)

        # ===== HS (invoice-scoped; HS_03 covered by X16) =====
        hs = _gv(data.get("invoice"), "hs_code")
        if hs:
            def hs01():
                if eng("RULE_HS_01", hs):
                    return
                if len(re.sub(r"\D", "", hs)) < 6:
                    add("RULE_HS_01", "CRITICAL_FAIL", f"HS '{hs}' breaks 6-digit structure (HS Conv Art 3(1)(a)(i),3(3)).")
            rule("RULE_HS_01", hs01)

            def hs02():
                if eng("RULE_HS_02", hs, inv_txt):
                    return
                if re.search(r"(?i)ignor(e|ing)\s+(GIR|notes|classification)", inv_txt):
                    add("RULE_HS_02", "WARNING", "Classification ignoring GIRs/Notes (HS Conv Art 3(1)(a)(ii)).")
            rule("RULE_HS_02", hs02)
        # RULE_HS_03 intentionally NOT implemented: COVERED -> on() skips (R1/R2).

        # ===== AIR: MC99 (AWB text only) =====
        if modes["air"]:
            def mc01():
                if eng("RULE_MC99_01", awb_text):
                    return
                miss = [l for l, p in (("departure", r"AIRPORT OF DEPARTURE"), ("destination", r"AIRPORT OF DESTINATION"), ("weight", r"WEIGHT")) if not re.search(p, awb_text, re.I)]
                if miss:
                    add("RULE_MC99_01", "WARNING", f"AWB lacks {', '.join(miss)} (MC99 Art 5).")
            rule("RULE_MC99_01", mc01)

            def mc02():
                if eng("RULE_MC99_02", awb_text):
                    return
                if re.search(r"(?i)\b(one|two|1|2)\s*original", awb_text) and not re.search(r"(?i)(three|3)\s*original", awb_text):
                    add("RULE_MC99_02", "WARNING", "Fewer than 3 AWB originals (MC99 Art 7(1)).")
                elif re.search(r"(?i)signature", awb_text) and re.search(r"(?i)printed|stamped", awb_text):
                    add("RULE_MC99_02", "PASS", "Printed/stamped AWB signatures acceptable (MC99 Art 7(3)).")
            rule("RULE_MC99_02", mc02)

            def mc03():
                # MC99_03 gross-weight anchor v2
                awv = _gv(data.get("air_waybill"), "gross_weight")
                if not awv:
                    mm = re.search(r"(?i)\bgross[\s_]+w(?:t|eight)?\s*[:=]?\s*([\d][\d,]*\.?\d*)", awb_text)
                    if mm:
                        awv = mm.group(1).replace(",", "")
                if not awv:
                    awv = _gv(data.get("bill_of_lading"), "gross_weight")
                iv = _gv(data.get("invoice"), "gross_weight") or _gv(data.get("packing_list"), "gross_weight")
                if eng("RULE_MC99_03", awv, iv):
                    return
                if awv and iv and abs(_num(awv) - _num(iv)) > 0.1:
                    add("RULE_MC99_03", "CRITICAL_FAIL", "AWB gross weight conflicts with commercial docs (MC99 Art 10).")
            rule("RULE_MC99_03", mc03)

            def mc04():
                if eng("RULE_MC99_04", awb_text):
                    return
                add("RULE_MC99_04", "PASS", "Unverified AWB statements not evidence against carrier (MC99 Art 11(2)).")
            rule("RULE_MC99_04", mc04)

            def mc05():
                aw = re.search(r"(?i)weight[:\s]*([\d.]+)", awb_text)
                iv = _gv(data.get("invoice"), "total_amount")
                if eng("RULE_MC99_05", aw.group(1) if aw else "", iv):
                    return
                if aw and iv:
                    cap = 17 * float(aw.group(1))
                    val = _num(iv)
                    if val > cap and not re.search(r"(?i)special declaration|declared value", awb_text):
                        add("RULE_MC99_05", "WARNING", f"Value {val:.0f} exceeds 17 SDR/kg cap {cap:.0f} (MC99 Art 22(3)).")
            rule("RULE_MC99_05", mc05)

            def mc06():
                if eng("RULE_MC99_06", awb_text):
                    return
                if re.search(r"(?i)damage.{0,40}\b(1[5-9]|[2-9]\d)\s*days", awb_text):
                    add("RULE_MC99_06", "CRITICAL_FAIL", "Damage complaint outside 14 days (MC99 Art 31(2)).")
                if re.search(r"(?i)delay.{0,40}\b(2[2-9]|[3-9]\d)\s*days", awb_text):
                    add("RULE_MC99_06", "CRITICAL_FAIL", "Delay complaint outside 21 days (MC99 Art 31(3)).")
            rule("RULE_MC99_06", mc06)

            def mc07():
                if eng("RULE_MC99_07", awb_text):
                    return
                if re.search(r"(?i)(claim|suit|action).{0,40}(2 years|24 months|two years)", awb_text):
                    add("RULE_MC99_07", "WARNING", "2-year limitation may have elapsed (MC99 Art 35(1)).")
            rule("RULE_MC99_07", mc07)

            def mc08():
                if eng("RULE_MC99_08", awb_text):
                    return
                if modes["sea"]:
                    add("RULE_MC99_08", "PASS", "Combined carriage: MC99 governs air leg only (Art 38(1),18(4)).")
            rule("RULE_MC99_08", mc08)

        # ===== COLLECTION: URC (invoice + B/L) =====
        if modes["collection"]:
            def urc01():
                if eng("RULE_URC_01", coll_txt):
                    return
                add("RULE_URC_01", "PASS", "URC collection: no LC-style examination (Art 4(a)(2),12(c)).")
            rule("RULE_URC_01", urc01)

            def urc02():
                if eng("RULE_URC_02", coll_txt):
                    return
                if re.search(r"(?i)\b(first|prompt|immediate)\b", coll_txt):
                    add("RULE_URC_02", "PASS", "Vague timing disregarded (URC Art 5(b)).")
            rule("RULE_URC_02", urc02)

            def urc03():
                if eng("RULE_URC_03", coll_txt):
                    return
                if re.search(r"(?i)usance|tenor|days after sight", coll_txt) and not re.search(r"(?i)\bD/[AP]\b", coll_txt):
                    add("RULE_URC_03", "WARNING", "Usance bill without D/A or D/P; release against payment only (URC Art 7(b)).")
            rule("RULE_URC_03", urc03)

            def urc04():
                cons = _gv(data.get("bill_of_lading"), "consignee") or _gv(data.get("invoice"), "buyer_name")
                if eng("RULE_URC_04", cons, coll_txt):
                    return
                if re.search(r"(?i)\bbank\b", cons) and not re.search(r"(?i)prior agreement|bank agreement", coll_txt):
                    add("RULE_URC_04", "CRITICAL_FAIL", "Consigned to bank without prior agreement (URC Art 10(a)).")
            rule("RULE_URC_04", urc04)

            def urc05():
                if eng("RULE_URC_05", coll_txt):
                    return
                add("RULE_URC_05", "WARNING", "Docs must match collection instruction list (URC Art 12).")
            rule("RULE_URC_05", urc05)

            def urc06():
                if eng("RULE_URC_06", coll_txt):
                    return
                if re.search(r"(?i)partial payment.{0,30}release|release.{0,30}partial", coll_txt):
                    add("RULE_URC_06", "CRITICAL_FAIL", "Docs released against unauthorized partial payment (URC Art 19(b)).")
            rule("RULE_URC_06", urc06)

            def urc07():
                if eng("RULE_URC_07", coll_txt):
                    return
                if re.search(r"(?i)(interest|charges).{0,30}non[- ]?waivable", coll_txt):
                    add("RULE_URC_07", "CRITICAL_FAIL", "Docs delivered despite refusal of non-waivable interest/charges (URC Art 20(c),21(b)).")
            rule("RULE_URC_07", urc07)

            def urc08():
                if eng("RULE_URC_08", coll_txt):
                    return
                if re.search(r"(?i)acceptance.{0,30}(incomplete|incorrect)", coll_txt):
                    add("RULE_URC_08", "WARNING", "Acceptance form incomplete/incorrect (URC Art 22).")
            rule("RULE_URC_08", urc08)

            def urc09():
                if eng("RULE_URC_09", coll_txt):
                    return
                if re.search(r"(?i)case[- ]of[- ]need", coll_txt) and not re.search(r"(?i)powers|authority", coll_txt):
                    add("RULE_URC_09", "PASS", "Case-of-need without powers cannot instruct banks (URC Art 25).")
            rule("RULE_URC_09", urc09)

        # ===== GUARANTEE: URDG (LC doc else invoice) =====
        if modes["guarantee"]:
            def ud01():
                if eng("RULE_URDG_01", guar_txt):
                    return
                if not re.search(r"(?i)revocable|irrevocable", guar_txt):
                    add("RULE_URDG_01", "PASS", "Silent on revocability = irrevocable (URDG Art 4(b)).")
            rule("RULE_URDG_01", ud01)

            def ud02():
                if eng("RULE_URDG_02", guar_txt):
                    return
                if re.search(r"(?i)condition", guar_txt) and not re.search(r"(?i)document required|supported by document", guar_txt):
                    add("RULE_URDG_02", "PASS", "Non-documentary conditions deemed not stated (URDG Art 7).")
            rule("RULE_URDG_02", ud02)

            def ud03():
                if eng("RULE_URDG_03", guar_txt):
                    return
                miss = [l for l, p in (("amount/currency", r"AMOUNT|CURRENCY"), ("expiry", r"EXPIRY|VALID UNTIL"), ("demand", r"DEMAND")) if not re.search(p, guar_txt, re.I)]
                if miss:
                    add("RULE_URDG_03", "WARNING", f"Guarantee omits {', '.join(miss)} (URDG Art 8).")
            rule("RULE_URDG_03", ud03)

            def ud04():
                if eng("RULE_URDG_04", guar_txt):
                    return
                if re.search(r"(?i)amendment.{0,30}partial|partial.{0,30}acceptance", guar_txt):
                    add("RULE_URDG_04", "CRITICAL_FAIL", "Partial amendment acceptance = rejection (URDG Art 11(b),(e),(f)).")
            rule("RULE_URDG_04", ud04)

            def ud05():
                if eng("RULE_URDG_05", guar_txt):
                    return
                if re.search(r"(?i)presentation.{0,30}(late|after expiry|incomplete)", guar_txt):
                    add("RULE_URDG_05", "CRITICAL_FAIL", "Presentation late/misplaced/incomplete (URDG Art 14).")
            rule("RULE_URDG_05", ud05)

            def ud06():
                if eng("RULE_URDG_06", guar_txt):
                    return
                if re.search(r"(?i)(demand|supporting).{0,30}language", guar_txt):
                    add("RULE_URDG_06", "WARNING", "Party doc not in guarantee language (URDG Art 14(g)).")
            rule("RULE_URDG_06", ud06)

            def ud07():
                if eng("RULE_URDG_07", guar_txt):
                    return
                if not re.search(r"(?i)breach statement|statement of breach", guar_txt):
                    add("RULE_URDG_07", "CRITICAL_FAIL", "Demand lacks breach statement (URDG Art 15(a),(c)).")
            rule("RULE_URDG_07", ud07)

            def ud08():
                if eng("RULE_URDG_08", guar_txt):
                    return
                if re.search(r"(?i)demand.{0,30}dated before|supporting.{0,30}dated after", guar_txt):
                    add("RULE_URDG_08", "CRITICAL_FAIL", "Demand/supporting mis-dated (URDG Art 15(d)).")
            rule("RULE_URDG_08", ud08)

            def ud09():
                if eng("RULE_URDG_09", guar_txt):
                    return
                if re.search(r"(?i)demand.{0,30}exceeds|supporting.{0,30}less than", guar_txt):
                    add("RULE_URDG_09", "CRITICAL_FAIL", "Demand exceeds available / supporting less than demand (URDG Art 17(e)).")
            rule("RULE_URDG_09", ud09)

            def ud10():
                if eng("RULE_URDG_10", guar_txt):
                    return
                if re.search(r"(?i)conflict.{0,20}data|data.{0,20}conflict", guar_txt):
                    add("RULE_URDG_10", "CRITICAL_FAIL", "Demand package data conflict (URDG Art 19(b)).")
            rule("RULE_URDG_10", ud10)

            def ud11():
                if eng("RULE_URDG_11", guar_txt):
                    return
                if re.search(r"(?i)rejection.{0,30}late|notice.{0,30}after 5th", guar_txt):
                    add("RULE_URDG_11", "CRITICAL_FAIL", "Rejection notice defective/late; preclusion (URDG Art 24(d)-(f)).")
            rule("RULE_URDG_11", ud11)

            def ud12():
                if eng("RULE_URDG_12", guar_txt):
                    return
                if not re.search(r"(?i)expiry|valid until", guar_txt):
                    add("RULE_URDG_12", "WARNING", "No expiry; deemed 3 years from issue (URDG Art 25(c)).")
            rule("RULE_URDG_12", ud12)

            def ud13():
                if eng("RULE_URDG_13", guar_txt):
                    return
                if re.search(r"(?i)transfer request", guar_txt) and not re.search(r"(?i)transferable", guar_txt):
                    add("RULE_URDG_13", "CRITICAL_FAIL", "Not stated transferable / signed statement missing (URDG Art 33(a),(d)).")
            rule("RULE_URDG_13", ud13)

        # ===== CUSTOMS: RKC (invoice + PL) =====
        if modes["customs"]:
            def rk01():
                if eng("RULE_RKC_01", customs_txt):
                    return
                add("RULE_RKC_01", "WARNING", "Declaration data should match commercial docs (RKC Std 3.8).")
            rule("RULE_RKC_01", rk01)

            def rk02():
                if eng("RULE_RKC_02", customs_txt):
                    return
                add("RULE_RKC_02", "PASS", "Format per RKC Std 3.11-3.16; surplus particulars not discrepancies.")
            rule("RULE_RKC_02", rk02)

            def rk03():
                if eng("RULE_RKC_03", customs_txt):
                    return
                if re.search(r"(?i)incomplete declaration|provisional declaration", customs_txt):
                    add("RULE_RKC_03", "PASS", "Incomplete declaration with undertaking permitted (RKC Std 3.13-3.14).")
            rule("RULE_RKC_03", rk03)

            def rk04():
                if eng("RULE_RKC_04", customs_txt):
                    return
                if re.search(r"(?i)inadvertent error|no fraud|no gross negligence", customs_txt):
                    add("RULE_RKC_04", "WARNING", "Inadvertent error without fraud; mitigation (RKC Std 3.39, Annex H Std 24).")
            rule("RULE_RKC_04", rk04)

            def rk05():
                if eng("RULE_RKC_05", customs_txt):
                    return
                if re.search(r"(?i)release blocked|offence|missing permit", customs_txt):
                    add("RULE_RKC_05", "WARNING", "Release conditions not met (RKC Std 3.40,3.42).")
            rule("RULE_RKC_05", rk05)

            def rk06():
                if eng("RULE_RKC_06", customs_txt):
                    return
                if re.search(r"(?i)wholly obtained", customs_txt):
                    add("RULE_RKC_06", "WARNING", "Wholly-obtained must fall in Annex K Ch1 Std 2 list.")
            rule("RULE_RKC_06", rk06)

            def rk07():
                if eng("RULE_RKC_07", customs_txt):
                    return
                if re.search(r"(?i)multi[- ]?country|two or more countries", customs_txt):
                    add("RULE_RKC_07", "WARNING", "Multi-country origin via substantial transformation/HS (Annex K Ch1 Rec 3-4).")
            rule("RULE_RKC_07", rk07)

            def rk08():
                if eng("RULE_RKC_08", customs_txt):
                    return
                if re.search(r"(?i)minimal operations|simple assembly|repack", customs_txt):
                    add("RULE_RKC_08", "CRITICAL_FAIL", "Minimal operations cannot confer origin (Annex K Ch1 Rec 6).")
            rule("RULE_RKC_08", rk08)

            def rk09():
                amt = _num(_gv(data.get("invoice"), "total_amount"))
                if eng("RULE_RKC_09", customs_txt):
                    return
                if 0 < amt <= 300:
                    add("RULE_RKC_09", "PASS", "Within Annex K Ch2 exemptions; invoice declaration suffices.")
            rule("RULE_RKC_09", rk09)

            def rk10():
                if eng("RULE_RKC_10", customs_txt):
                    return
                if re.search(r"(?i)false origin|fraudulent origin", customs_txt):
                    add("RULE_RKC_10", "CRITICAL_FAIL", "False origin information (Annex K Ch2 Std 13).")
            rule("RULE_RKC_10", rk10)

            def rk11():
                if eng("RULE_RKC_11", customs_txt):
                    return
                if re.search(r"(?i)verification request|control request", customs_txt):
                    add("RULE_RKC_11", "PASS", "Control request does not block release absent fraud (Annex K Ch3 Std 8-10).")
            rule("RULE_RKC_11", rk11)

        # ===== NON-LC CONTRACT: CISG + UNIDROIT (invoice + B/L) =====
        if not lc_on:
            def cg01():
                if eng("RULE_CISG_01", contract_txt):
                    return
                if re.search(r"(?i)counter[- ]?offer|material alteration", contract_txt):
                    add("RULE_CISG_01", "CRITICAL_FAIL", "Material alteration = counter-offer (CISG Art 19(1),(3)).")
            rule("RULE_CISG_01", cg01)

            def cg02():
                if eng("RULE_CISG_02", contract_txt):
                    return
                if re.search(r"(?i)non[- ]?material addition", contract_txt):
                    add("RULE_CISG_02", "WARNING", "Non-material additions became terms absent objection (CISG Art 19(2)).")
            rule("RULE_CISG_02", cg02)

            def cg03():
                if eng("RULE_CISG_03", contract_txt):
                    return
                if re.search(r"(?i)hand over documents|document handover", contract_txt):
                    add("RULE_CISG_03", "WARNING", "Documents must be handed per contract time/place/form (CISG Art 34).")
            rule("RULE_CISG_03", cg03)

            def cg04():
                if eng("RULE_CISG_04", contract_txt):
                    return
                if re.search(r"(?i)goods not identified|identification missing", contract_txt):
                    add("RULE_CISG_04", "CRITICAL_FAIL", "Goods not identified to contract; risk not passed (CISG Art 32(1),67(2)).")
            rule("RULE_CISG_04", cg04)

            def cg05():
                if eng("RULE_CISG_05", contract_txt):
                    return
                if re.search(r"(?i)conformity|packaging adequate", contract_txt):
                    add("RULE_CISG_05", "WARNING", "Goods must conform in quantity/description/packaging (CISG Art 35).")
            rule("RULE_CISG_05", cg05)

            def cg06():
                g = _gv(data.get("invoice"), "gross_weight")
                n = _gv(data.get("invoice"), "net_weight")
                if eng("RULE_CISG_06", g, n, contract_txt):
                    return
                if re.search(r"(?i)price per weight|weight[- ]?based", contract_txt) and g and n and g != n:
                    add("RULE_CISG_06", "WARNING", "Weight-based price must use net weight in doubt (CISG Art 56).")
            rule("RULE_CISG_06", cg06)

            def cg07():
                if eng("RULE_CISG_07", contract_txt):
                    return
                if re.search(r"(?i)notice of non[- ]?conformity|examination window", contract_txt):
                    add("RULE_CISG_07", "WARNING", "Notice outside CISG Art 39 windows.")
            rule("RULE_CISG_07", cg07)

            def cg08():
                if eng("RULE_CISG_08", contract_txt):
                    return
                if re.search(r"(?i)risk passage|insurance start", contract_txt):
                    add("RULE_CISG_08", "WARNING", "Risk passed at first-carrier handover; insurance must cover from then (CISG Art 67(1)).")
            rule("RULE_CISG_08", cg08)

            def un01():
                if eng("RULE_UNI_01", contract_txt):
                    return
                if re.search(r"(?i)unsigned|informal contract", contract_txt):
                    add("RULE_UNI_01", "PASS", "No form required; provable by any means (UNIDROIT Art 1.2).")
            rule("RULE_UNI_01", un01)

            def un02():
                if eng("RULE_UNI_02", contract_txt):
                    return
                if re.search(r"(?i)language discrepancy|multilingual", contract_txt):
                    add("RULE_UNI_02", "PASS", "Original drafting version prevails (UNIDROIT Art 4.7).")
            rule("RULE_UNI_02", un02)

            def un03():
                if eng("RULE_UNI_03", contract_txt):
                    return
                if re.search(r"(?i)unreasonable price|price reasonableness", contract_txt):
                    add("RULE_UNI_03", "WARNING", "Manifestly unreasonable pricing replaceable (UNIDROIT Art 5.1.7).")
            rule("RULE_UNI_03", un03)

            def un04():
                if eng("RULE_UNI_04", contract_txt):
                    return
                if re.search(r"(?i)payment currency|exchange rate", contract_txt):
                    add("RULE_UNI_04", "PASS", "Place-currency payment permitted unless non-convertible (UNIDROIT Art 6.1.9).")
            rule("RULE_UNI_04", un04)

            def un05():
                if eng("RULE_UNI_05", contract_txt):
                    return
                if re.search(r"(?i)set[- ]?off notice", contract_txt):
                    add("RULE_UNI_05", "WARNING", "Set-off notice reduces payable amount (UNIDROIT Art 8.1,8.3).")
            rule("RULE_UNI_05", un05)

            def un06():
                if eng("RULE_UNI_06", contract_txt):
                    return
                if re.search(r"(?i)confirmation letter|battle of forms", contract_txt):
                    add("RULE_UNI_06", "WARNING", "Added terms assessed under UNIDROIT Art 2.1.12,2.1.22.")
            rule("RULE_UNI_06", un06)

        # ===== LC-ONLY: UCP 600 additions (R4) =====
        if lc_on:
            def u01():
                refs = [
                    ("L/C", _gv(data.get("letter_of_credit"), "lc_number")),
                    ("invoice", _gv(data.get("invoice"), "lc_number")),
                    ("B/L", _gv(data.get("bill_of_lading"), "lc_number")),
                ]
                refs = [(label, value) for label, value in refs if value]
                if len(refs) < 2:
                    add("UCP_01_LC_NUMBER", "SKIP", "lc_number missing across L/C and commercial documents.")
                    return
                if eng("UCP_01_LC_NUMBER", *(value for _, value in refs)):
                    return
                if len({_norm(value) for _, value in refs}) == 1:
                    add("UCP_01_LC_NUMBER", "PASS", "LC number consistent across available documents (UCP 600 Art 14(d)).")
                else:
                    add("UCP_01_LC_NUMBER", "CRITICAL_FAIL",
                        "LC number mismatch across available documents (UCP 600 Art 14(d)).")
            rule("UCP_01_LC_NUMBER", u01)

            def u02():
                ld = _parse_date(_gv(data.get("letter_of_credit"), "lc_date") or _gv(data.get("invoice"), "lc_date"))
                iv = _parse_date(_gv(data.get("invoice"), "invoice_date"))
                bl_doc = data.get("bill_of_lading")
                bl = _parse_date(_gv(bl_doc, "clean_on_board_date")
                                 or _gv(bl_doc, "bl_date")
                                 or _gv(bl_doc, "shipped_on_board_date"))
                latest = _parse_date(_gv(data.get("letter_of_credit"), "latest_shipment_date"))
                if latest and bl and bl > latest:
                    add("UCP_02_LC_DATE", "CRITICAL_FAIL",
                        "B/L on-board date is later than the L/C latest shipment date (:44C:, UCP 600 Arts 14/20).")
                    return
                if not (ld and iv and bl):
                    if latest and bl:
                        add("UCP_02_LC_DATE", "PASS",
                            "B/L on-board date is on or before the L/C latest shipment date (:44C:).")
                    else:
                        add("UCP_02_LC_DATE", "SKIP", "lc/invoice/bl date or latest shipment date missing.")
                    return
                if ld <= iv <= bl:
                    add("UCP_02_LC_DATE", "PASS", "LC <= invoice <= B/L date sequential (UCP 600 Art 14(d)).")
                else:
                    add("UCP_02_LC_DATE", "CRITICAL_FAIL", "LC/invoice/B/L dates out of order (UCP 600 Art 14(d)).")
            rule("UCP_02_LC_DATE", u02)

            def u03():
                bd = _gv(data.get("bill_of_lading"), "goods_description")
                ld = _gv(data.get("letter_of_credit"), "goods_description") or _gv(data.get("invoice"), "goods_description")
                if not bd or not ld:
                    add("UCP_03_DESC_VS_LC", "SKIP", "goods_description missing.")
                    return
                if eng("UCP_03_DESC_VS_LC", bd, ld):
                    return
                if _norm(bd) == _norm(ld):
                    add("UCP_03_DESC_VS_LC", "PASS", "B/L description not contradictory to LC (UCP 600 Art 18(c)).")
                else:
                    add("UCP_03_DESC_VS_LC", "WARNING", "B/L description wording differs from LC (UCP 600 Art 18(c)).")
            rule("UCP_03_DESC_VS_LC", u03)

            def u05():

                if _is_air_shipment(data, modes):

                    add("UCP_05_BL_SIGNED", "SKIP", "Not applicable: air shipment (UCP 600 Art 23).")

                    return
                if eng("UCP_05_BL_SIGNED", bl_txt):
                    return
                if re.search(
                        r"(?i)signed\s+by|issued\s+by|as\s+agent(?:\s+for\s+(?:the\s+)?carrier)?|"
                        r"for\s+and\s+on\s+behalf|authorized\s+(?:signature|signatory)|"
                        r"surrendered|originals?\s*:\s*(?:three|3)|\b3\s+originals?\b",
                        bl_txt):
                    add("UCP_05_BL_SIGNED", "PASS", "B/L signed by carrier/agent (UCP 600 Art 20(a)(i)).")
                else:
                    add("UCP_05_BL_SIGNED", "CRITICAL_FAIL", "B/L lacks signature/agent attribution (UCP 600 Art 20(a)(i)).")
            if modes["sea"]:
                rule("UCP_05_BL_SIGNED", u05)

            def u06():

                if _is_air_shipment(data, modes):

                    add("UCP_06_SHIPPED_ON_BOARD", "SKIP", "Not applicable: air shipment (UCP 600 Art 23).")

                    return
                if eng("UCP_06_SHIPPED_ON_BOARD", bl_txt):
                    return
                bl_doc = data.get("bill_of_lading")
                field_evidence = (_gv(bl_doc, "shipped_on_board_date")
                                  or _gv(bl_doc, "clean_on_board_date")
                                  or _gv(bl_doc, "clean_on_board"))
                if field_evidence or re.search(
                        r"(?i)(shipped\s+on\s+board|on\s+board\s+date|loaded\s+on\s+board)",
                        bl_txt):
                    add("UCP_06_SHIPPED_ON_BOARD", "PASS", "On-board notation present (UCP 600 Art 20(a)(ii)).")
                else:
                    add("UCP_06_SHIPPED_ON_BOARD", "CRITICAL_FAIL", "B/L lacks shipped-on-board notation (UCP 600 Art 20(a)(ii)).")
            if modes["sea"]:
                rule("UCP_06_SHIPPED_ON_BOARD", u06)

            def u09():
                term = (_gv(data.get("invoice"), "incoterms") or "").split()[0].upper() if _gv(data.get("invoice"), "incoterms") else ""
                if term not in ("CIF", "CIP"):
                    add("UCP_09_INSURANCE_LC", "SKIP", "incoterms not CIF/CIP.")
                    return
                ins = _num(_gv(data.get("invoice"), "insurance_amount"))
                lca = _num(_gv(data.get("letter_of_credit"), "lc_amount") or _gv(data.get("invoice"), "lc_amount"))
                if not ins or not lca:
                    add("UCP_09_INSURANCE_LC", "SKIP", "insurance/lc amount missing.")
                    return
                if ins >= lca:
                    add("UCP_09_INSURANCE_LC", "PASS", "Insurance covers LC amount (UCP 600 Art 28).")
                else:
                    add("UCP_09_INSURANCE_LC", "CRITICAL_FAIL", "Insurance below LC amount (UCP 600 Art 28).")
            rule("UCP_09_INSURANCE_LC", u09)

            def u10():
                a = _gv(data.get("invoice"), "country_of_origin")
                b = _gv(data.get("letter_of_credit"), "country_of_origin")
                if not a or not b:
                    add("UCP_10_ORIGIN_VS_LC", "SKIP", "origin missing on invoice or LC.")
                    return
                if eng("UCP_10_ORIGIN_VS_LC", a, b):
                    return
                if _norm(a) == _norm(b):
                    add("UCP_10_ORIGIN_VS_LC", "PASS", "Origin consistent with LC (UCP 600 Art 18(c)).")
                else:
                    add("UCP_10_ORIGIN_VS_LC", "WARNING", "Origin differs from LC (UCP 600 Art 18(c)).")
            rule("UCP_10_ORIGIN_VS_LC", u10)

            def u11():
                ps = _gv(data.get("letter_of_credit"), "partial_shipment") or _gv(data.get("invoice"), "partial_shipment")
                if not ps:
                    add("UCP_11_PARTIAL_SHIP", "SKIP", "partial_shipment flag absent.")
                    return
                if eng("UCP_11_PARTIAL_SHIP", ps, bl_txt):
                    return
                containers = re.findall(r"\b[A-Z]{4}\d{7}\b", bl_txt)
                if "PROHIBITED" in ps.upper() and len(set(containers)) > 1:
                    add("UCP_11_PARTIAL_SHIP", "WARNING", "Partial shipments prohibited but multiple containers shown (UCP 600 Art 31).")
                else:
                    add("UCP_11_PARTIAL_SHIP", "PASS", "Partial-shipment instruction respected (UCP 600 Art 31).")
            rule("UCP_11_PARTIAL_SHIP", u11)

            def u12():
                ts = _gv(data.get("letter_of_credit"), "transshipment") or _gv(data.get("invoice"), "transshipment")
                if not ts:
                    add("UCP_12_TRANSSHIP", "SKIP", "transshipment flag absent.")
                    return
                if eng("UCP_12_TRANSSHIP", ts, bl_txt):
                    return
                if "PROHIBITED" in ts.upper() and re.search(r"(?i)transship", bl_txt):
                    add("UCP_12_TRANSSHIP", "WARNING", "Transshipment prohibited but B/L indicates transshipment (UCP 600 Art 20(c)).")
                else:
                    add("UCP_12_TRANSSHIP", "PASS", "Transshipment instruction respected (UCP 600 Art 20(c)).")
            rule("UCP_12_TRANSSHIP", u12)

            def u13():

                if _is_air_shipment(data, modes):

                    add("UCP_13_TO_ORDER_ENDORSE", "SKIP", "Not applicable: air shipment (UCP 600 Art 23).")

                    return
                cons = _gv(data.get("bill_of_lading"), "consignee")
                if not cons:
                    add("UCP_13_TO_ORDER_ENDORSE", "SKIP", "consignee absent.")
                    return
                if eng("UCP_13_TO_ORDER_ENDORSE", cons, bl_txt):
                    return
                if "TO THE ORDER OF" in cons.upper() or "TO ORDER" in cons.upper():
                    if re.search(r"(?i)(endorsed|endorsement|signed\s+on\s+behalf)", bl_txt):
                        add("UCP_13_TO_ORDER_ENDORSE", "PASS", "To-order B/L endorsed (UCP 600 Art 22).")
                    else:
                        add("UCP_13_TO_ORDER_ENDORSE", "WARNING", "To-order B/L without visible endorsement (UCP 600 Art 22).")
                else:
                    add("UCP_13_TO_ORDER_ENDORSE", "PASS", "Straight consignee; endorsement not required (UCP 600 Art 22).")
            rule("UCP_13_TO_ORDER_ENDORSE", u13)

            def u14():
                n = _gv(data.get("bill_of_lading"), "number_of_originals") or _gv(data.get("invoice"), "number_of_originals")
                if not n:
                    add("UCP_14_ORIGINALS", "SKIP", "number_of_originals absent.")
                    return
                if _num(n) == 0:
                    add("UCP_14_ORIGINALS", "CRITICAL_FAIL", "Zero originals presented (UCP 600 Art 17).")
                else:
                    add("UCP_14_ORIGINALS", "PASS", "At least one original presented (UCP 600 Art 17).")
            rule("UCP_14_ORIGINALS", u14)

            def u15():
                if eng("UCP_15_ALTERATIONS", bl_txt, inv_txt):
                    return
                if re.search(r"(?i)(altered|amended\s+without|hand[- ]?corrected)", bl_txt + " " + inv_txt):
                    add("UCP_15_ALTERATIONS", "WARNING", "Alteration markers detected (ISBP 745 A23).")
                else:
                    add("UCP_15_ALTERATIONS", "PASS", "No unauthorized alteration markers (ISBP 745 A23).")
            rule("UCP_15_ALTERATIONS", u15)

            # ===== LC-ONLY: ISBP 745 additions (R5) =====
            def i01():
                s = _gv(data.get("invoice"), "seller_name")
                b = _gv(data.get("letter_of_credit"), "beneficiary") or _gv(data.get("invoice"), "beneficiary")
                if not s or not b:
                    add("ISBP_01_INVOICE_BY_BENEFICIARY", "SKIP", "seller/beneficiary missing.")
                    return
                if eng("ISBP_01_INVOICE_BY_BENEFICIARY", s, b):
                    return
                if _norm(s) == _norm(b):
                    add("ISBP_01_INVOICE_BY_BENEFICIARY", "PASS", "Invoice issued by beneficiary (ISBP 745 A3).")
                else:
                    add("ISBP_01_INVOICE_BY_BENEFICIARY", "WARNING", "Invoice seller differs from beneficiary (ISBP 745 A3).")
            rule("ISBP_01_INVOICE_BY_BENEFICIARY", i01)

            def i02():
                a = _gv(data.get("invoice"), "goods_description")
                b = _gv(data.get("letter_of_credit"), "goods_description")
                if not a or not b:
                    add("ISBP_02_INVOICE_DESC_LC", "SKIP", "description missing.")
                    return
                if eng("ISBP_02_INVOICE_DESC_LC", a, b):
                    return
                if _norm(a) == _norm(b):
                    add("ISBP_02_INVOICE_DESC_LC", "PASS", "Invoice description matches LC (ISBP 745 A19).")
                else:
                    add("ISBP_02_INVOICE_DESC_LC", "WARNING", "Invoice description differs from LC (ISBP 745 A19).")
            rule("ISBP_02_INVOICE_DESC_LC", i02)

            def i03():
                a = _gv(data.get("bill_of_lading"), "consignee")
                b = _gv(data.get("letter_of_credit"), "consignee")
                if not a or not b:
                    add("ISBP_03_BL_CONSIGNEE_LC", "SKIP", "consignee not defined by LC.")
                    return
                if eng("ISBP_03_BL_CONSIGNEE_LC", a, b):
                    return
                if _norm(a) == _norm(b):
                    add("ISBP_03_BL_CONSIGNEE_LC", "PASS", "B/L consignee per LC (ISBP 745 E2).")
                else:
                    add("ISBP_03_BL_CONSIGNEE_LC", "WARNING", "B/L consignee differs from LC (ISBP 745 E2).")
            rule("ISBP_03_BL_CONSIGNEE_LC", i03)

            def i04():
                a = _gv(data.get("bill_of_lading"), "notify_party")
                b = _gv(data.get("letter_of_credit"), "notify_party")
                if not a or not b:
                    add("ISBP_04_NOTIFY_LC", "SKIP", "notify not defined by LC.")
                    return
                if eng("ISBP_04_NOTIFY_LC", a, b):
                    return
                if _norm(a) == _norm(b):
                    add("ISBP_04_NOTIFY_LC", "PASS", "Notify party per LC (ISBP 745 E3).")
                else:
                    add("ISBP_04_NOTIFY_LC", "WARNING", "Notify party differs from LC (ISBP 745 E3).")
            rule("ISBP_04_NOTIFY_LC", i04)

            def i05():
                a = _gv(data.get("bill_of_lading"), "port_of_loading")
                b = _gv(data.get("letter_of_credit"), "port_of_loading")
                if not a or not b:
                    add("ISBP_05_POL_LC", "SKIP", "POL not defined by LC.")
                    return
                if eng("ISBP_05_POL_LC", a, b):
                    return
                if _norm(a) == _norm(b):
                    add("ISBP_05_POL_LC", "PASS", "POL per LC (ISBP 745 E4).")
                else:
                    add("ISBP_05_POL_LC", "WARNING", "POL differs from LC (ISBP 745 E4).")
            rule("ISBP_05_POL_LC", i05)

            def i06():
                a = _gv(data.get("bill_of_lading"), "port_of_discharge")
                b = _gv(data.get("letter_of_credit"), "port_of_discharge")
                if not a or not b:
                    add("ISBP_06_POD_LC", "SKIP", "POD not defined by LC.")
                    return
                if eng("ISBP_06_POD_LC", a, b):
                    return
                if _norm(a) == _norm(b):
                    add("ISBP_06_POD_LC", "PASS", "POD per LC (ISBP 745 E5).")
                else:
                    add("ISBP_06_POD_LC", "WARNING", "POD differs from LC (ISBP 745 E5).")
            rule("ISBP_06_POD_LC", i06)

            def i09():
                units = [_gv(data.get(k), "weight_unit") for k in ("invoice", "packing_list", "bill_of_lading")]
                present = [u.upper() for u in units if u]
                if not present:
                    add("ISBP_09_WEIGHT_UNIT_CONSISTENT", "SKIP", "weight_unit absent.")
                    return
                if eng("ISBP_09_WEIGHT_UNIT_CONSISTENT", *present):
                    return
                if len(set(present)) > 1:
                    add("ISBP_09_WEIGHT_UNIT_CONSISTENT", "WARNING", f"Mixed weight units {sorted(set(present))} without conversion (ISBP 745 A22).")
                else:
                    add("ISBP_09_WEIGHT_UNIT_CONSISTENT", "PASS", "Consistent weight unit (ISBP 745 A22).")
            rule("ISBP_09_WEIGHT_UNIT_CONSISTENT", i09)

            def i12():

                if _is_air_shipment(data, modes):

                    add("ISBP_12_CLEAN_ON_BOARD", "SKIP", "Not applicable: air shipment (UCP 600 E17).")

                    return
                if eng("ISBP_12_CLEAN_ON_BOARD", bl_txt):
                    return
                if re.search(r"(?i)(clean\s+on\s+board|clean\s+bill)", bl_txt):
                    add("ISBP_12_CLEAN_ON_BOARD", "PASS", "Clean on board (ISBP 745 E17).")
                else:
                    add("ISBP_12_CLEAN_ON_BOARD", "WARNING", "No clean-on-board notation (ISBP 745 E17).")
            rule("ISBP_12_CLEAN_ON_BOARD", i12)

            def i13():

                if _is_air_shipment(data, modes):

                    add("ISBP_13_NO_CHARTER_PARTY", "SKIP", "Not applicable: air shipment (UCP 600 E17).")

                    return
                if eng("ISBP_13_NO_CHARTER_PARTY", bl_txt, lc_txt):
                    return
                if re.search(r"(?i)charter\s+party|chartered", bl_txt):
                    if re.search(r"(?i)charter\s+party\s+allowed|charter\s+allowed", lc_txt):
                        add("ISBP_13_NO_CHARTER_PARTY", "PASS", "Charter party permitted by LC (UCP 600 Art 20(a)(vi)).")
                    else:
                        add("ISBP_13_NO_CHARTER_PARTY", "CRITICAL_FAIL", "Charter party B/L not allowed by LC (UCP 600 Art 20(a)(vi)).")
                else:
                    add("ISBP_13_NO_CHARTER_PARTY", "PASS", "No charter party clause (UCP 600 Art 20(a)(vi)).")
            rule("ISBP_13_NO_CHARTER_PARTY", i13)

            def i14():
                term = (_gv(data.get("invoice"), "incoterms") or "").split()[0].upper() if _gv(data.get("invoice"), "incoterms") else ""
                if term not in ("CIF", "CIP"):
                    add("ISBP_14_INSURANCE_110", "SKIP", "incoterms not CIF/CIP.")
                    return
                ins = _num(_gv(data.get("invoice"), "insurance_amount"))
                tot = _num(_gv(data.get("invoice"), "total_amount"))
                if not ins or not tot:
                    add("ISBP_14_INSURANCE_110", "SKIP", "insurance/total missing.")
                    return
                if ins / tot >= 1.10:
                    add("ISBP_14_INSURANCE_110", "PASS", "Insurance >= 110% of CIF/CIP (ISBP 745 K10).")
                else:
                    add("ISBP_14_INSURANCE_110", "WARNING", f"Insurance {ins / tot:.0%} < 110% of CIF/CIP (ISBP 745 K10).")
            rule("ISBP_14_INSURANCE_110", i14)

            def i15():
                if not re.search(r"(?i)certificate\s+of\s+origin", lc_txt):
                    add("ISBP_15_CERT_ORIGIN", "SKIP", "LC does not require certificate of origin.")
                    return
                if _gv(data.get("invoice"), "certificate_of_origin") or re.search(r"(?i)certificate\s+of\s+origin", inv_txt):
                    add("ISBP_15_CERT_ORIGIN", "PASS", "Certificate of origin present (ISBP 745 C).")
                else:
                    add("ISBP_15_CERT_ORIGIN", "WARNING", "LC requires certificate of origin; absent (ISBP 745 C).")
            rule("ISBP_15_CERT_ORIGIN", i15)

            def i16():
                if not re.search(r"(?i)inspection\s+certificate", lc_txt):
                    add("ISBP_16_INSPECTION_CERT", "SKIP", "LC does not require inspection certificate.")
                    return
                if _gv(data.get("invoice"), "inspection_certificate") or re.search(r"(?i)inspection\s+certificate", inv_txt):
                    add("ISBP_16_INSPECTION_CERT", "PASS", "Inspection certificate present (ISBP 745 D).")
                else:
                    add("ISBP_16_INSPECTION_CERT", "WARNING", "LC requires inspection certificate; absent (ISBP 745 D).")
            rule("ISBP_16_INSPECTION_CERT", i16)

            def i19():
                p = _parse_date(_gv(data.get("invoice"), "presentation_date") or _gv(data.get("bill_of_lading"), "presentation_date"))
                e = _parse_date(_gv(data.get("letter_of_credit"), "expiry_date") or _gv(data.get("invoice"), "expiry_date"))
                if not p or not e:
                    add("ISBP_19_BEFORE_EXPIRY", "SKIP", "presentation/expiry date missing.")
                    return
                if p <= e:
                    add("ISBP_19_BEFORE_EXPIRY", "PASS", "Presentation before LC expiry (UCP 600 Art 6(e)).")
                else:
                    add("ISBP_19_BEFORE_EXPIRY", "CRITICAL_FAIL", "Presentation after LC expiry (UCP 600 Art 6(e)).")
            rule("ISBP_19_BEFORE_EXPIRY", i19)

            def i20():
                am = _gv(data.get("letter_of_credit"), "amendments") or _gv(data.get("invoice"), "amendments")
                if not am:
                    add("ISBP_20_AMENDMENTS", "SKIP", "no amendments field.")
                    return
                if eng("ISBP_20_AMENDMENTS", am, lc_txt, inv_txt):
                    return
                if re.search(r"(?i)incorporated", lc_txt + " " + inv_txt):
                    add("ISBP_20_AMENDMENTS", "PASS", "Amendments incorporated (ISBP 745 A29).")
                else:
                    add("ISBP_20_AMENDMENTS", "WARNING", "Amendments present but no incorporation language (ISBP 745 A29).")
            rule("ISBP_20_AMENDMENTS", i20)

        if modes["sea"] and not lc_on:
            bl_doc = data.get("bill_of_lading")
            signed = bool(_gv(bl_doc, "signed_by") or _gv(bl_doc, "number_of_originals"))
            signed = signed or bool(re.search(
                r"(?i)signed\s+by|issued\s+by|as\s+agent(?:\s+for\s+(?:the\s+)?carrier)?|"
                r"for\s+and\s+on\s+behalf|authorized\s+(?:signature|signatory)|"
                r"surrendered|originals?\s*:\s*(?:three|3)|\b3\s+originals?\b", bl_txt))
            add("UCP_05_BL_SIGNED", "PASS" if signed else "CRITICAL_FAIL",
                "B/L carrier execution evidence present (UCP 600 Art 20(a)(i))."
                if signed else "B/L lacks signature/agent attribution (UCP 600 Art 20(a)(i)).")
            on_board = (_gv(bl_doc, "shipped_on_board_date")
                        or _gv(bl_doc, "clean_on_board_date")
                        or _gv(bl_doc, "clean_on_board"))
            on_board = on_board or bool(re.search(
                r"(?i)shipped\s+on\s+board|clean\s+on\s+board|on\s+board\s+date|loaded\s+on\s+board",
                bl_txt))
            add("UCP_06_SHIPPED_ON_BOARD", "PASS" if on_board else "CRITICAL_FAIL",
                "On-board notation present (UCP 600 Art 20(a)(ii))."
                if on_board else "B/L lacks shipped-on-board notation (UCP 600 Art 20(a)(ii)).")

        skipped = sum(1 for c in checks if c["status"] == "SKIP")
        passed = sum(1 for c in checks if c["status"] == "PASS")
        warnings = sum(1 for c in checks if c["status"] == "WARNING")
        failures = sum(1 for c in checks if c["status"] == "CRITICAL_FAIL")
        logger.info("[catalog] Total: %d PASS, %d WARNING, %d FAIL, %d SKIP", passed, warnings, failures, skipped)
        return {"checks": checks, "errors": errors, "skipped": skipped,
                "executive_summary": {"passed": passed, "warnings": warnings,
                                      "failures": failures, "skipped": skipped}}
    except Exception as e:
        logger.exception("[catalog] catastrophic failure")
        return {"checks": [], "errors": [{"type": "CRITICAL_FAIL", "message": str(e)}], "skipped": 0}


def _self_test() -> None:
    """R12: ten offline cases; no network, no files beyond cached master."""
    global _cache
    _cache = {"meta": {}, "rules": [
        {"rule_id": "RULE_INC_01", "severity": "WARNING", "rule_name": "Incoterm version"},
        {"rule_id": "RULE_INC_02", "severity": "CRITICAL_FAIL", "rule_name": "Incoterm place"},
    ]}

    def codes(res, rid):
        return [c for c in res["checks"] if c["code"] == rid]

    # 1 + 4: RULE_HS_03 covered -> never executed.
    d1 = {"invoice": {"hs_code": {"value": "847130"}}, "packing_list": {"hs_code": {"value": "847140"}}}
    r1 = run_catalog_checks(d1, "", lc_on=True)
    assert not codes(r1, "RULE_HS_03"), "covered HS_03 must not fire"
    assert "RULE_HS_03" in COVERED and COVERED["RULE_HS_03"] == "X16_HS_CODE"

    # 2: MC99_03 reads AWB weight (11500), not invoice (12000).
    d2 = {"invoice": {"gross_weight": {"value": "12000"}},
          "air_waybill": {"gross_weight": {"value": "11500"}}}
    r2 = run_catalog_checks(d2, "AIR WAYBILL AWB", lc_on=False)
    c2 = codes(r2, "RULE_MC99_03")
    assert c2 and c2[0]["status"] == "CRITICAL_FAIL", "AWB-scoped weight must fail"
    assert _detect_modes("BILL OF LADING Vessel / Flight No.", {
        "bill_of_lading": {}, "air_waybill": {}})["sea"]
    assert not _detect_modes("BILL OF LADING Vessel / Flight No.", {
        "bill_of_lading": {}, "air_waybill": {}})["air"]
    air_only = run_catalog_checks({"air_waybill": {}}, "BILL OF LADING Vessel / Flight No.",
                                  lc_on=True)
    assert not codes(air_only, "UCP_05_BL_SIGNED")
    assert not codes(air_only, "UCP_06_SHIPPED_ON_BOARD")
    customs = run_catalog_checks({"customs_declaration": {}}, "", lc_on=False)
    assert codes(customs, "RULE_RKC_01")

    # L/C references and :44C: latest-shipment dates are enforced cross-document.
    lc_data = {
        "letter_of_credit": {"lc_number": {"value": "LC-REF-1"},
                             "lc_date": {"value": "2026-10-01"},
                             "latest_shipment_date": {"value": "2026-11-20"}},
        "invoice": {"lc_number": {"value": "LC-REF-1"},
                    "invoice_date": {"value": "2026-10-10"}},
        "bill_of_lading": {"lc_number": {"value": "LC-REF-1"},
                           "bl_date": {"value": "2026-11-21"}},
    }
    lcr = run_catalog_checks(lc_data, "", lc_on=True)
    assert codes(lcr, "UCP_01_LC_NUMBER")[0]["status"] == "PASS"
    assert codes(lcr, "UCP_02_LC_DATE")[0]["status"] == "CRITICAL_FAIL"

    # Extracted field alignment preserves UCP_05/UCP_06 evidence.
    d8a = {"bill_of_lading": {"shipped_on_board_date": {"value": "22 NOVEMBER 2026"}}}
    r8a = run_catalog_checks(d8a, "", lc_on=True)
    c8a = codes(r8a, "UCP_06_SHIPPED_ON_BOARD")
    assert c8a and c8a[0]["status"] == "PASS"
    d8b = {"bill_of_lading": {"signed_by": {"value": "SIGNED BY CARRIER FOR THE CARRIER"},
                              "clean_on_board": {"value": "CLEAN ON BOARD"}}}
    r8b = run_catalog_checks(d8b, "", lc_on=True)
    c8b = codes(r8b, "UCP_05_BL_SIGNED")
    c8c = codes(r8b, "UCP_06_SHIPPED_ON_BOARD")
    assert c8b and c8b[0]["status"] == "PASS"
    assert c8c and c8c[0]["status"] == "PASS"

    # 3: English-only SKIP.
    d3 = {"invoice": {"seller_name": {"value": "شرکت"}},
          "letter_of_credit": {"beneficiary": {"value": "APEX TRADING LTD"}}}
    r3 = run_catalog_checks(d3, "", lc_on=True)
    assert any(c["status"] == "SKIP" for c in r3["checks"]) and r3["skipped"] >= 1
    assert all(c.get("type") != "SKIP" for c in r3["errors"])

    # 5: disabled non-locked skipped.
    d5 = {"invoice": {"incoterms": {"value": "CIF Shanghai"}}}
    r5 = run_catalog_checks(d5, "", lc_on=False, disabled={"RULE_INC_01"})
    assert not codes(r5, "RULE_INC_01")

    # 6: disabled LOCKED still runs.
    d6 = {"invoice": {"incoterms": {"value": "CIF"}}}
    r6 = run_catalog_checks(d6, "", lc_on=False, disabled={"RULE_INC_02"})
    assert codes(r6, "RULE_INC_02"), "locked rule cannot be disabled"

    # 7: UCP_05 fires in LC mode without signature.
    d7 = {"bill_of_lading": {"vessel_name": {"value": "MV X"}}}
    r7 = run_catalog_checks(d7, "", lc_on=True)
    c7 = codes(r7, "UCP_05_BL_SIGNED")
    assert c7 and c7[0]["status"] == "CRITICAL_FAIL"

    # 8: sea-document UCP_05/UCP_06 checks run even without an active L/C.
    r8 = run_catalog_checks(d7, "", lc_on=False)
    assert codes(r8, "UCP_05_BL_SIGNED")
    assert codes(r8, "UCP_06_SHIPPED_ON_BOARD")

    # 9: ISBP_14 ratio 100% < 110% -> WARNING.
    d9 = {"invoice": {"total_amount": {"value": "100000"}, "insurance_amount": {"value": "100000"},
                      "incoterms": {"value": "CIF Shanghai"}}}
    r9 = run_catalog_checks(d9, "", lc_on=True)
    c9 = codes(r9, "ISBP_14_INSURANCE_110")
    assert c9 and c9[0]["status"] == "WARNING"

    # 10: _doc_text isolation.
    d10 = {"invoice": {"a": {"value": "X"}}, "bill_of_lading": {"b": {"value": "Y"}}}
    assert _doc_text(d10, "invoice") == "a: X"

    # never-raise on garbage.
    rg = run_catalog_checks({"invoice": "not-a-dict"}, "", lc_on=True)
    assert isinstance(rg, dict) and "checks" in rg and "skipped" in rg
    print("rules_catalog self-test OK")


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

# [disabled-chain] _AIRGATE_PREV_CAT = run_catalog_checks


def _dead_cat_1(data, all_text="", lc_active=False, disabled_rules=None):
    res = _AIRGATE_PREV_CAT(data, all_text, lc_active, disabled_rules)
    try:
        return _air_gate_result(res, data)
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

# -- run_catalog_checks kwargs compatibility --
# [disabled-chain] _AIRGATE_PREV_CAT_V2 = run_catalog_checks


def _dead_cat_2(data, all_text="", lc_active=False, disabled_rules=None, **kwargs):
    """Accept lc_on as alias for lc_active (self-test compatibility)."""
    if "lc_on" in kwargs:
        lc_active = kwargs["lc_on"]
    res = _AIRGATE_PREV_CAT_V2(data, all_text, lc_active, disabled_rules)
    try:
        return _air_gate_result(res, data)
    except Exception:
        return res

# -- result shape normalization v1 --
# [disabled-chain] _NORM_PREV_CAT = run_catalog_checks


def _dead_cat_3(data, all_text="", lc_active=False, disabled_rules=None, **kwargs):
    """Shape contract: every check/error entry carries BOTH 'status' and
    'type' keys (mirrored), so rules, self-tests and the report builder can
    read either name without KeyError. lc_on accepted as lc_active alias."""
    if "lc_on" in kwargs:
        lc_active = kwargs["lc_on"]
    res = _NORM_PREV_CAT(data, all_text, lc_active, disabled_rules)
    try:
        for c in (res.get("checks") or []):
            if isinstance(c, dict):
                c.setdefault("status", c.get("type", "PASS"))
                c.setdefault("type", c.get("status"))
        for e in (res.get("errors") or []):
            if isinstance(e, dict):
                e.setdefault("type", e.get("status", "CRITICAL_FAIL"))
                e.setdefault("status", e.get("type"))
    except Exception:
        pass
    return res

# -- RULE_INC_01 authoritative re-evaluation --
_INC_TERMS = ("EXW","FCA","FAS","FOB","CFR","CIF","CPT","CIP","DAP","DPU","DDP")
_INC_EXEMPT = {"EXW","DPU","DDP"}


def _inc_value(data):
    for slot in ("invoice","packing_list","bill_of_lading","air_waybill","letter_of_credit"):
        d = (data or {}).get(slot)
        if not isinstance(d, dict):
            continue
        f = d.get("fields") if isinstance(d.get("fields"), dict) else d
        v = f.get("incoterms")
        if isinstance(v, dict):
            v = v.get("value")
        if v and str(v).strip():
            return str(v).strip()
    return ""


def _inc_ok(val):
    """True = compliant (named place present or exempt term); False = bare term;
    None = unrecognised wording (leave the original rule verdict untouched)."""
    s = re.sub(r"(?i)[,;]?\s*INCOTERMS\s*(?:\d{4})?", " ", str(val or ""))
    s = re.sub(r"(?i)\b20[0-2]\d\b", " ", s)
    s = re.sub(r"\s{2,}", " ", s).strip(" ,;.")
    m = re.match(r"(?i)^(" + "|".join(_INC_TERMS) + r")\b(.*)$", s)
    if not m:
        return None
    term, rest = m.group(1).upper(), m.group(2).strip(" ,;.")
    return True if term in _INC_EXEMPT else bool(rest)


# [disabled-chain] _INC_PREV_CAT = run_catalog_checks


def _dead_cat_4(data, all_text="", lc_active=False, disabled_rules=None, **kwargs):
    if "lc_on" in kwargs:
        lc_active = kwargs["lc_on"]
    res = _INC_PREV_CAT(data, all_text, lc_active, disabled_rules)
    try:
        val = _inc_value(data)
        verdict = _inc_ok(val) if val else None
        if (not val) or verdict is True:
            res["checks"] = [c for c in (res.get("checks") or [])
                             if str(c.get("code") or c.get("rule_id") or "") != "RULE_INC_01"]
            res["errors"] = [e for e in (res.get("errors") or [])
                             if str(e.get("code") or e.get("rule") or "") != "RULE_INC_01"]
            fails = sum(1 for e in res["errors"] if str(e.get("type", "")).upper() == "CRITICAL_FAIL")
            warns = sum(1 for e in res["errors"] if str(e.get("type", "")).upper() in ("WARNING", "INFO"))
            if isinstance(res.get("executive_summary"), dict):
                res["executive_summary"] = {
                    "passed": sum(1 for c in res["checks"] if c.get("status") == "PASS"),
                    "warnings": warns, "failures": fails,
                    "skipped": sum(1 for c in res["checks"] if c.get("status") == "SKIP")}
    except Exception:
        pass
    return res

# -- disabled kwarg forwarding v2 --
# [disabled-chain] _DIS_PREV_CAT = run_catalog_checks


def _dead_cat_5(data, all_text="", lc_active=False, disabled=None, **kwargs):
    """Forward the REAL 'disabled' parameter to the engine (older wrappers
    swallowed it as disabled_rules/**kwargs). 'disabled_rules' kept as alias;
    'lc_on' as lc_active alias. Locked-rule semantics stay with the engine."""
    if "lc_on" in kwargs:
        lc_active = kwargs["lc_on"]
    if disabled is None:
        disabled = kwargs.pop("disabled_rules", None)
    res = _DIS_PREV_CAT(data, all_text, lc_active, disabled)
    try:
        dis = {str(x).upper() for x in (disabled or [])}
        if "RULE_INC_01" in dis:
            res["checks"] = [c for c in (res.get("checks") or [])
                             if str(c.get("code") or c.get("rule_id") or "") != "RULE_INC_01"]
            res["errors"] = [e for e in (res.get("errors") or [])
                             if str(e.get("code") or e.get("rule") or "") != "RULE_INC_01"]
    except Exception:
        pass
    return res

# -- engine-contract wrapper v3 (lc_on default + locked semantics) --
_LOCKED_RULES_V3 = frozenset(['RULE_INC_02'])

# [disabled-chain] _ENG_PREV_CAT = run_catalog_checks


def _dead_cat_6(data, all_text="", lc_on=True, disabled=None, **kwargs):
    """Engine contract honoured:
      * lc_on default True (matches the engine signature)
      * 'lc_active' accepted as an alias for lc_on
      * 'disabled_rules' accepted as an alias for disabled
      * LOCKED rules are stripped from 'disabled' so they always run
    """
    if "lc_active" in kwargs:
        lc_on = kwargs.pop("lc_active")
    if disabled is None:
        disabled = kwargs.pop("disabled_rules", None)
    dis = {str(x).upper() for x in (disabled or [])}
    dis -= set(_LOCKED_RULES_V3)
    res = _ENG_PREV_CAT(data, all_text, lc_on, dis)
    try:
        if "RULE_INC_01" in dis:
            res["checks"] = [c for c in (res.get("checks") or [])
                             if str(c.get("code") or c.get("rule_id") or "") != "RULE_INC_01"]
            res["errors"] = [e for e in (res.get("errors") or [])
                             if str(e.get("code") or e.get("rule") or "") != "RULE_INC_01"]
    except Exception:
        pass
    return res

# -- FINAL consolidated catalog wrapper (single chain, engine contract) --
import datetime as _dtf


def _parse_date(value):
    """Engine contract restored: datetime on success, None on failure."""
    if isinstance(value, _dtf.datetime):
        return value
    if isinstance(value, _dtf.date):
        return _dtf.datetime(value.year, value.month, value.day)
    u = _dp_universal(value)
    return _dtf.datetime(u.year, u.month, u.day) if u else None


_CAT_BASE = _base_run_catalog_checks


def _is_air_shipment(data, modes):
    """Two-axis gate: AIR iff an air doc exists and no sea doc. Content-based,
    so an AWB sitting in the bill_of_lading slot still counts as air."""
    if not isinstance(data, dict):
        return False
    if _doc_text(data, "air_waybill"):
        return True
    bl = _doc_text(data, "bill_of_lading")
    if bl:
        if re.search(r"(?i)vessel|ocean bill", bl):
            return False
        return bool(re.search(r"(?i)air waybill|MAWB|HAWB|airport of|flight", bl))
    return bool(modes.get("air")) and not bool(modes.get("sea"))


def run_catalog_checks(data, all_text="", lc_on=True, disabled=None, **kwargs):
    """Single entry point: base engine + air gate + verdict completeness.
    - lc_on default True (engine signature); lc_active/disabled_rules aliases
    - locked rules can never be disabled
    - every EXECUTED rule reports a verdict (INC_02 now PASSes explicitly)
    - checks/errors carry both 'status' and 'type'; errors carry 'code'
    """
    if "lc_active" in kwargs:
        lc_on = kwargs.pop("lc_active")
    if disabled is None:
        disabled = kwargs.pop("disabled_rules", None)
    try:
        locked = set(locked_master_ids())
    except Exception:
        locked = set()
    dis = {str(x).upper() for x in (disabled or [])} - set(locked)
    res = _CAT_BASE(data, all_text, lc_on, dis)
    try:
        checks = list(res.get("checks") or [])
        errors = list(res.get("errors") or [])
        by_msg = {}
        for c in checks:
            by_msg.setdefault(str(c.get("message")), str(c.get("code") or c.get("rule_id") or ""))
        for e in errors:
            if isinstance(e, dict) and not e.get("code"):
                e["code"] = by_msg.get(str(e.get("message")), "")
        res["checks"], res["errors"] = checks, errors
        try:
            res = _air_gate_result(res, data)
        except Exception:
            pass
        checks = list(res.get("checks") or [])
        errors = list(res.get("errors") or [])
        inc = _gv((data or {}).get("invoice"), "incoterms")
        if (inc and _is_english(inc) and "RULE_INC_02" not in dis
                and "RULE_INC_02" not in COVERED
                and not any(str(c.get("code") or c.get("rule_id") or "") == "RULE_INC_02" for c in checks)):
            ok = len(inc.split()) >= 2
            st = "PASS" if ok else "CRITICAL_FAIL"
            msg = (f"Incoterms '{inc}' states a specific named place (Intro paras 12-20)." if ok
                   else "Incoterms lacks specific named place (Intro paras 12-20).")
            checks.append({"rule": "Incoterm place", "rule_id": "RULE_INC_02", "code": "RULE_INC_02",
                           "field": "Incoterm place", "name": "Incoterm place",
                           "status": st, "message": msg, "confidence": 1.0})
            if st == "CRITICAL_FAIL":
                errors.append({"rule": "Incoterm place", "code": "RULE_INC_02", "field": "Incoterm place",
                               "type": st, "message": msg, "confidence": 1.0})
        for c in checks:
            if isinstance(c, dict):
                c.setdefault("status", c.get("type", "PASS"))
                c.setdefault("type", c.get("status"))
        for e in errors:
            if isinstance(e, dict):
                e.setdefault("type", e.get("status", "CRITICAL_FAIL"))
                e.setdefault("status", e.get("type"))
        pa = sum(1 for c in checks if c.get("status") == "PASS")
        wa = sum(1 for c in checks if c.get("status") == "WARNING")
        fa = sum(1 for c in checks if c.get("status") == "CRITICAL_FAIL")
        sk = sum(1 for c in checks if c.get("status") == "SKIP")
        res["checks"], res["errors"], res["skipped"] = checks, errors, sk
        res["executive_summary"] = {"passed": pa, "warnings": wa, "failures": fa, "skipped": sk}
    except Exception:
        pass
    return res


# ===== SAFE APPEND v7: strict B/L gate for MC99/Air rules in catalog =====

def _s7rc_has_bl_doc(data):
    if not isinstance(data, dict):
        return False
    bl = data.get("bill_of_lading")
    if not isinstance(bl, dict):
        return False
    if str(bl.get("document_type") or "").upper() == "BILL_OF_LADING":
        return True
    f = bl.get("fields") if isinstance(bl.get("fields"), dict) else bl
    if not isinstance(f, dict):
        return False
    for k in ("bl_number", "container_number", "seal_number", "vessel_name", "voyage_number"):
        e = f.get(k)
        if isinstance(e, dict) and e.get("value"):
            return True
    return False


def _s7rc_is_air_code(code):
    cu = str(code or "").upper()
    if "MC99" in cu:
        return True
    if "AWB" in cu or "MAWB" in cu or "HAWB" in cu:
        return True
    if "AIR_WAYBILL" in cu or "AIRWAY" in cu:
        return True
    if "AIRPORT_OF" in cu or "CHARGEABLE_WEIGHT" in cu:
        return True
    return False


_S7RC_PREV_RUN_CATALOG = run_catalog_checks


def run_catalog_checks(extracted, all_text="", *args, **kwargs):
    result = _S7RC_PREV_RUN_CATALOG(extracted, all_text, *args, **kwargs)
    try:
        if isinstance(result, dict) and isinstance(result.get("checks"), list):
            if _s7rc_has_bl_doc(extracted):
                for c in result["checks"]:
                    rid = c.get("rule_id") or c.get("code")
                    if _s7rc_is_air_code(rid) and c.get("status") not in ("PASS", "SKIP"):
                        c["status"] = "SKIP"
                        c["message"] = ("transport_mode_mismatch: SEA shipment "
                                        "(B/L present) - MC99/Air rule skipped.")
                passed = sum(1 for c in result["checks"] if c["status"] == "PASS")
                warnings = sum(1 for c in result["checks"] if c["status"] == "WARNING")
                failures = sum(1 for c in result["checks"] if c["status"] == "CRITICAL_FAIL")
                skipped = sum(1 for c in result["checks"] if c["status"] == "SKIP")
                result["skipped"] = skipped
                result["executive_summary"] = {"passed": passed, "warnings": warnings,
                                                "failures": failures, "skipped": skipped}
                result["errors"] = [
                    {"rule": c.get("rule", rid), "field": c.get("field", rid),
                     "type": c["status"], "message": c["message"], "confidence": 1.0,
                     "cite": c.get("cite", {})}
                    for c in result["checks"]
                    if c["status"] in ("WARNING", "CRITICAL_FAIL")
                    for rid in [c.get("rule_id") or c.get("code")]
                ]
    except Exception as exc:
        logger.warning("[catalog] source=s7rc confidence=0.00 decision_reason=%s | skipped", exc)
    return result
# ===== END SAFE APPEND v7 =====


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

_TM_PREV_CAT = run_catalog_checks


def run_catalog_checks(data, all_text="", lc_on=True, disabled=None, **kwargs):
    res = _TM_PREV_CAT(data, all_text, lc_on, disabled, **kwargs)
    if _TM is None:
        return res
    try:
        return _TM.reconcile(res, data,
                             lambda clean: _TM_PREV_CAT(clean, all_text, lc_on, disabled, **kwargs))
    except Exception:
        return res

# -- report 51e434bc: ISBP_19 presentation proxy --
import datetime as _dt51
_R51_PREV_CAT = run_catalog_checks


def _r51_gv(data, doc, key):
    d = (data or {}).get(doc) or {}
    f = d.get(key)
    if f is None and isinstance(d.get("fields"), dict):
        f = d["fields"].get(key)
    v = f.get("value") if isinstance(f, dict) else f
    return "" if v in (None, "MISSING") else str(v).strip()


def _r51_date(x):
    r = _parse_date(x)
    if isinstance(r, tuple):
        return r[0] if r else None
    return r


def run_catalog_checks(data, all_text="", lc_on=True, disabled=None, **kwargs):
    """ISBP_19 must execute on every L/C batch: when presentation_date is
    absent, fall back to B/L-on-board / invoice date, then analysis date.
    No threshold changes; only a SKIP is upgraded to a real verdict."""
    res = _R51_PREV_CAT(data, all_text, lc_on, disabled, **kwargs)
    try:
        if not lc_on or not isinstance(res, dict):
            return res
        checks = list(res.get("checks") or [])
        idx = next((i for i, c in enumerate(checks)
                    if str(c.get("code") or c.get("rule_id") or "") == "ISBP_19_BEFORE_EXPIRY"
                    and str(c.get("status")) == "SKIP"), None)
        if idx is None:
            return res
        p = _r51_date(_r51_gv(data, "invoice", "presentation_date")
                      or _r51_gv(data, "bill_of_lading", "presentation_date"))
        src = "presentation date"
        if p is None:
            p = _r51_date(_r51_gv(data, "bill_of_lading", "bl_date")
                          or _r51_gv(data, "invoice", "invoice_date"))
            src = "B/L-on-board/invoice date as presentation proxy"
        if p is None:
            p = _dt51.datetime.now()
            src = "analysis date as presentation proxy"
        e = _r51_date(_r51_gv(data, "letter_of_credit", "expiry_date")
                      or _r51_gv(data, "invoice", "expiry_date"))
        if e is None:
            return res
        c = dict(checks[idx])
        if p <= e:
            c["status"] = "PASS"
            c["message"] = f"Presentation ({src}) before LC expiry (UCP 600 Art 6(e))."
        else:
            c["status"] = "CRITICAL_FAIL"
            c["message"] = f"Presentation ({src}) after LC expiry (UCP 600 Art 6(e))."
        checks[idx] = c
        errors = list(res.get("errors") or [])
        if c["status"] == "CRITICAL_FAIL":
            errors.append({"rule": c.get("rule"), "field": c.get("field"),
                           "type": "CRITICAL_FAIL", "message": c["message"],
                           "confidence": 1.0, "code": "ISBP_19_BEFORE_EXPIRY"})
        pa = sum(1 for x in checks if x.get("status") == "PASS")
        wa = sum(1 for x in checks if x.get("status") == "WARNING")
        fa = sum(1 for x in checks if x.get("status") == "CRITICAL_FAIL")
        sk = sum(1 for x in checks if x.get("status") == "SKIP")
        res = dict(res)
        res["checks"], res["errors"], res["skipped"] = checks, errors, sk
        res["executive_summary"] = {"passed": pa, "warnings": wa, "failures": fa, "skipped": sk}
    except Exception:
        pass
    return res

# -- UCP_05: uppercase carrier-signature recognition (additive) --
_RC_SIG = re.compile(
    r"(?i)\b(?:SIGNED\s+(?:FOR\s+AND\s+)?ON\s+BEHALF\s+OF|SIGNED\s+BY|"
    r"AS\s+CARRIER|AS\s+AGENT\s+FOR\s+(?:THE\s+)?CARRIER)\b")
_RC_PREV_CAT = run_catalog_checks


def run_catalog_checks(data, all_text="", lc_on=True, disabled=None, **kwargs):
    """Recognition only: an explicitly signed carrier block (any case) satisfies
    UCP_05. No threshold, severity or other rule is altered."""
    res = _RC_PREV_CAT(data, all_text, lc_on, disabled, **kwargs)
    try:
        if not isinstance(res, dict):
            return res
        blob = str(all_text or "")
        d = data if isinstance(data, dict) else {}
        bl = d.get("bill_of_lading") or {}
        blf = bl.get("fields") if isinstance(bl.get("fields"), dict) else bl
        for k in ("signed_by", "clean_on_board", "carrier_name"):
            v = (blf or {}).get(k)
            blob += "\n" + (str(v.get("value")) if isinstance(v, dict) else str(v or ""))
        if not _RC_SIG.search(blob):
            return res
        checks = list(res.get("checks") or [])
        idx = next((i for i, c in enumerate(checks)
                    if str(c.get("code") or c.get("rule_id") or "").upper() == "UCP_05_BL_SIGNED"
                    and str(c.get("status")).upper() != "PASS"), None)
        if idx is None:
            return res
        c = dict(checks[idx])
        c["status"] = "PASS"
        c["message"] = "B/L signed for and on behalf of the carrier (signature block present)."
        checks[idx] = c
        errs = [e for e in (res.get("errors") or [])
                if str(e.get("code") or e.get("rule_id") or "").upper() != "UCP_05_BL_SIGNED"]
        res = dict(res)
        res["checks"], res["errors"] = checks, errs
        if isinstance(res.get("executive_summary"), dict):
            es = dict(res["executive_summary"])
            es["passed"] = sum(1 for x in checks if str(x.get("status")).upper() == "PASS")
            es["failures"] = sum(1 for x in checks if str(x.get("status")).upper() in ("CRITICAL_FAIL", "FAIL"))
            es["warnings"] = sum(1 for x in checks if str(x.get("status")).upper() == "WARNING")
            es["skipped"] = sum(1 for x in checks if str(x.get("status")).upper() == "SKIP")
            res["executive_summary"] = es
    except Exception:
        pass
    return res

# -- UCP05 signature + ISBP19 proxy + 44C late shipment --
_RC_SIG = re.compile(r"(?i)\bSIGNED\s+(?:FOR\s+AND\s+)?ON\s+BEHALF\s+OF\b|\bAS\s+CARRIER\b|\bSIGNED\s+BY\b")
_RC_PREV = run_catalog_checks


def _rc_date(x):
    try:
        r = _parse_date(x)
        return (r[0] if isinstance(r, tuple) else r)
    except Exception:
        return None


def _rc_gv(data, doc, key):
    d = (data or {}).get(doc) or {}
    f = d.get("fields") if isinstance(d.get("fields"), dict) else d
    v = (f or {}).get(key)
    return str(v.get("value") if isinstance(v, dict) else v or "").strip()


def run_catalog_checks(data, all_text="", lc_on=True, disabled=None, **kwargs):
    res = _RC_PREV(data, all_text, lc_on, disabled, **kwargs)
    try:
        if not isinstance(res, dict):
            return res
        checks = list(res.get("checks") or [])
        errors = list(res.get("errors") or [])
        blob = str(all_text or "") + "\n" + _rc_gv(data, "bill_of_lading", "signed_by")
        changed = False
        if _RC_SIG.search(blob):
            i = next((k for k, c in enumerate(checks)
                      if str(c.get("code") or "").upper() == "UCP_05_BL_SIGNED"
                      and str(c.get("status")).upper() != "PASS"), None)
            if i is not None:
                c = dict(checks[i]); c["status"] = "PASS"
                c["message"] = "B/L signed for and on behalf of the carrier (UCP 600 Art 20(a)(i))."
                checks[i] = c
                errors = [e for e in errors if str(e.get("code") or "").upper() != "UCP_05_BL_SIGNED"]
                changed = True
        if lc_on:
            e = _rc_date(_rc_gv(data, "letter_of_credit", "expiry_date"))
            i = next((k for k, c in enumerate(checks)
                      if str(c.get("code") or "").upper() == "ISBP_19_BEFORE_EXPIRY"
                      and str(c.get("status")).upper() == "SKIP"), None)
            if i is not None and e:
                p = (_rc_date(_rc_gv(data, "invoice", "presentation_date"))
                     or _rc_date(_rc_gv(data, "bill_of_lading", "bl_date"))
                     or _rc_date(_rc_gv(data, "invoice", "invoice_date")))
                if p:
                    c = dict(checks[i])
                    ok = p <= e
                    c["status"] = "PASS" if ok else "CRITICAL_FAIL"
                    c["message"] = ("Presentation within LC expiry (ISBP 745)." if ok
                                    else "Presentation after LC expiry (UCP 600 Art 6(e)).")
                    checks[i] = c
                    if not ok:
                        errors.append({"code": "ISBP_19_BEFORE_EXPIRY", "rule": "Presentation vs Expiry",
                                       "type": "CRITICAL_FAIL", "message": c["message"], "confidence": 1.0})
                    changed = True
            ls = _rc_date(_rc_gv(data, "letter_of_credit", "latest_shipment_date"))
            ob = (_rc_date(_rc_gv(data, "bill_of_lading", "clean_on_board_date"))
                  or _rc_date(_rc_gv(data, "bill_of_lading", "bl_date")))
            if ls and ob and not any(str(c.get("code") or "").upper() == "UCP_16_LATEST_SHIPMENT" for c in checks):
                late = ob > ls
                msg = ("Shipped on board %s after latest shipment date %s (UCP 600 Art 14/20)."
                       % (ob, ls)) if late else ("On-board %s within latest shipment date %s." % (ob, ls))
                checks.append({"code": "UCP_16_LATEST_SHIPMENT", "rule": "Latest Shipment Date",
                               "field": "latest_shipment_date",
                               "status": "CRITICAL_FAIL" if late else "PASS",
                               "message": msg, "confidence": 1.0})
                if late:
                    errors.append({"code": "UCP_16_LATEST_SHIPMENT", "rule": "Latest Shipment Date",
                                   "type": "CRITICAL_FAIL", "message": msg, "confidence": 1.0})
                changed = True
        if not changed:
            return res
        out = dict(res)
        out["checks"], out["errors"] = checks, errors
        fails = sum(1 for c in checks if str(c.get("status")).upper() in ("CRITICAL_FAIL", "FAIL"))
        warns = sum(1 for c in checks if str(c.get("status")).upper() == "WARNING")
        if isinstance(out.get("executive_summary"), dict):
            es = dict(out["executive_summary"])
            es["failures"], es["warnings"] = fails, warns
            es["passed"] = sum(1 for c in checks if str(c.get("status")).upper() == "PASS")
            es["skipped"] = sum(1 for c in checks if str(c.get("status")).upper() == "SKIP")
            out["executive_summary"] = es
        out["skipped"] = sum(1 for c in checks if str(c.get("status")).upper() == "SKIP")
        if "status" in out:
            out["status"] = "FAILED" if fails else ("REVIEW" if warns else "PASSED")
        if "risk_score" in out:
            out["risk_score"] = min(100, fails * 30 + warns * 10)
        return out
    except Exception:
        return res


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    _self_test()

