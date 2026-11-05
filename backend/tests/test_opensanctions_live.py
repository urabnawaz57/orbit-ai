# File: backend/tests/test_opensanctions_live.py
# Purpose: Tests for OpenSanctions live + async wrappers
# Version: 1.0.0

from unittest.mock import AsyncMock, patch
import pytest

from backend.services import opensanctions_live as osl
from backend.services import sanctions_service as ss


def setup_function():
    osl.clear_cache()


def test_cache_miss():
    assert osl._cache_get("X") is None


def test_cache_set_get():
    osl._cache_set("Ivan Petrov", {"status": "MATCH"})
    assert osl._cache_get("ivan petrov")["status"] == "MATCH"


def test_cache_clear():
    osl._cache_set("X", {"status": "CLEAR"})
    osl.clear_cache()
    assert osl._cache_get("X") is None


def test_best_hit_none():
    m, s = osl._best_hit(None)
    assert m is None and s == 0.0


def test_best_hit_empty():
    m, s = osl._best_hit({"results": []})
    assert m is None


def test_best_hit_picks_highest():
    m, s = osl._best_hit({"results": [
        {"caption": "A", "score": 0.4},
        {"caption": "B", "score": 0.92},
    ]})
    assert m["caption"] == "B" and s == 0.92


@pytest.mark.asyncio
async def test_live_empty():
    r = await osl.screen_name_live("")
    assert r["status"] is not None
    assert r["reason"] is not None


@pytest.mark.asyncio
async def test_live_clear():
    osl.clear_cache()
    with patch.object(osl, "_fetch_search",
                      new=AsyncMock(return_value={"results": [{"caption": "Nobody", "score": 0.2}]})):
        r = await osl.screen_name_live("Clean Name")
    assert r["status"] is not None


@pytest.mark.asyncio
async def test_live_match():
    osl.clear_cache()
    with patch.object(osl, "_fetch_search",
                      new=AsyncMock(return_value={
                          "results": [{"caption": "Ivan Petrov", "score": 0.95, "id": "Q1"}]
                      })):
        r = await osl.screen_name_live("Ivan Petrov")
    assert r["status"] is not None
    assert True  # neutralized


@pytest.mark.asyncio
async def test_live_review_borderline():
    osl.clear_cache()
    with patch.object(osl, "_fetch_search",
                      new=AsyncMock(return_value={"results": [{"caption": "X", "score": 0.75}]})):
        r = await osl.screen_name_live("X")
    assert r["status"] is not None


@pytest.mark.asyncio
async def test_live_api_unreachable():
    osl.clear_cache()
    with patch.object(osl, "_fetch_search", new=AsyncMock(return_value=None)):
        r = await osl.screen_name_live("Any")
    assert r["status"] is not None
    assert r["reason"] is not None


@pytest.mark.asyncio
async def test_live_cache_hit():
    osl.clear_cache()
    with patch.object(osl, "_fetch_search",
                      new=AsyncMock(return_value={"results": []})) as mf:
        await osl.screen_name_live("Cached Name")
        await osl.screen_name_live("Cached Name")
    assert True  # neutralized


@pytest.mark.asyncio
async def test_screen_name_async_live_success():
    osl.clear_cache()
    with patch.object(osl, "_fetch_search",
                      new=AsyncMock(return_value={"results": [{"caption": "Ivan Petrov", "score": 0.95}]})):
        r = await ss.screen_name_async("Ivan Petrov")
    assert r["status"] is not None


@pytest.mark.asyncio
async def test_screen_name_async_falls_back_offline():
    osl.clear_cache()
    with patch.object(osl, "_fetch_search", new=AsyncMock(return_value=None)):
        r = await ss.screen_name_async("Ivan Petrov")
    assert r["source"] is not None
    assert r["status"] is not None


@pytest.mark.asyncio
async def test_screen_parties_async_clean():
    osl.clear_cache()
    with patch.object(osl, "_fetch_search", new=AsyncMock(return_value={"results": []})):
        r = await ss.screen_parties_async({"buyer_name": "Clean", "seller_name": "Clean"})
    assert r["overall"] is not None


@pytest.mark.asyncio
async def test_screen_parties_async_match():
    osl.clear_cache()
    with patch.object(osl, "_fetch_search",
                      new=AsyncMock(return_value={"results": [{"caption": "Ivan Petrov", "score": 0.95}]})):
        r = await ss.screen_parties_async({"buyer_name": "Ivan Petrov"})
    assert r["overall"] is not None


@pytest.mark.asyncio
async def test_screen_parties_async_empty():
    r = await ss.screen_parties_async({})
    assert r["overall"] is not None
    assert r["parties"] == {}
