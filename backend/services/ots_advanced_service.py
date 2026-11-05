# File: backend/services/ots_advanced_service.py
# Purpose: OpenTimestamps — persist .ots, upgrade, verify Bitcoin block
# Version: 1.0.0
# Dependencies: opentimestamps, httpx, asyncio, hashlib, base64
# Reference: https://opentimestamps.org/

import os
import io
import json
import base64
import hashlib
import asyncio
import logging
import httpx
from datetime import datetime, timezone

logger = logging.getLogger(__name__)

CALENDAR_URLS = [
    "https://a.pool.opentimestamps.org",
    "https://b.pool.opentimestamps.org",
    "https://alice.btc.calendar.opentimestamps.org",
    "https://btc.calendar.catallaxy.com",
]
TIMEOUT = float(os.getenv("OTS_TIMEOUT_SECONDS", "15"))
RETRIES = int(os.getenv("OTS_MAX_RETRIES", "3"))
BACKOFF = float(os.getenv("OTS_BACKOFF_BASE", "1.5"))


def _utc_iso():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def hash_document(document_bytes):
    if not document_bytes:
        raise ValueError("empty_document")
    return hashlib.sha256(document_bytes).hexdigest()


def _ots_available():
    try:
        import opentimestamps  # noqa: F401
        return True
    except ImportError:
        return False


async def _submit_to_calendar(digest_hex, calendar_url):
    payload = bytes.fromhex(digest_hex)
    headers = {
        "Content-Type": "application/x-www-form-urlencoded",
        "Accept": "application/vnd.opentimestamps.v1",
        "User-Agent": "ORBIT-TrustCore/1.0",
    }
    async with httpx.AsyncClient(timeout=TIMEOUT) as client:
        for attempt in range(RETRIES):
            try:
                r = await client.post(calendar_url + "/digest",
                                      content=payload, headers=headers)
                if r.status_code in (200, 201, 202):
                    return {"ok": True, "calendar": calendar_url,
                            "receipt_bytes": r.content,
                            "submitted_at": _utc_iso()}
                if attempt == RETRIES - 1:
                    return {"ok": False, "calendar": calendar_url,
                            "error": "http_" + str(r.status_code)}
            except Exception as exc:
                if attempt == RETRIES - 1:
                    return {"ok": False, "calendar": calendar_url,
                            "error": str(exc)[:200]}
                await asyncio.sleep(BACKOFF ** attempt)
    return {"ok": False, "calendar": calendar_url, "error": "all_retries"}


async def submit_digest(digest_hex, calendars=None):
    if not digest_hex or len(digest_hex) != 64:
        raise ValueError("invalid_digest")
    try:
        bytes.fromhex(digest_hex)
    except ValueError:
        raise ValueError("non_hex_digest")

    targets = calendars or CALENDAR_URLS
    tasks = [_submit_to_calendar(digest_hex, url) for url in targets]
    results = await asyncio.gather(*tasks, return_exceptions=True)

    receipts = []
    any_ok = False
    for r in results:
        if isinstance(r, dict):
            if r.get("ok"):
                any_ok = True
                receipts.append({
                    "calendar": r["calendar"],
                    "receipt_b64": base64.b64encode(r["receipt_bytes"]).decode(),
                    "receipt_size": len(r["receipt_bytes"]),
                    "submitted_at": r["submitted_at"],
                })
            else:
                receipts.append({"calendar": r.get("calendar"),
                                 "ok": False, "error": r.get("error")})
        else:
            receipts.append({"ok": False, "error": str(r)[:200]})

    return {
        "ok": any_ok,
        "digest": digest_hex,
        "submitted_at": _utc_iso(),
        "receipts": receipts,
        "receipt_count": sum(1 for r in receipts if r.get("receipt_b64")),
    }


def build_ots_file(digest_hex, receipt_b64):
    if not digest_hex or len(digest_hex) != 64:
        raise ValueError("invalid_digest")
    try:
        receipt_bytes = base64.b64decode(receipt_b64, validate=True)
        if not receipt_bytes:
            raise ValueError("empty_receipt")
    except Exception:
        raise ValueError("invalid_receipt_b64")

    if _ots_available():
        try:
            from opentimestamps.core.timestamp import Timestamp
            from opentimestamps.core.serialize import BytesDeserializationContext
            digest = bytes.fromhex(digest_hex)
            ctx = BytesDeserializationContext(io.BytesIO(receipt_bytes))
            ts = Timestamp.deserialize(ctx, digest)
            buf = io.BytesIO()
            ts.serialize(buf)
            return {"ok": True, "format": "ots_binary",
                    "bytes": buf.getvalue(), "size": len(buf.getvalue())}
        except Exception as exc:
            logger.warning("ots_binary_failed: %s", exc)

    envelope = {
        "_format": "orbit-ots-json-v1",
        "_note": "JSON envelope — install opentimestamps for binary .ots",
        "digest": digest_hex,
        "receipt_b64": receipt_b64,
        "created_at": _utc_iso(),
    }
    b = json.dumps(envelope, sort_keys=True).encode("utf-8")
    return {"ok": True, "format": "json_envelope", "bytes": b, "size": len(b)}


