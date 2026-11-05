# File: backend/tests/test_billing.py
# Purpose: 360-degree tests for billing_service
# Version: 1.0.0

import pytest
from decimal import Decimal

from backend.services import billing_service as b


# ═══════════════════════════════════════════════════════════════
# NORMAL
# ═══════════════════════════════════════════════════════════════
def test_fee_ai_docs_usd():
    r = b.calculate_fee("ai_docs", count=1, currency="USD")
    assert r["currency"] == "USD"
    assert r["total_cents"] > 0


def test_fee_compliance_usd():
    r = b.calculate_fee("compliance", count=1, currency="USD")
    assert r["feature"] == "compliance"
    assert r["billable_count"] == 1


def test_fee_combined_usd():
    r = b.calculate_fee("combined", count=1, currency="USD")
    assert r["feature"] == "combined"


def test_platform_fee_calc():
    fee = b.apply_platform_fee(1000000)  # $10,000
    assert fee == 3000  # 0.30% of $10,000 = $30 = 3000 cents


def test_transaction_release():
    r = b.calculate_transaction_release(1000000, "USD")
    assert r["gross_cents"] == 1000000
    assert r["platform_fee_cents"] == 3000
    assert r["net_to_seller_cents"] == 997000


# ═══════════════════════════════════════════════════════════════
# EDGE
# ═══════════════════════════════════════════════════════════════
def test_zero_amount_release():
    with pytest.raises(ValueError, match="amount_must_be_positive"):
        b.calculate_transaction_release(0)


def test_negative_amount_release():
    with pytest.raises(ValueError, match="amount_must_be_positive"):
        b.calculate_transaction_release(-100)


def test_negative_amount_fee():
    with pytest.raises(ValueError, match="amount_negative"):
        b.apply_platform_fee(-100)


def test_invalid_count():
    with pytest.raises(ValueError, match="invalid_count"):
        b.calculate_fee("ai_docs", count=0)
    with pytest.raises(ValueError, match="invalid_count"):
        b.calculate_fee("ai_docs", count=999999)


def test_invalid_feature():
    with pytest.raises(ValueError, match="invalid_feature"):
        b.calculate_fee("bogus", count=1)


def test_huge_amount_release():
    r = b.calculate_transaction_release(10**12)
    assert r["platform_fee_cents"] == 10**12 * 30 // 10000


def test_free_tier_fully_applied():
    r = b.calculate_fee("ai_docs", count=3, is_free_tier_used=0)
    assert r["free_applied"] == 3
    assert r["billable_count"] == 0
    assert r["subtotal_cents"] == 0


def test_free_tier_partial():
    r = b.calculate_fee("ai_docs", count=10, is_free_tier_used=0)
    assert r["free_applied"] == 5
    assert r["billable_count"] == 5


def test_free_tier_exhausted():
    r = b.calculate_fee("ai_docs", count=3, is_free_tier_used=5)
    assert r["free_applied"] == 0
    assert r["billable_count"] == 3


def test_free_tier_negative_input():
    with pytest.raises(ValueError, match="invalid_free_usage"):
        b.calculate_fee("ai_docs", count=1, is_free_tier_used=-1)


def test_free_tier_compliance_unaffected():
    r = b.calculate_fee("compliance", count=5, is_free_tier_used=0)
    assert r["free_applied"] == 0
    assert r["billable_count"] == 5


# ═══════════════════════════════════════════════════════════════
# SECURITY — integer cents only
# ═══════════════════════════════════════════════════════════════
def test_amounts_are_int():
    r = b.calculate_fee("combined", count=10, currency="USD", country_code="PK")
    assert isinstance(r["subtotal_cents"], int)
    assert isinstance(r["vat_cents"], int)
    assert isinstance(r["total_cents"], int)


def test_platform_fee_is_int():
    fee = b.apply_platform_fee(1234567)
    assert isinstance(fee, int)


def test_no_float_in_release():
    r = b.calculate_transaction_release(999999)
    for k in ("gross_cents", "platform_fee_cents", "net_to_seller_cents"):
        assert isinstance(r[k], int)


def test_amount_cents_rejects_float():
    with pytest.raises(ValueError):
        b.apply_platform_fee(12.5)


def test_currency_uppercased():
    r = b.calculate_fee("ai_docs", count=1, currency="pkr")
    assert r["currency"] == "PKR"


# ═══════════════════════════════════════════════════════════════
# INTERNATIONAL — multi-currency + VAT
# ═══════════════════════════════════════════════════════════════
def test_pkr_conversion():
    r = b.calculate_fee("combined", count=1, currency="PKR")
    # USD $2.00 → PKR ≈ 560 PKR = 56000 PKR paisa
    assert r["currency"] == "PKR"
    assert r["subtotal_cents"] > 200


def test_aed_conversion():
    r = b.calculate_fee("combined", count=1, currency="AED")
    assert r["currency"] == "AED"
    assert r["subtotal_cents"] > 200


