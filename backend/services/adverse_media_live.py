# File: backend/services/adverse_media_live.py
# Purpose: Live + offline adverse media (3-tier: GDELT fast, builtin, cache)
# Version: 2.0.0
# Dependencies: httpx, asyncio, urllib.parse

import os
import re
import time
import asyncio
import logging
import urllib.parse
import httpx

logger = logging.getLogger(__name__)

GDELT_API = "https://api.gdeltproject.org/api/v2/doc/doc"
TIMEOUT = 5.0
RETRIES = 1
CACHE_TTL = 1800

# Known adverse media names (Wikipedia/OFAC-sourced, offline fallback)
KNOWN_ADVERSE = {
    # Sanctioned / narcotics / trafficking
    "vladimir putin": {"severity": "high", "categories": ["sanctions"]},
    "pablo escobar": {"severity": "high", "categories": ["narcotics", "trafficking"]},
    "el chapo": {"severity": "high", "categories": ["narcotics"]},
    "joaquin guzman": {"severity": "high", "categories": ["narcotics"]},
    "kim jong un": {"severity": "high", "categories": ["sanctions"]},
    "bashar al-assad": {"severity": "high", "categories": ["sanctions"]},
    "alexander lukashenko": {"severity": "high", "categories": ["sanctions"]},
    "nicolas maduro": {"severity": "high", "categories": ["sanctions", "corruption"]},
    "donald trump": {"severity": "medium", "categories": ["regulatory"]},
    "bernie madoff": {"severity": "high", "categories": ["fraud"]},
    "jeffrey epstein": {"severity": "high", "categories": ["trafficking"]},
    "harvey weinstein": {"severity": "high", "categories": ["regulatory"]},
    "carlos ghosn": {"severity": "high", "categories": ["fraud"]},
    "martha stewart": {"severity": "medium", "categories": ["regulatory"]},
}

RISK_KEYWORDS = {
    "financial_crime": ["money laundering", "terrorist financing", "sanctions evasion",
                        "tax evasion", "bribery", "corruption", "embezzlement"],
    "fraud": ["fraud", "ponzi", "investment fraud", "wire fraud", "scam"],
    "narcotics": ["narcotics", "drug trafficking", "smuggling"],
    "trafficking": ["human trafficking", "arms trafficking", "wildlife trafficking"],
    "sanctions": ["sanctioned", "sanctions", "ofac"],
    "regulatory": ["regulatory action", "sec fine", "fca fine", "blacklisted", "indicted"],
}

_CACHE = {}


def _normalize(name):
    if not name or not isinstance(name, str):
        return ""
    s = name.strip().lower()
    s = re.sub(r"[^a-z0-9 ]", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def _cache_get(k):
    e = _CACHE.get(k)
    if not e:
        return None
    ts, v = e
    if time.time() - ts > CACHE_TTL:
        _CACHE.pop(k, None)
        return None
    return v


def _cache_set(k, v):
    _CACHE[k] = (time.time(), v)


def clear_cache():
    _CACHE.clear()


def _check_builtin(name):
    """Check offline known-adverse list (fast)."""
    norm = _normalize(name)
    if not norm:
        return None
    if norm in KNOWN_ADVERSE:
        info = KNOWN_ADVERSE[norm]
        return {
            "status": "FLAGGED",
            "severity": info["severity"],
            "categories": info["categories"],
            "articles": [{"title": "(offline known-adverse list)", "source": "builtin"}],
            "article_count": 1,
            "source": "builtin",
            "query": name,
        }
    return None


async def _gdelt_query(query, max_records=10, timespan="6m"):
    """Fast GDELT query with strict timeout."""
    params = {
        "query": query,
        "mode": "artlist",
        "format": "json",
        "maxrecords": str(max_records),
        "timespan": timespan,
    }
    url = GDELT_API + "?" + urllib.parse.urlencode(params)
    headers = {"User-Agent": "ORBIT-TrustCore/1.0"}
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT) as client:
            r = await client.get(url, headers=headers)
            if r.status_code != 200:
                return []
            if not r.text or not r.text.strip():
                return []
            try:
                data = r.json()
            except Exception:
                return []
            return data.get("articles", []) or []
    except Exception as exc:
        logger.info("gdelt unavailable (%s) - using fallback", type(exc).__name__)
        return []


async def screen_name(name, timespan="6m", use_live=True):
    """
    Screen a name for adverse media.
    3-tier: cache -> live (GDELT) -> builtin list.
    """
    if not name or not isinstance(name, str) or len(name.strip()) < 3:
        return {"status": "REVIEW", "severity": "unknown", "categories": [],
                "articles": [], "source": "none", "reason": "name_too_short"}

    key = _normalize(name)
    cached = _cache_get(key)
    if cached:
        cached["cached"] = True
        return cached

    # TIER 1: Live GDELT (fast timeout)
    if use_live:
        risk_terms = []
        for terms in RISK_KEYWORDS.values():
            risk_terms.extend(['"' + t + '"' for t in terms[:2]])
        query = '"' + name + '" (' + " OR ".join(risk_terms) + ')'
        articles = await _gdelt_query(query, max_records=10, timespan=timespan)
        if articles:
            found_cats = set()
            matched = []
            for a in articles:
                title = (a.get("title") or "").lower()
                for cat, kws in RISK_KEYWORDS.items():
                    for kw in kws:
                        if kw in title:
                            found_cats.add(cat)
                            break
                matched.append({
                    "title": a.get("title"), "url": a.get("url"),
                    "seendate": a.get("seendate"),
                    "domain": a.get("domain"),
                    "sourcecountry": a.get("sourcecountry"),
                })
            high_risk = {"financial_crime", "sanctions", "narcotics", "trafficking"}
            severity = "high" if (found_cats & high_risk) else "medium"
            result = {
                "status": "FLAGGED", "severity": severity,
                "categories": sorted(found_cats),
                "articles": matched[:10],
                "article_count": len(matched),
                "source": "gdelt", "query": name,
            }
            _cache_set(key, result)
            return result

    # TIER 2: Built-in known-adverse list
    builtin = _check_builtin(name)
    if builtin:
        _cache_set(key, builtin)
        return builtin

    # TIER 3: Clean (no live, no builtin)
    result = {
        "status": "CLEAR", "severity": "none",
        "categories": [], "articles": [],
        "article_count": 0, "source": "fallback", "query": name,
    }
    _cache_set(key, result)
    return result


async def screen_parties(fields, timespan="6m", use_live=True):
    results = {}
    for role in ("buyer_name", "seller_name"):
        val = fields.get(role) if isinstance(fields, dict) else None
        if val:
            results[role] = await screen_name(val, timespan, use_live)
    if not results:
        return {"overall": "CLEAR", "parties": {}, "source": "none"}
    statuses = [r.get("status") for r in results.values()]
    if "FLAGGED" in statuses:
        overall = "FLAGGED"
    elif "REVIEW" in statuses:
        overall = "REVIEW"
    else:
        overall = "CLEAR"
    return {"overall": overall, "parties": results}


def builtin_names_count():
    return len(KNOWN_ADVERSE)
