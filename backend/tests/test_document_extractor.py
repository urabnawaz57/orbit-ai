# File: backend/tests/test_document_extractor.py
# Purpose: Unit tests for document_extractor (with validators + HS enrichment)
# Version: 1.1.0

import json
from unittest.mock import AsyncMock, patch
import pytest
from backend.services import document_extractor as de


def _ok_llm(payload):
    return {
        "ok": True,
        "provider": "ollama",
        "model": "qwen2.5:7b",
        "text": json.dumps(payload),
    }


ALL_KEYS = de.REQUIRED_FIELDS


# ═══ Basic behavior (from v1.0.0) ═══
@pytest.mark.asyncio
async def test_empty_text_returns_error():
    r = await de.extract_fields("")
    assert r["ok"] is False
    assert r["error"] == "empty_text"


@pytest.mark.asyncio
async def test_whitespace_text_returns_error():
    r = await de.extract_fields("    \n  ")
    assert r["ok"] is False
    assert r["error"] == "empty_text"


@pytest.mark.asyncio
async def test_llm_failure_propagates():
    with patch.object(de, "call_llm", new=AsyncMock(return_value={"ok": False, "error": "all_llm_failed"})):
        r = await de.extract_fields("some text")
    assert r["ok"] is False
    assert r["error"] == "llm_failed"


@pytest.mark.asyncio
async def test_invalid_json_returns_error():
    fake = {"ok": True, "provider": "ollama", "model": "x", "text": "not json"}
    with patch.object(de, "call_llm", new=AsyncMock(return_value=fake)):
        r = await de.extract_fields("some text")
    assert r["ok"] is False
    assert r["error"] == "invalid_json"


@pytest.mark.asyncio
async def test_success_extracts_all_keys():
    payload = {k: "value-" + k for k in ALL_KEYS}
    payload["hs_code"] = "610910"
    payload["document_currency_code"] = "USD"
    payload["incoterms"] = "FOB"
    with patch.object(de, "call_llm", new=AsyncMock(return_value=_ok_llm(payload))):
        r = await de.extract_fields("Invoice 12345 USD 12000")
    assert r["ok"] is True
    assert set(r["fields"].keys()) == set(ALL_KEYS)


@pytest.mark.asyncio
async def test_null_string_becomes_none():
    payload = {k: "null" for k in ALL_KEYS}
    with patch.object(de, "call_llm", new=AsyncMock(return_value=_ok_llm(payload))):
        r = await de.extract_fields("some text")
    assert r["fields"]["buyer_name"] is None


@pytest.mark.asyncio
async def test_markdown_fence_stripped():
    payload = {k: "x" for k in ALL_KEYS}
    fenced = "```json\n" + json.dumps(payload) + "\n```"
    fake = {"ok": True, "provider": "ollama", "model": "x", "text": fenced}
    with patch.object(de, "call_llm", new=AsyncMock(return_value=fake)):
        r = await de.extract_fields("some text")
    assert r["ok"] is True


@pytest.mark.asyncio
async def test_prompt_truncates_long_text():
    captured = {}
    async def fake_call_llm(prompt, system_prompt=""):
        captured["prompt"] = prompt
        return _ok_llm({k: None for k in ALL_KEYS})
    with patch.object(de, "call_llm", new=fake_call_llm):
        await de.extract_fields("A" * 20000)
    assert len(captured["prompt"]) < 20000


# ═══ NEW: Validation integration ═══
@pytest.mark.asyncio
async def test_validation_passes_with_clean_fields():
    payload = {k: None for k in ALL_KEYS}
    payload["document_currency_code"] = "USD"
    payload["document_issue_date"] = "2026-01-15"
    payload["hs_code"] = "610910"
    payload["incoterms"] = "FOB"
    payload["port_of_loading"] = "PKKHI"
    payload["port_of_discharge"] = "AEDXB"
    payload["unit_of_measure"] = "PCE"
    payload["package_type_code"] = "CTN"
    payload["transport_mode_code"] = "1"
    payload["document_type_code"] = "380"
    payload["total_invoice_amount"] = "12000"
    with patch.object(de, "call_llm", new=AsyncMock(return_value=_ok_llm(payload))):
        r = await de.extract_fields("some text")
    assert r["ok"] is True
    assert r["validation"]["ok"] is True
    assert r["validation"]["errors"] == []


@pytest.mark.asyncio
async def test_validation_flags_bad_currency():
    payload = {k: None for k in ALL_KEYS}
    payload["document_currency_code"] = "XYZ"
    with patch.object(de, "call_llm", new=AsyncMock(return_value=_ok_llm(payload))):
        r = await de.extract_fields("some text")
    assert r["ok"] is True
    assert r["validation"]["ok"] is False
    assert any("document_currency_code" in e for e in r["validation"]["errors"])


