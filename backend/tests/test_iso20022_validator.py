# File: backend/tests/test_iso20022_validator.py
# Purpose: 360-degree tests for ISO 20022 XSD validation
# Version: 1.0.0

import pytest
from backend.services import iso20022_validator as v
from backend.services import iso20022_service as iso


def _valid_pain001():
    r = iso.build_pain001(
        "ORBIT Buyer", "PK00MEZN0000000000000000",
        "Acme Exports", "AE000000000000000000000",
        50000, "USD", "2026-01-20",
    )
    return r["xml_bytes"]


def _valid_pacs008():
    r = iso.build_pacs008(
        None, "E2E-1", 100000, "EUR",
        "ORBIT Buyer", "PK00MEZN0000000000000000",
        "Acme Exports", "AE000000000000000000000",
        "2026-01-22",
    )
    return r["xml_bytes"]


def test_pain001_validates():
    report = v.validate_pain001(_valid_pain001())
    assert report["well_formed"] is True
    assert report["structural_ok"] is True
    assert report["ok"] is True
    assert report["errors"] == []
    assert report["message_type"] == "pain.001.001.03"


def test_pacs008_validates():
    report = v.validate_pacs008(_valid_pacs008())
    assert report["well_formed"] is True
    assert report["structural_ok"] is True
    assert report["ok"] is True


def test_auto_detect_pain001():
    r = v.validate_auto(_valid_pain001())
    assert r["message_type"] == "pain.001.001.03"


def test_auto_detect_pacs008():
    r = v.validate_auto(_valid_pacs008())
    assert r["message_type"] == "pacs.008.001.08"


def test_empty_xml():
    report = v.validate_pain001(b"")
    assert report["ok"] is False
    assert "empty_xml" in report["errors"]


def test_oversize_xml():
    big = b"<x>" + (b"a" * (6 * 1024 * 1024)) + b"</x>"
    report = v.validate_pain001(big)
    assert report["ok"] is False
    assert "xml_too_large" in report["errors"]


def test_wrong_type_raises():
    with pytest.raises(ValueError, match="xml_bytes_required"):
        v.validate_pain001("not bytes")


def test_malformed_xml():
    report = v.validate_pain001(b"<Document><unclosed>")
    assert report["well_formed"] is False


def test_unknown_message_type():
    xml = b'<?xml version="1.0"?><Document><Unknown/></Document>'
    r = v.validate_auto(xml)
    assert r["ok"] is False
    assert "unknown_message_type" in r["errors"]


def test_xxe_doctype_rejected():
    xxe = b'<?xml version="1.0"?><!DOCTYPE foo [<!ENTITY xxe SYSTEM "file:///etc/passwd">]><Document>&xxe;</Document>'
    report = v.validate_pain001(xxe)
    assert report["ok"] is False
    assert "doctype_forbidden" in report["errors"]


def test_billion_laughs_rejected():
    bomb = b'<?xml version="1.0"?><!DOCTYPE lolz [<!ENTITY lol "lol">]><Document>&lol;</Document>'
    report = v.validate_pain001(bomb)
    assert report["ok"] is False
    assert "doctype_forbidden" in report["errors"]


def test_entity_declaration_rejected():
    bad = b'<!ENTITY foo "bar"><Document/>'
    report = v.validate_pain001(bad)
    assert report["ok"] is False
    assert "entity_forbidden" in report["errors"]


def test_safe_parse_valid():
    root, err = v.safe_parse(b"<Document><X/></Document>")
    assert err is None
    assert root is not None


def test_safe_parse_empty():
    root, err = v.safe_parse(b"")
    assert root is None
    assert err == "empty_xml"


def test_safe_parse_malformed():
    root, err = v.safe_parse(b"<not closed")
    assert root is None
    assert err is not None
    assert "parse_error" in err


def test_safe_parse_doctype():
    root, err = v.safe_parse(b'<!DOCTYPE x><Document/>')
    assert err == "doctype_forbidden"


def test_integration_service_output_validates():
    pain = iso.build_pain001(
        "Buyer Ltd", "PK00MEZN0000000000000001",
        "Seller Co", "AE000000000000000000001",
        250000, "PKR", "2026-02-01",
        remittance_info="Trade INV-001",
    )
    r = v.validate_auto(pain["xml_bytes"])
    assert r["ok"] is True