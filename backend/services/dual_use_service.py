# File: backend/services/dual_use_service.py
# Purpose: Dual-use goods detection (EU 2021/821, Wassenaar)
# Version: 1.0.0
# Dependencies: hs_code_service, logging

import logging
from backend.services.hs_code_service import get_chapter, normalize_hs_code

logger = logging.getLogger(__name__)

# HS chapters prone to dual-use (EU 2021/821 Annex I subset)
DUAL_USE_CHAPTERS = {
    28: "Inorganic chemicals (many controlled)",
    29: "Organic chemicals (precursors)",
    38: "Miscellaneous chemical products",
    84: "Machinery (nuclear, encryption, etc.)",
    85: "Electrical / electronics (encryption, radar)",
    88: "Aircraft / spacecraft",
    90: "Optical / measuring instruments (some controlled)",
}

# Specific HS codes flagged dual-use (subset)
DUAL_USE_CODES = {
    "284410": "Natural uranium and compounds",
    "284420": "Uranium enriched in U-235",
    "284430": "Uranium depleted in U-235",
    "284440": "Radioactive elements",
    "284450": "Spent fuel",
    "841330": "Nuclear reactor fuel elements",
    "847110": "Analogue / hybrid computers",
    "851762": "Encryption / telecom equipment",
    "901380": "Liquid crystal devices (some)",
    "901420": "Navigation instruments (aerospace)",
    "880330": "Aircraft parts (some)",
}


def check_dual_use(hs_code):
    if not hs_code:
        return {"status": "REVIEW", "reason": "missing_hs_code"}
    norm = normalize_hs_code(hs_code)
    if not norm or len(norm) < 4:
        return {"status": "REVIEW", "reason": "invalid_hs_code",
                "input": hs_code}

    six = norm[:6] if len(norm) >= 6 else None

    if six and six in DUAL_USE_CODES:
        return {
            "status": "FLAGGED",
            "hs_code": norm,
            "reason": DUAL_USE_CODES[six],
            "source_list": "EU 2021/821 (Annex I)",
            "export_license_required": True,
        }

    ch = get_chapter(norm)
    if ch in DUAL_USE_CHAPTERS:
        return {
            "status": "REVIEW",
            "hs_code": norm,
            "chapter": ch,
            "reason": DUAL_USE_CHAPTERS[ch],
            "source_list": "EU dual-use chapter",
            "export_license_required": False,
        }

    return {"status": "CLEAR", "hs_code": norm, "chapter": ch,
            "export_license_required": False}


def extract_hs_codes(fields):
    """Pull hs_code + line items if present."""
    codes = []
    if isinstance(fields, dict):
        if fields.get("hs_code"):
            codes.append(fields["hs_code"])
        items = fields.get("line_items")
        if isinstance(items, list):
            for it in items:
                if isinstance(it, dict) and it.get("hs_code"):
                    codes.append(it["hs_code"])
    return codes


def check_document(fields):
    codes = extract_hs_codes(fields)
    if not codes:
        return {"overall": "REVIEW", "results": [],
                "reason": "no_hs_codes"}
    results = [check_dual_use(c) for c in codes]
    statuses = [r["status"] for r in results]
    if "FLAGGED" in statuses:
        overall = "FLAGGED"
    elif "REVIEW" in statuses:
        overall = "REVIEW"
    else:
        overall = "CLEAR"
    return {"overall": overall, "results": results}
