# File: backend/tests/test_compliance_persistence.py
# Purpose: Tests for compliance_persistence_service + real results endpoint
# Version: 1.0.0
# Dependencies: pytest, TestClient, unittest.mock

import pytest
from unittest.mock import MagicMock, patch
from fastapi.testclient import TestClient

from backend.main import app
from backend.services import compliance_persistence_service as cps


client = TestClient(app)


_DEFAULT_CHECKS = {
    "sanctions": {"overall": "CLEAR"},
    "country": {"overall": "CLEAR"},
    "dual_use": {"overall": "CLEAR"},
    "aml": {"overall": "CLEAR"},
    "pep": {"overall": "CLEAR"},
    "adverse_media": {"overall": "CLEAR"},
    "export_control": {"status": "CLEAR"},
}


def _result(overall="CLEAR", confidence=96.5, checks="__default__", latest_hash="a" * 64):
    if checks == "__default__":
        checks = dict(_DEFAULT_CHECKS)
    return {
        "overall": overall,
        "confidence": confidence,
        "checks": checks,
        "total_checks": 7,
        "audit_chain": [],
        "audit_chain_valid": True,
        "audit_chain_errors": [],
        "latest_hash": latest_hash,
    }


# ═══ build_row ═══
def test_build_row_valid():
    row = cps.build_row("t1", _result())
    assert row["transaction_id"] == "t1"
    assert row["overall_status"] == "CLEAR"
    assert row["confidence"] == 96.5
    assert row["sanctions_status"] == "CLEAR"
    assert row["export_control_status"] == "CLEAR"
    assert row["audit_hash"] == "a" * 64


def test_build_row_missing_tx():
    with pytest.raises(ValueError, match="missing_transaction_id"):
        cps.build_row("", _result())


def test_build_row_invalid_result():
    with pytest.raises(ValueError, match="invalid_compliance_result"):
        cps.build_row("t1", None)


def test_build_row_missing_hash():
    r = _result()
    r["latest_hash"] = ""
    with pytest.raises(ValueError, match="missing_audit_hash"):
        cps.build_row("t1", r)


def test_build_row_blocked():
    checks = {
        "sanctions": {"overall": "MATCH"},
        "country": {"overall": "CLEAR"},
        "dual_use": {"overall": "CLEAR"},
        "aml": {"overall": "CLEAR"},
        "pep": {"overall": "CLEAR"},
        "adverse_media": {"overall": "CLEAR"},
        "export_control": {"status": "CLEAR"},
    }
    row = cps.build_row("t1", _result(overall="BLOCKED", checks=checks))
    assert row["overall_status"] == "BLOCKED"
    assert row["sanctions_status"] == "MATCH"


def test_build_row_missing_check_defaults_review():
    row = cps.build_row("t1", _result(checks={}))
    assert row["sanctions_status"] == "REVIEW"


# ═══ save_compliance_result (mock client) ═══
def test_save_without_client_returns_error():
    with patch.object(cps, "_get_client", return_value=None):
        r = cps.save_compliance_result("t1", _result())
    assert r["ok"] is False
    assert r["error"] == "supabase_not_configured"


def test_save_with_mock_client():
    mock = MagicMock()
    mock.table.return_value.insert.return_value.execute.return_value = \
        MagicMock(data=[{"id": "row-123"}])
    r = cps.save_compliance_result("t1", _result(), client=mock)
    assert r["ok"] is True
    assert r["row_id"] == "row-123"
    mock.table.assert_called_with("compliance_results")


def test_save_handles_insert_failure():
    mock = MagicMock()
    mock.table.return_value.insert.return_value.execute.side_effect = \
        RuntimeError("db down")
    r = cps.save_compliance_result("t1", _result(), client=mock)
    assert r["ok"] is False
    assert r["error"] == "insert_failed"


# ═══ get_latest (mock client) ═══
def test_get_latest_no_client_returns_none():
    with patch.object(cps, "_get_client", return_value=None):
        assert cps.get_latest_compliance_result("t1") is None


def test_get_latest_with_mock_client():
    mock = MagicMock()
    chain = mock.table.return_value.select.return_value.eq.return_value
    chain.order.return_value.limit.return_value.execute.return_value = \
        MagicMock(data=[{"id": "row-1", "overall_status": "CLEAR"}])
    r = cps.get_latest_compliance_result("t1", client=mock)
    assert r["overall_status"] == "CLEAR"


def test_get_latest_empty():
    mock = MagicMock()
    chain = mock.table.return_value.select.return_value.eq.return_value
    chain.order.return_value.limit.return_value.execute.return_value = \
        MagicMock(data=[])
    assert cps.get_latest_compliance_result("t1", client=mock) is None


# ═══ API /results ═══
def test_results_endpoint_returns_null_when_no_client():
    with patch.object(cps, "_get_client", return_value=None):
        r = client.get("/api/compliance/tx-1/results")
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is True
    assert body["result"] is None
    assert "no_compliance_result_yet" in body["message"]


# ═══ API check auto-save (with mock client) ═══
def test_check_autosave_when_tx_present():
    mock = MagicMock()
    mock.table.return_value.insert.return_value.execute.return_value = \
        MagicMock(data=[{"id": "row-1"}])
    with patch.object(cps, "_get_client", return_value=mock):
        r = client.post("/api/compliance/check/tx-1",
                        json={"fields": {
                            "buyer_name": "Acme",
                            "seller_name": "Global",
                            "buyer_address": "Dubai, AE",
                            "seller_address": "Karachi, PK",
                            "hs_code": "610910",
                            "total_invoice_amount": 50000,
                        }})
    assert r.status_code == 200
    body = r.json()
    assert body["saved"] is True


def test_check_no_save_when_flag_false():
    r = client.post("/api/compliance/check", json={
        "fields": {"buyer_name": "Acme",
                   "buyer_address": "Dubai, AE",
                   "seller_address": "Karachi, PK"},
        "save": False,
    })
    assert r.status_code == 200
    assert r.json()["saved"] is False


def test_check_no_tx_no_save():
    r = client.post("/api/compliance/check", json={
        "fields": {"buyer_name": "Acme",
                   "buyer_address": "Dubai, AE",
                   "seller_address": "Karachi, PK"},
    })
    assert r.status_code == 200
    assert r.json()["saved"] is False
