# File: backend/services/ucp600_full_engine.py
# Purpose: Complete UCP 600 (39 articles) + ISBP 745 rule engine - machine readable
# Version: 1.0.0
# Dependencies: logging, typing

import logging
from typing import Dict, List, Optional, Any

logger = logging.getLogger(__name__)

# All 39 UCP 600 Articles - machine readable
ARTICLES: Dict[str, Dict[str, Any]] = {
    "1":  {"title": "Application of UCP", "mandatory": False},
    "2":  {"title": "Definitions", "mandatory": True, "keys": ["honour","negotiation","complying_presentation","issuing_bank","nominate_bank"]},
    "3":  {"title": "Interpretations", "mandatory": True, "keys": ["irrevocable","signatures","branches","legal_effect"]},
    "4":  {"title": "Credit v. Contract", "mandatory": True},
    "5":  {"title": "Banks Deal with Documents", "mandatory": True},
    "6":  {"title": "Availability, Expiry, Place", "mandatory": True, "check": "expiry_date_required"},
    "7":  {"title": "Issuing Bank Undertaking", "mandatory": True},
    "8":  {"title": "Confirming Bank Undertaking", "mandatory": False},
    "9":  {"title": "Advising Bank", "mandatory": True},
    "10": {"title": "Amendments", "mandatory": True},
    "11": {"title": "Teletransmission", "mandatory": False},
    "12": {"title": "Nomination", "mandatory": False},
    "13": {"title": "Bank-to-Bank Reimbursement", "mandatory": False},
    "14": {"title": "Standard for Examination", "mandatory": True, "max_days": 5, "presentation_period_default": 21},
    "15": {"title": "Complying Presentation", "mandatory": True},
    "16": {"title": "Discrepant Documents", "mandatory": True, "notice_days": 5},
    "17": {"title": "Original Documents", "mandatory": True},
    "18": {"title": "Commercial Invoice", "mandatory": True, "must_be_made_by": "beneficiary", "must_be_made_to": "applicant"},
    "19": {"title": "Transport Document (multi-modal)", "mandatory": True},
    "20": {"title": "Bill of Lading", "mandatory": True, "must_show": ["port_of_loading","port_of_discharge","shipped_on_board"]},
    "21": {"title": "Non-Negotiable Sea Waybill", "mandatory": True},
    "22": {"title": "Charter Party B/L", "mandatory": True},
    "23": {"title": "Air Transport Document", "mandatory": True},
    "24": {"title": "Road, Rail, Inland Waterway", "mandatory": True},
    "25": {"title": "Courier Receipt", "mandatory": True},
    "26": {"title": "On Deck Shipment", "mandatory": True},
    "27": {"title": "Clean Transport Document", "mandatory": True},
    "28": {"title": "Insurance Document", "mandatory": True, "min_coverage_percent": 110, "currency": "same_as_credit"},
    "29": {"title": "Extension of Expiry", "mandatory": True},
    "30": {"title": "Tolerance in Amount/Credit", "mandatory": True, "default_tolerance_percent": 5, "quantity_variance": "5_percent_or_10_percent"},
    "31": {"title": "Partial Drawings/Shipments", "mandatory": True},
    "32": {"title": "Instalment Drawings", "mandatory": True},
    "33": {"title": "Hours of Presentation", "mandatory": True},
    "34": {"title": "General Disclaimers", "mandatory": True},
    "35": {"title": "Documents Lost in Transit", "mandatory": True},
    "36": {"title": "Force Majeure", "mandatory": True},
    "37": {"title": "Disclaimer on Effectiveness", "mandatory": True},
    "38": {"title": "Transferable Credit", "mandatory": False},
    "39": {"title": "Assignment of Proceeds", "mandatory": False},
}

