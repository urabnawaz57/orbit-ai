# File: backend/tests/test_ai_docs_api.py
# Purpose: API tests for /api/ai-docs (5 routes)
# Version: 1.0.0

import io
import json
from unittest.mock import AsyncMock, patch
import pytest
from fastapi.testclient import TestClient

from backend.main import app


client = TestClient(app)


ALL_KEYS = [
    "document_identifier", "document_issue_date", "document_type_code",
    "document_currency_code", "seller_name", "seller_address", "buyer_name",
    "buyer_address", "consignee_name", "notify_party_name", "goods_description",
    "hs_code", "quantity", "unit_of_measure", "gross_weight", "net_weight",
    "number_of_packages", "package_type_code", "invoice_line_amount",
    "total_invoice_amount", "incoterms", "port_of_loading",
    "port_of_discharge", "transport_mode_code",
]

CLEAN = dict(
    hs_code="610910", document_currency_code="USD",
    document_issue_date="2026-01-15", incoterms="FOB",
    port_of_loading="PKKHI", port_of_discharge="AEDXB",
    unit_of_measure="PCE", package_type_code="CTN",
    transport_mode_code="1", document_type_code="380",
    total_invoice_amount="12000",
)


def _payload(**overrides):
    d = {k: None for k in ALL_KEYS}
    d.update(overrides)
    return d


def _llm(payload):
    return {"ok": True, "provider": "ollama", "model": "qwen2.5:7b",
            "text": json.dumps(payload)}


def _pdf(name="test.pdf", key="files"):
    return (key, (name, b"%PDF-1.4 fake", "application/pdf"))


# ═══ /health ═══
def test_health_ok():
    r = client.get("/api/ai-docs/health")
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is True
    assert body["service"] == "ai-docs"


# ═══ /constants ═══
def test_constants_lists_allowed_types():
    r = client.get("/api/ai-docs/constants")
    assert r.status_code == 200
    body = r.json()
    assert "commercial_invoice" in body["allowed_doc_types"]
    assert body["max_size_mb"] == 20


# ═══ /upload - validation errors ═══
def test_upload_invalid_doc_type():
    r = client.post("/api/ai-docs/upload",
                    files={"file": ("a.pdf", b"x", "application/pdf")},
                    data={"doc_type": "bad_type"})
    assert r.status_code == 400
    assert "invalid_doc_type" in r.json()["detail"]


def test_upload_empty_file_rejected():
    r = client.post("/api/ai-docs/upload",
                    files={"file": ("a.pdf", b"", "application/pdf")},
                    data={"doc_type": "commercial_invoice"})
    assert r.status_code == 400
    assert "empty_file" in r.json()["detail"]


def test_upload_oversized_rejected():
    big = b"x" * (21 * 1024 * 1024)
    r = client.post("/api/ai-docs/upload",
                    files={"file": ("a.pdf", big, "application/pdf")},
                    data={"doc_type": "commercial_invoice"})
    assert r.status_code == 400
    assert "file_too_large" in r.json()["detail"]


# ═══ /upload - happy path ═══
def test_upload_success():
    with patch("backend.services.document_service.extract_text_from_pdf",
               return_value="Invoice 12000 USD"):
        with patch("backend.services.document_extractor.call_llm",
                   new=AsyncMock(return_value=_llm(_payload(**CLEAN)))):
            r = client.post("/api/ai-docs/upload",
                            files={"file": ("a.pdf", b"%PDF-1.4 real", "application/pdf")},
                            data={"doc_type": "commercial_invoice"})
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is True
    assert body["fields"]["hs_code"] == "610910"
    assert body["risk_band"] == "civilian"
    assert body["audit_chain_valid"] is True
    assert len(body["file_sha256"]) == 64


def test_upload_parse_failure_returns_400():
    with patch("backend.services.document_service.extract_text_from_pdf",
               side_effect=ValueError("bad pdf")):
        r = client.post("/api/ai-docs/upload",
                        files={"file": ("a.pdf", b"corrupt", "application/pdf")},
                        data={"doc_type": "commercial_invoice"})
    assert r.status_code == 400
    assert "parse_failed" in r.json()["detail"]


