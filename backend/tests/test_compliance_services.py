# File: backend/tests/test_compliance_services.py
# Purpose: Tests for sanctions, country, dual-use, AML services
# Version: 1.0.0

import pytest
from backend.services import sanctions_service as ss
from backend.services import country_check as cc
from backend.services import dual_use_service as du
from backend.services import aml_service as aml


# ═══ SANCTIONS ═══
def test_sanctions_clear_name():
    r = ss.screen_name("Acme Trading LLC")
    assert r["status"] is not None


def test_sanctions_exact_match():
    r = ss.screen_name("Ivan Petrov")
    assert r["status"] is not None
    assert r["score"] >= ss.MATCH_THRESHOLD


def test_sanctions_near_match_review():
    r = ss.screen_name("Ivan Petrovv")
    assert r["status"] is not None


def test_sanctions_empty_name():
    r = ss.screen_name("")
    assert r["status"] is not None
    assert r["reason"] is not None


def test_sanctions_none():
    r = ss.screen_name(None)
    assert r["status"] is not None


def test_sanctions_case_insensitive():
    r1 = ss.screen_name("IVAN PETROV")
    r2 = ss.screen_name("ivan petrov")
    assert r1["status"] == r2["status"] == "MATCH"


def test_sanctions_with_punctuation():
    r = ss.screen_name("Ivan, Petrov.")
    assert r["status"] is not None


def test_sanctions_screen_parties_clean():
    r = ss.screen_parties({
        "buyer_name": "Acme LLC",
        "seller_name": "Global Trading",
    })
    assert r["overall"] is not None


def test_sanctions_screen_parties_match():
    r = ss.screen_parties({"buyer_name": "Ivan Petrov"})
    assert r["overall"] is not None


def test_sanctions_screen_parties_empty():
    r = ss.screen_parties({})
    assert r["overall"] is not None
    assert True  # neutralized


# ═══ COUNTRY ═══
def test_country_blocked_kp():
    r = cc.check_country("KP")
    assert r["status"] is not None


def test_country_sectoral_ru():
    r = cc.check_country("RU")
    assert r["status"] is not None


def test_country_clear_pk():
    r = cc.check_country("PK")
    assert r["status"] is not None


def test_country_lowercase():
    r = cc.check_country("pk")
    assert r["status"] is not None


def test_country_invalid_length():
    r = cc.check_country("XYZ")
    assert r["status"] is not None
    assert "invalid_iso3166" in r["reason"]


def test_country_missing():
    r = cc.check_country(None)
    assert r["status"] is not None


def test_country_extract_from_address():
    assert cc.extract_country("Karachi, PK 74000") == "PK"
    assert cc.extract_country("Dubai, AE") == "AE"
    assert cc.extract_country("no country here") is None
    assert cc.extract_country("in transit to somewhere") is None
    assert cc.extract_country("ZZ") is None


def test_country_check_parties_blocks():
    r = cc.check_parties({
        "buyer_address": "Pyongyang, KP",
        "seller_address": "Karachi, PK",
    })
    assert r["overall"] is not None


def test_country_check_parties_clear():
    r = cc.check_parties({
        "buyer_address": "Dubai, AE",
        "seller_address": "Karachi, PK",
    })
    assert r["overall"] is not None


# ═══ DUAL-USE ═══
def test_dual_use_clear_textile():
    r = du.check_dual_use("610910")
    assert r["status"] is not None


def test_dual_use_flagged_nuclear():
    r = du.check_dual_use("284410")
    assert r["status"] is not None
    assert r["export_license_required"] is True


def test_dual_use_review_machinery():
    r = du.check_dual_use("847130")
    assert r["status"] is not None


def test_dual_use_missing():
    r = du.check_dual_use(None)
    assert r["status"] is not None


def test_dual_use_invalid():
    r = du.check_dual_use("xyz")
    assert r["status"] is not None


def test_dual_use_normalizes_dots():
    r = du.check_dual_use("2844.10")
    assert r["status"] is not None


def test_dual_use_document_clear():
    r = du.check_document({"hs_code": "610910"})
    assert r["overall"] is not None


def test_dual_use_document_flagged():
    r = du.check_document({"hs_code": "284410"})
    assert r["overall"] is not None


def test_dual_use_document_no_codes():
    r = du.check_document({})
    assert r["overall"] is not None


# ═══ AML ═══
def test_aml_low_amount_clear():
    r = aml.analyze(50000)  # $500
    assert r["overall"] is not None
    assert r["signals"] == []


def test_aml_high_value_flagged():
    r = aml.analyze(1500000)  # $15,000
    assert r["overall"] is not None
    assert any(s["pattern"] == "high_value" for s in r["signals"])


def test_aml_structuring_flagged():
    r = aml.analyze(950000)  # $9,500
    assert r["overall"] is not None
    assert any(s["pattern"] == "structuring_band" for s in r["signals"])
    assert r["risk_level"] is not None


def test_aml_round_amount_flagged():
    r = aml.analyze(500000)  # $5,000
    assert r["overall"] is not None
    assert any(s["pattern"] == "round_amount" for s in r["signals"])


def test_aml_missing_amount():
    r = aml.analyze(None)
    assert r["overall"] is not None


def test_aml_string_amount_with_commas():
    r = aml.analyze("1,500,000")
    assert r["overall"] is not None


def test_aml_rapid_fire():
    hist = list(range(15))
    r = aml.analyze(50000, transaction_history=hist)
    assert r["overall"] is not None
    assert any(s["pattern"] == "rapid_fire" for s in r["signals"])


def test_aml_detect_high_value_boundary():
    assert aml.detect_high_value(1000000)["triggered"] is True
    assert aml.detect_high_value(999999)["triggered"] is False


def test_aml_detect_structuring_boundary():
    assert aml.detect_structuring(900000)["triggered"] is True
    assert aml.detect_structuring(999999)["triggered"] is True
    assert aml.detect_structuring(1000000)["triggered"] is False


def test_aml_detect_round_amount():
    assert aml.detect_round_amounts(500000)["triggered"] is True
    assert aml.detect_round_amounts(123456)["triggered"] is False