# ISBP 745 - International Standard Banking Practice
ISBP_745: Dict[str, Dict[str, Any]] = {
    "A": {"title": "General Principles", "checks": ["no_abbreviations_conflict","language_acceptable","math_calculations_recheck"]},
    "C": {"title": "Certificates", "checks": ["signature_required","date_within_validity"]},
    "D": {"title": "Drafts", "checks": ["amount_matches_invoice","tenor_matches_credit"]},
    "E": {"title": "Invoices", "checks": ["goods_match_description","consignee_correct","no_extra_charges_unless_allowed","currency_matches"]},
    "F": {"title": "Transport Docs (general)", "checks": ["all_originals_present","no_alteration_without_auth"]},
    "G": {"title": "Bills of Lading", "checks": ["on_board_notation","port_names_exact","consignee_correct"]},
    "H": {"title": "Air Transport", "checks": ["awb_number","flight_date","goods_desc_match"]},
    "J": {"title": "Insurance", "checks": ["tenor_matches","coverage_min_110","currency_matches"]},
    "K": {"title": "Originals & Copies", "checks": ["marked_original","signature_original"]},
    "L": {"title": "Origin Certificates", "checks": ["issuing_authority_acceptable","origin_country_match"]},
    "M": {"title": "Packing Lists", "checks": ["weight_match_invoice","quantity_match_invoice","marks_match"]},
}

# Tolerance rules
TOLERANCE_RULES = {
    "ABOUT": 10,
    "APPROX": 10,
    "CIRCA": 10,
    "UP_TO": 0,
    "NOT_EXCEEDING": 0,
    "MINIMUM": 0,
    "MAXIMUM": 0,
    "DEFAULT": 5,
}

def get_article(article_num: str) -> Optional[Dict[str, Any]]:
    try:
        return ARTICLES.get(str(article_num))
    except Exception as e:
        logger.error("get_article failed: %s", e)
        return None

def get_isbp(section: str) -> Optional[Dict[str, Any]]:
    try:
        return ISBP_745.get(section.upper())
    except Exception as e:
        logger.error("get_isbp failed: %s", e)
        return None

def check_tolerance(credit_amount: int, invoice_amount: int, tolerance_word: Optional[str] = None) -> Dict[str, Any]:
    """Check Article 30 tolerance. Amounts are integer cents."""
    try:
        if not isinstance(credit_amount, int) or not isinstance(invoice_amount, int):
            return {"valid": False, "reason": "amounts_must_be_integer_cents"}
        if credit_amount <= 0:
            return {"valid": False, "reason": "credit_amount_positive_required"}
        percent = TOLERANCE_RULES["DEFAULT"]
        if tolerance_word:
            w = tolerance_word.upper().strip()
            for k, v in TOLERANCE_RULES.items():
                if k in w:
                    percent = v
                    break
        min_amt = int(credit_amount * (100 - percent) / 100)
        max_amt = int(credit_amount * (100 + percent) / 100)
        allowed = min_amt <= invoice_amount <= max_amt
        return {
            "valid": True,
            "allowed": allowed,
            "tolerance_percent": percent,
            "min_amount": min_amt,
            "max_amount": max_amt,
            "invoice_amount": invoice_amount,
            "article": "30",
        }
    except Exception as e:
        logger.error("check_tolerance failed: %s", e, exc_info=True)
        return {"valid": False, "reason": str(e)}

def check_presentation_period(issue_date_iso: str, presentation_date_iso: str, credit_expiry_iso: str, period_days: Optional[int] = None) -> Dict[str, Any]:
    """Article 14c: presentation within 21 days of shipment, before expiry."""
    try:
        from datetime import date
        def _parse(s):
            y, m, d = s.split("-")
            return date(int(y), int(m), int(d))
        issue = _parse(issue_date_iso)
        pres = _parse(presentation_date_iso)
        exp = _parse(credit_expiry_iso)
        max_days = period_days or ARTICLES["14"]["presentation_period_default"]
        days_elapsed = (pres - issue).days
        within_period = days_elapsed <= max_days
        within_expiry = pres <= exp
        return {
            "valid": True,
            "within_period": within_period,
            "within_expiry": within_expiry,
            "days_elapsed": days_elapsed,
            "max_days": max_days,
            "article": "14c",
            "allowed": within_period and within_expiry,
        }
    except Exception as e:
        logger.error("check_presentation_period failed: %s", e, exc_info=True)
        return {"valid": False, "reason": str(e)}

def list_articles() -> List[Dict[str, str]]:
    return [{"number": k, "title": v["title"]} for k, v in ARTICLES.items()]

def list_isbp() -> List[Dict[str, str]]:
    return [{"section": k, "title": v["title"]} for k, v in ISBP_745.items()]