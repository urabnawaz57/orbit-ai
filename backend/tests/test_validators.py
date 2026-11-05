# File: backend/tests/test_validators.py
# Purpose: Unit tests for validators (ISO/WCO/UN standards)
# Version: 1.0.0

import pytest
from backend.services import validators as v


# ═══ Currency (ISO 4217) ═══
def test_currency_valid_usd():
    ok, result = v.validate_currency("USD")
    assert ok is True
    assert result == "USD"


def test_currency_lowercase_normalized():
    ok, result = v.validate_currency("pkr")
    assert ok is True
    assert result == "PKR"


def test_currency_invalid():
    ok, result = v.validate_currency("XYZ")
    assert ok is False
    assert "invalid_iso4217" in result


def test_currency_none():
    ok, _ = v.validate_currency(None)
    assert ok is False


# ═══ Date (ISO 8601) ═══
def test_date_valid():
    ok, result = v.validate_iso8601_date("2026-01-15")
    assert ok is True
    assert result == "2026-01-15"


def test_date_wrong_format():
    ok, _ = v.validate_iso8601_date("15/01/2026")
    assert ok is False


def test_date_invalid_calendar():
    ok, _ = v.validate_iso8601_date("2026-13-45")
    assert ok is False


# ═══ HS Code (WCO 6-10 digits) ═══
def test_hs_valid_6_digit():
    ok, result = v.validate_hs_code("610910")
    assert ok is True
    assert result == "610910"


def test_hs_with_dots_normalized():
    ok, result = v.validate_hs_code("6109.10")
    assert ok is True
    assert result == "610910"


def test_hs_too_short():
    ok, _ = v.validate_hs_code("6109")
    assert ok is False


def test_hs_too_long():
    ok, _ = v.validate_hs_code("12345678901")
    assert ok is False


# ═══ UN/LOCODE ═══
def test_locode_valid():
    ok, result = v.validate_un_locode("PKKHI")
    assert ok is True
    assert result == "PKKHI"


def test_locode_with_spaces():
    ok, result = v.validate_un_locode("PK KHI")
    assert ok is True
    assert result == "PKKHI"


def test_locode_invalid():
    ok, _ = v.validate_un_locode("XX")
    assert ok is False


# ═══ Email (RFC 5322) ═══
def test_email_valid():
    ok, result = v.validate_email("Seller@Test.COM")
    assert ok is True
    assert result == "seller@test.com"


def test_email_invalid_no_at():
    ok, _ = v.validate_email("notanemail")
    assert ok is False


def test_email_invalid_no_domain():
    ok, _ = v.validate_email("user@")
    assert ok is False


# ═══ Incoterms 2020 ═══
def test_incoterms_fob_valid():
    ok, result = v.validate_incoterms("FOB")
    assert ok is True


def test_incoterms_lowercase():
    ok, result = v.validate_incoterms("cif")
    assert ok is True
    assert result == "CIF"


def test_incoterms_invalid():
    ok, _ = v.validate_incoterms("XYZ")
    assert ok is False


# ═══ Unit of measure (UN/CEFACT Rec 20) ═══
def test_unit_kg_valid():
    ok, _ = v.validate_unit_of_measure("KGM")
    assert ok is True


def test_unit_pcs_valid():
    ok, _ = v.validate_unit_of_measure("PCE")
    assert ok is True


def test_unit_invalid():
    ok, _ = v.validate_unit_of_measure("ZZZ")
    assert ok is False


# ═══ Package type ═══
def test_package_ctn_valid():
    ok, _ = v.validate_package_type("CTN")
    assert ok is True


def test_package_invalid():
    ok, _ = v.validate_package_type("ABC")
    assert ok is False


# ═══ Transport mode (UN/CEFACT Rec 19) ═══
def test_mode_sea_valid():
    ok, _ = v.validate_transport_mode("1")
    assert ok is True


def test_mode_air_valid():
    ok, _ = v.validate_transport_mode("4")
    assert ok is True


def test_mode_invalid():
    ok, _ = v.validate_transport_mode("99")
    assert ok is False


# ═══ Document type code (WCO) ═══
def test_doctype_380_valid():
    ok, _ = v.validate_document_type_code("380")
    assert ok is True


def test_doctype_invalid():
    ok, _ = v.validate_document_type_code("999")
    assert ok is False


# ═══ Amount positive ═══
def test_amount_valid_int():
    ok, result = v.validate_amount_positive(5000)
    assert ok is True
    assert result == 5000


def test_amount_string_with_commas():
    ok, result = v.validate_amount_positive("12,000")
    assert ok is True
    assert result == 12000


def test_amount_zero_invalid():
    ok, _ = v.validate_amount_positive(0)
    assert ok is False


def test_amount_negative_invalid():
    ok, _ = v.validate_amount_positive(-100)
    assert ok is False


# ═══ validate_fields (batch) ═══
def test_validate_fields_all_valid():
    fields = {
        "document_currency_code": "usd",
        "document_issue_date": "2026-01-15",
        "hs_code": "6109.10",
        "incoterms": "fob",
        "port_of_loading": "PK KHI",
        "total_invoice_amount": "12,000",
    }
    ok, errors, cleaned = v.validate_fields(fields)
    assert ok is True
    assert errors == []
    assert cleaned["document_currency_code"] == "USD"
    assert cleaned["hs_code"] == "610910"
    assert cleaned["incoterms"] == "FOB"
    assert cleaned["port_of_loading"] == "PKKHI"
    assert cleaned["total_invoice_amount"] == 12000


def test_validate_fields_some_invalid():
    fields = {
        "document_currency_code": "XYZ",
        "hs_code": "abc",
    }
    ok, errors, cleaned = v.validate_fields(fields)
    assert ok is False
    assert len(errors) == 2


def test_validate_fields_skips_none():
    fields = {"document_currency_code": None, "hs_code": None}
    ok, errors, cleaned = v.validate_fields(fields)
    assert ok is True
    assert errors == []


def test_validate_fields_not_dict():
    ok, errors, cleaned = v.validate_fields("not a dict")
    assert ok is False
    assert "fields_not_dict" in errors


def test_validate_fields_empty_dict():
    ok, errors, cleaned = v.validate_fields({})
    assert ok is True
    assert cleaned == {}
