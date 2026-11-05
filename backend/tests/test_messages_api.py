# File: backend/tests/test_messages_api.py
# Purpose: 360-degree tests for transaction chat
# Version: 1.0.0

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.api import messages as msg_api
from backend.auth import jwt_handler
from backend.middleware import rate_limit as rl


class FakeResp:
    def __init__(self, data):
        self.data = data


class FakeQuery:
    def __init__(self, t):
        self._t = t
        self._mode = None
        self._payload = None
        self._eq = {}
        self._lt = {}
        self._order_desc = False
        self._order_key = None
        self._limit = None

    def select(self, *_):
        self._mode = "select"; return self

    def insert(self, p):
        self._mode = "insert"; self._payload = p; return self

    def eq(self, k, v):
        self._eq[k] = v; return self

    def lt(self, k, v):
        self._lt[k] = v; return self

    def order(self, k, desc=False):
        self._order_key = k; self._order_desc = desc; return self

    def limit(self, n):
        self._limit = n; return self

    def execute(self):
        if self._mode == "select":
            rows = list(self._t.rows)
            for k, v in self._eq.items():
                rows = [r for r in rows if r.get(k) == v]
            for k, v in self._lt.items():
                rows = [r for r in rows if (r.get(k) or "") < v]
            if self._order_key:
                rows.sort(key=lambda r: r.get(self._order_key, ""), reverse=self._order_desc)
            if self._limit:
                rows = rows[: self._limit]
            return FakeResp(rows)
        if self._mode == "insert":
            row = dict(self._payload)
            row.setdefault("id", f"msg-{len(self._t.rows)+1}")
            row.setdefault("created_at", f"2026-01-01T00:00:{len(self._t.rows):02d}+00:00")
            self._t.rows.append(row)
            return FakeResp([row])
        return FakeResp([])


class FakeTable:
    def __init__(self):
        self.rows = []

    def select(self, *a):
        return FakeQuery(self).select(*a)

    def insert(self, p):
        return FakeQuery(self).insert(p)


class FakeSupabase:
    def __init__(self):
        self.tables = {"messages": FakeTable(), "transactions": FakeTable()}

    def table(self, n):
        return self.tables[n]


BUYER = "11111111-1111-1111-1111-111111111111"
SELLER = "22222222-2222-2222-2222-222222222222"
OTHER = "33333333-3333-3333-3333-333333333333"
TX = "44444444-4444-4444-4444-444444444444"


@pytest.fixture
def client(monkeypatch):
    rl.reset_buckets()
    app = FastAPI()
    app.include_router(msg_api.router)
    fake = FakeSupabase()
    app.dependency_overrides[msg_api.get_supabase] = lambda: fake

    async def fake_audit(**kwargs):
        return {"ok": True}
    monkeypatch.setattr(msg_api.audit_logger, "log_action", fake_audit)
    return TestClient(app), fake


def _token(uid):
    return jwt_handler.create_access_token(uid, "u@e.com")["token"]


def _auth(uid):
    return {"Authorization": f"Bearer {_token(uid)}"}


def _seed_tx(sb, buyer=BUYER, seller=SELLER):
    sb.tables["transactions"].rows.append({
        "id": TX, "buyer_id": buyer, "seller_id": seller, "status": "funded",
    })


def test_send_message_unauthorized(client):
    c, _ = client
    r = c.post(f"/api/transactions/{TX}/messages", json={"body": "hi"})
    assert r.status_code == 401


def test_send_message_no_tx(client):
    c, _ = client
    r = c.post(f"/api/transactions/{TX}/messages", json={"body": "hi"}, headers=_auth(BUYER))
    assert r.status_code == 404


def test_send_message_not_participant(client):
    c, sb = client
    _seed_tx(sb)
    r = c.post(f"/api/transactions/{TX}/messages", json={"body": "hi"}, headers=_auth(OTHER))
    assert r.status_code == 403


def test_send_message_empty(client):
    c, sb = client
    _seed_tx(sb)
    r = c.post(f"/api/transactions/{TX}/messages", json={"body": "   "}, headers=_auth(BUYER))
    assert r.status_code == 422


def test_send_message_too_long(client):
    c, sb = client
    _seed_tx(sb)
    r = c.post(f"/api/transactions/{TX}/messages", json={"body": "x" * 2001}, headers=_auth(BUYER))
    assert r.status_code == 422


def test_send_message_happy(client):
    c, sb = client
    _seed_tx(sb)
    r = c.post(f"/api/transactions/{TX}/messages", json={"body": "Hello seller"}, headers=_auth(BUYER))
    assert r.status_code == 201
    assert r.json()["ok"] is True
    assert sb.tables["messages"].rows[0]["body"] == "Hello seller"
    assert sb.tables["messages"].rows[0]["sender_id"] == BUYER


def test_send_message_trims_whitespace(client):
    c, sb = client
    _seed_tx(sb)
    r = c.post(f"/api/transactions/{TX}/messages", json={"body": "  hey  "}, headers=_auth(BUYER))
    assert r.status_code == 201
    assert sb.tables["messages"].rows[0]["body"] == "hey"


def test_list_messages_not_participant(client):
    c, sb = client
    _seed_tx(sb)
    r = c.get(f"/api/transactions/{TX}/messages", headers=_auth(OTHER))
    assert r.status_code == 403


def test_list_messages_happy(client):
    c, sb = client
    _seed_tx(sb)
    sb.tables["messages"].rows.extend([
        {"id": "m1", "transaction_id": TX, "sender_id": BUYER, "body": "a", "created_at": "2026-01-01T00:00:01+00:00"},
        {"id": "m2", "transaction_id": TX, "sender_id": SELLER, "body": "b", "created_at": "2026-01-01T00:00:02+00:00"},
    ])
    r = c.get(f"/api/transactions/{TX}/messages", headers=_auth(BUYER))
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is True
    assert len(body["messages"]) == 2
    # Chronological order
    assert body["messages"][0]["id"] == "m1"
    assert body["messages"][1]["id"] == "m2"


def test_list_messages_limit(client):
    c, sb = client
    _seed_tx(sb)
    for i in range(5):
        sb.tables["messages"].rows.append({
            "id": f"m{i}", "transaction_id": TX, "sender_id": BUYER,
            "body": f"msg {i}", "created_at": f"2026-01-01T00:00:0{i}+00:00",
        })
    r = c.get(f"/api/transactions/{TX}/messages?limit=3", headers=_auth(BUYER))
    body = r.json()
    assert len(body["messages"]) == 3
    assert body["has_more"] is True


def test_send_rate_limited(client):
    c, sb = client
    _seed_tx(sb)
    headers = _auth(BUYER)
    for i in range(60):
        c.post(f"/api/transactions/{TX}/messages", json={"body": f"m{i}"}, headers=headers)
    r = c.post(f"/api/transactions/{TX}/messages", json={"body": "one too many"}, headers=headers)
    assert r.status_code == 429