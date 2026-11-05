# File: backend/tests/test_transaction_actions.py
# Purpose: Tests for accept / i-have-paid / admin-confirm-payment endpoints
# Version: 1.1.0

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.api import transaction_actions as actions_api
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

    def limit(self, _):
        return self

    def execute(self):
        if self._mode == "select":
            rows = [r for r in self._t.rows if all(r.get(k) == v for k, v in self._eq.items())]
            return FakeResp(rows)
        if self._mode == "insert":
            row = dict(self._payload)
            row.setdefault("id", f"auto-{len(self._t.rows)+1}")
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
        self.tables = {"users": FakeTable(), "transactions": FakeTable(), "escrows": FakeTable()}

    def table(self, n):
        return self.tables[n]


BUYER = "11111111-1111-1111-1111-111111111111"
SELLER = "22222222-2222-2222-2222-222222222222"
ADMIN = "33333333-3333-3333-3333-333333333333"
TX = "55555555-5555-5555-5555-555555555555"


@pytest.fixture
def client(monkeypatch):
    rl.reset_buckets()
    app = FastAPI()
    app.include_router(actions_api.router)

    fake_sb = FakeSupabase()
    app.dependency_overrides[actions_api.get_supabase] = lambda: fake_sb

    async def fake_audit(**kwargs):
        return {"ok": True, "hash": "a" * 64}

    monkeypatch.setattr(actions_api.audit_logger, "log_action", fake_audit)

    async def noop(*a, **kw):
        return None
    monkeypatch.setattr(actions_api, "_notify_user", noop)
    monkeypatch.setattr(actions_api, "notify_escrow_funded", noop)

    return TestClient(app), fake_sb, monkeypatch


def _token(uid, role=None):
    extra = {"role": role} if role else None
    return jwt_handler.create_access_token(uid, "u@e.com", extra=extra)["token"]


def _auth(uid, role=None):
    return {"Authorization": f"Bearer {_token(uid, role)}"}


def _seed_tx(sb, status="created"):
    sb.tables["transactions"].rows.append({
        "id": TX, "buyer_id": BUYER, "seller_id": SELLER,
        "amount": 5000, "currency": "USD", "status": status,
    })


def _seed_users(sb):
    sb.tables["users"].rows.append({"id": BUYER, "email": "b@t.com"})
    sb.tables["users"].rows.append({"id": SELLER, "email": "s@t.com"})


# â”€â”€â”€ Accept â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
def test_accept_sets_status(client):
    c, sb, _ = client
    _seed_tx(sb, status="created")
    _seed_users(sb)
    r = c.post(f"/api/transactions/{TX}/accept", headers=_auth(SELLER), json={"token": "test-token", "seller_consent": True})
    assert r.status_code == 200
    assert r.json()["status"] == "accepted"
    assert sb.tables["transactions"].rows[0]["status"] == "accepted"
    assert sb.tables["transactions"].rows[0]["accepted_at"] is not None


def test_accept_only_seller(client):
    c, sb, _ = client
    _seed_tx(sb, status="created")
    r = c.post(f"/api/transactions/{TX}/accept", headers=_auth(BUYER), json={"token": "test-token", "seller_consent": True})
    assert r.status_code == 403


def test_accept_not_found(client):
    c, _, _ = client
    r = c.post(f"/api/transactions/{TX}/accept", headers=_auth(SELLER), json={"token": "test-token", "seller_consent": True})
    assert r.status_code == 404


def test_accept_idempotent(client):
    c, sb, _ = client
    _seed_tx(sb, status="accepted")
    sb.tables["transactions"].rows[0]["accepted_at"] = "2026-01-01T00:00:00+00:00"
    _seed_users(sb)
    r = c.post(f"/api/transactions/{TX}/accept", headers=_auth(SELLER), json={"token": "test-token", "seller_consent": True})
    assert r.status_code == 200
    assert r.json().get("already_accepted") is True


def test_accept_wrong_state(client):
    c, sb, _ = client
    _seed_tx(sb, status="funded")
    _seed_users(sb)
    r = c.post(f"/api/transactions/{TX}/accept", headers=_auth(SELLER), json={"token": "test-token", "seller_consent": True})
    assert r.status_code == 409