@pytest.mark.asyncio
async def test_validation_flags_bad_date():
    # "15/01/2026" is now VALID internationally — use truly unparseable date
    payload = {k: None for k in ALL_KEYS}
    payload["document_issue_date"] = "not-a-date-xyz"
    with patch.object(de, "call_llm", new=AsyncMock(return_value=_ok_llm(payload))):
        r = await de.extract_fields("some text")
    assert r["validation"]["ok"] is False
    assert any("document_issue_date" in e for e in r["validation"]["errors"])

@pytest.mark.asyncio
async def test_validation_normalizes_currency_to_upper():
    payload = {k: None for k in ALL_KEYS}
    payload["document_currency_code"] = "usd"
    with patch.object(de, "call_llm", new=AsyncMock(return_value=_ok_llm(payload))):
        r = await de.extract_fields("some text")
    assert r["fields"]["document_currency_code"] == "USD"


# ═══ NEW: HS enrichment integration ═══
@pytest.mark.asyncio
async def test_hs_enrichment_present():
    payload = {k: None for k in ALL_KEYS}
    payload["hs_code"] = "610910"
    with patch.object(de, "call_llm", new=AsyncMock(return_value=_ok_llm(payload))):
        r = await de.extract_fields("some text")
    assert r["hs_enrichment"] is not None
    assert r["hs_enrichment"]["ok"] is True
    assert r["hs_enrichment"]["chapter"] == 61
    assert r["hs_enrichment"]["section"] == "XI"


@pytest.mark.asyncio
async def test_hs_enrichment_absent_when_no_hs():
    payload = {k: None for k in ALL_KEYS}
    payload["hs_code"] = None
    with patch.object(de, "call_llm", new=AsyncMock(return_value=_ok_llm(payload))):
        r = await de.extract_fields("some text")
    assert r["hs_enrichment"] is None


@pytest.mark.asyncio
async def test_risk_band_civilian():
    payload = {k: None for k in ALL_KEYS}
    payload["hs_code"] = "610910"
    with patch.object(de, "call_llm", new=AsyncMock(return_value=_ok_llm(payload))):
        r = await de.extract_fields("some text")
    assert r["risk_band"] == "civilian"


@pytest.mark.asyncio
async def test_risk_band_dual_use():
    payload = {k: None for k in ALL_KEYS}
    payload["hs_code"] = "847130"
    with patch.object(de, "call_llm", new=AsyncMock(return_value=_ok_llm(payload))):
        r = await de.extract_fields("some text")
    assert r["risk_band"] == "dual_use_review"


@pytest.mark.asyncio
async def test_risk_band_restricted():
    payload = {k: None for k in ALL_KEYS}
    payload["hs_code"] = "930100"
    with patch.object(de, "call_llm", new=AsyncMock(return_value=_ok_llm(payload))):
        r = await de.extract_fields("some text")
    assert r["risk_band"] == "restricted"


@pytest.mark.asyncio
async def test_risk_band_none_when_no_hs():
    payload = {k: None for k in ALL_KEYS}
    with patch.object(de, "call_llm", new=AsyncMock(return_value=_ok_llm(payload))):
        r = await de.extract_fields("some text")
    assert r["risk_band"] is None

@pytest.mark.asyncio
async def test_international_date_formats():
    """15/01/2026 (EU), 01/15/2026 (US) both become 2026-01-15."""
    for inp in ["15/01/2026", "01/15/2026", "15 January 2026", "15-01-26"]:
        payload = {k: None for k in ALL_KEYS}
        payload["document_issue_date"] = inp
        with patch.object(de, "call_llm", new=AsyncMock(return_value=_ok_llm(payload))):
            r = await de.extract_fields("x")
        assert r["fields"]["document_issue_date"] == "2026-01-15", f"failed for {inp}"


@pytest.mark.asyncio
async def test_international_number_formats():
    """US (1,234.56) and EU (1.234,56) both parse correctly."""
    payload = {k: None for k in ALL_KEYS}
    payload["gross_weight"] = "1.234,56"  # EU format
    payload["quantity"] = "1,500"          # US format
    with patch.object(de, "call_llm", new=AsyncMock(return_value=_ok_llm(payload))):
        r = await de.extract_fields("x")
    assert float(r["fields"]["gross_weight"]) == 1234.56
    assert float(r["fields"]["quantity"]) == 1500.0


@pytest.mark.asyncio
async def test_international_currency_normalization():
    """'rupee' -> PKR, 'dollar' -> USD, 'dirham' -> AED."""
    cases = [("rupee", "PKR"), ("dollar", "USD"), ("dirham", "AED"), ("euro", "EUR")]
    for inp, expected in cases:
        payload = {k: None for k in ALL_KEYS}
        payload["document_currency_code"] = inp
        with patch.object(de, "call_llm", new=AsyncMock(return_value=_ok_llm(payload))):
            r = await de.extract_fields("x")
        assert r["fields"]["document_currency_code"] == expected, f"failed for {inp}"
