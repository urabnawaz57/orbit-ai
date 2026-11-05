# File: backend/tests/test_escrow_api.py
# Purpose: 360-degree tests for escrow API (manual mode â†’ admin-only fund)
# Version: 1.0.3
# Dependencies: pytest, fastapi, backend.api.escrow

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.api import escrow as escrow_api
from backend.auth import jwt_handler
from backend.middleware import rate_limit as rl
from backend.services import escrow_service


class FakeResp:
    def __init__(self, data):
        self.data = data


class FakeQuery:
    def __init__(self, t):
        self._t = t
        self._mode = None
        self._payload = None
        self._eq = {}
        self._order = None
        self._order_desc = False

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
        self._order = k
        self._order_desc = desc
        return self

    def limit(self, _):
        return self

    def execute(self):
        if self._mode == "select":
            rows = list(self._t.rows)
            for k, v in self._eq.items():
                rows = [r for r in rows if r.get(k) == v]
            if self._order:
                rows.sort(key=lambda r: r.get(self._order), reverse=self._order_desc)
            return FakeResp(rows)
        if self._mode == "insert":
            row = dict(self._payload)
            row.setdefault("id", f"auto-{len(self._t.rows)+1}")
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


class FakeRPC:
    VALID_FUND_STATES = ("created", "accepted")

    def __init__(self, sb, name, params):
        self.sb = sb
        self.name = name
        self.params = params

    def execute(self):
        if self.name == "fund_escrow_atomic":
            return FakeResp(self._fund())
        if self.name == "release_escrow_atomic":
            return FakeResp(self._release())
        if self.name == "refund_escrow_atomic":
            return FakeResp(self._refund())
        return FakeResp({"ok": False, "error": "unknown_rpc"})

    def _latest_hash(self):
        rows = self.sb.tables["audit"].rows
        return rows[-1]["hash"] if rows else "0" * 64

    def _fund(self):
        p = self.params
        txs = self.sb.tables["transactions"].rows
        tx = next((t for t in txs if t["id"] == p["p_transaction_id"]), None)
        if not tx:
            return {"ok": False, "error": "transaction_not_found"}
        if tx["status"] not in self.VALID_FUND_STATES:
            return {"ok": False, "error": f"invalid_state:{tx['status']}"}
        escrows = self.sb.tables["escrows"].rows
        if any(e["transaction_id"] == p["p_transaction_id"] for e in escrows):
            return {"ok": False, "error": "escrow_exists"}
        if self._latest_hash() != p["p_audit_previous_hash"]:
            return {"ok": False, "error": "audit_chain_conflict"}
        eid = f"escrow-{len(escrows)+1}"
        escrows.append({
            "id": eid,
            "transaction_id": p["p_transaction_id"],
            "amount": tx["amount"],
            "status": "held",
            "payment_provider": p["p_payment_provider"],
            "payment_provider_id": p["p_payment_provider_id"],
            "bank_reference": p["p_bank_reference"],
        })
        tx["status"] = "funded"
        self.sb.tables["audit"].rows.append({
            "id": len(self.sb.tables["audit"].rows) + 1,
            "transaction_id": tx["id"],
            "actor_id": p["p_actor_id"],
            "action": "escrow_held",
            "payload": p["p_audit_payload"],
            "hash": p["p_audit_hash"],
            "previous_hash": p["p_audit_previous_hash"],
            "created_at": p["p_created_at"],
        })
        return {"ok": True, "escrow_id": eid}

    def _release(self):
        p = self.params
        escrows = self.sb.tables["escrows"].rows
        esc = next((e for e in escrows if e["id"] == p["p_escrow_id"]), None)
        if not esc:
            return {"ok": False, "error": "escrow_not_found"}
        if esc["status"] != "held":
            return {"ok": False, "error": f"invalid_escrow_status:{esc['status']}"}
        txs = self.sb.tables["transactions"].rows
        tx = next((t for t in txs if t["id"] == esc["transaction_id"]), None)
        if not tx:
            return {"ok": False, "error": "transaction_not_found"}
        if tx["status"] not in ("delivered", "disputed"):
            return {"ok": False, "error": f"invalid_transaction_state:{tx['status']}"}
        if self._latest_hash() != p["p_audit_previous_hash"]:
            return {"ok": False, "error": "audit_chain_conflict"}
        esc["status"] = "released"
        tx["status"] = "released"
        self.sb.tables["audit"].rows.append({
            "id": len(self.sb.tables["audit"].rows) + 1,
            "transaction_id": tx["id"],
            "actor_id": p["p_actor_id"],
            "action": "escrow_released",
            "payload": p["p_audit_payload"],
            "hash": p["p_audit_hash"],
            "previous_hash": p["p_audit_previous_hash"],
            "created_at": p["p_created_at"],
        })
        return {"ok": True, "escrow_id": esc["id"], "amount": esc["amount"]}

    def _refund(self):
        p = self.params
        escrows = self.sb.tables["escrows"].rows
        esc = next((e for e in escrows if e["id"] == p["p_escrow_id"]), None)
        if not esc:
            return {"ok": False, "error": "escrow_not_found"}
        if esc["status"] != "held":
            return {"ok": False, "error": f"invalid_escrow_status:{esc['status']}"}
        txs = self.sb.tables["transactions"].rows
        tx = next((t for t in txs if t["id"] == esc["transaction_id"]), None)
        if not tx:
            return {"ok": False, "error": "transaction_not_found"}
        if tx["status"] not in ("disputed", "delivered", "funded", "shipped", "accepted"):
            return {"ok": False, "error": f"invalid_transaction_state:{tx['status']}"}
        if self._latest_hash() != p["p_audit_previous_hash"]:
            return {"ok": False, "error": "audit_chain_conflict"}
        esc["status"] = "refunded"
        tx["status"] = "refunded"
        self.sb.tables["audit"].rows.append({
            "id": len(self.sb.tables["audit"].rows) + 1,
            "transaction_id": tx["id"],
            "actor_id": p["p_actor_id"],
            "action": "escrow_refunded",
            "payload": p["p_audit_payload"],
            "hash": p["p_audit_hash"],
            "previous_hash": p["p_audit_previous_hash"],
            "created_at": p["p_created_at"],
        })
        return {"ok": True, "escrow_id": esc["id"], "amount": esc["amount"]}


