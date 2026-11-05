# File: backend/services/compliance_engine_v2.py
# Purpose: Sanctions + PEP + FATF screening (international logic, zero-crash)
# Version: 2.2.0 (cached choices + names)
import os
import re
import json
import logging
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

try:
    from rapidfuzz import fuzz, process
except ImportError:
    fuzz = None
    process = None
    logger.critical("rapidfuzz not installed - sanctions screening disabled")

_SANCTIONS_CACHE: Optional[List[Dict[str, Any]]] = None
_CHOICES_CACHE: Optional[Tuple[List[tuple], List[str]]] = None


def _data_dir() -> str:
    return os.path.join(os.path.dirname(__file__), "..", "data")


def _load_sanctions() -> List[Dict[str, Any]]:
    global _SANCTIONS_CACHE
    if _SANCTIONS_CACHE is not None:
        return _SANCTIONS_CACHE
    sanctions: List[Dict[str, Any]] = []
    try:
        from backend.services import international_data_loader as idl
        for item in (idl.load_sanctions() or []):
            if isinstance(item, dict) and item.get("name"):
                sanctions.append({
                    "name": str(item["name"]).strip(),
                    "aliases": item.get("aliases") or [],
                    "source": item.get("source", "UNKNOWN"),
                })
    except Exception as e:
        logger.warning("idl.load_sanctions() failed: %s", e)
    if not sanctions:
        candidates = [
            os.path.join(_data_dir(), "sanctions_list.txt"),
            os.path.join(os.path.dirname(__file__), "sanctions_list.txt"),
            "sanctions_list.txt",
        ]
        for path in candidates:
            try:
                if os.path.exists(path):
                    with open(path, "r", encoding="utf-8", errors="ignore") as f:
                        for line in f:
                            name = line.strip()
                            if name and not name.startswith("#"):
                                sanctions.append({"name": name, "aliases": [], "source": "FILE"})
                    logger.info("Loaded %d sanctions from %s", len(sanctions), path)
                    break
            except FileNotFoundError:
                continue
            except Exception as e:
                logger.warning("Failed to load %s: %s", path, e)
    if not sanctions:
        logger.warning("Sanctions list EMPTY - screening will be limited.")
    _SANCTIONS_CACHE = sanctions
    return _SANCTIONS_CACHE


def _build_choices() -> Tuple[List[tuple], List[str]]:
    """Returns (choices, flat_names) â€” cached once, reused every call."""
    global _CHOICES_CACHE
    if _CHOICES_CACHE is not None:
        return _CHOICES_CACHE
    choices: List[tuple] = []
    for s in _load_sanctions():
        nm = s.get("name", "")
        if nm:
            choices.append((nm, s.get("source", "")))
        for a in (s.get("aliases") or []):
            if a:
                choices.append((a, s.get("source", "")))
    names: List[str] = [c[0] for c in choices]
    _CHOICES_CACHE = (choices, names)
    return _CHOICES_CACHE


def _load_fatf_codes() -> set:
    try:
        path = os.path.join(_data_dir(), "fatf_countries.json")
        if os.path.exists(path):
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, list) and data:
                return {str(x).strip().upper() for x in data}
    except Exception as e:
        logger.warning("Failed to load FATF codes: %s", e)
    return {"IR", "KP", "MM", "SY", "AF"}


def _load_pep_pattern() -> re.Pattern:
    try:
        path = os.path.join(_data_dir(), "pep_keywords.json")
        if os.path.exists(path):
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, list) and data:
                return re.compile(r"\b(" + "|".join(re.escape(str(k)) for k in data) + r")\b", re.IGNORECASE)
    except Exception as e:
        logger.warning("Failed to load PEP keywords: %s", e)
    return re.compile(r"\b(Minister|President|Sheikh|Senator|Ambassador|Royal)\b", re.IGNORECASE)


_COUNTRY_ISO = {
    "IRAN": "IR", "NORTH KOREA": "KP", "DPRK": "KP",
    "MYANMAR": "MM", "BURMA": "MM",
    "SYRIA": "SY", "SYRIAN ARAB REPUBLIC": "SY",
    "AFGHANISTAN": "AF",
}


def _normalize_country(value: str) -> str:
    if not value:
        return ""
    v = str(value).strip().upper()
    return _COUNTRY_ISO.get(v, v)


def _get_val(doc: dict, key: str) -> str:
    if not isinstance(doc, dict):
        return ""
    v = doc.get(key, "")
    if isinstance(v, dict):
        v = v.get("value", "")
    if isinstance(v, list):
        v = " ".join(str(x) for x in v)
    if v is None:
        return ""
    return str(v).strip()


