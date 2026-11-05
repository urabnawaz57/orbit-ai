# File: backend/tests/test_document_service.py
# Purpose: Unit tests for document_service (main orchestrator)
# Version: 1.0.0
# Dependencies: pytest, pytest-asyncio, document_service

import json
from unittest.mock import AsyncMock, patch
import pytest
from backend.services import document_service as ds


ALL_KEYS = [
    "document_identifier", "document_issue_date", "document_type_code",
    "document_currency_code", "seller_name", "seller_address", "buyer_name",
    "buyer_address", "consignee_name", "notify_party_name", "goods_description",
    "hs_code", "quantity", "unit_of_measure", "gross_weight", "net_weight",
    "number_of_packages", "package_type_code", "invoice_line_amount",
    "total_invoice_amount", "incoterms", "port_of_loading",
    "port_of_discharge", "transport_mode_code",
]


def _payload(**overrides):
    d = {k: None for k in ALL_KEYS}
    d.update(overrides)
    return d


def _llm(payload):
    return {"ok": True, "provider": "ollama", "model": "qwen2.5:7b",
            "text": json.dumps(payload)}


CLEAN = dict(
    hs_code="610910", document_currency_code="USD",
    document_issue_date="2026-01-15", incoterms="FOB",
    port_of_loading="PKKHI", port_of_discharge="AEDXB",
    unit_of_measure="PCE", package_type_code="CTN",
    transport_mode_code="1", document_type_code="380",
    total_invoice_amount="12000",
)


# ═══ analyze_document - input validation ═══
@pytest.mark.asyncio
async def test_empty_file_returns_error():
    r = await ds.analyze_document(b"")
    assert r["ok"] is False
    assert r["error"] == "empty_file"


@pytest.mark.asyncio
async def test_invalid_doc_type_rejected():
    r = await ds.analyze_document(b"x", doc_type="bad_type")
    assert r["ok"] is False
    assert r["error"] == "invalid_doc_type"
    assert "commercial_invoice" in r["allowed"]


@pytest.mark.asyncio
async def test_parse_failure_returns_error():
    with patch.object(ds, "extract_text_from_pdf", side_effect=ValueError("bad pdf")):
        r = await ds.analyze_document(b"notpdf", doc_type="commercial_invoice")
    assert r["ok"] is False
    assert r["error"] == "parse_failed"
    assert r["file_sha256"]


@pytest.mark.asyncio
async def test_extraction_failure_returns_error():
    with patch.object(ds, "extract_text_from_pdf", return_value="text"):
        with patch("backend.services.document_extractor.call_llm",
                   new=AsyncMock(return_value={"ok": False, "error": "llm_failed"})):
            r = await ds.analyze_document(b"valid", doc_type="commercial_invoice")
    assert r["ok"] is False
    assert r["error"] == "extraction_failed"


# ═══ analyze_document - happy path ═══
@pytest.mark.asyncio
async def test_full_pipeline_success():
    with patch.object(ds, "extract_text_from_pdf", return_value="Invoice 12000 USD"):
        with patch("backend.services.document_extractor.call_llm",
                   new=AsyncMock(return_value=_llm(_payload(**CLEAN)))):
            r = await ds.analyze_document(b"valid pdf", user_id="u1",
                                          transaction_id="t1",
                                          doc_type="commercial_invoice")
    assert r["ok"] is True
    assert r["file_sha256"]
    assert len(r["file_sha256"]) == 64
    assert r["fields"]["hs_code"] == "610910"
    assert r["validation"]["ok"] is True
    assert r["hs_enrichment"]["chapter"] == 61
    assert r["risk_band"] == "civilian"
    assert r["audit_chain_valid"] is True
    assert len(r["audit_chain"]) == 5  # validation + analysis + hs + prompt_hardened + forgery


@pytest.mark.asyncio
async def test_audit_chain_verified():
    with patch.object(ds, "extract_text_from_pdf", return_value="text"):
        with patch("backend.services.document_extractor.call_llm",
                   new=AsyncMock(return_value=_llm(_payload(**CLEAN)))):
            r = await ds.analyze_document(b"valid", user_id="u1", transaction_id="t1",
                                          doc_type="commercial_invoice")
    from backend.services import audit_ai as audit
    ok, errors = audit.verify_chain(r["audit_chain"])
    assert ok is True
    assert errors == []


@pytest.mark.asyncio
async def test_validation_failed_is_audited():
    bad = _payload(hs_code="bad_hs", document_currency_code="XYZ")
    with patch.object(ds, "extract_text_from_pdf", return_value="text"):
        with patch("backend.services.document_extractor.call_llm",
                   new=AsyncMock(return_value=_llm(bad))):
            r = await ds.analyze_document(b"valid", user_id="u1", transaction_id="t1",
                                          doc_type="commercial_invoice")
    assert r["ok"] is True
    assert r["validation"]["ok"] is False
    from backend.services import audit_ai as audit
    actions = [e["action"] for e in r["audit_chain"]]
    assert audit.ACTION_VALIDATION_FAILED in actions