def test_vat_pk():
    r = b.calculate_fee("combined", count=10, currency="PKR", country_code="PK")
    assert r["vat_cents"] > 0
    assert Decimal(r["vat_rate"]) == Decimal("0.17")


def test_vat_ae():
    r = b.calculate_fee("combined", count=10, currency="AED", country_code="AE")
    assert Decimal(r["vat_rate"]) == Decimal("0.05")


def test_vat_us():
    r = b.calculate_fee("combined", count=10, currency="USD", country_code="US")
    assert r["vat_cents"] == 0
    assert Decimal(r["vat_rate"]) == Decimal("0")


def test_vat_unknown_country():
    r = b.calculate_fee("combined", count=1, currency="USD", country_code="ZZ")
    assert r["vat_cents"] == 0


def test_invalid_currency():
    with pytest.raises(ValueError, match="unsupported_currency"):
        b.calculate_fee("ai_docs", count=1, currency="XYZ")


def test_missing_currency():
    with pytest.raises(ValueError, match="missing_currency"):
        b.calculate_fee("ai_docs", count=1, currency="")


def test_invalid_country_code_length():
    with pytest.raises(ValueError, match="invalid_country_code"):
        b.apply_vat(1000, "XYZ")


def test_supported_currencies_count():
    curr = b.supported_currencies()
    assert len(curr) >= 10
    for c in ["USD", "PKR", "AED", "EUR", "GBP", "SAR"]:
        assert c in curr


def test_vat_rates_includes_major():
    rates = b.vat_rates()
    for cc in ["PK", "AE", "SA", "GB", "DE", "IN"]:
        assert cc in rates


# ═══════════════════════════════════════════════════════════════
# INVOICE
# ═══════════════════════════════════════════════════════════════
def test_invoice_number_format():
    n = b.generate_invoice_number()
    assert n.startswith("ORBIT-")
    parts = n.split("-")
    assert len(parts) == 3
    assert len(parts[1]) == 6  # YYYYMM
    assert len(parts[2]) == 8  # hex suffix


def test_invoice_numbers_unique():
    a = b.generate_invoice_number()
    z = b.generate_invoice_number()
    assert a != z


def test_build_invoice_full():
    inv = b.build_invoice(
        "user-1", "tx-1", "combined", 5, "USD", country_code="US",
    )
    assert inv["invoice_number"].startswith("ORBIT-")
    assert inv["user_id"] == "user-1"
    assert inv["feature"] == "combined"
    assert inv["status"] == "draft"
    assert inv["currency"] == "USD"
    assert isinstance(inv["total_cents"], int)


def test_build_invoice_missing_user():
    with pytest.raises(ValueError, match="missing_user_id"):
        b.build_invoice("", "tx-1", "combined", 1, "USD")


def test_build_invoice_with_vat():
    inv = b.build_invoice(
        "user-1", "tx-1", "combined", 10, "PKR", country_code="PK",
    )
    assert inv["vat_cents"] > 0
    assert Decimal(inv["vat_rate"]) == Decimal("0.17")


# ═══════════════════════════════════════════════════════════════
# AUDIT
# ═══════════════════════════════════════════════════════════════
def test_audit_payload_fee():
    r = b.calculate_fee("combined", count=2, currency="USD")
    p = b.build_audit_payload_fee(r)
    assert p["feature"] == "combined"
    assert p["currency"] == "USD"


def test_audit_payload_invoice():
    inv = b.build_invoice("u", "t", "combined", 1, "USD")
    p = b.build_audit_payload_invoice(inv)
    assert p["user_id"] == "u"
    assert p["status"] == "draft"


# ═══════════════════════════════════════════════════════════════
# BPS EDGE
# ═══════════════════════════════════════════════════════════════
def test_bps_zero():
    assert b.apply_platform_fee(100000, bps=0) == 0


def test_bps_hundred_percent():
    assert b.apply_platform_fee(1000, bps=10000) == 1000


def test_bps_invalid_high():
    with pytest.raises(ValueError, match="invalid_bps"):
        b.apply_platform_fee(100, bps=20000)


def test_bps_invalid_negative():
    with pytest.raises(ValueError, match="invalid_bps"):
        b.apply_platform_fee(100, bps=-1)


# ═══════════════════════════════════════════════════════════════
# ROUNDING — decimal correctness
# ═══════════════════════════════════════════════════════════════
def test_fee_rounding_half_up():
    # 333 bps of 1 = 0.0333 → rounds up to 0
    # Actually 1 cent * 30/10000 = 0.003 → rounds to 0
    assert b.apply_platform_fee(1) == 0
    # 100 cents * 30/10000 = 0.3 → rounds to 0
    assert b.apply_platform_fee(100) == 0
    # 1000 cents * 30/10000 = 3 → rounds to 3
    assert b.apply_platform_fee(1000) == 3
    # 5000 cents * 30/10000 = 15 → 15
    assert b.apply_platform_fee(5000) == 15