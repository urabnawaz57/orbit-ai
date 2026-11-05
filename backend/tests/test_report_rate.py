# File: backend/tests/test_report_rate.py
# Purpose: Tests for report_generator + rate_limit_service
# Version: 1.0.0

import pytest
from backend.services import report_generator as rg
from backend.services import rate_limit_service as rl


# ═══ REPORT GENERATOR ═══
def _sample_ai_result():
    return {
        "ok": True,
        "file_sha256": "a" * 64,
        "doc_type": "commercial_invoice",
        "raw_text_length": 1234,
        "fields": {"hs_code": "610910", "total_invoice_amount": 12000,
                   "buyer_name": "Acme", "seller_name": "Global"},
        "validation": {"ok": True, "errors": []},
        "hs_enrichment": {
            "ok": True, "normalized": "610910", "length": 6,
            "level": "international (WCO HS)",
            "chapter": 61, "chapter_description": "Articles of apparel, knitted",
            "section": "XI", "section_description": "Textiles",
        },
        "risk_band": "civilian",
        "audit_chain": [
            {"action": "ai_docs.validation_passed", "hash": "1" * 64},
            {"action": "ai_docs.analysis_completed", "hash": "2" * 64},
        ],
        "audit_chain_valid": True,
        "audit_chain_errors": [],
        "latest_hash": "2" * 64,
    }


def _sample_compliance_result():
    return {
        "overall": "CLEAR",
        "confidence": 96.5,
        "checks": {
            "sanctions": {"overall": "CLEAR"},
            "country": {"overall": "CLEAR"},
            "dual_use": {"overall": "CLEAR"},
            "aml": {"overall": "CLEAR"},
            "pep": {"overall": "CLEAR"},
            "adverse_media": {"overall": "CLEAR"},
            "export_control": {"status": "CLEAR"},
        },
        "total_checks": 7,
        "audit_chain": [
            {"action": "compliance.check_started", "hash": "a" * 64},
            {"action": "compliance.check_completed", "hash": "b" * 64},
        ],
        "audit_chain_valid": True,
        "latest_hash": "b" * 64,
    }


def test_ai_report_generates_pdf():
    pdf = rg.generate_ai_docs_report(_sample_ai_result())
    assert isinstance(pdf, bytes)
    assert len(pdf) > 500
    assert pdf.startswith(b"%PDF")


def test_ai_report_invalid_result():
    with pytest.raises(ValueError):
        rg.generate_ai_docs_report({"ok": False})
    with pytest.raises(ValueError):
        rg.generate_ai_docs_report(None)


def test_ai_report_with_no_hs():
    r = _sample_ai_result()
    r["hs_enrichment"] = None
    pdf = rg.generate_ai_docs_report(r)
    assert pdf.startswith(b"%PDF")


def test_compliance_report_generates_pdf():
    pdf = rg.generate_compliance_report(_sample_compliance_result())
    assert isinstance(pdf, bytes)
    assert len(pdf) > 500
    assert pdf.startswith(b"%PDF")


def test_compliance_report_invalid():
    with pytest.raises(ValueError):
        rg.generate_compliance_report(None)


# ═══ RATE LIMIT ═══
def setup_function():
    rl.reset_all()


def test_rate_allows_first():
    r = rl.check_and_increment("user-1", 1024)
    assert r["ok"] is True
    assert r["used"] == 1


def test_rate_increments():
    for i in range(5):
        r = rl.check_and_increment("user-1", 1024)
    assert r["used"] == 5


def test_rate_missing_user():
    r = rl.check_and_increment(None, 1024)
    assert r["ok"] is False
    assert r["error"] == "missing_user_id"


def test_rate_invalid_size():
    r = rl.check_and_increment("user-1", -1)
    assert r["ok"] is False
    assert r["error"] == "invalid_size"


def test_rate_file_limit():
    rl.MAX_FILES_PER_USER_DAY = 3
    rl._store._counts.clear()
    for i in range(3):
        assert rl.check_and_increment("u", 1)["ok"] is True
    r = rl.check_and_increment("u", 1)
    assert r["ok"] is False
    assert r["error"] == "daily_file_limit_reached"
    rl.MAX_FILES_PER_USER_DAY = 50


def test_rate_bytes_limit():
    old = rl.MAX_BYTES_PER_USER_DAY
    rl.MAX_BYTES_PER_USER_DAY = 100
    rl._store._counts.clear()
    assert rl.check_and_increment("u", 60)["ok"] is True
    r = rl.check_and_increment("u", 60)
    assert r["ok"] is False
    assert r["error"] == "daily_bytes_limit_reached"
    rl.MAX_BYTES_PER_USER_DAY = old


def test_rate_get_usage_fresh():
    u = rl.get_usage("brand-new-user")
    assert u["used"] == 0
    assert u["limit"] == 50


def test_rate_get_usage_after_checks():
    rl.check_and_increment("u1", 100)
    rl.check_and_increment("u1", 200)
    u = rl.get_usage("u1")
    assert u["used"] == 2
    assert u["used_bytes"] == 300


def test_rate_users_isolated():
    rl.check_and_increment("a", 100)
    rl.check_and_increment("a", 100)
    rl.check_and_increment("b", 100)
    assert rl.get_usage("a")["used"] == 2
    assert rl.get_usage("b")["used"] == 1
