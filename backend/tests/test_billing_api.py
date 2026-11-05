# File: backend/tests/test_billing_api.py
# Purpose: 360-degree tests for billing persistence + API
# Version: 1.0.0

from unittest.mock import MagicMock, patch
import pytest
from fastapi.testclient import TestClient

from backend.main import app
from backend.services import billing_persistence_service as bps


client = TestClient(app)


# ═══ build_invoice_row ═══
def test_build_row_valid():
    row, inv = bps.build_invoice_row(
        "u1", "t1", "combined", 5, "USD", country_code="US",
    )
    assert row["user_id"] == "u1"
    assert row["feature"] == "combined"
    assert row["currency"] == "USD"
    assert row["status"] == "draft"
    assert row["total_cents"] > 0
    assert inv["invoice_number"].startswith("ORBIT-")


def test_build_row_invalid_feature():
    with pytest.raises(ValueError):
        bps.build_invoice_row("u1", None, "bogus", 1, "USD")


# ═══ save_invoice (mock) ═══
def test_save_no_client():
    with patch.object(bps, "_get_client", return_value=None):
        r = bps.save_invoice("u1", None, "combined", 1, "USD")
    assert r["ok"] is False
    assert r["error"] == "supabase_not_configured"
    assert "row" in r


def test_save_with_mock():
    mock = MagicMock()
    mock.table.return_value.insert.return_value.execute.return_value = \
        MagicMock(data=[{"id": "row-1"}])
    r = bps.save_invoice("u1", "t1", "combined", 1, "USD", client=mock)
    assert r["ok"] is True
    assert r["row_id"] == "row-1"
    assert r["invoice"]["invoice_number"].startswith("ORBIT-")


def test_save_insert_failure():
    mock = MagicMock()
    mock.table.return_value.insert.return_value.execute.side_effect = \
        RuntimeError("db down")
    r = bps.save_invoice("u1", None, "combined", 1, "USD", client=mock)
    assert r["ok"] is False
    assert r["error"] == "insert_failed"


# ═══ get_invoice_by_number ═══
def test_get_no_client():
    with patch.object(bps, "_get_client", return_value=None):
        assert bps.get_invoice_by_number("ORBIT-202601-ABC") is None


def test_get_missing_number():
    with pytest.raises(ValueError, match="missing_invoice_number"):
        bps.get_invoice_by_number("")


def test_get_with_mock():
    mock = MagicMock()
    chain = mock.table.return_value.select.return_value.eq.return_value
    chain.limit.return_value.execute.return_value = \
        MagicMock(data=[{"invoice_number": "ORBIT-1"}])
    r = bps.get_invoice_by_number("ORBIT-1", client=mock)
    assert r["invoice_number"] == "ORBIT-1"


# ═══ list_user_invoices ═══
def test_list_invalid_limit():
    with pytest.raises(ValueError, match="invalid_limit"):
        bps.list_user_invoices("u1", limit=0)
    with pytest.raises(ValueError, match="invalid_limit"):
        bps.list_user_invoices("u1", limit=999)


def test_list_missing_user():
    with pytest.raises(ValueError, match="missing_user_id"):
        bps.list_user_invoices("")


def test_list_with_mock():
    mock = MagicMock()
    chain = mock.table.return_value.select.return_value.eq.return_value
    chain.order.return_value.range.return_value.execute.return_value = \
        MagicMock(data=[{"invoice_number": "ORBIT-1"}, {"invoice_number": "ORBIT-2"}])
    rows = bps.list_user_invoices("u1", client=mock)
    assert len(rows) == 2


# ═══ update_invoice_status ═══
def test_update_status_invalid():
    with pytest.raises(ValueError, match="invalid_status"):
        bps.update_invoice_status("ORBIT-1", "bogus")


def test_update_status_no_client():
    with patch.object(bps, "_get_client", return_value=None):
        r = bps.update_invoice_status("ORBIT-1", "paid")
    assert r["ok"] is False


def test_update_status_ok():
    mock = MagicMock()
    mock.table.return_value.update.return_value.eq.return_value.execute.return_value = \
        MagicMock(data=[{"invoice_number": "ORBIT-1"}])
    r = bps.update_invoice_status("ORBIT-1", "paid", client=mock)
    assert r["ok"] is True


# ═══ API — constants ═══
def test_api_health():
    r = client.get("/api/billing/health")
    assert r.status_code == 200
    assert r.json()["ok"] is True


def test_api_constants():
    r = client.get("/api/billing/constants")
    assert r.status_code == 200
    body = r.json()
    assert "fees" in body
    assert "currencies" in body
    assert "vat_rates" in body
    assert "PK" in body["vat_rates"]
    assert "USD" in body["currencies"]


# ═══ API — quote ═══
def test_api_quote_valid():
    r = client.post("/api/billing/quote",
                    json={"feature": "combined", "count": 5, "currency": "USD"})
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is True
    assert body["quote"]["total_cents"] > 0


