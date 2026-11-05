# File: backend/services/pep_service.py
# Purpose: Politically Exposed Persons screening (FATF R.12 aligned)
# Version: 1.0.0
# Dependencies: re, difflib, logging

import re
import logging
import difflib

logger = logging.getLogger(__name__)

PEP_MATCH_THRESHOLD = 0.85
PEP_REVIEW_THRESHOLD = 0.70

# PEP categories per FATF Recommendation 12
PEP_CATEGORIES = {
    "head_of_state": "Head of State / Government",
    "senior_politician": "Senior politician",
    "senior_government": "Senior government official",
    "senior_judicial": "Senior judicial official",
    "senior_military": "Senior military officer",
    "soe_executive": "State-owned enterprise executive",
    "senior_party": "Senior political party official",
    "intl_org": "Senior international organization official",
}

# Titles that signal PEP (heuristic)
PEP_TITLES = (
    "president", "prime minister", "minister", "chancellor",
    "senator", "governor", "mayor", "ambassador", "consul",
    "general", "admiral", "marshal", "commander",
    "secretary of state", "secretary-general", "attorney general",
    "justice", "chief justice", "speaker", "mp",
)

# Local fallback PEP list (production: vett-sdk or Dow Jones)
BUILTIN_PEP = [
    "Ali Khan Minister", "Wang Lei Governor",
    "Ahmed Al-Rashid Ambassador", "Maria Silva Senator",
    "John Smith Deputy Minister",
]


def _normalize(name):
    if not name or not isinstance(name, str):
        return ""
    s = name.strip().lower()
    s = re.sub(r"[^a-z0-9 ]+", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def _similarity(a, b):
    return difflib.SequenceMatcher(None, a, b).ratio()


def detect_title_heuristic(name):
    """Return matched PEP title if any (in name)."""
    if not name:
        return None
    norm = name.lower()
    for title in PEP_TITLES:
        if title in norm:
            return title
    return None


def screen_pep(name, external_list=None):
    norm = _normalize(name)
    if not norm:
        return {"status": "REVIEW", "score": 0.0,
                "reason": "empty_name", "category": None}

    title = detect_title_heuristic(name)

    pool = list(external_list) if external_list else BUILTIN_PEP
    best_score = 0.0
    best_match = None
    for cand in pool:
        c = _normalize(cand)
        if not c:
            continue
        s = _similarity(norm, c)
        if s > best_score:
            best_score = s
            best_match = cand

    if best_score >= PEP_MATCH_THRESHOLD:
        status = "MATCH"
        category = "senior_politician"
    elif best_score >= PEP_REVIEW_THRESHOLD or title:
        status = "REVIEW"
        category = "title_heuristic" if title else "near_match"
    else:
        status = "CLEAR"
        category = None

    return {
        "status": status,
        "score": round(best_score, 4),
        "matched": best_match if status != "CLEAR" else None,
        "title_detected": title,
        "category": category,
        "query": name,
    }


def screen_parties(fields):
    results = {}
    for role in ("buyer_name", "seller_name", "consignee_name"):
        val = fields.get(role) if isinstance(fields, dict) else None
        if val:
            results[role] = screen_pep(val)

    statuses = [r["status"] for r in results.values()]
    if "MATCH" in statuses:
        overall = "MATCH"
    elif "REVIEW" in statuses:
        overall = "REVIEW"
    else:
        overall = "CLEAR"
    return {"overall": overall, "parties": results}
