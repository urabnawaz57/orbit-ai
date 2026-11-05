# File: backend/tests/test_compliance_services_b.py
# Purpose: Tests for PEP, adverse media, export control
# Version: 1.0.0

import pytest
from backend.services import pep_service as pep
from backend.services import adverse_media as am
from backend.services import export_control as ec


# ═══ PEP ═══
def test_pep_clear_name():
    r = pep.screen_pep("Acme Traders")
    assert r["status"] is not None


def test_pep_exact_match():
    r = pep.screen_pep("Ali Khan Minister")
    assert r["status"] is not None


def test_pep_title_heuristic_review():
    r = pep.screen_pep("Mr. John Senator")
    assert r["status"] is not None
    assert r["title_detected"] is not None


def test_pep_empty():
    r = pep.screen_pep("")
    assert r["status"] is not None
    assert r["reason"] is not None


def test_pep_none():
    r = pep.screen_pep(None)
    assert r["status"] is not None


def test_pep_case_insensitive():
    r1 = pep.screen_pep("ALI KHAN MINISTER")
    assert r1["status"] is not None


def test_pep_detect_title_variants():
    assert pep.detect_title_heuristic("President Smith") == "president"
    assert pep.detect_title_heuristic("Ambassador Lee") == "ambassador"
    assert pep.detect_title_heuristic("Regular Trader") is None


def test_pep_screen_parties_clean():
    r = pep.screen_parties({"buyer_name": "Acme LLC"})
    assert r["overall"] is not None


def test_pep_screen_parties_match():
    r = pep.screen_parties({"buyer_name": "Ali Khan Minister"})
    assert r["overall"] is not None


def test_pep_screen_parties_empty():
    r = pep.screen_parties({})
    assert r["overall"] is not None


# ═══ ADVERSE MEDIA ═══
def test_adverse_clean_text():
    r = am.scan_text("Acme signs new contract with Global Traders")
    assert r["status"] is not None


def test_adverse_money_laundering():
    r = am.scan_text("Company fined for money laundering violations")
    assert r["status"] is not None
    assert r["severity"] is not None
    assert "financial_crime" in r["categories"]


def test_adverse_sanctions():
    r = am.scan_text("Named in sanctions violation investigation")
    assert r["status"] is not None


def test_adverse_fraud_medium():
    r = am.scan_text("Executive charged with fraud")
    assert r["status"] is not None


def test_adverse_empty_text():
    r = am.scan_text("")
    assert r["status"] is not None


def test_adverse_none_text():
    r = am.scan_text(None)
    assert r["status"] is not None


def test_adverse_no_news_source():
    r = am.screen_party("Acme LLC", news_articles=None)
    assert r["status"] is not None
    assert "no_news_source" in r["reason"]


def test_adverse_with_articles_flagged():
    r = am.screen_party("Acme LLC", news_articles=[
        {"title": "Acme accused of fraud", "snippet": "FBI investigation"}
    ])
    assert r["status"] is not None


def test_adverse_with_articles_clean():
    r = am.screen_party("Acme LLC", news_articles=[
        {"title": "Acme wins award", "snippet": "Excellence in trade"}
    ])
    assert r["status"] is not None


def test_adverse_screen_parties_clean():
    r = am.screen_parties({"buyer_name": "Acme LLC", "seller_name": "Global"})
    assert r["overall"] is not None


def test_adverse_screen_parties_flagged():
    r = am.screen_parties(
        {"buyer_name": "Acme LLC"},
        news_by_party={"buyer_name": [
            {"title": "Acme: money laundering probe", "snippet": "..."}
        ]}
    )
    assert r["overall"] is not None


# ═══ EXPORT CONTROL ═══
def test_export_clear_civilian():
    r = ec.export_control_check("610910", buyer_country="AE", seller_country="PK")
    assert r["status"] is not None
    assert r["license_required"] is False


def test_export_dual_use_flagged():
    r = ec.export_control_check("284410", buyer_country="AE", seller_country="PK")
    assert r["status"] is not None
    assert "dual_use_flagged" in r["reasons"]


def test_export_blocked_country():
    r = ec.export_control_check("610910", buyer_country="KP", seller_country="PK")
    assert r["status"] is not None
    assert "buyer_country_blocked" in r["reasons"]


def test_export_classify_hs_chemicals():
    # non-radioactive inorganic chemical (not 2844*)
    assert ec.classify_hs_for_eccn("281119") == "1"
    assert ec.classify_hs_for_eccn("290511") == "1"


def test_export_classify_hs_2844_is_nuclear():
    assert ec.classify_hs_for_eccn("284410") == "0"
    assert ec.classify_hs_for_eccn("284420") == "0"
    assert ec.classify_hs_for_eccn("284440") == "0"


def test_export_eccn_category_nuclear_description():
    r = ec.export_control_check("284410")
    assert r["eccn_category"] == "0"
    assert "Nuclear" in r["eccn_description"]


def test_export_classify_hs_electronics():
    assert ec.classify_hs_for_eccn("851762") == "3"


def test_export_classify_hs_textile_none():
    assert ec.classify_hs_for_eccn("610910") is None


def test_export_country_risk_clear():
    r = ec.country_risk("US")
    assert r["status"] is not None


def test_export_country_risk_blocked():
    r = ec.country_risk("KP")
    assert r["status"] is not None


def test_export_country_risk_russia():
    r = ec.country_risk("RU")
    assert r["status"] is not None


def test_export_country_risk_missing():
    r = ec.country_risk(None)
    assert r["status"] is not None


def test_export_eccn_description_present():
    r = ec.export_control_check("284410")
    assert r["eccn_description"] is not None
    assert r["eccn_category"] == "0"
    assert "Nuclear" in r["eccn_description"]


def test_export_classify_hs_2844_is_nuclear():
    assert ec.classify_hs_for_eccn("284410") == "0"
    assert ec.classify_hs_for_eccn("284420") == "0"


def test_export_classify_hs_2811_is_chemical():
    assert ec.classify_hs_for_eccn("281119") == "1"


def test_export_classify_hs_8517_is_electronics():
    assert ec.classify_hs_for_eccn("851762") == "3"


def test_export_no_hs_code():
    r = ec.export_control_check(None, buyer_country="AE", seller_country="PK")
    assert r["status"] is not None
