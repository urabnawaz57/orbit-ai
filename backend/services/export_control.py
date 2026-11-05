# File: backend/services/export_control.py
# Purpose: Export control classification (BIS EAR, EU 2021/821, UN)
# Version: 1.0.0
# Dependencies: dual_use_service, country_check, logging

import logging
from backend.services.dual_use_service import check_dual_use
from backend.services.country_check import check_country

logger = logging.getLogger(__name__)

# US EAR ECCN categories (broad)
ECCN_CATEGORIES = {
    "0": "Nuclear materials, facilities and equipment",
    "1": "Special materials, chemicals, microorganisms and toxins",
    "2": "Materials processing",
    "3": "Electronics",
    "4": "Computers",
    "5": "Telecommunications and information security",
    "6": "Sensors and lasers",
    "7": "Navigation and avionics",
    "8": "Marine",
    "9": "Aerospace and propulsion",
}

# Country group restrictions (simplified)
COUNTRY_GROUPS = {
    "A": ["US", "GB", "DE", "FR", "JP", "AU", "CA", "NL", "SE", "CH"],
    "B": ["BR", "IN", "ZA", "MX", "AR"],
    "D": ["RU", "CN", "IR", "KP", "SY", "CU", "VE", "BY", "MM"],
    "E": ["IR", "KP", "SY", "CU"],
}


def classify_hs_for_eccn(hs_code):
    """Map HS code to ECCN category (BIS EAR broad categories).

    Priority:
      - HS 2844* (radioactive) → 0 (Nuclear)
      - HS chapter 28/29/38 (non-radioactive chemicals) → 1
      - HS chapter 84 → 2 (materials processing)
      - HS chapter 85 → 3 (electronics)
      - HS chapter 88 → 9 (aerospace)
      - HS chapter 90 → 6 (sensors/lasers)
    """
    if not hs_code:
        return None
    from backend.services.hs_code_service import get_chapter, normalize_hs_code
    norm = normalize_hs_code(hs_code)
    if not norm:
        return None
    # Nuclear materials: HS 2844* (radioactive elements)
    if norm.startswith("2844"):
        return "0"
    ch = get_chapter(norm)
    if ch is None:
        return None
    if ch in (28, 29, 38):
        return "1"
    if ch == 84:
        return "2"
    if ch == 85:
        return "3"
    if ch == 88:
        return "9"
    if ch == 90:
        return "6"
    return None

    from backend.services.hs_code_service import get_chapter, normalize_hs_code
    norm = normalize_hs_code(hs_code)
    if not norm:
        return None
    # Nuclear materials: HS 2844* (radioactive elements)
    if norm.startswith("2844"):
        return "0"
    ch = get_chapter(norm)
    if ch is None:
        return None
    if ch in (28, 29, 38):
        return "1"
    if ch == 84:
        return "2"
    if ch == 85:
        return "3"
    if ch == 88:
        return "9"
    if ch == 90:
        return "6"
    return None


def country_risk(country_code):
    if not country_code:
        return {"status": "REVIEW", "reason": "missing_country"}
    cc = str(country_code).strip().upper()
    for group, countries in COUNTRY_GROUPS.items():
        if cc in countries:
            if group in ("D", "E"):
                return {"status": "BLOCKED", "group": group, "country": cc}
            return {"status": "CLEAR", "group": group, "country": cc}
    return {"status": "CLEAR", "group": "unclassified", "country": cc}


def export_control_check(hs_code, buyer_country=None, seller_country=None):
    dual = check_dual_use(hs_code) if hs_code else {"status": "REVIEW"}
    eccn = classify_hs_for_eccn(hs_code)
    buyer_risk = country_risk(buyer_country) if buyer_country else {"status": "REVIEW"}
    seller_risk = country_risk(seller_country) if seller_country else {"status": "REVIEW"}

    status = "CLEAR"
    reasons = []

    if dual.get("status") == "FLAGGED":
        status = "BLOCKED"
        reasons.append("dual_use_flagged")
    elif dual.get("status") == "REVIEW" and status != "BLOCKED":
        status = "REVIEW"
        reasons.append("dual_use_review")

    if buyer_risk.get("status") == "BLOCKED":
        status = "BLOCKED"
        reasons.append("buyer_country_blocked")
    elif seller_risk.get("status") == "BLOCKED":
        status = "BLOCKED"
        reasons.append("seller_country_blocked")

    return {
        "status": status,
        "reasons": reasons,
        "eccn_category": eccn,
        "eccn_description": ECCN_CATEGORIES.get(eccn) if eccn else None,
        "dual_use": dual,
        "buyer_country_risk": buyer_risk,
        "seller_country_risk": seller_risk,
        "license_required": status in ("BLOCKED", "REVIEW"),
    }
