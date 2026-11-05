# File: backend/services/hs_code_expander.py
# Purpose: Expand 4-digit WCO headings to 6-digit subheadings algorithmically + keyword search
# Version: 1.0.0
# Dependencies: logging, typing, backend.services.hs_code_5000plus

import re
import logging
from typing import Dict, List, Optional, Any

logger = logging.getLogger(__name__)

def _get_master():
    from backend.services.hs_code_5000plus import get_all_headings
    return get_all_headings()

def expand_to_6digit(hs_4: str) -> List[Dict[str, str]]:
    """Return all known 6-digit codes under a 4-digit heading."""
    try:
        if not hs_4 or not str(hs_4).isdigit() or len(str(hs_4)) < 4:
            return []
        all_h = _get_master()
        prefix = str(hs_4)[:4]
        return [{"code": c, "description": d} for c, d in all_h.items() if c.startswith(prefix) and len(c) >= 6]
    except Exception as e:
        logger.error("expand_to_6digit failed: %s", e, exc_info=True)
        return []

def search_fuzzy(keyword: str, limit: int = 30, min_score: float = 0.5) -> List[Dict[str, Any]]:
    """Fuzzy search HS descriptions - algorithmic, no hardcoded keywords."""
    try:
        if not keyword or not isinstance(keyword, str): return []
        from backend.services.sanctions_fuzzy_matcher import similarity
        all_h = _get_master()
        results = []
        for code, desc in all_h.items():
            sim = similarity(keyword, desc)
            if sim["combined"] >= min_score:
                results.append({"code": code, "description": desc, "score": sim["combined"]})
        results.sort(key=lambda x: x["score"], reverse=True)
        return results[:limit]
    except Exception as e:
        logger.error("search_fuzzy failed: %s", e, exc_info=True)
        return []

def suggest_for_amount_unit(description: str, unit: Optional[str] = None) -> List[Dict[str, Any]]:
    """Suggest likely HS codes given goods description + optional unit."""
    try:
        if not description: return []
        keywords = [w for w in re.sub(r"[^\w\s]", " ", description.lower()).split() if len(w) > 3]
        if not keywords: return []
        all_h = _get_master()
        scored = []
        for code, desc in all_h.items():
            d = desc.lower()
            hits = sum(1 for k in keywords if k in d)
            if hits:
                scored.append({"code": code, "description": desc, "hits": hits})
        scored.sort(key=lambda x: x["hits"], reverse=True)
        return scored[:20]
    except Exception as e:
        logger.error("suggest_for_amount_unit failed: %s", e, exc_info=True)
        return []

def stats() -> Dict[str, Any]:
    try:
        all_h = _get_master()
        by_len = {}
        for c in all_h:
            by_len[len(c)] = by_len.get(len(c), 0) + 1
        return {"total": len(all_h), "by_code_length": by_len}
    except Exception as e:
        logger.error("stats failed: %s", e)
        return {"total": 0}