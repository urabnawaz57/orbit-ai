# File: backend/services/iso20022_service.py
# Purpose: ISO 20022 financial messaging (pain.001 + pacs.008 subset)
# Version: 1.0.0
# Dependencies: xml.etree.ElementTree, hashlib, datetime, logging

import uuid
import hashlib
import logging
from datetime import datetime, timezone
from xml.etree.ElementTree import Element, SubElement, tostring

logger = logging.getLogger(__name__)

NAMESPACE = "urn:iso:std:iso:20022:tech:xsd"
AMOUNT_PATTERN_LEN = 18

SUPPORTED_CURRENCIES = {"USD", "EUR", "GBP", "PKR", "AED", "SAR", "JPY",
                        "CNY", "CHF", "INR", "TRY", "RUB"}


def _utc_iso():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _new_message_id():
    return uuid.uuid4().hex[:35].upper()


def _validate_currency(curr):
    if not curr or not isinstance(curr, str):
        raise ValueError("missing_currency")
    if curr.upper() not in SUPPORTED_CURRENCIES:
        raise ValueError("unsupported_currency: " + curr)
    return curr.upper()


def _validate_amount_cents(cents):
    if cents is None:
        raise ValueError("missing_amount")
    try:
        c = int(cents)
    except (ValueError, TypeError):
        raise ValueError("invalid_amount")
    if c <= 0:
        raise ValueError("amount_must_be_positive")
    return c


def _format_amount(cents):
    """ISO 20022 amount: major.minor with 2 decimals, max 18 chars total."""
    major = cents // 100
    minor = cents % 100
    s = f"{major}.{minor:02d}"
    if len(s) > AMOUNT_PATTERN_LEN:
        raise ValueError("amount_exceeds_iso20022_max")
    return s


def _validate_iso_date(date_str):
    if not date_str:
        raise ValueError("missing_date")
    try:
        datetime.strptime(date_str, "%Y-%m-%d")
    except ValueError:
        raise ValueError("invalid_iso_date")
    return date_str


def build_pain001(debtor_name, debtor_iban, creditor_name, creditor_iban,
                  amount_cents, currency, requested_exec_date,
                  remittance_info=None, end_to_end_id=None):
    """
    Build an ISO 20022 pain.001.001.03 Customer Credit Transfer Initiation.
    Returns { message_id, xml_bytes, hash, created_at }.
    """
    currency = _validate_currency(currency)
    amount = _format_amount(_validate_amount_cents(amount_cents))
    exec_date = _validate_iso_date(requested_exec_date)

    if not debtor_name or not creditor_name:
        raise ValueError("missing_party_name")
    if not debtor_iban or not creditor_iban:
        raise ValueError("missing_iban")

    msg_id = _new_message_id()
    e2e = end_to_end_id or msg_id
    now = _utc_iso()

    root = Element("Document")
    cstmr = SubElement(root, "CstmrCdtTrfInitn")
    grp = SubElement(cstmr, "GrpHdr")
    SubElement(grp, "MsgId").text = msg_id
    SubElement(grp, "CreDtTm").text = now
    SubElement(grp, "NbOfTxs").text = "1"
    SubElement(grp, "CtrlSum").text = amount

    pmt = SubElement(cstmr, "PmtInf")
    SubElement(pmt, "PmtInfId").text = msg_id + "P"
    SubElement(pmt, "PmtMtd").text = "TRF"
    SubElement(pmt, "ReqdExctnDt").text = exec_date

    dbtr = SubElement(pmt, "Dbtr")
    SubElement(dbtr, "Nm").text = debtor_name[:140]
    dbtr_acct = SubElement(pmt, "DbtrAcct")
    dbtr_id = SubElement(dbtr_acct, "Id")
    SubElement(dbtr_id, "IBAN").text = debtor_iban[:34]

    tx = SubElement(pmt, "CdtTrfTxInf")
    pmt_id = SubElement(tx, "PmtId")
    SubElement(pmt_id, "EndToEndId").text = e2e[:35]
    amt = SubElement(tx, "Amt")
    inst = SubElement(amt, "InstdAmt", Ccy=currency)
    inst.text = amount
    cdtr = SubElement(tx, "Cdtr")
    SubElement(cdtr, "Nm").text = creditor_name[:140]
    cdtr_acct = SubElement(tx, "CdtrAcct")
    cdtr_id = SubElement(cdtr_acct, "Id")
    SubElement(cdtr_id, "IBAN").text = creditor_iban[:34]
    if remittance_info:
        rmt = SubElement(tx, "RmtInf")
        SubElement(rmt, "Ustrd").text = remittance_info[:140]

    xml_bytes = b'<?xml version="1.0" encoding="UTF-8"?>\n' + tostring(root, encoding="utf-8")
    hash_ = hashlib.sha256(xml_bytes).hexdigest()
    return {"message_id": msg_id, "xml_bytes": xml_bytes,
            "hash": hash_, "created_at": now}


