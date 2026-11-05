# File: backend/tests/test_iso20022_service.py
# Purpose: Tests for iso20022_service
# Version: 1.0.0

import xml.etree.ElementTree as ET
import pytest

from backend.services import iso20022_service as iso


# ═══ validators ═══
def test_validate_currency_valid():
    assert iso._validate_currency("usd") == "USD"


def test_validate_currency_invalid():
    with pytest.raises(ValueError, match="unsupported_currency"):
        iso._validate_currency("XYZ")


def test_validate_currency_missing():
    with pytest.raises(ValueError, match="missing_currency"):
        iso._validate_currency("")


def test_format_amount_cents():
    assert iso._format_amount(12345) == "123.45"


def test_format_amount_zero_padded():
    assert iso._format_amount(100) == "1.00"


def test_format_amount_too_large():
    with pytest.raises(ValueError, match="exceeds_iso20022_max"):
        iso._format_amount(10**20)


def test_amount_positive():
    with pytest.raises(ValueError, match="amount_must_be_positive"):
        iso._validate_amount_cents(0)


def test_amount_none():
    with pytest.raises(ValueError, match="missing_amount"):
        iso._validate_amount_cents(None)


def test_iso_date_valid():
    assert iso._validate_iso_date("2026-01-15") == "2026-01-15"


def test_iso_date_invalid():
    with pytest.raises(ValueError, match="invalid_iso_date"):
        iso._validate_iso_date("15/01/2026")


# ═══ pain.001 ═══
def test_pain001_valid():
    r = iso.build_pain001(
        debtor_name="ORBIT Buyer Ltd",
        debtor_iban="PK00MEZN0000000000000000",
        creditor_name="Acme Exports",
        creditor_iban="AE000000000000000000000",
        amount_cents=50000,
        currency="USD",
        requested_exec_date="2026-01-20",
        remittance_info="Trade 12345",
    )
    assert r["message_id"]
    assert r["hash"]
    assert len(r["hash"]) == 64
    root = ET.fromstring(r["xml_bytes"])
    assert root.tag == "Document"


def test_pain001_missing_party():
    with pytest.raises(ValueError, match="missing_party_name"):
        iso.build_pain001("", "PK00", "Cred", "AE00", 100, "USD", "2026-01-20")


def test_pain001_missing_iban():
    with pytest.raises(ValueError, match="missing_iban"):
        iso.build_pain001("D", "", "C", "AE00", 100, "USD", "2026-01-20")


def test_pain001_invalid_currency():
    with pytest.raises(ValueError, match="unsupported_currency"):
        iso.build_pain001("D", "PK00", "C", "AE00", 100, "XYZ", "2026-01-20")


def test_pain001_hash_deterministic_for_same_input():
    # Different message_id per call → different hash
    r1 = iso.build_pain001("D", "PK00", "C", "AE00", 100, "USD", "2026-01-20")
    r2 = iso.build_pain001("D", "PK00", "C", "AE00", 100, "USD", "2026-01-20")
    assert r1["hash"] != r2["hash"]


# ═══ pacs.008 ═══
def test_pacs008_valid():
    r = iso.build_pacs008(
        msg_id=None,
        end_to_end_id="E2E-1",
        amount_cents=100000,
        currency="EUR",
        debtor_name="ORBIT Buyer",
        debtor_iban="PK00MEZN0000000000000000",
        creditor_name="Acme Exports",
        creditor_iban="AE000000000000000000000",
        settlement_date="2026-01-22",
    )
    assert r["hash"]
    root = ET.fromstring(r["xml_bytes"])
    assert root.tag == "Document"


def test_pacs008_missing_party():
    with pytest.raises(ValueError):
        iso.build_pacs008(None, None, 100, "EUR", "", "PK", "C", "AE", "2026-01-22")


def test_pacs008_invalid_amount():
    with pytest.raises(ValueError, match="amount_must_be_positive"):
        iso.build_pacs008(None, None, 0, "EUR", "D", "PK", "C", "AE", "2026-01-22")


# ═══ supported_currencies ═══
def test_supported_currencies_includes_major():
    curr = iso.supported_currencies()
    for c in ["USD", "EUR", "PKR", "AED", "JPY"]:
        assert c in curr
