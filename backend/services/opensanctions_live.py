# File: backend/services/opensanctions_live.py
# Purpose: OpenSanctions live API client (async, cache, retry)
# Version: 1.0.0
# Dependencies: httpx, asyncio, time

import os
import time
import asyncio
import logging
import httpx

logger = logging.getLogger(__name__)

API_BASE = "https://api.opensanctions.org"
API_KEY = os.getenv("OPENSANCTIONS_API_KEY", "").strip()
TIMEOUT = float(os.getenv("OPENSANCTIONS_TIMEOUT_SECONDS", "10"))
RETRIES = int(os.getenv("OPENSANCTIONS_MAX_RETRIES", "3"))
BACKOFF = float(os.getenv("OPENSANCTIONS_BACKOFF_BASE", "1.5"))
THRESHOLD = float(os.getenv("SANCTIONS_MATCH_THRESHOLD", "0.85"))
CACHE_TTL = 3600
_CACHE = {}


def clear_cache():
    _CACHE.clear()


def _cache_get(name):
    key = (name or "").strip().lower()
    e = _CACHE.get(key)
    if not e:
        return None
    ts, val = e
    if time.time() - ts > CACHE_TTL:
        _CACHE.pop(key, None)
        return None
    return val


def _cache_set(name, val):
    _CACHE[(name or "").strip().lower()] = (time.time(), val)


def _headers():
    h = {"Accept": "application/json", "User-Agent": "ORBIT-TrustCore/1.0"}
    if API_KEY:
        h["Authorization"] = "ApiKey " + API_KEY
    return h


async def _fetch_search(query):
    url = API_BASE + "/search/default"
    params = {"q": query, "limit": 5}
    async with httpx.AsyncClient(timeout=TIMEOUT) as client:
        for attempt in range(RETRIES):
            try:
                r = await client.get(url, params=params, headers=_headers())
                r.raise_for_status()
                return r.json()
            except Exception as exc:
                if attempt == RETRIES - 1:
                    logger.warning("opensanctions fetch failed: %s", exc)
                    return None
                await asyncio.sleep(BACKOFF ** attempt)
    return None


def _best_hit(data):
    if not isinstance(data, dict):
        return None, 0.0
    hits = data.get("results") or data.get("hits") or []
    best, best_s = None, 0.0
    for h in hits:
        if not isinstance(h, dict):
            continue
        s = float(h.get("score") or 0.0)
        if s > best_s:
            best_s, best = s, h
    return best, best_s


async def screen_name_live(name, threshold=None):
    if not name or not isinstance(name, str):
        return {"status": "REVIEW", "score": 0.0, "source": "live",
                "reason": "empty_name"}
    threshold = threshold if threshold is not None else THRESHOLD
    cached = _cache_get(name)
    if cached is not None:
        cached["cached"] = True
        return cached

    data = await _fetch_search(name)
    if data is None:
        res = {"status": "REVIEW", "score": 0.0, "matched": None,
               "source": "live", "reason": "api_unreachable", "query": name}
        _cache_set(name, res)
        return res

    best, score = _best_hit(data)
    if best is None or score < 0.5:
        res = {"status": "CLEAR", "score": round(score, 4), "matched": None,
               "source": "live", "query": name}
    elif score >= threshold:
        res = {"status": "MATCH", "score": round(score, 4),
               "matched": best.get("caption") or best.get("name"),
               "entity_id": best.get("id"),
               "datasets": best.get("datasets") or [],
               "source": "live", "query": name}
    else:
        res = {"status": "REVIEW", "score": round(score, 4),
               "matched": best.get("caption") or best.get("name"),
               "entity_id": best.get("id"),
               "source": "live", "query": name}
    _cache_set(name, res)
    return res