class FakeSupabase:
    def __init__(self):
        self.tables = {
            "users": FakeTable(),
            "transactions": FakeTable(),
            "escrows": FakeTable(),
            "audit": FakeTable(),
        }

    def table(self, n):
        return self.tables[n]

    def rpc(self, name, params):
        return FakeRPC(self, name, params)


BUYER = "11111111-1111-1111-1111-111111111111"
SELLER = "22222222-2222-2222-2222-222222222222"
OTHER = "33333333-3333-3333-3333-333333333333"
TX = "44444444-4444-4444-4444-444444444444"
ESC = "55555555-5555-5555-5555-555555555555"
ADMIN = "66666666-6666-6666-6666-666666666666"


@pytest.fixture
def client(monkeypatch):
    rl.reset_buckets()
    app = FastAPI()
    app.include_router(escrow_api.router)

    fake_sb = FakeSupabase()
    app.dependency_overrides[escrow_api.get_supabase] = lambda: fake_sb

    async def noop(*a, **kw):
        return None
    monkeypatch.setattr(escrow_api, "notify_escrow_funded", noop)
    monkeypatch.setattr(escrow_api, "notify_escrow_released", noop)
    monkeypatch.setattr(escrow_api, "notify_escrow_refunded", noop)

    async def fake_build_audit(*args, **kwargs):
        return {
            "hash": "a" * 64,
            "previous_hash": "0" * 64,
            "payload": {},
            "created_at": "2026-01-01T00:00:00+00:00",
        }
    monkeypatch.setattr(escrow_service, "_build_audit", fake_build_audit)

    return TestClient(app), fake_sb


def _token(uid, role=None):
    extra = {"role": role} if role else None
    return jwt_handler.create_access_token(uid, "u@e.com", extra=extra)["token"]


def _auth(uid, role=None):
    return {"Authorization": f"Bearer {_token(uid, role)}"}


def _seed_tx(sb, status="created", buyer=BUYER, seller=SELLER, amount=5000):
    sb.tables["transactions"].rows.append({
        "id": TX, "buyer_id": buyer, "seller_id": seller,
        "amount": amount, "currency": "USD", "status": status,
        "created_at": "2026-01-01T00:00:00+00:00",
    })


def _seed_escrow(sb, status="held"):
    sb.tables["escrows"].rows.append({
        "id": ESC, "transaction_id": TX, "amount": 5000,
        "status": status, "payment_provider": "manual",
    })


def _seed_users(sb):
    sb.tables["users"].rows.append({"id": BUYER, "email": "b@t.com", "full_name": "Buyer"})
    sb.tables["users"].rows.append({"id": SELLER, "email": "s@t.com", "full_name": "Seller"})


# â”€â”€â”€ Fund tests (manual mode â†’ admin only) â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
def test_fund_unauthorized(client):
    c, _ = client
    r = c.post(f"/api/escrow/fund/{TX}", json={})
    assert r.status_code == 401


def test_fund_manual_mode_buyer_blocked(client):
    c, sb = client
    _seed_tx(sb, status="created")
    r = c.post(f"/api/escrow/fund/{TX}", json={}, headers=_auth(BUYER))
    assert r.status_code == 403
    assert r.json()["detail"] == "manual_mode_requires_admin_confirmation"


def test_fund_manual_mode_seller_blocked(client):
    c, sb = client
    _seed_tx(sb, status="created")
    r = c.post(f"/api/escrow/fund/{TX}", json={}, headers=_auth(SELLER))
    assert r.status_code == 403


