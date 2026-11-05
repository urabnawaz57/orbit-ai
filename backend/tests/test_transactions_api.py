# File: backend/tests/test_transactions_api.py
# Purpose: 360-degree tests for transactions API (seller_email based)
# Version: 1.2.0

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.api import transactions as tx_api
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

    def select(self, *_):
        self._mode = "select"
        return self

    def insert(self, p):
        self._mode = "insert"
        self._payload = p
        return self

    def update(self, p):
        self._mode = "update"
        self._payload = p
        return self

    def eq(self, k, v):
        self._eq[k] = v
        return self

    def order(self, k, desc=False):
        return self

    def limit(self, _):
        return self

    def execute(self):
        if self._mode == "select":
            rows = [r for r in self._t.rows if all(r.get(k) == v for k, v in self._eq.items())]
            return FakeResp(rows)
        if self._mode == "insert":
            row = dict(self._payload)
            row.setdefault("id", f"tx-{len(self._t.rows)+1}")
            row.setdefault("created_at", "2026-01-01T00:00:00+00:00")
            self._t.rows.append(row)
            return FakeResp([row])
        if self._mode == "update":
            updated = []
            for r in self._t.rows:
                if all(r.get(k) == v for k, v in self._eq.items()):
                    r.update(self._payload)
                    updated.append(r)
            return FakeResp(updated)
        return FakeResp([])


class FakeTable:
    def __init__(self):
        self.rows = []

    def select(self, *a):
        return FakeQuery(self).select(*a)

    def insert(self, p):
        return FakeQuery(self).insert(p)

    def update(self, p):
        return FakeQuery(self).update(p)


class FakeSupabase:
    def __init__(self):
        self.tables = {"users": FakeTable(), "transactions": FakeTable()}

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
    app.include_router(tx_api.router)

    fake_sb = FakeSupabase()
    app.dependency_overrides[tx_api.get_supabase] = lambda: fake_sb

    async def fake_audit(**kwargs):
        return {"ok": True, "hash": "a" * 64}

    monkeypatch.setattr(tx_api.audit_logger, "log_action", fake_audit)

    async def noop_invite(*a, **kw):
        return {"ok": True}

    monkeypatch.setattr(tx_api.seller_invitation_service, "send_seller_invitation", noop_invite)

    return TestClient(app), fake_sb


def _token(uid):
    return jwt_handler.create_access_token(uid, "u@e.com")["token"]


def _auth(uid):
    return {"Authorization": f"Bearer {_token(uid)}"}


def _seed_users(sb):
    sb.tables["users"].rows.append({"id": SELLER, "email": "seller@test.com", "full_name": "Seller"})
    sb.tables["users"].rows.append({"id": BUYER, "email": "buyer@test.com", "full_name": "Buyer"})


# â”€â”€â”€ Create tests â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
def test_create_ok(client):
    c, sb = client
    _seed_users(sb)
    r = c.post("/api/transactions", json={
        "seller_email": "seller@test.com", "amount": 5000, "currency": "USD", "buyer_consent": True }, headers=_auth(BUYER))
    assert r.status_code == 201
    assert r.json()["transaction"]["seller_id"] == SELLER
    assert r.json()["transaction"]["buyer_id"] == BUYER
    assert r.json()["transaction"]["status"] == "created"


def test_create_seller_not_registered(client):
    """Fallback: seller not registered -> invitation is sent (201)."""
    c, sb = client
    sb.tables["users"].rows.append({"id": BUYER, "email": "buyer@test.com", "full_name": "Buyer"})
    # Add invitations table to fake
    if "transaction_invitations" not in sb.tables:
        from backend.tests.test_transactions_api import FakeTable
        sb.tables["transaction_invitations"] = FakeTable()
    r = c.post("/api/transactions", json={
        "seller_email": "notexist@test.com", "amount": 5000, "currency": "USD", "buyer_consent": True }, headers=_auth(BUYER))
    assert r.status_code in (200, 201)
    body = r.json()
    assert body.get("invitation_sent") is True
    assert body.get("invitation_id")