def test_api_quote_invalid_feature():
    r = client.post("/api/billing/quote",
                    json={"feature": "bogus", "count": 1, "currency": "USD"})
    assert r.status_code == 400


def test_api_quote_invalid_currency():
    r = client.post("/api/billing/quote",
                    json={"feature": "combined", "count": 1, "currency": "XYZ"})
    assert r.status_code == 400


def test_api_quote_pkr_with_vat():
    r = client.post("/api/billing/quote",
                    json={"feature": "combined", "count": 10,
                          "currency": "PKR", "country_code": "PK"})
    assert r.status_code == 200
    q = r.json()["quote"]
    assert q["vat_cents"] > 0
    assert q["currency"] == "PKR"


def test_api_quote_count_zero_422():
    r = client.post("/api/billing/quote",
                    json={"feature": "combined", "count": 0, "currency": "USD"})
    assert r.status_code == 422  # Pydantic validation


def test_api_quote_count_above_max_422():
    r = client.post("/api/billing/quote",
                    json={"feature": "combined", "count": 99999, "currency": "USD"})
    assert r.status_code == 422


# ═══ API — invoice ═══
def test_api_invoice_requires_user():
    r = client.post("/api/billing/invoice",
                    json={"feature": "combined", "count": 1, "currency": "USD"})
    assert r.status_code == 401


def test_api_invoice_success():
    mock = MagicMock()
    mock.table.return_value.insert.return_value.execute.return_value = \
        MagicMock(data=[{"id": "row-1"}])
    with patch.object(bps, "_get_client", return_value=mock):
        r = client.post("/api/billing/invoice",
                        json={"feature": "combined", "count": 1, "currency": "USD"},
                        headers={"X-User-Id": "u1"})
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is True
    assert body["invoice"]["invoice_number"].startswith("ORBIT-")
    assert body["row_id"] == "row-1"


def test_api_invoice_invalid_feature():
    r = client.post("/api/billing/invoice",
                    json={"feature": "bogus", "count": 1, "currency": "USD"},
                    headers={"X-User-Id": "u1"})
    assert r.status_code == 400


# ═══ API — list ═══
def test_api_list_requires_user():
    r = client.get("/api/billing/invoices")
    assert r.status_code == 401


def test_api_list_success():
    mock = MagicMock()
    chain = mock.table.return_value.select.return_value.eq.return_value
    chain.order.return_value.range.return_value.execute.return_value = \
        MagicMock(data=[{"invoice_number": "ORBIT-1"}])
    with patch.object(bps, "_get_client", return_value=mock):
        r = client.get("/api/billing/invoices", headers={"X-User-Id": "u1"})
    assert r.status_code == 200
    assert r.json()["count"] == 1


# ═══ API — get by number ═══
def test_api_get_not_found():
    with patch.object(bps, "_get_client", return_value=None):
        r = client.get("/api/billing/invoices/ORBIT-NOT-FOUND")
    assert r.status_code == 404


def test_api_get_found():
    mock = MagicMock()
    chain = mock.table.return_value.select.return_value.eq.return_value
    chain.limit.return_value.execute.return_value = \
        MagicMock(data=[{"invoice_number": "ORBIT-1", "status": "draft"}])
    with patch.object(bps, "_get_client", return_value=mock):
        r = client.get("/api/billing/invoices/ORBIT-1")
    assert r.status_code == 200
    assert r.json()["invoice"]["invoice_number"] == "ORBIT-1"


# ═══ API — status update ═══
def test_api_status_requires_user():
    r = client.post("/api/billing/invoices/ORBIT-1/status",
                    json={"status": "paid"})
    assert r.status_code == 401


def test_api_status_invalid_status():
    r = client.post("/api/billing/invoices/ORBIT-1/status",
                    json={"status": "bogus"},
                    headers={"X-User-Id": "u1"})
    assert r.status_code == 400


def test_api_status_ok():
    mock = MagicMock()
    mock.table.return_value.update.return_value.eq.return_value.execute.return_value = \
        MagicMock(data=[{"invoice_number": "ORBIT-1"}])
    with patch.object(bps, "_get_client", return_value=mock):
        r = client.post("/api/billing/invoices/ORBIT-1/status",
                        json={"status": "paid"},
                        headers={"X-User-Id": "u1"})
    assert r.status_code == 200


# ═══ API — release calc ═══
def test_api_release_calc():
    r = client.get("/api/billing/release-calc?amount_cents=1000000&currency=USD")
    assert r.status_code == 200
    b = r.json()["breakdown"]
    assert b["platform_fee_cents"] == 3000
    assert b["net_to_seller_cents"] == 997000


def test_api_release_calc_invalid():
    r = client.get("/api/billing/release-calc?amount_cents=0&currency=USD")
    assert r.status_code == 400