# â”€â”€â”€ I have paid â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
def test_i_have_paid_ok(client):
    c, sb, _ = client
    _seed_tx(sb, status="accepted")
    _seed_users(sb)
    r = c.post(f"/api/transactions/{TX}/i-have-paid",
               json={"bank_reference": "TXN-ABC-123"}, headers=_auth(BUYER))
    assert r.status_code == 200
    assert sb.tables["transactions"].rows[0]["payment_claimed_at"] is not None
    assert sb.tables["transactions"].rows[0]["payment_claimed_reference"] == "TXN-ABC-123"


def test_i_have_paid_only_buyer(client):
    c, sb, _ = client
    _seed_tx(sb, status="accepted")
    r = c.post(f"/api/transactions/{TX}/i-have-paid",
               json={"bank_reference": "REF-1"}, headers=_auth(SELLER))
    assert r.status_code == 403


def test_i_have_paid_short_ref(client):
    c, sb, _ = client
    _seed_tx(sb, status="accepted")
    r = c.post(f"/api/transactions/{TX}/i-have-paid",
               json={"bank_reference": "x"}, headers=_auth(BUYER))
    assert r.status_code == 422


def test_i_have_paid_wrong_state(client):
    c, sb, _ = client
    _seed_tx(sb, status="funded")
    r = c.post(f"/api/transactions/{TX}/i-have-paid",
               json={"bank_reference": "REF-1"}, headers=_auth(BUYER))
    assert r.status_code == 409


def test_i_have_paid_idempotent(client):
    c, sb, _ = client
    _seed_tx(sb, status="accepted")
    sb.tables["transactions"].rows[0]["payment_claimed_at"] = "2026-01-01T00:00:00+00:00"
    sb.tables["transactions"].rows[0]["payment_claimed_reference"] = "REF-1"
    r = c.post(f"/api/transactions/{TX}/i-have-paid",
               json={"bank_reference": "REF-2"}, headers=_auth(BUYER))
    assert r.status_code == 200
    assert r.json().get("already_claimed") is True


# â”€â”€â”€ Admin confirm payment â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
def test_admin_confirm_admin_only(client):
    c, sb, _ = client
    _seed_tx(sb, status="accepted")
    r = c.post(f"/api/transactions/{TX}/admin-confirm-payment", headers=_auth(BUYER))
    assert r.status_code == 403


def test_admin_confirm_requires_claim(client):
    c, sb, _ = client
    _seed_tx(sb, status="accepted")
    r = c.post(f"/api/transactions/{TX}/admin-confirm-payment",
               headers=_auth(ADMIN, role="admin"))
    assert r.status_code == 409
    assert r.json()["detail"] == "buyer_has_not_claimed_payment"


def test_admin_confirm_passes_bank_reference_as_provider_id(client):
    """FIX verification: payment_provider_id must equal bank_reference."""
    c, sb, monkeypatch = client
    _seed_tx(sb, status="accepted")
    sb.tables["transactions"].rows[0]["payment_claimed_at"] = "2026-01-01T00:00:00+00:00"
    sb.tables["transactions"].rows[0]["payment_claimed_reference"] = "REF-XYZ-999"

    captured = {}

    async def fake_fund(**kwargs):
        captured.update(kwargs)
        return {"ok": True, "escrow_id": "esc-1"}

    monkeypatch.setattr(actions_api.escrow_service, "fund_escrow", fake_fund)

    r = c.post(f"/api/transactions/{TX}/admin-confirm-payment",
               headers=_auth(ADMIN, role="admin"))
    assert r.status_code == 200
    assert r.json()["escrow_id"] == "esc-1"
    assert captured["payment_provider_id"] == "REF-XYZ-999"
    assert captured["bank_reference"] == "REF-XYZ-999"


def test_admin_confirm_fund_fails(client):
    c, sb, monkeypatch = client
    _seed_tx(sb, status="accepted")
    sb.tables["transactions"].rows[0]["payment_claimed_at"] = "2026-01-01T00:00:00+00:00"

    async def fake_fund(**kwargs):
        return {"ok": False, "error": "escrow_exists"}

    monkeypatch.setattr(actions_api.escrow_service, "fund_escrow", fake_fund)

    r = c.post(f"/api/transactions/{TX}/admin-confirm-payment",
               headers=_auth(ADMIN, role="admin"))
    assert r.status_code == 409


