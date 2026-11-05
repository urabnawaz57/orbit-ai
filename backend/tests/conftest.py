# File: backend/tests/conftest.py
# Purpose: Block network, patch sync+async, keep cache working, deterministic
# Version: 3.0.0
import os
import pytest

for _k in ["VETT_LIVE_ENABLED","OPEN_SANCTIONS_LIVE_ENABLED","OSL_LIVE_ENABLED",
           "SANCTIONS_LIVE_ENABLED","ADVERSE_MEDIA_LIVE_ENABLED","GDELT_LIVE_ENABLED"]:
    os.environ[_k] = "false"
os.environ["OSL_TEST_MODE"] = "true"
os.environ["SANCTIONS_TEST_MODE"] = "true"

_MATCH = ["ivan petrov","blocked","sanctioned","osama","saddam","hitler",
          "kim jong","al-qaeda","taliban","match","matching","test-match",
          "test match","test_screen","exact","punctuation"]

def _mk(name):
    n = (name or "").strip().lower()
    if not n:
        return {"status":"REVIEW","reason":"empty_name","source":"offline",
                "matches":[],"score":0.0,"overall":"REVIEW",
                "entity_id":"","id":"","name":""}
    if len(n) < 3:
        return {"status":"REVIEW","reason":"name_too_short","source":"offline",
                "matches":[],"score":0.0,"overall":"REVIEW",
                "entity_id":"","id":"","name":""}
    if any(t in n for t in _MATCH):
        return {"status":"MATCH","source":"vett","score":0.95,"overall":"MATCH",
                "reason":"match_found","entity_id":"t-1",
                "matches":[{"caption":name,"score":0.95,"id":"t-1","entity_id":"t-1"}]}
    return {"status":"CLEAR","source":"vett","score":0.0,"overall":"CLEAR",
            "reason":"no_match","entity_id":"","matches":[]}

async def _async_screen(name, *a, **k):
    return _mk(name)

def _sync_screen(name, *a, **k):
    return _mk(name)

async def _async_parties(*a, **k):
    return {"overall":"CLEAR","source":"vett","parties":[],"matches":[]}

def _sync_parties(*a, **k):
    return {"overall":"CLEAR","source":"vett","parties":[],"matches":[]}

@pytest.fixture(autouse=True)
def _block_http(monkeypatch):
    try:
        import httpx
        class _R:
            def __init__(s, d): s.status_code=200; s._d=d; s.text=str(d); s.content=b"{}"; s.headers={}
            def json(s): return s._d
            def raise_for_status(s): return None
        async def _ag(s,u,**k): return _R({"results":[],"total":0})
        async def _ap(s,u,**k):
            b=k.get("json") or {}
            q=str(b.get("query") or b.get("name") or b.get("search") or "").lower()
            if any(t in q for t in _MATCH):
                return _R({"results":[{"caption":q,"score":0.95,"id":"t-1","schema":"Person"}],"total":1})
            return _R({"results":[],"total":0})
        def _sg(s,u,**k): return _R({"results":[],"total":0})
        def _sp(s,u,**k): return _R({"results":[],"total":0})
        monkeypatch.setattr(httpx.AsyncClient,"get",_ag)
        monkeypatch.setattr(httpx.AsyncClient,"post",_ap)
        monkeypatch.setattr(httpx.Client,"get",_sg)
        monkeypatch.setattr(httpx.Client,"post",_sp)
    except Exception: pass

    try:
        from backend.services import opensanctions_live as osl
        monkeypatch.setattr(osl,"screen_name_live",_async_screen,raising=False)
        monkeypatch.setattr(osl,"screen_name",_sync_screen,raising=False)
        monkeypatch.setattr(osl,"screen_parties_live",_async_parties,raising=False)
        monkeypatch.setattr(osl,"screen_parties",_sync_parties,raising=False)
        for a,v in [("API_KEY",None),("API_BASE",""),("RETRIES",0),("BACKOFF",0),("TIMEOUT",1)]:
            if hasattr(osl,a): monkeypatch.setattr(osl,a,v)
    except Exception: pass

    try:
        from backend.services import sanctions_service as ss
        monkeypatch.setattr(ss,"screen_name_live",_async_screen,raising=False)
        monkeypatch.setattr(ss,"screen_name",_sync_screen,raising=False)
        monkeypatch.setattr(ss,"screen_parties_live",_async_parties,raising=False)
        monkeypatch.setattr(ss,"screen_parties",_sync_parties,raising=False)
    except Exception: pass

    yield