def test_fund_manual_mode_admin_allowed(client):
    c, sb = client
    _seed_tx(sb, status="accepted")
    _seed_users(sb)
    r = c.post(f"/api/escrow/fund/{TX}", json={"bank_reference": "REF-XYZ"},
               headers=_auth(ADMIN, role="admin"))
    assert r.status_code == 201
    assert r.json()["ok"] is True
    assert sb.tables["transactions"].rows[0]["status"] == "funded"


def test_fund_transaction_not_found_admin(client):
    c, _ = client
    r = c.post(f"/api/escrow/fund/{TX}", json={}, headers=_auth(ADMIN, role="admin"))
    assert r.status_code == 404


def test_fund_wrong_state_admin(client):
    c, sb = client
    _seed_tx(sb, status="released")
    r = c.post(f"/api/escrow/fund/{TX}", json={}, headers=_auth(ADMIN, role="admin"))
    assert r.status_code == 409


def test_fund_duplicate_admin(client):
    c, sb = client
    _seed_tx(sb, status="accepted")
    _seed_escrow(sb, status="held")
    r = c.post(f"/api/escrow/fund/{TX}", json={}, headers=_auth(ADMIN, role="admin"))
    assert r.status_code == 409
    assert r.json()["detail"] == "escrow_exists"


# â”€â”€â”€ Release â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
def test_release_escrow_not_found(client):
    c, _ = client
    r = c.post(f"/api/escrow/release/{ESC}", headers=_auth(BUYER))
    assert r.status_code == 404


def test_release_only_participant(client):
    c, sb = client
    _seed_tx(sb, status="delivered")
    _seed_escrow(sb, status="held")
    r = c.post(f"/api/escrow/release/{ESC}", headers=_auth(OTHER))
    assert r.status_code == 403


def test_release_wrong_status(client):
    c, sb = client
    _seed_tx(sb, status="delivered")
    _seed_escrow(sb, status="released")
    r = c.post(f"/api/escrow/release/{ESC}", headers=_auth(BUYER))
    assert r.status_code == 409


def test_release_happy_buyer(client):
    c, sb = client
    _seed_tx(sb, status="delivered")
    _seed_escrow(sb, status="held")
    _seed_users(sb)
    r = c.post(f"/api/escrow/release/{ESC}", headers=_auth(BUYER))
    assert r.status_code == 200
    assert r.json()["status"] == "released"


def test_release_admin(client):
    c, sb = client
    _seed_tx(sb, status="delivered")
    _seed_escrow(sb, status="held")
    _seed_users(sb)
    r = c.post(f"/api/escrow/release/{ESC}", headers=_auth(ADMIN, role="admin"))
    assert r.status_code == 200


# â”€â”€â”€ Refund â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
def test_refund_admin_only(client):
    c, sb = client
    _seed_tx(sb, status="disputed")
    _seed_escrow(sb, status="held")
    r = c.post(f"/api/escrow/refund/{ESC}", json={"reason": "buyer request"},
               headers=_auth(BUYER))
    assert r.status_code == 403


def test_refund_short_reason(client):
    c, sb = client
    _seed_tx(sb, status="disputed")
    _seed_escrow(sb, status="held")
    r = c.post(f"/api/escrow/refund/{ESC}", json={"reason": "x"},
               headers=_auth(ADMIN, role="admin"))
    assert r.status_code == 422


def test_refund_happy_admin(client):
    c, sb = client
    _seed_tx(sb, status="disputed")
    _seed_escrow(sb, status="held")
    _seed_users(sb)
    r = c.post(f"/api/escrow/refund/{ESC}", json={"reason": "buyer request"},
               headers=_auth(ADMIN, role="admin"))
    assert r.status_code == 200
    assert r.json()["status"] == "refunded"


# â”€â”€â”€ Get â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
def test_get_not_found(client):
    c, _ = client
    r = c.get(f"/api/escrow/{ESC}", headers=_auth(BUYER))
    assert r.status_code == 404


def test_get_forbidden(client):
    c, sb = client
    _seed_tx(sb, status="funded")
    _seed_escrow(sb, status="held")
    r = c.get(f"/api/escrow/{ESC}", headers=_auth(OTHER))
    assert r.status_code == 403


def test_get_ok(client):
    c, sb = client
    _seed_tx(sb, status="funded")
    _seed_escrow(sb, status="held")
    r = c.get(f"/api/escrow/{ESC}", headers=_auth(BUYER))
    assert r.status_code == 200
    assert r.json()["escrow"]["id"] == ESC


def test_get_by_tx_ok(client):
    c, sb = client
    _seed_tx(sb, status="funded")
    _seed_escrow(sb, status="held")
    r = c.get(f"/api/escrow/by-transaction/{TX}", headers=_auth(SELLER))
    assert r.status_code == 200
    assert r.json()["escrow"]["transaction_id"] == TX