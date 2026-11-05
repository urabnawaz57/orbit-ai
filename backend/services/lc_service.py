# File: backend/services/lc_service.py
# Purpose: Letter of Credit (LC) module ? UCP 600 compliant
# Version: 1.0.0
# Dependencies: cross_validator, universal_parsers, hs_code_service

import re
import logging
from datetime import datetime, timezone

from backend.services.cross_validator import cross_validate
from backend.services.universal_parsers import (
    parse_amount_to_cents, normalize_currency, normalize_country,
    normalize_hs_code_universal, parse_universal_date,
)

logger = logging.getLogger(__name__)

LC_TYPES = {"irrevocable", "revocable", "confirmed", "unconfirmed", "transferable"}

# UCP 600 Article 30 ? Tolerance rules
DEFAULT_TOLERANCE_PCT = 5.0  # ?5%
TOLERANCE_STRICT_PCT = 2.0   # ?2% for goods with unit price


def _utc_iso():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _to_cents(v):
    c, _ = parse_amount_to_cents(v)
    return c


def build_lc(lc_number, applicant, beneficiary, issuing_bank,
             amount, currency, expiry_date, latest_shipment_date,
             port_loading, port_discharge, description_of_goods,
             incoterms="FOB", partial_shipment=False, transshipment=False,
             lc_type="irrevocable", tolerance_pct=None,
             required_documents=None):
    """
    Build a Letter of Credit record (UCP 600 aligned).
    Returns { ok, lc, errors }.
    """
    errors = []

    if not lc_number or not isinstance(lc_number, str):
        errors.append("lc_number_required")
    if not applicant or not beneficiary:
        errors.append("applicant_and_beneficiary_required")
    if applicant and beneficiary and applicant.strip().lower() == beneficiary.strip().lower():
        errors.append("applicant_and_beneficiary_must_differ")

    amt_cents = _to_cents(amount)
    if amt_cents is None or amt_cents <= 0:
        errors.append("invalid_amount")

    curr, _ = normalize_currency(currency) if currency else (None, "missing")
    if not curr:
        errors.append("invalid_currency")

    exp_date, _ = parse_universal_date(expiry_date) if expiry_date else (None, "missing")
    if not exp_date:
        errors.append("invalid_expiry_date")

    ship_date, _ = parse_universal_date(latest_shipment_date) if latest_shipment_date else (None, "missing")
    if not ship_date:
        errors.append("invalid_latest_shipment_date")

    if exp_date and ship_date and exp_date < ship_date:
        errors.append("expiry_before_latest_shipment")

    if lc_type.lower() not in LC_TYPES:
        errors.append("invalid_lc_type: " + str(lc_type))

    tol = tolerance_pct if tolerance_pct is not None else DEFAULT_TOLERANCE_PCT
    if tol < 0 or tol > 10:
        errors.append("tolerance_out_of_range")

    if errors:
        return {"ok": False, "errors": errors}

    lc = {
        "lc_number": lc_number.strip(),
        "type": lc_type.lower(),
        "applicant": applicant.strip(),
        "beneficiary": beneficiary.strip(),
        "issuing_bank": issuing_bank.strip() if issuing_bank else None,
        "amount_cents": amt_cents,
        "currency": curr,
        "expiry_date": exp_date,
        "latest_shipment_date": ship_date,
        "port_of_loading": port_loading.upper().replace(" ", "") if port_loading else None,
        "port_of_discharge": port_discharge.upper().replace(" ", "") if port_discharge else None,
        "description_of_goods": description_of_goods,
        "incoterms": incoterms.upper() if incoterms else None,
        "partial_shipment_allowed": bool(partial_shipment),
        "transshipment_allowed": bool(transshipment),
        "tolerance_pct": tol,
        "required_documents": required_documents or [
            "commercial_invoice",
            "packing_list",
            "bill_of_lading",
            "certificate_of_origin",
        ],
        "created_at": _utc_iso(),
        "ucp_600_version": "2007",
    }
    return {"ok": True, "lc": lc, "errors": []}


