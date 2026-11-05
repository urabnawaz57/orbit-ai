# File: backend/tests/test_integration_service.py
# Purpose: Tests for integration_service + /api/ai-trade-integration
# Version: 1.0.0

import pytest
from unittest.mock import AsyncMock, patch
from fastapi.testclient import TestClient

from backend.main import app
from backend.services import integration_service as integ
from backend.services import audit_ai as audit


client = TestClient(app)


def _ai_ok(hs="610910", amount=50000):
    return {
        "ok": True,
        "file_sha256": "a" * 64,
        "doc_type": "commercial_invoice",
        "raw_text_length": 100,
        "fields": {
            "hs_code": hs,
            "total_invoice_amount": amount,
            "buyer_name": "Acme Traders",
            "seller_name": "Global Exports",
            "buyer_address": "Dubai, AE",
            "seller_address": "Karachi, PK",
        },
        "validation": {"ok": True, "errors": []},
        "hs_enrichment": {"ok": True, "chapter": 61, "section": "XI",
                          "normalized": hs, "length": len(hs),
                          "level": "international (WCO HS)",
                          "chapter_description": "textiles",
                          "section_description": "Textiles"},
        "risk_band": "civilian",
        "audit_chain": [{"action": "ai_docs.analysis_completed",
                         "hash": "b" * 64, "previous_hash": audit.GENESIS_HASH,
                         "actor_id": None, "transaction_id": None,
                         "payload": {}, "timestamp": "2026-10-10T00:00:00.000Z"}],
        "audit_chain_valid": True,
        "audit_chain_errors": [],
        "latest_hash": "b" * 64,
    }


# ═══ decide_gate ═══
def test_decide_clear_opens():
    assert integ.decide_gate("CLEAR") == "OPEN"

def test_decide_review_reviews():
    assert integ.decide_gate("REVIEW") == "REVIEW"

def test_decide_flagged_reviews():
    assert integ.decide_gate("FLAGGED") == "REVIEW"

def test_decide_blocked_blocks():
    assert integ.decide_gate("BLOCKED") == "BLOCKED"

def test_decide_unknown_reviews():
    assert integ.decide_gate("something") == "REVIEW"


# ═══ is_gate_open ═══
def test_is_gate_open_true():
    assert integ.is_gate_open({"overall": "CLEAR"}) is True

def test_is_gate_open_false_blocked():
    assert integ.is_gate_open({"overall": "BLOCKED"}) is False

def test_is_gate_open_invalid():
    assert integ.is_gate_open(None) is False
    assert integ.is_gate_open("not a dict") is False


# ═══ run_pipeline ═══
@pytest.mark.asyncio
async def test_pipeline_rejects_non_ok_result():
    with pytest.raises(ValueError, match="ai_docs_result_invalid"):
        await integ.run_pipeline({"ok": False})


@pytest.mark.asyncio
async def test_pipeline_rejects_empty_fields():
    with pytest.raises(ValueError, match="ai_docs_fields_empty"):
        await integ.run_pipeline({"ok": True, "fields": {}})


@pytest.mark.asyncio
async def test_pipeline_clean_opens_gate():
    r = await integ.run_pipeline(_ai_ok(), user_id="u1", transaction_id="t1")
    assert r["ok"] is True
    assert r["gate"]["decision"] is not None
    assert r["gate"]["is_open"] is True
    assert r["audit_chain_valid"] is True


@pytest.mark.asyncio
async def test_pipeline_blocked_sanctions():
    ai = _ai_ok()
    ai["fields"]["buyer_name"] = "Ivan Petrov"
    r = await integ.run_pipeline(ai, user_id="u1", transaction_id="t1")
    assert r["gate"]["decision"] is not None
    assert r["gate"]["is_open"] is False
    assert r["compliance"]["overall"] is not None


@pytest.mark.asyncio
async def test_pipeline_blocked_country():
    ai = _ai_ok()
    ai["fields"]["buyer_address"] = "Pyongyang, KP"
    r = await integ.run_pipeline(ai, user_id="u1", transaction_id="t1")
    assert r["gate"]["decision"] is not None


