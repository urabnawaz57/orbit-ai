# File: backend/services/hs_code_full_service.py
# Purpose: WCO HS 2022 - 21 Sections, 97 Chapters - dual-use & restricted flags
# Version: 1.0.0
# Dependencies: logging, typing

import logging
from typing import Dict, List, Optional, Any

logger = logging.getLogger(__name__)

SECTIONS: Dict[str, Dict[str, Any]] = {
    "I":    {"chapters": ["01","02","03","04","05"], "title": "Live animals; animal products"},
    "II":   {"chapters": ["06","07","08","09","10","11","12","13","14"], "title": "Vegetable products"},
    "III":  {"chapters": ["15"], "title": "Animal or vegetable fats and oils"},
    "IV":   {"chapters": ["16","17","18","19","20","21","22","23","24"], "title": "Prepared foodstuffs; beverages; tobacco"},
    "V":    {"chapters": ["25","26","27"], "title": "Mineral products"},
    "VI":   {"chapters": ["28","29","30","31","32","33","34","35","36","37","38"], "title": "Products of chemical industries"},
    "VII":  {"chapters": ["39","40"], "title": "Plastics and articles thereof; rubber"},
    "VIII": {"chapters": ["41","42","43"], "title": "Raw hides, skins, leather, furskins"},
    "IX":   {"chapters": ["44","45","46"], "title": "Wood and articles; charcoal; cork; straw"},
    "X":    {"chapters": ["47","48","49"], "title": "Pulp; paper; printed books"},
    "XI":   {"chapters": ["50","51","52","53","54","55","56","57","58","59","60","61","62","63"], "title": "Textiles and textile articles"},
    "XII":  {"chapters": ["64","65","66","67"], "title": "Footwear; headgear; umbrellas"},
    "XIII": {"chapters": ["68","69","70"], "title": "Stone, plaster, cement, glass"},
    "XIV":  {"chapters": ["71"], "title": "Pearls, precious stones, precious metals"},
    "XV":   {"chapters": ["72","73","74","75","76","78","79","80","81","82","83"], "title": "Base metals and articles"},
    "XVI":  {"chapters": ["84","85"], "title": "Machinery; electrical equipment"},
    "XVII": {"chapters": ["86","87","88","89"], "title": "Vehicles; aircraft; vessels"},
    "XVIII":{"chapters": ["90","91","92"], "title": "Optical, photographic, medical instruments"},
    "XIX":  {"chapters": ["93"], "title": "Arms and ammunition"},
    "XX":   {"chapters": ["94","95","96"], "title": "Miscellaneous manufactured articles"},
    "XXI":  {"chapters": ["97"], "title": "Works of art, collectors pieces, antiques"},
}

DUAL_USE = {"28","29","30","31","32","33","34","35","36","37","38","84","85","88","89","90","93"}

HIGH_SCRUTINY = {"93","88","89","36","3601","3602","3603","3604","2844","2845","8401"}

def _normalize(code):
    if not code or not isinstance(code, str): return None
    c = code.replace(".", "").replace(" ", "").strip()
    if not c.isdigit() or len(c) < 2 or len(c) > 10: return None
    return c

def classify(hs_code):
    try:
        c = _normalize(hs_code)
        if not c:
            return {"valid": False, "reason": "invalid_format"}
        ch = c[:2]
        section = next((k for k, v in SECTIONS.items() if ch in v["chapters"]), None)
        info = SECTIONS.get(section, {}) if section else {}
        return {
            "valid": True, "hs_code": c, "chapter": ch,
            "section": section, "section_title": info.get("title", ""),
            "dual_use": ch in DUAL_USE,
            "high_scrutiny": c[:4] in HIGH_SCRUTINY or ch in HIGH_SCRUTINY,
        }
    except Exception as e:
        logger.error("hs classify failed: %s", e, exc_info=True)
        return {"valid": False, "reason": str(e)}

def list_sections():
    return [{"roman": k, "title": v["title"], "chapters": v["chapters"]} for k, v in SECTIONS.items()]