# â”€â”€â”€ Ship / Received sanity â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
def test_ship_only_seller(client):
    c, sb, _ = client
    _seed_tx(sb, status="funded")
    r = c.post(f"/api/transactions/{TX}/ship",
               headers=_auth(BUYER), json={"tracking_number": "TRK123", "tracking_carrier": "DHL", "estimated_delivery_date": "2026-02-01"})
    assert r.status_code == 403


def test_ship_happy(client):
    c, sb, _ = client
    _seed_tx(sb, status="funded")
    _seed_users(sb)
    r = c.post(f"/api/transactions/{TX}/ship",
               headers=_auth(SELLER), json={"tracking_number": "TRK123", "tracking_carrier": "DHL", "estimated_delivery_date": "2026-02-01"})
    assert r.status_code == 200
    assert sb.tables["transactions"].rows[0]["status"] == "shipped"


def test_received_only_buyer(client):
    c, sb, _ = client
    _seed_tx(sb, status="shipped")
    r = c.post(f"/api/transactions/{TX}/received", headers=_auth(SELLER))
    assert r.status_code == 403


def test_received_happy(client):
    c, sb, _ = client
    _seed_tx(sb, status="shipped")
    _seed_users(sb)
    r = c.post(f"/api/transactions/{TX}/received", headers=_auth(BUYER))
    assert r.status_code == 200
    assert sb.tables["transactions"].rows[0]["status"] == "delivered"
# ─── Admin reject tests ───────────────────────────────────────
def test_admin_reject_admin_only(client):
    c, sb, _ = client
    _seed_tx(sb, status="accepted")
    sb.tables["transactions"].rows[0]["payment_claimed_at"] = "2026-01-01T00:00:00+00:00"
    r = c.post(f"/api/transactions/{TX}/admin-reject-payment",
               json={"reason": "reference not valid"}, headers=_auth(BUYER))
    assert r.status_code == 403


def test_admin_reject_requires_claim(client):
    c, sb, _ = client
    _seed_tx(sb, status="accepted")
    r = c.post(f"/api/transactions/{TX}/admin-reject-payment",
               json={"reason": "no claim"}, headers=_auth(ADMIN, role="admin"))
    assert r.status_code == 409
    assert r.json()["detail"] == "buyer_has_not_claimed_payment"


def test_admin_reject_short_reason(client):
    c, sb, _ = client
    _seed_tx(sb, status="accepted")
    sb.tables["transactions"].rows[0]["payment_claimed_at"] = "2026-01-01T00:00:00+00:00"
    r = c.post(f"/api/transactions/{TX}/admin-reject-payment",
               json={"reason": "x"}, headers=_auth(ADMIN, role="admin"))
    assert r.status_code == 422


def test_admin_reject_happy_path(client):
    c, sb, _ = client
    _seed_tx(sb, status="accepted")
    sb.tables["transactions"].rows[0]["payment_claimed_at"] = "2026-01-01T00:00:00+00:00"
    sb.tables["transactions"].rows[0]["payment_claimed_reference"] = "BAD-REF"
    r = c.post(f"/api/transactions/{TX}/admin-reject-payment",
               json={"reason": "reference not found at bank"},
               headers=_auth(ADMIN, role="admin"))
    assert r.status_code == 200
    assert r.json()["ok"] is True
    row = sb.tables["transactions"].rows[0]
    assert row["payment_claimed_at"] is None
    assert row["payment_claimed_reference"] is None


def test_admin_reject_wrong_state(client):
    c, sb, _ = client
    _seed_tx(sb, status="funded")
    sb.tables["transactions"].rows[0]["payment_claimed_at"] = "2026-01-01T00:00:00+00:00"
    r = c.post(f"/api/transactions/{TX}/admin-reject-payment",
               json={"reason": "test"}, headers=_auth(ADMIN, role="admin"))
    assert r.status_code == 409