def test_create_self_transaction_blocked(client):
    c, sb = client
    _seed_users(sb)
    r = c.post("/api/transactions", json={
        "seller_email": "buyer@test.com", "amount": 5000, "currency": "USD", "buyer_consent": True }, headers=_auth(BUYER))
    assert r.status_code == 400


def test_create_unauthorized(client):
    c, _ = client
    r = c.post("/api/transactions", json={
        "seller_email": "seller@test.com", "amount": 5000, "currency": "USD", "buyer_consent": True })
    assert r.status_code == 401


def test_create_bad_email(client):
    c, _ = client
    r = c.post("/api/transactions", json={
        "seller_email": "notanemail", "amount": 5000, "currency": "USD", "buyer_consent": True }, headers=_auth(BUYER))
    assert r.status_code == 422


def test_create_bad_currency(client):
    c, sb = client
    _seed_users(sb)
    r = c.post("/api/transactions", json={
        "seller_email": "seller@test.com", "amount": 5000, "currency": "EUR", "buyer_consent": True }, headers=_auth(BUYER))
    assert r.status_code == 422


def test_create_negative_amount(client):
    c, sb = client
    _seed_users(sb)
    r = c.post("/api/transactions", json={
        "seller_email": "seller@test.com", "amount": -100, "currency": "USD", "buyer_consent": True }, headers=_auth(BUYER))
    assert r.status_code == 422


def test_create_case_insensitive_email(client):
    c, sb = client
    _seed_users(sb)
    r = c.post("/api/transactions", json={
        "seller_email": "SELLER@TEST.COM", "amount": 5000, "currency": "USD", "buyer_consent": True }, headers=_auth(BUYER))
    assert r.status_code == 201


# â”€â”€â”€ List tests â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
def test_list_transactions_pagination(client):
    c, sb = client
    _seed_users(sb)
    for i in range(5):
        sb.tables["transactions"].rows.append({
            "id": f"tx-{i}", "buyer_id": BUYER, "seller_id": SELLER,
            "status": "created", "amount": 100, "currency": "USD",
            "created_at": f"2026-01-0{i+1}T00:00:00+00:00",
        })
    r = c.get("/api/transactions?limit=2&offset=0", headers=_auth(BUYER))
    body = r.json()
    assert r.status_code == 200
    assert len(body["transactions"]) == 2
    assert body["pagination"]["total"] == 5
    assert body["pagination"]["has_more"] is True


def test_list_filter_status(client):
    c, sb = client
    _seed_users(sb)
    sb.tables["transactions"].rows.append({
        "id": "t1", "buyer_id": BUYER, "seller_id": SELLER, "status": "created",
        "amount": 100, "currency": "USD", "created_at": "2026-01-01T00:00:00+00:00"})
    sb.tables["transactions"].rows.append({
        "id": "t2", "buyer_id": BUYER, "seller_id": SELLER, "status": "funded",
        "amount": 100, "currency": "USD", "created_at": "2026-01-02T00:00:00+00:00"})
    r = c.get("/api/transactions?status=funded", headers=_auth(BUYER))
    assert len(r.json()["transactions"]) == 1
    assert r.json()["transactions"][0]["id"] == "t2"


def test_list_invalid_status(client):
    c, _ = client
    r = c.get("/api/transactions?status=garbage", headers=_auth(BUYER))
    assert r.status_code == 422


# â”€â”€â”€ Get tests â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
def test_get_forbidden(client):
    c, sb = client
    sb.tables["transactions"].rows.append({
        "id": TX, "buyer_id": "other-1", "seller_id": "other-2",
        "status": "created", "amount": 100, "currency": "USD"})
    r = c.get(f"/api/transactions/{TX}", headers=_auth(BUYER))
    assert r.status_code == 403


def test_get_not_found(client):
    c, _ = client
    r = c.get(f"/api/transactions/{TX}", headers=_auth(BUYER))
    assert r.status_code == 404


def test_get_ok(client):
    c, sb = client
    sb.tables["transactions"].rows.append({
        "id": TX, "buyer_id": BUYER, "seller_id": SELLER,
        "status": "created", "amount": 100, "currency": "USD"})
    r = c.get(f"/api/transactions/{TX}", headers=_auth(BUYER))
    assert r.status_code == 200
    assert r.json()["transaction"]["id"] == TX