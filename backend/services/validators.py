# File: backend/services/validators.py
# Purpose: International field validators (ISO 4217, ISO 8601, HS Code, UN/LOCODE, etc.)
# Version: 1.0.0
# Dependencies: re, datetime

import re
import logging
from datetime import datetime

logger = logging.getLogger(__name__)

# ISO 4217 currencies (subset - major trade currencies)
ISO_4217_CURRENCIES = {
    "USD", "EUR", "GBP", "JPY", "CNY", "CHF", "AUD", "CAD", "HKD", "SGD",
    "PKR", "AED", "SAR", "QAR", "KWD", "BHD", "OMR", "INR", "BDT", "LKR",
    "MYR", "IDR", "THB", "VND", "PHP", "KRW", "TWD", "NZD", "ZAR", "EGP",
    "TRY", "RUB", "BRL", "MXN", "ARS", "CLP", "COP", "PEN", "NGN", "KES",
}

# Incoterms 2020
INCOTERMS_2020 = {
    "EXW", "FCA", "CPT", "CIP", "DAP", "DPU", "DDP",
    "FAS", "FOB", "CFR", "CIF",
}

# UN/CEFACT Rec 20 - common units of measure
UNITS_OF_MEASURE = {
    "KGM", "GRM", "TNE", "LTR", "MLT", "MTR", "CMT", "MMT", "KMT",
    "PCE", "SET", "PR", "DZN", "NPR", "BAG", "BOX", "CTN", "PLT", "DRM", "PKG",
    "SQM", "SQC", "SQK", "CBM", "CBF", "FTK", "GLL", "OZA", "LBR",
}

# UN/CEFACT package types
PACKAGE_TYPES = {
    "CTN", "PLT", "DRM", "BAG", "BOX", "CRT", "PKG", "PCS", "PAL", "BAL",
    "BDL", "CAS", "SKD", "TRB",
}

# UN/CEFACT Rec 19 transport modes
TRANSPORT_MODES = {"1", "2", "3", "4", "5", "7", "8", "9"}

# WCO document type codes (subset)
DOCUMENT_TYPE_CODES = {"380", "271", "705", "381", "384", "386"}

# Regex patterns
ISO8601_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
HS_CODE_RE = re.compile(r"^\d{6,10}$")
UN_LOCODE_RE = re.compile(r"^[A-Z]{2}[A-Z0-9]{3}$")
EMAIL_RFC5322 = re.compile(r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}$")


def validate_currency(value):
    if value is None:
        return False, "currency_missing"
    if not isinstance(value, str):
        return False, "currency_not_string"
    v = value.strip().upper()
    if v not in ISO_4217_CURRENCIES:
        return False, "invalid_iso4217: " + v
    return True, v


def validate_iso8601_date(value):
    if value is None:
        return False, "date_missing"
    if not isinstance(value, str):
        return False, "date_not_string"
    v = value.strip()
    if not ISO8601_DATE.match(v):
        return False, "invalid_iso8601_format: " + v
    try:
        datetime.strptime(v, "%Y-%m-%d")
    except ValueError:
        return False, "invalid_calendar_date: " + v
    return True, v


def validate_hs_code(value):
    if value is None:
        return False, "hs_missing"
    s = "".join(c for c in str(value) if c.isdigit())
    if not HS_CODE_RE.match(s):
        return False, "hs_must_be_6_to_10_digits: " + s
    return True, s


def validate_un_locode(value):
    if value is None:
        return False, "locode_missing"
    v = str(value).strip().upper().replace(" ", "")
    if not UN_LOCODE_RE.match(v):
        return False, "invalid_unlocode: " + v
    return True, v


def validate_email(value):
    if value is None:
        return False, "email_missing"
    v = str(value).strip()
    if not EMAIL_RFC5322.match(v):
        return False, "invalid_email_rfc5322: " + v
    return True, v.lower()


def validate_incoterms(value):
    if value is None:
        return False, "incoterms_missing"
    v = str(value).strip().upper()
    if v not in INCOTERMS_2020:
        return False, "invalid_incoterms_2020: " + v
    return True, v


def validate_unit_of_measure(value):
    if value is None:
        return False, "unit_missing"
    v = str(value).strip().upper()
    if v not in UNITS_OF_MEASURE:
        return False, "invalid_uncefact_rec20_unit: " + v
    return True, v


def validate_package_type(value):
    if value is None:
        return False, "package_type_missing"
    v = str(value).strip().upper()
    if v not in PACKAGE_TYPES:
        return False, "invalid_package_type: " + v
    return True, v


def validate_transport_mode(value):
    if value is None:
        return False, "mode_missing"
    v = str(value).strip()
    if v not in TRANSPORT_MODES:
        return False, "invalid_uncefact_rec19_mode: " + v
    return True, v


def validate_document_type_code(value):
    if value is None:
        return False, "doc_type_missing"
    v = str(value).strip()
    if v not in DOCUMENT_TYPE_CODES:
        return False, "invalid_wco_doc_type: " + v
    return True, v


def validate_amount_positive(value):
    if value is None:
        return False, "amount_missing"
    try:
        if isinstance(value, str):
            value = value.replace(",", "").strip()
        n = float(value)
    except (ValueError, TypeError):
        return False, "amount_not_numeric"
    if n <= 0:
        return False, "amount_must_be_positive"
    return True, int(round(n))


FIELD_RULES = {
    "document_currency_code": validate_currency,
    "document_issue_date": validate_iso8601_date,
    "document_type_code": validate_document_type_code,
    "hs_code": validate_hs_code,
    "incoterms": validate_incoterms,
    "unit_of_measure": validate_unit_of_measure,
    "package_type_code": validate_package_type,
    "transport_mode_code": validate_transport_mode,
    "port_of_loading": validate_un_locode,
    "port_of_discharge": validate_un_locode,
    "total_invoice_amount": validate_amount_positive,
    "invoice_line_amount": validate_amount_positive,
}


def validate_fields(fields):
    """Validate dict of extracted fields. Returns (ok, errors, cleaned)."""
    if not isinstance(fields, dict):
        return False, ["fields_not_dict"], {}

    errors = []
    cleaned = dict(fields)

    for field, validator in FIELD_RULES.items():
        val = fields.get(field)
        if val is None or val == "":
            continue
        ok, result = validator(val)
        if ok:
            cleaned[field] = result
        else:
            errors.append(field + ": " + str(result))

    return len(errors) == 0, errors, cleaned
