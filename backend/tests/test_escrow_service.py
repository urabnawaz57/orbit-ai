# File: backend/tests/test_escrow_service.py
# Purpose: Unit tests for escrow_service (RPC-based, atomic)
# Version: 1.2.0
# Dependencies: pytest, backend.services.escrow_service

import pytest

from backend.services import escrow_helpers as helpers
from backend.services import escrow_service


# â”€â”€â”€ Validation â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
def test_validate_uuid_ok():
    helpers.validate_uuid("12345678-1234-1234-1234-123456789abc", "tx")


def test_validate_uuid_bad():
    with pytest.raises(ValueError):
        helpers.validate_uuid("not-a-uuid", "tx")


def test_validate_amount_ok():
    helpers.validate_amount(100)


def test_validate_amount_zero_and_negative():
    with pytest.raises(ValueError):
        helpers.validate_amount(0)
    with pytest.raises(ValueError):
        helpers.validate_amount(-50)


def test_validate_amount_bool_rejected():
    with pytest.raises(ValueError):
        helpers.validate_amount(True)


def test_validate_currency_ok():
    helpers.validate_currency("USD")
    helpers.validate_currency("PKR")
    helpers.validate_currency("AED")


def test_validate_currency_bad():
    with pytest.raises(ValueError):
        helpers.validate_currency("EUR")


class FakeResp:
    def __init__(self, data):
        self.data = data


class FakeQuery:
    def __init__(self, t):
        self._t = t
        self._mode = None
        self._payload = None
        self._eq = {}
        self._limit = None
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

    def limit(self, n):
        self._limit = n
        return self

    def execute(self):
        if self._mode == "select":
            rows = list(self._t.rows)
            for k, v in self._eq.items():
                rows = [r for r in rows if r.get(k) == v]
            if self._order:
                rows.sort(key=lambda r: r.get(self._order), reverse=self._order_desc)
            if self._limit:
                rows = rows[: self._limit]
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
            "transactions": FakeTable(),
            "escrows": FakeTable(),
            "audit": FakeTable(),
        }

    def table(self, n):
        return self.tables[n]

    def rpc(self, name, params):
        return FakeRPC(self, name, params)


VALID_TX = "11111111-1111-1111-1111-111111111111"
VALID_ACTOR = "22222222-2222-2222-2222-222222222222"
VALID_ESCROW = "33333333-3333-3333-3333-333333333333"


@pytest.mark.asyncio
async def test_fund_escrow_transaction_not_found():
    sb = FakeSupabase()
    result = await escrow_service.fund_escrow(sb, VALID_TX, VALID_ACTOR)
    assert result["ok"] is False
    assert result["error"] == "transaction_not_found"


@pytest.mark.asyncio
async def test_fund_escrow_wrong_state():
    sb = FakeSupabase()
    sb.tables["transactions"].rows.append(
        {"id": VALID_TX, "status": "released", "amount": 1000, "currency": "USD"}
    )
    result = await escrow_service.fund_escrow(sb, VALID_TX, VALID_ACTOR)
    assert result["ok"] is False
    assert result["error"].startswith("invalid_state")


@pytest.mark.asyncio
async def test_fund_escrow_happy_path_created():
    sb = FakeSupabase()
    sb.tables["transactions"].rows.append(
        {"id": VALID_TX, "status": "created", "amount": 5000, "currency": "USD"}
    )
    result = await escrow_service.fund_escrow(sb, VALID_TX, VALID_ACTOR)
    assert result["ok"] is True
    assert result["escrow_id"].startswith("escrow-")
    assert sb.tables["transactions"].rows[0]["status"] == "funded"


@pytest.mark.asyncio
async def test_fund_escrow_happy_path_accepted():
    sb = FakeSupabase()
    sb.tables["transactions"].rows.append(
        {"id": VALID_TX, "status": "accepted", "amount": 5000, "currency": "USD"}
    )
    result = await escrow_service.fund_escrow(sb, VALID_TX, VALID_ACTOR)
    assert result["ok"] is True
    assert sb.tables["transactions"].rows[0]["status"] == "funded"


@pytest.mark.asyncio
async def test_fund_escrow_duplicate_blocked():
    sb = FakeSupabase()
    sb.tables["transactions"].rows.append(
        {"id": VALID_TX, "status": "created", "amount": 5000, "currency": "USD"}
    )
    sb.tables["escrows"].rows.append(
        {"id": VALID_ESCROW, "transaction_id": VALID_TX, "status": "held", "amount": 5000}
    )
    result = await escrow_service.fund_escrow(sb, VALID_TX, VALID_ACTOR)
    assert result["ok"] is False
    assert result["error"] == "escrow_exists"


@pytest.mark.asyncio
async def test_release_escrow_not_found():
    sb = FakeSupabase()
    result = await escrow_service.release_escrow(sb, VALID_ESCROW, VALID_ACTOR)
    assert result["ok"] is False
    assert result["error"] == "escrow_not_found"


@pytest.mark.asyncio
async def test_release_escrow_wrong_status():
    sb = FakeSupabase()
    sb.tables["escrows"].rows.append(
        {"id": VALID_ESCROW, "transaction_id": VALID_TX, "status": "released", "amount": 1000}
    )
    result = await escrow_service.release_escrow(sb, VALID_ESCROW, VALID_ACTOR)
    assert result["ok"] is False
    assert result["error"].startswith("invalid_escrow_status")


@pytest.mark.asyncio
async def test_release_escrow_happy_path():
    sb = FakeSupabase()
    sb.tables["escrows"].rows.append(
        {"id": VALID_ESCROW, "transaction_id": VALID_TX, "status": "held", "amount": 5000}
    )
    sb.tables["transactions"].rows.append(
        {"id": VALID_TX, "status": "delivered", "amount": 5000, "currency": "USD"}
    )
    result = await escrow_service.release_escrow(sb, VALID_ESCROW, VALID_ACTOR)
    assert result["ok"] is True
    assert sb.tables["escrows"].rows[0]["status"] == "released"
    assert sb.tables["transactions"].rows[0]["status"] == "released"


@pytest.mark.asyncio
async def test_refund_escrow_happy_path():
    sb = FakeSupabase()
    sb.tables["escrows"].rows.append(
        {"id": VALID_ESCROW, "transaction_id": VALID_TX, "status": "held", "amount": 5000}
    )
    sb.tables["transactions"].rows.append(
        {"id": VALID_TX, "status": "disputed", "amount": 5000, "currency": "USD"}
    )
    result = await escrow_service.refund_escrow(
        sb, VALID_ESCROW, VALID_ACTOR, reason="buyer request"
    )
    assert result["ok"] is True
    assert sb.tables["escrows"].rows[0]["status"] == "refunded"


@pytest.mark.asyncio
async def test_refund_escrow_empty_reason():
    sb = FakeSupabase()
    result = await escrow_service.refund_escrow(
        sb, VALID_ESCROW, VALID_ACTOR, reason="  "
    )
    assert result["ok"] is False
    assert result["error"].startswith("validation")


@pytest.mark.asyncio
async def test_get_escrow_ok():
    sb = FakeSupabase()
    sb.tables["escrows"].rows.append(
        {"id": VALID_ESCROW, "transaction_id": VALID_TX, "status": "held", "amount": 5000}
    )
    result = await escrow_service.get_escrow(sb, VALID_ESCROW)
    assert result["ok"] is True
    assert result["escrow"]["id"] == VALID_ESCROW


@pytest.mark.asyncio
async def test_get_escrow_not_found():
    sb = FakeSupabase()
    result = await escrow_service.get_escrow(sb, VALID_ESCROW)
    assert result["ok"] is False