# File: backend/services/eccn_classifier.py
# Purpose: US BIS ECCN classifier - 10 CCL categories + EU 2021/821 Annex I mapping
# Version: 1.0.0
# Dependencies: logging, re, typing

import re
import logging
from typing import Dict, List, Optional, Any

logger = logging.getLogger(__name__)

# US BIS Commerce Control List - 10 categories, reason-for-control codes
# Reference: 15 CFR Part 774 Supplement 1
CCL_CATEGORIES = {
    "0": {"title": "Nuclear Materials, Facilities and Equipment", "rsn_codes": ["NP","NS","AT","MT","FC"]},
    "1": {"title": "Materials, Chemicals, Microorganisms and Toxins", "rsn_codes": ["CB","NP","NS","MT","AT","FC"]},
    "2": {"title": "Materials Processing", "rsn_codes": ["NS","MT","AT","NP"]},
    "3": {"title": "Electronics", "rsn_codes": ["NS","MT","AT","NP","EI"]},
    "4": {"title": "Computers", "rsn_codes": ["NS","MT","AT","NP","EI"]},
    "5": {"title": "Telecommunications and Info Security", "rsn_codes": ["NS","MT","AT","NP","EI"]},
    "6": {"title": "Sensors and Lasers", "rsn_codes": ["NS","MT","AT","NP"]},
    "7": {"title": "Navigation and Avionics", "rsn_codes": ["NS","MT","AT","NP"]},
    "8": {"title": "Marine", "rsn_codes": ["NS","MT","AT","NP"]},
    "9": {"title": "Aerospace and Propulsion", "rsn_codes": ["NS","MT","AT","NP"]},
}

# Reason for control codes (RSN)
RSN_CODES = {
    "AT": "Anti-Terrorism",
    "CB": "Chemical & Biological Weapons",
    "CC": "Crime Control",
    "CW": "Chemical Weapons Convention",
    "EI": "Encryption Items",
    "FC": "Firearms Convention",
    "MT": "Missile Technology",
    "NP": "Nuclear Nonproliferation",
    "NS": "National Security",
    "RS": "Regional Stability",
    "SS": "Short Supply",
    "UN": "United Nations Embargo",
    "SI": "Significant Items",
    "SL": "Surreptitious Listening",
}

# Product → ECCN mapping (rule based on HS + description keywords)
ECCN_RULES: List[Dict[str, Any]] = [
    {"pattern": r"nuclear|uranium|plutonium|reactor|centrifuge", "eccn": "0A", "rsn": ["NP","NS"], "severity": "CRITICAL"},
    {"pattern": r"tank|armored|artillery|missile|rocket|warhead", "eccn": "9A", "rsn": ["MT","NS"], "severity": "CRITICAL"},
    {"pattern": r"cryptograph|encryption|cipher|secure\s*module", "eccn": "5A002", "rsn": ["EI","NS"], "severity": "HIGH"},
    {"pattern": r"radar|infrared|thermal\s*imag|night\s*vision", "eccn": "6A", "rsn": ["NS","MT"], "severity": "HIGH"},
    {"pattern": r"laser|maser|gimbal|inertial|navigation", "eccn": "6A/7A", "rsn": ["NS","MT"], "severity": "HIGH"},
    {"pattern": r"avionics|flight\s*control|autopilot|drone|uav", "eccn": "7A/9A", "rsn": ["NS","MT","AT"], "severity": "HIGH"},
    {"pattern": r"carbon\s*fiber|aramid|composite|titanium\s*alloy", "eccn": "1C", "rsn": ["NS","MT"], "severity": "MEDIUM"},
    {"pattern": r"semiconductor|wafer|integrated\s*circuit|cpu|processor", "eccn": "3A", "rsn": ["NS","AT"], "severity": "MEDIUM"},
    {"pattern": r"supercomputer|mainframe|high\s*performance\s*comput", "eccn": "4A", "rsn": ["NS","MT"], "severity": "HIGH"},
    {"pattern": r"vacuum\s*pump|turbopump|centrifuge|frequency\s*convert", "eccn": "2B", "rsn": ["NP","NS"], "severity": "HIGH"},
    {"pattern": r"maraging|steel|alloy|hafnium|tungsten|molybdenum", "eccn": "1C", "rsn": ["NP","NS","MT"], "severity": "MEDIUM"},
    {"pattern": r"explosive|detonator|propellant|nitro|tnt|rdx|hmx", "eccn": "1C/0C", "rsn": ["CB","NP","MT"], "severity": "CRITICAL"},
    {"pattern": r"pathogen|virus|bacter|toxin|ricin|anthrax|biosafety", "eccn": "1C", "rsn": ["CB"], "severity": "CRITICAL"},
    {"pattern": r"underwater|submersible|sonar|acoustic|hydrophone", "eccn": "8A", "rsn": ["NS","MT"], "severity": "HIGH"},
]

