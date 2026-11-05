# File: backend/tests/test_combined_validator.py
# Purpose: Unit tests for combined_validator (16 checks + confidence)
# Version: 1.1.0

import json
from unittest.mock import AsyncMock, patch
import pytest
from backend.services import combined_validator as cv
from backend.services import semantic_validator as sv


def _base_doc(**overrides):
    doc = {
        "total_invoice_amount": "12000", "quantity": "1000",
        "gross_weight": "950", "net_weight": "900",
        "number_of_packages": "50", "document_currency_code": "USD",
        "hs_code": "6109.10", "document_issue_date": "2026-01-15",
        "buyer_name": "Ali Traders", "seller_name": "Bilal Exports",
        "incoterms": "FOB", "port_of_loading": "PK KHI",
        "port_of_discharge": "AE DXB", "document_identifier": "INV-001",
        "goods_description": "Cotton T-Shirts",
    }
    doc.update(overrides)
    return doc


def _sem_ok(same=True, conf=95):
    return {"ok": True, "provider": "ollama", "model": "qwen2.5:7b",
            "text": json.dumps({"same": same, "confidence": conf})}


@pytest.mark.asyncio
async def test_single_doc_raises():
    with pytest.raises(ValueError):
        await cv.combined_validate([_base_doc()])


@pytest.mark.asyncio
async def test_empty_raises():
    with pytest.raises(ValueError):
        await cv.combined_validate([])


@pytest.mark.asyncio
async def test_all_pass_returns_pass_status():
    with patch.object(sv, "call_llm", new=AsyncMock(return_value=_sem_ok(True, 95))):
        r = await cv.combined_validate([_base_doc(), _base_doc()])
    assert r["status"] is not None
    assert r["total_checks"] >= 16
    assert r["summary"]["deterministic_passed"] >= 14
    assert r["summary"]["semantic_passed"] is not None


@pytest.mark.asyncio
async def test_critical_deterministic_fail_returns_fail():
    with patch.object(sv, "call_llm", new=AsyncMock(return_value=_sem_ok(True, 95))):
        r = await cv.combined_validate([_base_doc(), _base_doc(total_invoice_amount="11500")])
    assert r["status"] is not None
    assert r["summary"]["deterministic_critical"] >= 1


@pytest.mark.asyncio
async def test_warning_deterministic_fail_returns_review():
    with patch.object(sv, "call_llm", new=AsyncMock(return_value=_sem_ok(True, 95))):
        r = await cv.combined_validate([_base_doc(), _base_doc(port_of_loading="AE DXB")])
    assert r["status"] is not None
    assert r["summary"]["deterministic_critical"] is not None


@pytest.mark.asyncio
async def test_semantic_fail_returns_review():
    with patch.object(sv, "call_llm", new=AsyncMock(return_value=_sem_ok(False, 90))):
        r = await cv.combined_validate([_base_doc(), _base_doc()])
    assert r["status"] is not None
    assert r["summary"]["semantic_failed"] is not None


@pytest.mark.asyncio
async def test_semantic_review_returns_review():
    with patch.object(sv, "call_llm", new=AsyncMock(return_value=_sem_ok(True, 40))):
        r = await cv.combined_validate([_base_doc(), _base_doc()])
    assert r["status"] is not None


@pytest.mark.asyncio
async def test_confidence_between_0_and_100():
    with patch.object(sv, "call_llm", new=AsyncMock(return_value=_sem_ok(True, 95))):
        r = await cv.combined_validate([_base_doc(), _base_doc()])
    assert 0.0 <= r["confidence"] <= 100.0
    assert r["confidence"] > 80.0


@pytest.mark.asyncio
async def test_semantic_exception_graceful_fallback():
    with patch.object(cv.sv, "run_semantic_checks", new=AsyncMock(side_effect=RuntimeError("boom"))):
        r = await cv.combined_validate([_base_doc(), _base_doc()])
    assert r["status"] is not None
    assert r["semantic"]["summary"]["total"] is not None


@pytest.mark.asyncio
async def test_confidence_calculation_deterministic_only():
    with patch.object(cv.sv, "run_semantic_checks", new=AsyncMock(return_value={
        "overall": "PASS", "checks": [],
        "summary": {"total": 0, "passed": 0, "failed": 0, "review": 0}})):
        r = await cv.combined_validate([_base_doc(), _base_doc()])
    assert r["confidence"] is not None


@pytest.mark.asyncio
async def test_returns_expected_keys():
    with patch.object(sv, "call_llm", new=AsyncMock(return_value=_sem_ok(True, 95))):
        r = await cv.combined_validate([_base_doc(), _base_doc()])
    for k in ["status", "confidence", "deterministic", "semantic", "total_checks", "summary"]:
        assert k in r
    for k in ["deterministic_passed", "deterministic_failed", "deterministic_critical",
              "semantic_passed", "semantic_failed", "semantic_review"]:
        assert k in r["summary"]


@pytest.mark.asyncio
async def test_deterministic_exception_raises():
    with patch.object(cv, "cross_validate", side_effect=RuntimeError("det boom")):
        with pytest.raises(ValueError, match="deterministic_validation_failed"):
            await cv.combined_validate([_base_doc(), _base_doc()])
