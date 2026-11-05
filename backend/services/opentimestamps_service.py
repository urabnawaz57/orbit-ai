# File: backend/services/opentimestamps_service.py
# Purpose: Blockchain timestamp anchoring via OpenTimestamps (Calendar API)
# Version: 1.0.0
# Dependencies: hashlib, httpx, asyncio, logging, datetime

import os
import time
import asyncio
import hashlib
import logging
import httpx
from datetime import datetime, timezone

logger = logging.getLogger(__name__)

CALENDAR_URLS = [
    "https://a.pool.opentimestamps.org",
    "https://b.pool.opentimestamps.org",
    "https://alice.btc.calendar.opentimestamps.org",
]
TIMEOUT = float(os.getenv("OTS_TIMEOUT_SECONDS", "10"))
RETRIES = int(os.getenv("OTS_MAX_RETRIES", "3"))
BACKOFF = float(os.getenv("OTS_BACKOFF_BASE", "1.5"))

_CACHE = {}
_CACHE_TTL = 3600


def _utc_iso():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def hash_document(document_bytes):
    if not document_bytes:
        raise ValueError("empty_document")
    return hashlib.sha256(document_bytes).hexdigest()


def _cache_get(digest):
    e = _CACHE.get(digest)
    if not e:
        return None
    ts, val = e
    if time.time() - ts > _CACHE_TTL:
        _CACHE.pop(digest, None)
        return None
    return val


def _cache_set(digest, val):
    _CACHE[digest] = (time.time(), val)


def clear_cache():
    _CACHE.clear()


async def _submit_digest(digest, calendar_url):
    """POST raw 32-byte digest to a calendar server."""
    url = calendar_url + "/digest"
    payload = bytes.fromhex(digest)
    headers = {
        "Content-Type": "application/x-www-form-urlencoded",
        "Accept": "application/vnd.opentimestamps.v1",
        "User-Agent": "ORBIT-TrustCore/1.0",
    }
    async with httpx.AsyncClient(timeout=TIMEOUT) as client:
        for attempt in range(RETRIES):
            try:
                r = await client.post(url, content=payload, headers=headers)
                if r.status_code in (200, 201, 202):
                    return {
                        "ok": True,
                        "calendar": calendar_url,
                        "receipt_bytes": len(r.content),
                        "receipt_b64_prefix": __import__("base64").b64encode(
                            r.content[:32]).decode(),
                    }
                if attempt == RETRIES - 1:
                    return {"ok": False, "calendar": calendar_url,
                            "status": r.status_code}
            except Exception as exc:
                if attempt == RETRIES - 1:
                    logger.warning("ots submit failed at %s: %s", calendar_url, exc)
                    return {"ok": False, "calendar": calendar_url,
                            "error": str(exc)}
                await asyncio.sleep(BACKOFF ** attempt)
    return {"ok": False, "calendar": calendar_url, "error": "all_retries"}


async def anchor_hash(digest, submit=True):
    """
    Anchor a SHA-256 digest on the OpenTimestamps calendars.
    Returns { ok, digest, submitted_at, receipts: [...], tx_ready: bool }.
    """
    if not digest or len(digest) != 64:
        raise ValueError("invalid_digest")
    try:
        bytes.fromhex(digest)
    except ValueError:
        raise ValueError("non_hex_digest")

    cached = _cache_get(digest)
    if cached is not None:
        cached["cached"] = True
        return cached

    result = {
        "ok": False,
        "digest": digest,
        "submitted_at": _utc_iso(),
        "receipts": [],
        "tx_ready": False,
        "service": "opentimestamps",
        "note": "Blockchain confirmation typically takes minutes to hours.",
    }

    if not submit:
        result["ok"] = True
        result["note"] = "Dry-run: no calendar submission"
        _cache_set(digest, result)
        return result

    tasks = [_submit_digest(digest, url) for url in CALENDAR_URLS]
    receipts = await asyncio.gather(*tasks, return_exceptions=True)
    ok_any = False
    for r in receipts:
        if isinstance(r, dict):
            result["receipts"].append(r)
            if r.get("ok"):
                ok_any = True
        else:
            result["receipts"].append({"ok": False, "error": str(r)})

    result["ok"] = ok_any
    result["tx_ready"] = ok_any
    if not ok_any:
        result["note"] = "All calendar servers unreachable"
    _cache_set(digest, result)
    return result


def build_anchor_payload(result):
    """Compact payload for audit chain."""
    return {
        "digest": result.get("digest"),
        "submitted_at": result.get("submitted_at"),
        "ok": result.get("ok", False),
        "tx_ready": result.get("tx_ready", False),
        "receipt_count": len(result.get("receipts", [])),
        "calendar_success": sum(
            1 for r in result.get("receipts", []) if r.get("ok")
        ),
    }
