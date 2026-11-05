# File: backend/tests/test_ots_advanced.py
# Purpose: 360-degree tests — OpenTimestamps advanced service
# Version: 1.0.0

import base64
import hashlib
from unittest.mock import AsyncMock, patch, MagicMock

import pytest
from fastapi.testclient import TestClient

from backend.main import app
from backend.services import ots_advanced_service as ots


client = TestClient(app)


# ═══ NORMAL ═══
def test_hash_document():
    assert ots.hash_document(b"ORBIT") == hashlib.sha256(b"ORBIT").hexdigest()


def test_hash_empty_raises():
    with pytest.raises(ValueError):
        ots.hash_document(b"")


@pytest.mark.asyncio
async def test_submit_success():
    with patch.object(ots, "_submit_to_calendar",
                      new=AsyncMock(return_value={
                          "ok": True, "calendar": "c1",
                          "receipt_bytes": b"r",
                          "submitted_at": "2026-01-01T00:00:00Z"})):
        r = await ots.submit_digest("a" * 64)
    assert r["ok"] is True
    assert r["receipt_count"] == 4


@pytest.mark.asyncio
async def test_submit_all_fail():
    with patch.object(ots, "_submit_to_calendar",
                      new=AsyncMock(return_value={"ok": False, "error": "x"})):
        r = await ots.submit_digest("a" * 64)
    assert r["ok"] is False


def test_build_ots_file_valid():
    b64 = base64.b64encode(b"test-receipt").decode()
    r = ots.build_ots_file("a" * 64, b64)
    assert r["ok"] is True
    assert r["format"] in ("ots_binary", "json_envelope")
    assert r["size"] > 0


def test_build_ots_file_invalid_digest():
    with pytest.raises(ValueError):
        ots.build_ots_file("short", base64.b64encode(b"x").decode())


def test_build_ots_file_invalid_b64():
    with pytest.raises(ValueError, match="invalid_receipt_b64"):
        ots.build_ots_file("a" * 64, "!!!")


@pytest.mark.asyncio
async def test_upgrade_pending():
    b64 = base64.b64encode(b"fake").decode()
    r = await ots.upgrade_ots("a" * 64, b64)
    assert r["ok"] is True
    assert r["pending"] is True


def test_audit_payload_submit():
    r = {"digest": "a" * 64, "submitted_at": "x", "receipt_count": 2, "ok": True}
    p = ots.build_audit_payload(r)
    assert p["calendar_count"] == 2
    assert p["ok"] is True


def test_audit_payload_upgrade():
    sub = {"digest": "a" * 64, "submitted_at": "x", "receipt_count": 2, "ok": True}
    upg = {"bitcoin_block": 900000, "attestation": "bitcoin", "pending": False}
    p = ots.build_audit_payload(sub, upg)
    assert p["bitcoin_block"] == 900000


# ═══ EDGE ═══
@pytest.mark.asyncio
async def test_submit_invalid_digest():
    with pytest.raises(ValueError, match="invalid_digest"):
        await ots.submit_digest("short")


@pytest.mark.asyncio
async def test_submit_non_hex_digest():
    with pytest.raises(ValueError, match="non_hex_digest"):
        await ots.submit_digest("z" * 64)


@pytest.mark.asyncio
async def test_upgrade_invalid_digest():
    with pytest.raises(ValueError):
        await ots.upgrade_ots("short", "x")


@pytest.mark.asyncio
async def test_fetch_block_invalid():
    with pytest.raises(ValueError):
        await ots.fetch_bitcoin_block_info(0)


def test_verify_empty_ots():
    with pytest.raises(ValueError, match="empty_ots_file"):
        ots.verify_bitcoin_anchor("a" * 64, b"")


