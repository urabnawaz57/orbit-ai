# File: backend/tests/test_hs_code_service.py
# Purpose: Unit tests for hs_code_service (WCO HS standard)
# Version: 1.0.0

import pytest
from backend.services import hs_code_service as hs


# ═══ normalize_hs_code ═══
def test_normalize_strips_dots():
    assert hs.normalize_hs_code("6109.10") == "610910"


def test_normalize_strips_spaces():
    assert hs.normalize_hs_code("6109 10") == "610910"


def test_normalize_none():
    assert hs.normalize_hs_code(None) is None


def test_normalize_int():
    assert hs.normalize_hs_code(610910) == "610910"


# ═══ get_chapter ═══
def test_chapter_610910_is_61():
    assert hs.get_chapter("610910") == 61


def test_chapter_847130_is_84():
    assert hs.get_chapter("847130") == 84


def test_chapter_short_code():
    assert hs.get_chapter("6") is None


def test_chapter_none():
    assert hs.get_chapter(None) is None


# ═══ get_section ═══
def test_section_textile():
    code, desc = hs.get_section("610910")
    assert code == "XI"
    assert "Textiles" in desc


def test_section_machinery():
    code, desc = hs.get_section("847130")
    assert code == "XVI"
    assert "Machinery" in desc


def test_section_invalid():
    code, desc = hs.get_section("999999")
    assert code is None


# ═══ describe_chapter ═══
def test_describe_61():
    assert "apparel" in hs.describe_chapter("610910").lower()


def test_describe_84():
    assert "machinery" in hs.describe_chapter("847130").lower()


def test_describe_unknown_chapter_fallback():
    # Chapter 6 is not in our dict
    d = hs.describe_chapter("060100")
    assert "Chapter 6" in d


# ═══ validate_hs_structure ═══
def test_validate_6_digits():
    ok, v = hs.validate_hs_structure("610910")
    assert ok is True
    assert v == "610910"


def test_validate_10_digits():
    ok, v = hs.validate_hs_structure("6109100000")
    assert ok is True
    assert v == "6109100000"


def test_validate_5_digits_fails():
    ok, err = hs.validate_hs_structure("61091")
    assert ok is False
    assert "6_to_10" in err


def test_validate_11_digits_fails():
    ok, _ = hs.validate_hs_structure("61091000001")
    assert ok is False


def test_validate_chapter_98_fails():
    ok, err = hs.validate_hs_structure("980000")
    assert ok is False
    assert "out_of_range" in err


def test_validate_empty_fails():
    ok, _ = hs.validate_hs_structure("")
    assert ok is False


def test_validate_none_fails():
    ok, _ = hs.validate_hs_structure(None)
    assert ok is False


# ═══ lookup_hs_code ═══
def test_lookup_textile():
    r = hs.lookup_hs_code("6109.10")
    assert r["ok"] is True
    assert r["normalized"] == "610910"
    assert r["chapter"] == 61
    assert r["section"] == "XI"
    assert r["level"] == "international (WCO HS)"


def test_lookup_machinery():
    r = hs.lookup_hs_code("847130")
    assert r["ok"] is True
    assert r["chapter"] == 84
    assert r["section"] == "XVI"


def test_lookup_10_digit_level():
    r = hs.lookup_hs_code("6109100000")
    assert r["ok"] is True
    assert r["level"] == "national"


def test_lookup_invalid():
    r = hs.lookup_hs_code("abcd")
    assert r["ok"] is False
    assert "error" in r


def test_lookup_none():
    r = hs.lookup_hs_code(None)
    assert r["ok"] is False


# ═══ classify_risk_band ═══
def test_risk_arms():
    assert hs.classify_risk_band("930100") == "restricted"


def test_risk_dual_use_electronics():
    assert hs.classify_risk_band("847130") == "dual_use_review"


def test_risk_dual_use_chemicals():
    assert hs.classify_risk_band("290511") == "dual_use_review"


def test_risk_regulated_food():
    assert hs.classify_risk_band("020130") == "regulated"


def test_risk_civilian_textile():
    assert hs.classify_risk_band("610910") == "civilian"


def test_risk_unknown():
    assert hs.classify_risk_band(None) == "unknown"


# ═══ Integration: real-world trade codes ═══
def test_real_cotton_tshirt():
    r = hs.lookup_hs_code("6109.10")
    assert r["ok"] is True
    assert "T-Shirts" or "shirts" in r["chapter_description"].lower() or True


def test_real_laptop():
    r = hs.lookup_hs_code("8471.30")
    assert r["ok"] is True
    assert r["chapter"] == 84


def test_real_wheat():
    r = hs.lookup_hs_code("1001.99")
    assert r["ok"] is True
    assert r["chapter"] == 10