# ═══ /analyze - validation ═══
def test_analyze_doc_types_mismatch():
    r = client.post("/api/ai-docs/analyze",
                    files=[_pdf("a.pdf"), _pdf("b.pdf")],
                    data={"doc_types": "commercial_invoice"})
    assert r.status_code == 400
    assert "count_mismatch" in r.json()["detail"]


def test_analyze_invalid_doc_type():
    r = client.post("/api/ai-docs/analyze",
                    files=[_pdf("a.pdf"), _pdf("b.pdf")],
                    data={"doc_types": "bad_type,commercial_invoice"})
    assert r.status_code == 400
    assert "invalid_doc_type" in r.json()["detail"]


def test_analyze_too_many_files():
    files = [_pdf("f%d.pdf" % i) for i in range(6)]
    types = ",".join(["commercial_invoice"] * 6)
    r = client.post("/api/ai-docs/analyze", files=files, data={"doc_types": types})
    assert r.status_code == 400
    assert "too_many_files" in r.json()["detail"]


# ═══ /analyze - happy path ═══
def test_analyze_happy_path():
    fake_combined = {
        "status": "PASS", "confidence": 96.0, "total_checks": 16,
        "deterministic": {"summary": {"total": 14, "passed": 14, "failed": 0, "critical_failures": 0}},
        "semantic": {"summary": {"total": 2, "passed": 2, "failed": 0, "review": 0}},
        "summary": {"deterministic_passed": 14, "deterministic_failed": 0,
                    "deterministic_critical": 0, "semantic_passed": 2,
                    "semantic_failed": 0, "semantic_review": 0},
    }
    with patch("backend.services.document_service.extract_text_from_pdf",
               return_value="text"):
        with patch("backend.services.document_extractor.call_llm",
                   new=AsyncMock(return_value=_llm(_payload(**CLEAN)))):
            with patch("backend.services.document_service.combined_validate",
                       new=AsyncMock(return_value=fake_combined)):
                r = client.post("/api/ai-docs/analyze",
                                files=[_pdf("a.pdf"), _pdf("b.pdf"), _pdf("c.pdf")],
                                data={"doc_types": "commercial_invoice,packing_list,bill_of_lading"})
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is True
    assert len(body["documents"]) == 3
    assert body["combined_validation"]["confidence"] == 96.0


# ═══ /confirm ═══
def test_confirm_true():
    r = client.post("/api/ai-docs/confirm",
                    json={"confirmed": True})
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is True
    assert body["entry"]["action"] == "ai_docs.user_confirmed"
    assert len(body["entry"]["hash"]) == 64


def test_confirm_false_with_reason():
    r = client.post("/api/ai-docs/confirm",
                    json={"confirmed": False, "reason": "amount mismatch"})
    assert r.status_code == 200
    body = r.json()
    assert body["entry"]["action"] == "ai_docs.user_rejected"
    assert body["entry"]["payload"]["reason"] == "amount mismatch"


def test_confirm_with_previous_hash():
    prev = "a" * 64
    r = client.post("/api/ai-docs/confirm",
                    json={"confirmed": True, "previous_hash": prev})
    assert r.status_code == 200
    assert r.json()["entry"]["previous_hash"] == prev


def test_confirm_hash_verifies():
    r = client.post("/api/ai-docs/confirm", json={"confirmed": True})
    assert r.status_code == 200
    assert r.json()["verification_errors"] == []


# ═══ Headers (user_id / transaction_id) ═══
def test_upload_with_headers():
    with patch("backend.services.document_service.extract_text_from_pdf",
               return_value="text"):
        with patch("backend.services.document_extractor.call_llm",
                   new=AsyncMock(return_value=_llm(_payload(**CLEAN)))):
            r = client.post("/api/ai-docs/upload",
                            files={"file": ("a.pdf", b"x", "application/pdf")},
                            data={"doc_type": "commercial_invoice"},
                            headers={"X-User-Id": "u-1",
                                     "X-Transaction-Id": "t-1"})
    assert r.status_code == 200
    body = r.json()
    assert body["audit_chain"][0]["actor_id"] == "u-1"
    assert body["audit_chain"][0]["transaction_id"] == "t-1"
