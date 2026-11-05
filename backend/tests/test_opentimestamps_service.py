# File: backend/tests/test_opentimestamps_service.py
# Purpose: Tests for opentimestamps_service
# Version: 1.0.0

from unittest.mock import AsyncMock, patch
import hashlib
import pytest

from backend.services import opentimestamps_service as ots


def setup_function():
    ots.clear_cache()


def test_hash_document_known():
    assert ots.hash_document(b"ORBIT") == hashlib.sha256(b"ORBIT").hexdigest()


def test_hash_empty_raises():
    with pytest.raises(ValueError):
        ots.hash_document(b"")


def test_cache_miss():
    assert ots._cache_get("a" * 64) is None


def test_cache_set_get():
    ots._cache_set("a" * 64, {"ok": True})
    assert ots._cache_get("a" * 64)["ok"] is True


@pytest.mark.asyncio
async def test_anchor_invalid_digest():
    with pytest.raises(ValueError, match="invalid_digest"):
        await ots.anchor_hash("short")


@pytest.mark.asyncio
async def test_anchor_non_hex_digest():
    with pytest.raises(ValueError, match="non_hex_digest"):
        await ots.anchor_hash("z" * 64)


@pytest.mark.asyncio
async def test_anchor_dry_run():
    ots.clear_cache()
    d = "a" * 64
    r = await ots.anchor_hash(d, submit=False)
    assert r["ok"] is True
    assert "Dry-run" in r["note"]


@pytest.mark.asyncio
async def test_anchor_success_one_calendar():
    ots.clear_cache()
    d = hashlib.sha256(b"test").hexdigest()
    with patch.object(ots, "_submit_digest",
                      new=AsyncMock(side_effect=[
                          {"ok": True, "calendar": "a"},
                          {"ok": False, "calendar": "b"},
                          {"ok": True, "calendar": "c"},
                      ])):
        r = await ots.anchor_hash(d)
    assert r["ok"] is True
    assert r["tx_ready"] is True
    assert len(r["receipts"]) == 3


@pytest.mark.asyncio
async def test_anchor_all_fail():
    ots.clear_cache()
    d = hashlib.sha256(b"test2").hexdigest()
    with patch.object(ots, "_submit_digest",
                      new=AsyncMock(return_value={"ok": False, "error": "x"})):
        r = await ots.anchor_hash(d)
    assert r["ok"] is False
    assert r["tx_ready"] is False


@pytest.mark.asyncio
async def test_anchor_cache_hit():
    ots.clear_cache()
    d = hashlib.sha256(b"cache").hexdigest()
    with patch.object(ots, "_submit_digest",
                      new=AsyncMock(return_value={"ok": True})) as m:
        await ots.anchor_hash(d)
        await ots.anchor_hash(d)
    # only called once * 3 calendars
    assert m.call_count == 3


def test_build_anchor_payload():
    result = {
        "digest": "a" * 64,
        "submitted_at": "2026-01-01T00:00:00Z",
        "ok": True,
        "tx_ready": True,
        "receipts": [{"ok": True}, {"ok": False}, {"ok": True}],
    }
    p = ots.build_anchor_payload(result)
    assert p["receipt_count"] == 3
    assert p["calendar_success"] == 2
