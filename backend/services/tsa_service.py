# File: backend/services/tsa_service.py
# Purpose: RFC 3161 Time-Stamp Protocol — for eIDAS QES timestamping
# Version: 1.0.0
# Dependencies: httpx, asyncio, hashlib, base64
# Reference: RFC 3161 (Internet X.509 PKI Time-Stamp Protocol)

import os
import time
import base64
import hashlib
import asyncio
import logging
import httpx
from datetime import datetime, timezone

logger = logging.getLogger(__name__)

TSA_SERVERS = [
    "https://freetsa.org/tsr",
    "http://timestamp.digicert.com",
    "http://timestamp.sectigo.com",
    "http://timestamp.globalsign.com/tsa/r6advanced1",
]

TSA_TIMEOUT = float(os.getenv("TSA_TIMEOUT_SECONDS", "15"))
TSA_MAX_RETRIES = int(os.getenv("TSA_MAX_RETRIES", "3"))
TSA_BACKOFF = float(os.getenv("TSA_BACKOFF_BASE", "1.5"))
MOCK_TSA_ENABLED = os.getenv("TSA_MOCK_ENABLED", "true").strip().lower() in ("1", "true", "yes", "on")


def _utc_iso():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def build_timestamp_request_der(digest_hex, nonce=None):
    """Build minimal RFC 3161 TimeStampReq (DER)."""
    n = nonce or int(time.time() * 1000)
    try:
        from asn1crypto import tsp, algos, core
        digest = bytes.fromhex(digest_hex)
        req = tsp.TimeStampReq({
            "version": "v1",
            "message_imprint": tsp.MessageImprint({
                "hash_algorithm": algos.DigestAlgorithm({"algorithm": "sha256"}),
                "hashed_message": digest,
            }),
            "nonce": core.Integer(n),
            "cert_req": True,
        })
        return {"ok": True, "format": "der", "bytes": req.dump(), "nonce": n}
    except ImportError:
        return {
            "ok": True, "format": "json_mock",
            "payload": {"hash_algorithm": "sha256", "digest": digest_hex, "nonce": n},
            "nonce": n,
        }


async def _request_real_tsa(digest_hex, server_url):
    """Attempt real TSA. Returns receipt dict."""
    req = build_timestamp_request_der(digest_hex)
    async with httpx.AsyncClient(timeout=TSA_TIMEOUT) as client:
        for attempt in range(TSA_MAX_RETRIES):
            try:
                if req["format"] == "der":
                    r = await client.post(
                        server_url,
                        content=req["bytes"],
                        headers={
                            "Content-Type": "application/timestamp-query",
                            "Accept": "application/timestamp-reply",
                            "User-Agent": "ORBIT-TrustCore/1.0",
                        },
                    )
                else:
                    r = await client.post(server_url, json=req["payload"])
                if r.status_code == 200:
                    return {
                        "ok": True, "server": server_url,
                        "format": req["format"],
                        "receipt_b64": base64.b64encode(r.content).decode(),
                        "receipt_bytes": len(r.content),
                        "received_at": _utc_iso(),
                        "mode": "real",
                    }
                if attempt == TSA_MAX_RETRIES - 1:
                    return {"ok": False, "server": server_url,
                            "status": r.status_code,
                            "error": "http_" + str(r.status_code)}
            except Exception as exc:
                if attempt == TSA_MAX_RETRIES - 1:
                    logger.warning("TSA %s failed: %s", server_url, exc)
                    return {"ok": False, "server": server_url,
                            "error": str(exc)[:200]}
                await asyncio.sleep(TSA_BACKOFF ** attempt)
    return {"ok": False, "server": server_url, "error": "all_retries"}


def _mock_timestamp(digest_hex):
    """Deterministic mock for dev/offline — marked clearly."""
    bucket = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M")
    payload = (digest_hex + "|" + bucket).encode("utf-8")
    serial = hashlib.sha256(payload).hexdigest()[:20]
    details = {
        "mode": "mock",
        "digest": digest_hex,
        "hash_algorithm": "sha256",
        "gen_time": _utc_iso(),
        "serial": serial,
        "policy": "1.2.3.4.1.ORBIT.MOCK",
        "note": "Mock TSA — NOT for legal use. Enable real TSA in production.",
    }
    b64 = base64.b64encode(hashlib.sha256(str(details).encode()).digest()).decode()
    return {
        "ok": True, "server": "mock", "format": "json_mock",
        "receipt_b64": b64, "receipt_bytes": 32,
        "received_at": _utc_iso(), "mode": "mock", "details": details,
    }


async def get_timestamp(digest_hex, servers=None, allow_mock=True):
    """Request RFC 3161 timestamp. Tries each server, falls back to mock."""
    if not digest_hex or not isinstance(digest_hex, str):
        raise ValueError("missing_digest")
    if len(digest_hex) != 64:
        raise ValueError("digest_must_be_sha256_64_chars")
    try:
        bytes.fromhex(digest_hex)
    except ValueError:
        raise ValueError("non_hex_digest")

    attempts = []
    for srv in (servers or TSA_SERVERS):
        result = await _request_real_tsa(digest_hex, srv)
        attempts.append({"server": srv, "ok": result.get("ok", False),
                         "error": result.get("error")})
        if result.get("ok"):
            result["attempted_server"] = srv
            result["all_attempts"] = attempts
            return result

    if allow_mock and MOCK_TSA_ENABLED:
        mock = _mock_timestamp(digest_hex)
        mock["all_attempts"] = attempts
        mock["note"] = "All real TSA servers failed; mock returned."
        return mock

    return {"ok": False, "mode": "none", "attempts": attempts,
            "error": "all_tsa_failed"}


def verify_timestamp_receipt(receipt):
    if not isinstance(receipt, dict):
        return False, "receipt_not_dict"
    if not receipt.get("ok"):
        return False, "receipt_not_ok"
    if not receipt.get("receipt_b64"):
        return False, "missing_receipt_b64"
    if receipt.get("mode") not in ("real", "mock"):
        return False, "invalid_mode"
    return True, "ok"


def is_real_timestamp(receipt):
    return isinstance(receipt, dict) and receipt.get("mode") == "real"


def is_mock_timestamp(receipt):
    return isinstance(receipt, dict) and receipt.get("mode") == "mock"


def build_audit_payload(receipt):
    return {
        "mode": receipt.get("mode"),
        "server": receipt.get("server") or receipt.get("attempted_server"),
        "received_at": receipt.get("received_at"),
        "receipt_bytes": receipt.get("receipt_bytes"),
        "is_real": receipt.get("mode") == "real",
    }