def _screen_name(name: str, role: str, sanctions: List[Dict[str, Any]]) -> dict:
    if not name:
        return {"name": f"Sanctions ({role})", "status": "PASS",
                "message": f"No {role} name provided; skipped."}
    if fuzz is None or process is None:
        return {"name": f"Sanctions ({role})", "status": "WARNING",
                "message": "rapidfuzz unavailable - manual review required."}
    choices, names = _build_choices()
    if not names:
        return {"name": f"Sanctions ({role})", "status": "WARNING",
                "message": "Sanctions list unavailable - manual review."}
    result = process.extractOne(name, names, scorer=fuzz.token_sort_ratio)
    if not result:
        return {"name": f"Sanctions ({role})", "status": "PASS",
                "message": f"'{name}' cleared."}
    match_name, score, idx = result[0], result[1], result[2]
    source = choices[idx][1] if idx < len(choices) else ""
    if score >= 92:
        return {"name": f"Sanctions ({role})", "status": "CRITICAL_FAIL",
    elif score >= 85:
        return {"name": f"Sanctions ({role})", "status": "WARNING",
                "message": (f"Name '{name}' matched '{match_name}' "
                            f"(Score: {score:.0f}%, Source: {source or 'N/A'}).")}
    if score >= 70:
        return {"name": f"Sanctions ({role})", "status": "WARNING",
                "message": (f"Name '{name}' resembles '{match_name}' "
                            f"(Score: {score:.0f}%). Manual review.")}
    return {"name": f"Sanctions ({role})", "status": "PASS",
            "message": f"'{name}' cleared (best score {score:.0f}%)."}


def _pep_check(entries: List[tuple], pattern: re.Pattern) -> dict:
    for name, role in entries:
        if not name:
            continue
        m = pattern.search(name)
        if m:
            return {"name": "PEP Screening", "status": "WARNING",
                    "message": (f"{role} name contains '{m.group(1)}'. "
                                f"Enhanced Due Diligence required.")}
    return {"name": "PEP Screening", "status": "PASS",
            "message": "No PEP indicators detected."}


def _fatf_check(destination: str, origin: str, fatf: set) -> dict:
    dest = _normalize_country(destination)
    org = _normalize_country(origin)
    hits = []
    if dest in fatf:
        hits.append(f"destination '{destination}' ({dest})")
    if org in fatf:
        hits.append(f"origin '{origin}' ({org})")
    if hits:
        return {"name": "FATF Country Check", "status": "CRITICAL_FAIL",
                "message": "Transaction Blocked - FATF high-risk: " +
                           ", ".join(hits) + "."}
    return {"name": "FATF Country Check", "status": "PASS",
            "message": (f"Destination '{destination or 'N/A'}' and "
                        f"origin '{origin or 'N/A'}' not on FATF blacklist.")}


def _determine_status(checks: List[dict]) -> str:
    if any(c["status"] == "CRITICAL_FAIL" for c in checks):
        return "CRITICAL_FAIL"
    if any(c["status"] == "WARNING" for c in checks):
        return "WARNING"
    return "PASSED"


class ComplianceEngine:
    def __init__(self):
        self.sanctions = _load_sanctions()
        self.fatf = _load_fatf_codes()
        self.pep_pattern = _load_pep_pattern()
        _build_choices()

    def screen(self, extracted_data: dict, destination_country: str,
               all_text: str = "") -> dict:
        invoice = (extracted_data or {}).get("invoice", {}) or {}
        bl = (extracted_data or {}).get("bill_of_lading", {}) or {}
        buyer = _get_val(invoice, "buyer_name")
        seller = _get_val(invoice, "seller_name")
        shipper = _get_val(bl, "shipper_name")
    vessel = _get_val(bl, "vessel_name")
        consignee = _get_val(bl, "consignee")
        origin = (_get_val(invoice, "country_of_origin")
                  or _get_val(bl, "country_of_origin")
                  or _get_val(bl, "port_of_loading"))
        checks = [
            _screen_name(buyer, "Buyer", self.sanctions),
            _screen_name(seller, "Seller", self.sanctions),
            _screen_name(shipper, "Shipper", self.sanctions),
            _screen_name(consignee, "Consignee", self.sanctions),
            _pep_check([(buyer, "Buyer"), (seller, "Seller"),
                        (shipper, "Shipper"), (consignee, "Consignee")],
                       self.pep_pattern),
            _fatf_check(destination_country, origin, self.fatf),
        ]
        return {"status": _determine_status(checks), "checks": checks}


def run_full_screening(extracted_data: dict, destination_country: str,
                       all_text: str = "") -> dict:
    

    try:
        return ComplianceEngine().screen(extracted_data, destination_country, all_text)
    except Exception as e:
        logger.exception("Compliance engine crashed: %s", e)
        return {"status": "WARNING",
                "checks": [{"name": "Compliance Engine", "status": "WARNING",
                            "message": "Screening failed internally."}]}


if __name__ == "__main__":
    mock = {
        "invoice": {
            "buyer_name": {"value": "BANNED COMPANY"},
            "seller_name": {"value": "Sheikh Ahmed Trading"},
            "country_of_origin": {"value": "AE"},
        },
        "bill_of_lading": {
            "shipper_name": {"value": "Global Logistics LLC"},
            "consignee": {"value": "BANNED COMPANY"},
        },
    }
    print(json.dumps(run_full_screening(mock, "IR", ""), indent=2))