@pytest.mark.asyncio
async def test_risk_band_dual_use():
    p = _payload(hs_code="847130", document_currency_code="USD")
    with patch.object(ds, "extract_text_from_pdf", return_value="text"):
        with patch("backend.services.document_extractor.call_llm",
                   new=AsyncMock(return_value=_llm(p))):
            r = await ds.analyze_document(b"valid", doc_type="commercial_invoice")
    assert r["risk_band"] == "dual_use_review"


@pytest.mark.asyncio
async def test_risk_band_restricted():
    p = _payload(hs_code="930100", document_currency_code="USD")
    with patch.object(ds, "extract_text_from_pdf", return_value="text"):
        with patch("backend.services.document_extractor.call_llm",
                   new=AsyncMock(return_value=_llm(p))):
            r = await ds.analyze_document(b"valid", doc_type="commercial_invoice")
    assert r["risk_band"] == "restricted"


@pytest.mark.asyncio
async def test_no_hs_code_no_enrichment():
    with patch.object(ds, "extract_text_from_pdf", return_value="text"):
        with patch("backend.services.document_extractor.call_llm",
                   new=AsyncMock(return_value=_llm(_payload(document_currency_code="USD")))):
            r = await ds.analyze_document(b"valid", doc_type="commercial_invoice")
    assert r["hs_enrichment"] is None
    assert r["risk_band"] is None


@pytest.mark.asyncio
async def test_custom_previous_hash_is_used():
    prev = "a" * 64
    with patch.object(ds, "extract_text_from_pdf", return_value="text"):
        with patch("backend.services.document_extractor.call_llm",
                   new=AsyncMock(return_value=_llm(_payload(**CLEAN)))):
            r = await ds.analyze_document(b"valid", user_id="u1", transaction_id="t1",
                                          doc_type="commercial_invoice",
                                          previous_hash=prev)
    assert r["audit_chain"][0]["previous_hash"] == prev


@pytest.mark.asyncio
async def test_no_user_id_allowed():
    with patch.object(ds, "extract_text_from_pdf", return_value="text"):
        with patch("backend.services.document_extractor.call_llm",
                   new=AsyncMock(return_value=_llm(_payload(**CLEAN)))):
            r = await ds.analyze_document(b"valid", doc_type="commercial_invoice")
    assert r["ok"] is True
    assert r["audit_chain"][0]["actor_id"] is None


# ═══ analyze_multiple ═══
@pytest.mark.asyncio
async def test_multiple_no_files():
    r = await ds.analyze_multiple(None)
    assert r["ok"] is False
    assert r["error"] == "no_files"


@pytest.mark.asyncio
async def test_multiple_empty_list():
    r = await ds.analyze_multiple([])
    assert r["ok"] is False
    assert r["error"] == "no_files"


@pytest.mark.asyncio
async def test_multiple_one_file_rejected():
    r = await ds.analyze_multiple([{"bytes": b"x", "doc_type": "commercial_invoice"}])
    assert r["ok"] is False
    assert r["error"] == "at_least_2_files"


@pytest.mark.asyncio
async def test_multiple_too_many_rejected():
    files = [{"bytes": b"x", "doc_type": "commercial_invoice"}] * 6
    r = await ds.analyze_multiple(files)
    assert r["ok"] is False
    assert r["error"] == "too_many_files"


@pytest.mark.asyncio
async def test_multiple_happy_path():
    files = [
        {"bytes": b"pdf1", "doc_type": "commercial_invoice"},
        {"bytes": b"pdf2", "doc_type": "packing_list"},
        {"bytes": b"pdf3", "doc_type": "bill_of_lading"},
    ]
    fake_combined = {
        "status": "PASS", "confidence": 96.0, "total_checks": 16,
        "deterministic": {"summary": {"total": 14, "passed": 14, "failed": 0, "critical_failures": 0}},
        "semantic": {"summary": {"total": 2, "passed": 2, "failed": 0, "review": 0}},
        "summary": {
            "deterministic_passed": 14, "deterministic_failed": 0,
            "deterministic_critical": 0, "semantic_passed": 2,
            "semantic_failed": 0, "semantic_review": 0,
        },
    }
    with patch.object(ds, "extract_text_from_pdf", return_value="text"):
        with patch("backend.services.document_extractor.call_llm",
                   new=AsyncMock(return_value=_llm(_payload(**CLEAN)))):
            with patch.object(ds, "combined_validate",
                              new=AsyncMock(return_value=fake_combined)):
                r = await ds.analyze_multiple(files, user_id="u1", transaction_id="t1")
    assert r["ok"] is True
    assert len(r["documents"]) == 3
    assert r["combined_validation"]["total_checks"] == 16
    assert r["combined_validation"]["confidence"] == 96.0


