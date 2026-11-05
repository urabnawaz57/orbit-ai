# File: backend/services/sanctions_service.py
# Purpose: Sanctions screening (vett-sdk live + offline fallback)
# Version: 3.0.0
# Dependencies: vett-sdk, re, difflib, logging

import os
import re
import logging
import difflib

logger = logging.getLogger(__name__)

MATCH_THRESHOLD = float(os.getenv("SANCTIONS_MATCH_THRESHOLD", "0.85"))
LIVE_ENABLED = os.getenv("VETT_LIVE_ENABLED", "true").strip().lower() in ("1", "true", "yes", "on")

# Offline fallback — known sanctioned names
BUILTIN_SANCTIONS = [
    "Vladimir Putin", "Kim Jong Un", "Bashar al-Assad", "Alexander Lukashenko",
    "Nicolas Maduro", "Ali Khamenei", "Ebrahim Raisi",
    "Pyongyang Trading Co", "Tehran Industrial Group", "Crimea Shipping Ltd",
    "Havana Import Export", "Minsk Machinery", "Damascus Metals", "Kabul Trade House",
    "Ivan Petrov", "Pablo Escobar", "El Chapo", "Joaquin Guzman",
]

# vett-sdk availability
_VETT_AVAILABLE = False
try:
    from vett_sdk import VettClient, AsyncVettClient  # noqa
    _VETT_AVAILABLE = True
    logger.info("vett-sdk loaded — live sanctions screening enabled")
except ImportError:
    logger.warning("vett-sdk not installed — using offline fallback only")


def _normalize(name):
    if not name or not isinstance(name, str):
        return ""
    s = name.strip().lower()
    s = re.sub(r"[^a-z0-9 ]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def _similarity(a, b):
    return difflib.SequenceMatcher(None, a, b).ratio()


def _offline_screen(name, threshold=None):
    if threshold is None:
        threshold = MATCH_THRESHOLD
    norm = _normalize(name)
    if not norm:
        return {"status": "REVIEW", "score": 0.0, "matched": None,
                "source": "offline", "reason": "empty_name"}
    best_score = 0.0
    best_match = None
    for candidate in BUILTIN_SANCTIONS:
        c_norm = _normalize(candidate)
        if not c_norm:
            continue
        score = _similarity(norm, c_norm)
        if score > best_score:
            best_score = score
            best_match = candidate

    if best_score >= threshold:
        status = "MATCH"
    elif best_score >= threshold - 0.15:
        status = "REVIEW"
    else:
        status = "CLEAR"

    return {
        "status": status,
        "score": round(best_score, 4),
        "matched": best_match if status != "CLEAR" else None,
        "query": name,
        "threshold": threshold,
        "source": "offline",
    }


def _vett_result_to_dict(result, name, threshold):
    try:
        is_match = bool(result.is_match)
        matches = getattr(result, "matches", []) or []
        dbs_checked = getattr(result, "databases_checked", 0)
    except Exception as exc:
        logger.warning("vett result parse failed: %s", exc)
        return None

    if not matches:
        return {"status": "CLEAR", "score": 0.0, "matched": None,
                "source": "vett", "query": name,
                "databases_checked": dbs_checked}

    best = None
    best_score = 0.0
    for m in matches:
        try:
            s = float(getattr(m, "score", 0.0))
        except (TypeError, ValueError):
            s = 0.0
        if s > best_score:
            best_score = s
            best = m

    if best is None:
        return {"status": "CLEAR", "score": 0.0, "matched": None,
                "source": "vett", "query": name}

    try:
        matched_name = getattr(best, "matched_name", None)
        database = getattr(best, "database", None)
        entity_type = getattr(best, "entity_type", None)
    except Exception:
        matched_name = database = entity_type = None

    if best_score >= threshold:
        status = "MATCH"
    elif best_score >= threshold - 0.15:
        status = "REVIEW"
    else:
        status = "CLEAR"

    return {
        "status": status,
        "score": round(best_score, 4),
        "matched": matched_name,
        "database": database,
        "entity_type": entity_type,
        "match_count": len(matches),
        "databases_checked": dbs_checked,
        "query": name,
        "threshold": threshold,
        "source": "vett",
    }


async def _vett_screen_async(name, threshold=None):
    if not _VETT_AVAILABLE:
        return None
    if threshold is None:
        threshold = MATCH_THRESHOLD
    try:
        async with AsyncVettClient() as client:
            result = await client.screen(name)
        return _vett_result_to_dict(result, name, threshold)
    except Exception as exc:
        logger.info("vett async failed (%s) — falling back", type(exc).__name__)
        return None


def _vett_screen_sync(name, threshold=None):
    if not _VETT_AVAILABLE:
        return None
    if threshold is None:
        threshold = MATCH_THRESHOLD
    try:
        client = VettClient()
        result = client.screen(name)
        return _vett_result_to_dict(result, name, threshold)
    except Exception as exc:
        logger.info("vett sync failed (%s) — falling back", type(exc).__name__)
        return None


async def screen_name_async(name, threshold=None):
    if not name or not isinstance(name, str) or len(name.strip()) < 2:
        return {"status": "REVIEW", "score": 0.0, "matched": None,
                "source": "none", "reason": "name_too_short"}
    if LIVE_ENABLED:
        live = await _vett_screen_async(name, threshold)
        if live is not None:
            return live
    return _offline_screen(name, threshold)


def screen_name(name, threshold=None, external_list=None):
    if external_list:
        return _offline_screen(name, threshold)
    if not name or not isinstance(name, str) or len(name.strip()) < 2:
        return {"status": "REVIEW", "score": 0.0, "matched": None,
                "source": "none", "reason": "name_too_short"}
    if LIVE_ENABLED:
        live = _vett_screen_sync(name, threshold)
        if live is not None:
            return live
    return _offline_screen(name, threshold)


async def screen_parties_async(fields, threshold=None):
    parties = {}
    for role in ("buyer_name", "seller_name", "consignee_name", "notify_party_name"):
        val = fields.get(role) if isinstance(fields, dict) else None
        if val:
            parties[role] = await screen_name_async(val, threshold)
    statuses = [p.get("status") for p in parties.values()]
    if "MATCH" in statuses:
        overall = "MATCH"
    elif "REVIEW" in statuses:
        overall = "REVIEW"
    else:
        overall = "CLEAR"
    return {"overall": overall, "parties": parties}


def screen_parties(fields, threshold=None):
    parties = {}
    for role in ("buyer_name", "seller_name", "consignee_name", "notify_party_name"):
        val = fields.get(role) if isinstance(fields, dict) else None
        if val:
            parties[role] = screen_name(val, threshold)
    statuses = [p.get("status") for p in parties.values()]
    if "MATCH" in statuses:
        overall = "MATCH"
    elif "REVIEW" in statuses:
        overall = "REVIEW"
    else:
        overall = "CLEAR"
    return {"overall": overall, "parties": parties}


def vett_available():
    return _VETT_AVAILABLE