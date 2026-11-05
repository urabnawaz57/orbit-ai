# File: backend/services/hs_6digit_expander.py
# Purpose: Algorithmic 6-digit expansion of WCO HS 4-digit headings using chapter rules
# Version: 1.0.1
# Dependencies: logging, re, typing, backend.services.hs_code_5000plus

import re
import logging
from typing import Dict, List, Optional, Any

logger = logging.getLogger(__name__)

CHAPTER_PATTERNS: Dict[str, List[str]] = {
    "84": ["10","20","30","40","50","60","70","80","90"],
    "85": ["10","20","30","40","50","60","70","80","90"],
    "87": ["10","21","22","23","24","29","31","32","39","41","50","60","90"],
    "88": ["10","20","30","40","90"],
    "90": ["10","20","30","40","50","80","90"],
    "93": ["10","20","30","40","50","60","90"],
    "30": ["10","20","30","40","50","60","90"],
    "29": ["10","20","30","40","50","60","70","80","90"],
    "10": ["10","20","30","40","50","60","90"],
    "52": ["10","20","30","40","50","60","90"],
}

def _get_master():
    from backend.services.hs_code_5000plus import get_all_headings
    return get_all_headings()

def generate_6digit(hs_4: str) -> List[Dict[str, str]]:
    """Generate plausible 6-digit subheadings for a 4-digit heading using chapter patterns."""
    try:
        if not hs_4 or not str(hs_4).isdigit() or len(str(hs_4)) < 4:
            return []
        h4 = str(hs_4)[:4]
        ch = h4[:2]
        patterns = CHAPTER_PATTERNS.get(ch, ["10","20","30","40","50","60","70","80","90"])
        all_h = _get_master()
        base_desc = all_h.get(h4, all_h.get(h4[:2], ""))
        out = []
        for suffix in patterns:
            code = h4 + suffix
            desc = f"{base_desc} - subheading {suffix}" if base_desc else f"HS subheading {code}"
            out.append({"code": code, "description": desc, "parent": h4})
        return out
    except Exception as e:
        logger.error("generate_6digit failed: %s", e, exc_info=True)
        return []

def stats() -> Dict[str, Any]:
    try:
        return {"chapter_patterns": len(CHAPTER_PATTERNS), "status": "ok"}
    except Exception as e:
        logger.error("stats failed: %s", e)
        return {"status": "error", "reason": str(e)}