# ═══ FAILURE ═══
@pytest.mark.asyncio
async def test_fetch_block_http_500():
    class F:
        status_code = 500
        def json(self): return {}
    with patch("httpx.AsyncClient.get", new=AsyncMock(return_value=F())):
        r = await ots.fetch_bitcoin_block_info(900000)
    assert r["ok"] is False


@pytest.mark.asyncio
async def test_fetch_block_ok():
    class F:
        status_code = 200
        def json(self):
            return {"height": 900000, "hash": "abc", "time": 1,
                    "mrkl_root": "r", "n_tx": 100}
    with patch("httpx.AsyncClient.get", new=AsyncMock(return_value=F())):
        r = await ots.fetch_bitcoin_block_info(900000)
    assert r["ok"] is True


# ═══ PERSIST ═══
def test_persist_no_client():
    with patch.object(ots, "_get_supabase_client", return_value=None, create=True):
        with patch.dict("os.environ", {"SUPABASE_URL": ""}, clear=False):
            r = ots.persist_anchor("a"*64, "json_envelope", b"x", client=None)
    assert r["ok"] is False


def test_persist_with_mock():
    mock = MagicMock()
    mock.table.return_value.insert.return_value.execute.return_value = \
        MagicMock(data=[{"id": "row-1"}])
    r = ots.persist_anchor("a"*64, "json_envelope", b"x", client=mock)
    assert r["ok"] is True
    assert r["row_id"] == "row-1"


# ═══ API ═══
def test_api_health():
    r = client.get("/api/opentimestamps/health")
    assert r.status_code == 200
    assert r.json()["ok"] is True


def test_api_constants():
    r = client.get("/api/opentimestamps/constants")
    assert r.status_code == 200
    body = r.json()
    assert "Bitcoin" in body["blockchain"]
    assert len(body["calendars"]) == 4


def test_api_submit_invalid_b64():
    r = client.post("/api/opentimestamps/submit",
                    json={"document_base64": "!!!"})
    assert r.status_code == 400


def test_api_submit_success():
    doc_b64 = base64.b64encode(b"ORBIT").decode()
    with patch("backend.api.opentimestamps.submit_digest",
               new=AsyncMock(return_value={
                   "ok": True, "digest": "a" * 64,
                   "submitted_at": "2026-01-01T00:00:00Z",
                   "receipts": [{"calendar": "c1", "receipt_b64": "AAAA"}],
                   "receipt_count": 1})):
        with patch("backend.api.opentimestamps.persist_anchor",
                   return_value={"ok": False, "error": "no_db"}):
            r = client.post("/api/opentimestamps/submit",
                            json={"document_base64": doc_b64},
                            headers={"X-User-Id": "u1"})
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is True
    assert body["digest"]


def test_api_submit_all_fail():
    doc_b64 = base64.b64encode(b"ORBIT").decode()
    with patch("backend.api.opentimestamps.submit_digest",
               new=AsyncMock(return_value={"ok": False, "receipts": []})):
        r = client.post("/api/opentimestamps/submit",
                        json={"document_base64": doc_b64})
    assert r.status_code == 502


def test_api_upgrade_invalid():
    r = client.post("/api/opentimestamps/upgrade",
                    json={"digest": "short", "receipt_b64": "AAAA"})
    assert r.status_code == 400


def test_api_verify_invalid_ots_b64():
    r = client.post("/api/opentimestamps/verify",
                    json={"digest": "a" * 64, "ots_file_base64": "!!!"})
    assert r.status_code == 400


def test_api_block_invalid():
    r = client.get("/api/opentimestamps/block/0")
    assert r.status_code == 400


def test_api_block_ok():
    class F:
        status_code = 200
        def json(self):
            return {"height": 900000, "hash": "abc", "time": 1,
                    "mrkl_root": "r", "n_tx": 100}
    with patch("httpx.AsyncClient.get", new=AsyncMock(return_value=F())):
        r = client.get("/api/opentimestamps/block/900000")
    assert r.status_code == 200
    assert r.json()["ok"] is True