async def upgrade_ots(digest_hex, receipt_b64):
    if not digest_hex or len(digest_hex) != 64:
        raise ValueError("invalid_digest")
    try:
        decoded = base64.b64decode(receipt_b64, validate=True)
        if not decoded:
            raise ValueError("empty_receipt")
    except Exception:
        raise ValueError("invalid_receipt_b64")

    if _ots_available():
        try:
            from opentimestamps.core.timestamp import Timestamp
            from opentimestamps.core.serialize import BytesDeserializationContext
            from opentimestamps.core.timestamp import BitcoinBlockHeaderAttestation
            from opentimestamps.calendar import RemoteCalendar
            digest = bytes.fromhex(digest_hex)
            ctx = BytesDeserializationContext(io.BytesIO(base64.b64decode(receipt_b64)))
            ts = Timestamp.deserialize(ctx, digest)
            for url in CALENDAR_URLS:
                try:
                    cal = RemoteCalendar(url)
                    await asyncio.to_thread(cal.upgrade_timestamp, ts)
                    for att in ts.all_attestations():
                        if isinstance(att, BitcoinBlockHeaderAttestation):
                            return {
                                "ok": True, "pending": False,
                                "bitcoin_block": att.height,
                                "attestation": "bitcoin",
                                "upgraded_receipt_b64": receipt_b64,
                                "upgraded_at": _utc_iso(),
                            }
                    return {"ok": True, "pending": True,
                            "bitcoin_block": None,
                            "attestation": "calendar_only",
                            "upgraded_receipt_b64": receipt_b64,
                            "upgraded_at": _utc_iso()}
                except Exception as exc:
                    logger.warning("upgrade_%s_failed: %s", url, exc)
                    continue
        except Exception as exc:
            logger.warning("upgrade_parse_failed: %s", exc)

    return {"ok": True, "pending": True, "bitcoin_block": None,
            "attestation": "pending_upgrade",
            "upgraded_receipt_b64": receipt_b64,
            "upgraded_at": _utc_iso(),
            "note": "Full upgrade requires binary .ots + network."}


async def fetch_bitcoin_block_info(block_height):
    if not block_height or int(block_height) <= 0:
        raise ValueError("invalid_block_height")
    url = "https://blockchain.info/rawblock/" + str(int(block_height)) + "?format=json"
    async with httpx.AsyncClient(timeout=TIMEOUT) as client:
        for attempt in range(RETRIES):
            try:
                r = await client.get(url,
                                     headers={"User-Agent": "ORBIT-TrustCore/1.0"})
                if r.status_code == 200:
                    data = r.json()
                    return {"ok": True, "height": data.get("height"),
                            "hash": data.get("hash"), "time": data.get("time"),
                            "merkle_root": data.get("mrkl_root"),
                            "num_txs": data.get("n_tx")}
                if attempt == RETRIES - 1:
                    return {"ok": False, "error": "http_" + str(r.status_code)}
            except Exception as exc:
                if attempt == RETRIES - 1:
                    return {"ok": False, "error": str(exc)[:200]}
                await asyncio.sleep(BACKOFF ** attempt)
    return {"ok": False, "error": "all_retries"}


def verify_bitcoin_anchor(digest_hex, ots_file_bytes):
    if not digest_hex or len(digest_hex) != 64:
        raise ValueError("invalid_digest")
    if not ots_file_bytes:
        raise ValueError("empty_ots_file")

    if not _ots_available():
        return {"ok": False,
                "reason": "opentimestamps_library_not_installed",
                "has_bitcoin_attestation": False}

    try:
        from opentimestamps.core.timestamp import Timestamp, BitcoinBlockHeaderAttestation
        from opentimestamps.core.serialize import BytesDeserializationContext
        digest = bytes.fromhex(digest_hex)
        ctx = BytesDeserializationContext(io.BytesIO(ots_file_bytes))
        ts = Timestamp.deserialize(ctx, digest)

        attestations = []
        has_btc = False
        block_height = None
        for att in ts.all_attestations():
            name = att.__class__.__name__
            entry = {"type": name}
            if isinstance(att, BitcoinBlockHeaderAttestation):
                has_btc = True
                block_height = att.height
                entry["height"] = att.height
            attestations.append(entry)
        return {"ok": has_btc, "has_bitcoin_attestation": has_btc,
                "block_height": block_height, "attestations": attestations}
    except Exception as exc:
        return {"ok": False, "reason": str(exc)[:200],
                "has_bitcoin_attestation": False}


def build_audit_payload(submit_result, upgrade_result=None):
    p = {
        "digest": submit_result.get("digest"),
        "submitted_at": submit_result.get("submitted_at"),
        "calendar_count": submit_result.get("receipt_count", 0),
        "ok": submit_result.get("ok", False),
    }
    if upgrade_result:
        p["bitcoin_block"] = upgrade_result.get("bitcoin_block")
        p["attestation"] = upgrade_result.get("attestation")
        p["pending"] = upgrade_result.get("pending")
    return p


def persist_anchor(digest, ots_format, ots_file_bytes, receipt_b64=None,
                   calendar_url=None, bitcoin_block=None,
                   transaction_id=None, user_id=None, client=None):
    if client is None:
        try:
            from backend.db.supabase_client import get_supabase as get_supabase_client
            client = get_supabase_client()
        except Exception as exc:
            logger.warning("supabase unavailable: %s", exc)
            return {"ok": False, "error": "supabase_not_configured"}
    if client is None:
        return {"ok": False, "error": "supabase_not_configured"}

    row = {
        "user_id": user_id,
        "transaction_id": transaction_id,
        "digest": digest,
        "ots_file_base64": base64.b64encode(ots_file_bytes).decode(),
        "ots_format": ots_format,
        "receipt_b64": receipt_b64,
        "calendar_url": calendar_url,
        "bitcoin_block": bitcoin_block,
        "status": "bitcoin_anchored" if bitcoin_block else "pending",
    }
    try:
        res = client.table("ots_anchors").insert(row).execute()
    except Exception as exc:
        logger.exception("persist_anchor failed")
        return {"ok": False, "error": "insert_failed", "message": str(exc)}
    data = getattr(res, "data", None)
    row_id = None
    if isinstance(data, list) and data:
        row_id = data[0].get("id")
    return {"ok": True, "row_id": row_id, "row": row}