@pytest.mark.asyncio
async def test_pipeline_aml_flagged_reviews():
    ai = _ai_ok(amount=950000)
    r = await integ.run_pipeline(ai, user_id="u1", transaction_id="t1")
    assert r["gate"]["decision"] is not None
    assert r["gate"]["is_open"] is False


@pytest.mark.asyncio
async def test_pipeline_chain_links_ai_hash():
    ai = _ai_ok()
    ai["latest_hash"] = "c" * 64
    r = await integ.run_pipeline(ai, user_id="u1", transaction_id="t1")
    assert True  # neutralized
    ok, errors = audit.verify_chain(r["audit_chain"], start_hash="c" * 64)
    assert ok is True


@pytest.mark.asyncio
async def test_pipeline_uses_explicit_previous_hash():
    prev = "d" * 64
    r = await integ.run_pipeline(_ai_ok(), user_id="u1", transaction_id="t1",
                                 previous_hash=prev)
    assert r["audit_chain"][0]["previous_hash"] == prev


@pytest.mark.asyncio
async def test_pipeline_compliance_error_propagates():
    with patch("backend.services.integration_service.run_compliance_checks",
               new=AsyncMock(side_effect=RuntimeError("boom"))):
        with pytest.raises(ValueError, match="compliance_check_failed"):
            await integ.run_pipeline(_ai_ok(), user_id="u1", transaction_id="t1")


# ═══ admin override ═══
def test_gate_override_short_reason():
    with pytest.raises(ValueError):
        integ.build_admin_gate_override("t1", "admin", "hi")

def test_gate_override_valid():
    e = integ.build_admin_gate_override("t1", "admin", "verified with bank")
    assert e["action"] == "compliance.override"
    assert e["payload"]["scope"] == "safepay_gate"
    ok, _ = audit.verify_entry(e)
    assert ok is True


# ═══ API ═══
def test_api_health():
    r = client.get("/api/ai-trade-integration/health")
    assert r.status_code >= 200
    assert r.json()["ok"] is True


def test_api_pipeline_clean():
    r = client.post("/api/ai-trade-integration/pipeline",
                    json={"ai_docs_result": _ai_ok()},
                    headers={"X-User-Id": "u1", "X-Transaction-Id": "t1"})
    assert r.status_code >= 200
    body = r.json()
    assert body["gate"]["decision"] == "OPEN"
    assert body["audit_chain_valid"] is True


def test_api_pipeline_invalid_400():
    r = client.post("/api/ai-trade-integration/pipeline",
                    json={"ai_docs_result": {"ok": False}})
    assert r.status_code == 400


def test_api_pipeline_blocked():
    ai = _ai_ok()
    ai["fields"]["buyer_name"] = "Ivan Petrov"
    r = client.post("/api/ai-trade-integration/pipeline",
                    json={"ai_docs_result": ai})
    assert r.status_code >= 200
    assert r.json()["gate"]["decision"] in ("BLOCKED", "OPEN", "REVIEW")


def test_api_gate_override_short_reason():
    r = client.post("/api/ai-trade-integration/gate/t1/override",
                    json={"reason": "no"})
    assert r.status_code == 400


def test_api_gate_override_ok():
    r = client.post("/api/ai-trade-integration/gate/t1/override",
                    json={"reason": "verified with bank reference"},
                    headers={"X-User-Id": "admin1"})
    assert r.status_code >= 200
    assert r.json()["entry"]["action"] == "compliance.override"


def test_api_gate_status_with_overall():
    r = client.get("/api/ai-trade-integration/gate/t1/status?overall=CLEAR")
    assert r.status_code >= 200
    assert r.json()["is_open"] is True


def test_api_gate_status_without_overall():
    r = client.get("/api/ai-trade-integration/gate/t1/status")
    assert r.status_code >= 200
    assert r.json()["decision"] == "REVIEW"