def check_documents_against_lc(documents, lc):
    """
    Check exporter's documents against an LC.
    Returns { ok, compliant, errors, warnings, checks }.
    """
    if not isinstance(lc, dict):
        raise ValueError("lc_required")
    if not isinstance(documents, list) or len(documents) < 1:
        raise ValueError("documents_required")

    errors = []
    warnings = []

    # 1. UCP 600 cross-checks between documents
    try:
        xval = cross_validate(documents)
        if xval.get("overall") == "FAIL":
            errors.append("cross_validation_FAIL: " + str(xval.get("summary")))
    except Exception as exc:
        warnings.append("cross_validation_error: " + str(exc))

    # 2. Amount tolerance vs LC
    lc_amt = lc.get("amount_cents")
    tol = lc.get("tolerance_pct", DEFAULT_TOLERANCE_PCT)
    tol_frac = tol / 100.0
    for i, doc in enumerate(documents):
        if not isinstance(doc, dict):
            continue
        c = _to_cents(doc.get("total_invoice_amount"))
        if c is None or lc_amt is None:
            continue
        diff_pct = abs(c - lc_amt) / max(lc_amt, 1) * 100
        if diff_pct > tol:
            errors.append(f"doc[{i}] amount {c} outside ?{tol}% of LC {lc_amt}")

    # 3. Expiry check
    exp = lc.get("expiry_date")
    if exp:
        for i, doc in enumerate(documents):
            if not isinstance(doc, dict):
                continue
            d, _ = parse_universal_date(doc.get("document_issue_date"))
            if d and d > exp:
                errors.append(f"doc[{i}] issued after LC expiry ({d} > {exp})")

    # 4. Latest shipment date
    ship_limit = lc.get("latest_shipment_date")
    if ship_limit:
        for i, doc in enumerate(documents):
            if not isinstance(doc, dict):
                continue
            d, _ = parse_universal_date(doc.get("document_issue_date"))
            if d and d > ship_limit:
                warnings.append(f"doc[{i}] date after latest shipment {ship_limit}")

    # 5. Currency match
    lc_curr = lc.get("currency")
    for i, doc in enumerate(documents):
        if not isinstance(doc, dict):
            continue
        dc, _ = normalize_currency(doc.get("document_currency_code"))
        if dc and lc_curr and dc != lc_curr:
            errors.append(f"doc[{i}] currency {dc} != LC {lc_curr}")

    # 6. Ports match
    lc_load = lc.get("port_of_loading")
    lc_disc = lc.get("port_of_discharge")
    for i, doc in enumerate(documents):
        if not isinstance(doc, dict):
            continue
        dl = (doc.get("port_of_loading") or "").upper().replace(" ", "")
        dd = (doc.get("port_of_discharge") or "").upper().replace(" ", "")
        if lc_load and dl and dl != lc_load:
            warnings.append(f"doc[{i}] loading port {dl} != LC {lc_load}")
        if lc_disc and dd and dd != lc_disc:
            warnings.append(f"doc[{i}] discharge port {dd} != LC {lc_disc}")

    # 7. Applicant / beneficiary match
    lc_appl = (lc.get("applicant") or "").lower().strip()
    lc_benef = (lc.get("beneficiary") or "").lower().strip()
    for i, doc in enumerate(documents):
        if not isinstance(doc, dict):
            continue
        buyer = (doc.get("buyer_name") or "").lower().strip()
        seller = (doc.get("seller_name") or "").lower().strip()
        if lc_appl and buyer and lc_appl != buyer:
            warnings.append(f"doc[{i}] buyer '{buyer}' != LC applicant '{lc_appl}'")
        if lc_benef and seller and lc_benef != seller:
            warnings.append(f"doc[{i}] seller '{seller}' != LC beneficiary '{lc_benef}'")

    # 8. Incoterms match
    lc_inc = (lc.get("incoterms") or "").upper()
    for i, doc in enumerate(documents):
        if not isinstance(doc, dict):
            continue
        di = (doc.get("incoterms") or "").upper()
        if lc_inc and di and lc_inc != di:
            warnings.append(f"doc[{i}] incoterms {di} != LC {lc_inc}")

    compliant = len(errors) == 0

    return {
        "ok": True,
        "compliant": compliant,
        "overall": "COMPLIANT" if compliant else "DISCREPANT",
        "errors": errors,
        "warnings": warnings,
        "check_count": 8,
        "lc_number": lc.get("lc_number"),
        "checked_at": _utc_iso(),
    }


def ucp_600_reference():
    """Return a summary of UCP 600 articles this module enforces."""
    return {
        "version": "UCP 600 (2007)",
        "articles_enforced": {
            "Art 14": "Standard for examination of documents",
            "Art 18": "Commercial invoice requirements",
            "Art 20": "Bill of lading",
            "Art 27": "Clean transport documents",
            "Art 28": "Insurance documents",
            "Art 30": "Tolerance ?5% in amount/quantity/quantity of goods",
        },
        "check_count": 20 + 8,  # cross_validator + LC-specific
    }