@pytest.mark.asyncio
async def test_multiple_chain_links_across_docs():
    files = [
        {"bytes": b"pdf1", "doc_type": "commercial_invoice"},
        {"bytes": b"pdf2", "doc_type": "packing_list"},
    ]
    fake_combined = {"status": "PASS", "confidence": 100.0, "total_checks": 16,
                     "deterministic": {"summary": {}}, "semantic": {"summary": {}},
                     "summary": {}}
    with patch.object(ds, "extract_text_from_pdf", return_value="text"):
        with patch("backend.services.document_extractor.call_llm",
                   new=AsyncMock(return_value=_llm(_payload(**CLEAN)))):
            with patch.object(ds, "combined_validate",
                              new=AsyncMock(return_value=fake_combined)):
                r = await ds.analyze_multiple(files, user_id="u1", transaction_id="t1")
    d1, d2 = r["documents"]
    # Doc 2's first entry should chain to Doc 1's latest hash
    assert d2["audit_chain"][0]["previous_hash"] == d1["latest_hash"]


@pytest.mark.asyncio
async def test_multiple_not_enough_parsed():
    files = [
        {"bytes": b"pdf1", "doc_type": "commercial_invoice"},
        {"bytes": b"", "doc_type": "packing_list"},
    ]
    with patch.object(ds, "extract_text_from_pdf", return_value="text"):
        with patch("backend.services.document_extractor.call_llm",
                   new=AsyncMock(return_value=_llm(_payload(**CLEAN)))):
            r = await ds.analyze_multiple(files, user_id="u1")
    assert r["ok"] is False
    assert r["error"] == "not_enough_parsed"


@pytest.mark.asyncio
async def test_compute_sha256_known():
    import hashlib
    data = b"ORBIT"
    expected = hashlib.sha256(data).hexdigest()
    assert ds.compute_sha256(data) == expected


@pytest.mark.asyncio
async def test_compute_sha256_empty_raises():
    with pytest.raises(ValueError):
        ds.compute_sha256(b"")

# ═══ Forgery integration ═══
@pytest.mark.asyncio
async def test_forgery_key_present():
    with patch.object(ds, "extract_text_from_pdf", return_value="text"):
        with patch("backend.services.document_extractor.call_llm",
                   new=AsyncMock(return_value=_llm(_payload(**CLEAN)))):
            r = await ds.analyze_document(b"%PDF-1.4 fake",
                                          doc_type="commercial_invoice")
    assert "forgery" in r
    assert isinstance(r["forgery"], dict)
    assert r["forgery"].get("status") in (
        "CLEAN", "MINOR_WARNINGS", "SUSPICIOUS", "LIKELY_FORGED"
    )


@pytest.mark.asyncio
async def test_forgery_audit_entry_in_chain():
    with patch.object(ds, "extract_text_from_pdf", return_value="text"):
        with patch("backend.services.document_extractor.call_llm",
                   new=AsyncMock(return_value=_llm(_payload(**CLEAN)))):
            r = await ds.analyze_document(b"%PDF-1.4 fake",
                                          user_id="u1", transaction_id="t1",
                                          doc_type="commercial_invoice")
    actions = [e["action"] for e in r["audit_chain"]]
    from backend.services import audit_ai as _audit
    assert _audit.ACTION_FORGERY_CHECKED in actions
    ok, errors = _audit.verify_chain(r["audit_chain"])
    assert ok is True
    assert errors == []


@pytest.mark.asyncio
async def test_forgery_duplicate_detected_via_service():
    pdf = b"%PDF-1.4 duplicate test"
    import hashlib as _hashlib
    sha = _hashlib.sha256(pdf).hexdigest()
    with patch("backend.services.document_service.detect_forgery") as mock_fd:
        mock_fd.return_value = {
            "status": "SUSPICIOUS",
            "score": 0.4,
            "file_sha256": sha,
            "warnings": ["duplicate_sha256"],
            "page_count": 1,
            "producer": None,
            "creator": None,
        }
        with patch.object(ds, "extract_text_from_pdf", return_value="text"):
            with patch("backend.services.document_extractor.call_llm",
                       new=AsyncMock(return_value=_llm(_payload(**CLEAN)))):
                r = await ds.analyze_document(pdf, doc_type="commercial_invoice")
    assert r["forgery"]["status"] == "SUSPICIOUS"
    assert "duplicate_sha256" in r["forgery"]["warnings"]


@pytest.mark.asyncio
async def test_forgery_exception_graceful():
    with patch("backend.services.document_service.detect_forgery",
               side_effect=RuntimeError("boom")):
        with patch.object(ds, "extract_text_from_pdf", return_value="text"):
            with patch("backend.services.document_extractor.call_llm",
                       new=AsyncMock(return_value=_llm(_payload(**CLEAN)))):
                r = await ds.analyze_document(b"%PDF fake",
                                              doc_type="commercial_invoice")
    assert r["ok"] is True
    assert r["forgery"]["status"] == "REVIEW"
    assert "forgery_check_error" in r["forgery"]["warnings"]

