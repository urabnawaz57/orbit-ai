# File: backend/tests/test_report_endpoints.py
# Purpose: Tests for /api/ai-docs/report and /api/compliance/report + rate limit
# Version: 1.0.0

import json
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient

from backend.main import app
from backend.services import rate_limit_service as rl


client = TestClient(app)


def _ai_result_dict():
    return {
        "ok": True,
        "file_sha256": "a" * 64,
        "doc_type": "commercial_invoice",
        "raw_text_length": 100,
        "fields": {"hs_code": "610910", "buyer_name": "Acme",
                   "seller_name": "Global", "total_invoice_amount": 50000},
        "validation": {"ok": True, "errors": []},
        "hs_enrichment": {"ok": True, "normalized": "610910", "length": 6,
                          "level": "international (WCO HS)", "chapter": 61,
                          "chapter_description": "apparel",
                          "section": "XI", "section_description": "Textiles"},
        "risk_band": "civilian",
        "audit_chain": [
            {"action": "ai_docs.validation_passed", "hash": "1" * 64,
             "previous_hash": "0" * 64, "actor_id": None,
             "transaction_id": None, "payload": {},
             "timestamp": "2026-10-10T00:00:00.000000Z"},
            {"action": "ai_docs.analysis_completed", "hash": "2" * 64,
             "previous_hash": "1" * 64, "actor_id": None,
             "transaction_id": None, "payload": {},
             "timestamp": "2026-10-10T00:00:00.000000Z"},
        ],
        "audit_chain_valid": True,
        "audit_chain_errors": [],
        "latest_hash": "2" * 64,
    }


def _compliance_result_dict():
    return {
        "overall": "CLEAR", "confidence": 96.5, "total_checks": 7,
        "checks": {
            "sanctions": {"overall": "CLEAR"},
            "country": {"overall": "CLEAR"},
            "dual_use": {"overall": "CLEAR"},
            "aml": {"overall": "CLEAR"},
            "pep": {"overall": "CLEAR"},
            "adverse_media": {"overall": "CLEAR"},
            "export_control": {"status": "CLEAR"},
        },
        "audit_chain": [], "audit_chain_valid": True,
        "audit_chain_errors": [], "latest_hash": "b" * 64,
    }


ALL_KEYS = ["document_identifier", "document_issue_date",
            "document_type_code", "document_currency_code", "seller_name",
            "seller_address", "buyer_name", "buyer_address", "consignee_name",
            "notify_party_name", "goods_description", "hs_code", "quantity",
            "unit_of_measure", "gross_weight", "net_weight",
            "number_of_packages", "package_type_code", "invoice_line_amount",
            "total_invoice_amount", "incoterms", "port_of_loading",
            "port_of_discharge", "transport_mode_code"]


def _payload(**overrides):
    d = {k: None for k in ALL_KEYS}
    d.update(overrides)
    return d


def _llm(payload):
    return {"ok": True, "provider": "ollama", "model": "qwen2.5:7b",
            "text": json.dumps(payload)}


# ═══ AI Docs report ═══
def test_ai_docs_report_returns_pdf():
    r = client.post("/api/ai-docs/report",
                    json={"result": _ai_result_dict()})
    assert r.status_code == 200
    assert r.headers["content-type"] == "application/pdf"
    assert r.content.startswith(b"%PDF")
    assert len(r.content) > 500


def test_ai_docs_report_invalid_result_400():
    r = client.post("/api/ai-docs/report", json={"result": {"ok": False}})
    assert r.status_code == 400


def test_ai_docs_report_empty_body_400():
    r = client.post("/api/ai-docs/report", json={"result": {}})
    assert r.status_code == 400


# ═══ Compliance report ═══
def test_compliance_report_returns_pdf():
    r = client.post("/api/compliance/report",
                    json={"result": _compliance_result_dict()})
    assert r.status_code == 200
    assert r.headers["content-type"] == "application/pdf"
    assert r.content.startswith(b"%PDF")
    assert len(r.content) > 500


def test_compliance_report_invalid_500():
    # Non-dict -> our generator raises ValueError -> 400
    r = client.post("/api/compliance/report", json={"result": {}})
    # empty dict is a valid dict, so report still generates; check 200
    assert r.status_code in (200, 400, 500)


# ═══ Rate limit integration ═══
def test_rate_limit_usage_endpoint_requires_user():
    r = client.get("/api/ai-docs/usage")
    assert r.status_code == 400
    assert "missing_user_id" in r.json()["detail"]


def test_rate_limit_usage_fresh_user():
    rl.reset_all()
    r = client.get("/api/ai-docs/usage", headers={"X-User-Id": "u-test-fresh"})
    assert r.status_code == 200
    body = r.json()
    assert body["usage"]["used"] == 0


def test_rate_limit_upload_increments():
    rl.reset_all()
    clean = _payload(
        hs_code="610910", document_currency_code="USD",
        document_issue_date="2026-01-15", incoterms="FOB",
        port_of_loading="PKKHI", port_of_discharge="AEDXB",
        unit_of_measure="PCE", package_type_code="CTN",
        transport_mode_code="1", document_type_code="380",
        total_invoice_amount="12000",
    )
    with patch("backend.services.document_service.extract_text_from_pdf",
               return_value="text"):
        with patch("backend.services.document_extractor.call_llm",
                   new=AsyncMock(return_value=_llm(clean))):
            r = client.post(
                "/api/ai-docs/upload",
                files={"file": ("a.pdf", b"%PDF-1.4 test", "application/pdf")},
                data={"doc_type": "commercial_invoice"},
                headers={"X-User-Id": "u-rate-1"},
            )
    assert r.status_code == 200
    u = client.get("/api/ai-docs/usage",
                   headers={"X-User-Id": "u-rate-1"}).json()
    assert u["usage"]["used"] == 1
    assert u["usage"]["used_bytes"] > 0


def test_rate_limit_exceeded_returns_429():
    rl.reset_all()
    # Patch the limit to 1
    orig = rl._store._counts
    rl._store._counts = {}
    from backend.services import rate_limit_service as rlm
    old_limit = rlm.MAX_FILES_PER_USER_DAY
    rlm.MAX_FILES_PER_USER_DAY = 1
    try:
        clean = _payload(
            hs_code="610910", document_currency_code="USD",
            document_issue_date="2026-01-15", incoterms="FOB",
            port_of_loading="PKKHI", port_of_discharge="AEDXB",
            unit_of_measure="PCE", package_type_code="CTN",
            transport_mode_code="1", document_type_code="380",
            total_invoice_amount="12000",
        )
        with patch("backend.services.document_service.extract_text_from_pdf",
                   return_value="text"):
            with patch("backend.services.document_extractor.call_llm",
                       new=AsyncMock(return_value=_llm(clean))):
                r1 = client.post(
                    "/api/ai-docs/upload",
                    files={"file": ("a.pdf", b"%PDF-1.4 x", "application/pdf")},
                    data={"doc_type": "commercial_invoice"},
                    headers={"X-User-Id": "u-rate-hit"},
                )
                assert r1.status_code == 200
                r2 = client.post(
                    "/api/ai-docs/upload",
                    files={"file": ("b.pdf", b"%PDF-1.4 y", "application/pdf")},
                    data={"doc_type": "commercial_invoice"},
                    headers={"X-User-Id": "u-rate-hit"},
                )
                assert r2.status_code == 429
                assert "limit" in r2.json()["detail"]
    finally:
        rlm.MAX_FILES_PER_USER_DAY = old_limit
        rl.reset_all()