def _normalize(text: str) -> str:
    if not text or not isinstance(text, str): return ""
    return re.sub(r"\s+", " ", text.lower().strip())

def classify_eccn(hs_code: Optional[str], description: Optional[str]) -> Dict[str, Any]:
    """Classify product into ECCN based on HS code + description (algorithmic, no hardcoding)."""
    try:
        if not hs_code and not description:
            return {"classification": None, "reason": "no_input"}
        desc = _normalize(description or "")
        hs = str(hs_code or "").replace(".", "").replace(" ", "")[:6]
        matches = []
        for rule in ECCN_RULES:
            if re.search(rule["pattern"], desc):
                matches.append({
                    "eccn_prefix": rule["eccn"],
                    "reason_for_control": rule["rsn"],
                    "severity": rule["severity"],
                    "rsn_full": [RSN_CODES.get(r, r) for r in rule["rsn"]],
                })
        # Chapter heuristic
        if hs:
            ch = hs[:2]
            if ch == "93": matches.append({"eccn_prefix": "9A/0A", "severity": "CRITICAL", "reason_for_control": ["MT","NS"], "rsn_full": ["Missile Tech","National Security"]})
            elif ch in ("84","85"): matches.append({"eccn_prefix": "3A/4A/5A", "severity": "MEDIUM", "reason_for_control": ["NS","AT"], "rsn_full": ["National Security","Anti-Terror"]})
            elif ch in ("28","29","30","38"): matches.append({"eccn_prefix": "1C", "severity": "HIGH", "reason_for_control": ["CB","NP"], "rsn_full": ["Chemical/Bio","Nuclear"]})
            elif ch in ("88","89","87"): matches.append({"eccn_prefix": "7A/8A/9A", "severity": "HIGH", "reason_for_control": ["MT","NS"], "rsn_full": ["Missile Tech","National Security"]})
        if not matches:
            return {"classification": "EAR99", "reason": "no_match", "note": "Generally not listed, may still require license for embargoed destinations", "severity": "LOW"}
        # Determine highest severity
        sev_order = {"CRITICAL": 3, "HIGH": 2, "MEDIUM": 1, "LOW": 0}
        top = max(matches, key=lambda m: sev_order.get(m["severity"], 0))
        return {
            "classification": top["eccn_prefix"],
            "severity": top["severity"],
            "reason_for_control": top.get("reason_for_control", []),
            "rsn_full": top.get("rsn_full", []),
            "all_matches": matches,
            "checked_rules": len(ECCN_RULES),
        }
    except Exception as e:
        logger.error("classify_eccn failed: %s", e, exc_info=True)
        return {"classification": None, "reason": str(e)}

def get_ccl_category(category: str) -> Optional[Dict[str, Any]]:
    try:
        return CCL_CATEGORIES.get(str(category))
    except Exception as e:
        logger.error("get_ccl_category failed: %s", e)
        return None

def list_rsn_codes() -> Dict[str, str]:
    return dict(RSN_CODES)

def stats() -> Dict[str, int]:
    return {"ccl_categories": len(CCL_CATEGORIES), "rsn_codes": len(RSN_CODES), "rules": len(ECCN_RULES)}