def build_pacs008(msg_id, end_to_end_id, amount_cents, currency,
                  debtor_name, debtor_iban, creditor_name, creditor_iban,
                  settlement_date, transaction_id=None):
    """
    Build an ISO 20022 pacs.008.001.08 FI To FI Customer Credit Transfer.
    """
    currency = _validate_currency(currency)
    amount = _format_amount(_validate_amount_cents(amount_cents))
    settle = _validate_iso_date(settlement_date)

    if not debtor_name or not creditor_name:
        raise ValueError("missing_party_name")

    tx_id = transaction_id or uuid.uuid4().hex[:35].upper()
    now = _utc_iso()

    root = Element("Document")
    fi = SubElement(root, "FIToFICstmrCdtTrf")
    grp = SubElement(fi, "GrpHdr")
    SubElement(grp, "MsgId").text = (msg_id or _new_message_id())[:35]
    SubElement(grp, "CreDtTm").text = now
    SubElement(grp, "NbOfTxs").text = "1"
    SubElement(grp, "SttlmInf").append(Element("SttlmMtd"))

    tx = SubElement(fi, "CdtTrfTxInf")
    pmt_id = SubElement(tx, "PmtId")
    SubElement(pmt_id, "InstrId").text = tx_id[:35]
    SubElement(pmt_id, "EndToEndId").text = (end_to_end_id or tx_id)[:35]
    SubElement(pmt_id, "TxId").text = tx_id[:35]

    intb = SubElement(tx, "IntrBkSttlmAmt", Ccy=currency)
    intb.text = amount
    SubElement(tx, "IntrBkSttlmDt").text = settle

    dbtr = SubElement(tx, "Dbtr")
    SubElement(dbtr, "Nm").text = debtor_name[:140]
    dbtr_acct = SubElement(tx, "DbtrAcct")
    SubElement(SubElement(dbtr_acct, "Id"), "IBAN").text = debtor_iban[:34]

    cdtr = SubElement(tx, "Cdtr")
    SubElement(cdtr, "Nm").text = creditor_name[:140]
    cdtr_acct = SubElement(tx, "CdtrAcct")
    SubElement(SubElement(cdtr_acct, "Id"), "IBAN").text = creditor_iban[:34]

    xml_bytes = b'<?xml version="1.0" encoding="UTF-8"?>\n' + tostring(root, encoding="utf-8")
    return {"message_id": msg_id, "transaction_id": tx_id,
            "xml_bytes": xml_bytes,
            "hash": hashlib.sha256(xml_bytes).hexdigest(),
            "created_at": now}


def supported_currencies():
    return sorted(SUPPORTED_CURRENCIES)


# XSD VALIDATION INTEGRATION
def validate_with_schema(xml_bytes):
    try:
        from backend.services.iso20022_validator import validate_auto
        return validate_auto(xml_bytes)
    except ImportError:
        return {'ok': False, 'errors': ['validator_unavailable'], 'message_type': None}


def build_and_validate_pain001(*args, **kwargs):
    result = build_pain001(*args, **kwargs)
    report = validate_with_schema(result['xml_bytes'])
    result['validation'] = report
    return result


def build_and_validate_pacs008(*args, **kwargs):
    result = build_pacs008(*args, **kwargs)
    report = validate_with_schema(result['xml_bytes'])
    result['validation'] = report
    return result
