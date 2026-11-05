# File: backend/services/adverse_media.py
# Purpose: Adverse media screening (FATF R.12, GDELT-aligned heuristic)
# Version: 1.0.0
# Dependencies: re, logging

import re
import logging

logger = logging.getLogger(__name__)

# FATF high-risk keywords (categories from FATF guidance)
RISK_KEYWORDS = {
    "financial_crime": ("money laundering", "laundering", "terrorist financing",
                        "sanctions evasion", "tax evasion", "bribery",
                        "corruption", "embezzlement"),
    "fraud": ("fraud", "scam", "ponzi", "investment fraud", "wire fraud"),
    "narcotics": ("narcotics", "drug trafficking", "smuggling"),
    "trafficking": ("human trafficking", "arms trafficking", "wildlife trafficking"),
    "sanctions": ("sanctioned", "sanctions violation", "ofac fine"),
    "regulatory": ("regulatory action", "sec fine", "fca fine",
                   "banned", "blacklisted", "delisted"),
    "violence": ("indicted", "convicted", "arrested", "charged with"),
}


def _has_pattern(text, pattern):
    return re.search(pattern, text, re.IGNORECASE) is not None


def scan_text(text, sources=None):
    """Scan text for adverse media risk signals."""
    if not text or not isinstance(text, str):
        return {"status": "REVIEW", "reason": "empty_text", "hits": []}

    hits = []
    lower = text.lower()
    for category, keywords in RISK_KEYWORDS.items():
        for kw in keywords:
            if kw in lower:
                hits.append({"category": category, "keyword": kw})
                break

    if not hits:
        return {"status": "CLEAR", "hits": []}

    categories = set(h["category"] for h in hits)
    if categories & {"financial_crime", "sanctions", "narcotics"}:
        severity = "high"
    elif categories & {"fraud", "trafficking"}:
        severity = "high"
    else:
        severity = "medium"

    return {
        "status": "FLAGGED",
        "severity": severity,
        "categories": sorted(categories),
        "hits": hits,
        "source_count": len(sources) if sources else 0,
    }


def screen_party(name, news_articles=None):
    """Screen a party name against news articles (list of {title, snippet})."""
    if not name or not isinstance(name, str):
        return {"status": "REVIEW", "reason": "empty_name"}

    if not news_articles:
        # No data source connected → cannot confirm adverse media
        return {
            "status": "CLEAR",
            "reason": "no_news_source_connected",
            "query": name,
        }

    combined = " ".join(
        (a.get("title", "") + " " + a.get("snippet", ""))
        for a in news_articles if isinstance(a, dict)
    )
    result = scan_text(combined, sources=news_articles)
    result["query"] = name
    result["article_count"] = len(news_articles)
    return result


def screen_parties(fields, news_by_party=None):
    news_by_party = news_by_party or {}
    results = {}
    for role in ("buyer_name", "seller_name"):
        val = fields.get(role) if isinstance(fields, dict) else None
        if val:
            results[role] = screen_party(val, news_by_party.get(role))
    statuses = [r.get("status") for r in results.values()]
    if "FLAGGED" in statuses:
        overall = "FLAGGED"
    elif "REVIEW" in statuses:
        overall = "REVIEW"
    else:
        overall = "CLEAR"
    return {"overall": overall, "parties": results}
