# File: backend/tests/test_document_parser.py
# Purpose: Unit tests for document_parser
# Version: 1.1.0
# Dependencies: pytest, fpdf2, document_parser

import pytest
from fpdf import FPDF
from backend.services.document_parser import extract_text_from_pdf, MAX_PDF_SIZE_BYTES


def _make_pdf(text):
    pdf = FPDF()
    pdf.add_page()
    pdf.set_font("Helvetica", size=12)
    pdf.cell(0, 10, text, new_x="LMARGIN", new_y="NEXT")
    return bytes(pdf.output())


def test_simple():
    r = extract_text_from_pdf(_make_pdf("ORBIT TRUST CORE"))
    assert "ORBIT" in r


def test_numbers():
    r = extract_text_from_pdf(_make_pdf("Invoice 12345 USD 12000"))
    assert "12345" in r
    assert "12000" in r


def test_longer_text():
    r = extract_text_from_pdf(_make_pdf("Commercial Invoice No 999 Buyer Ali Seller Bilal"))
    assert "999" in r
    assert "Ali" in r


def test_empty():
    with pytest.raises(ValueError):
        extract_text_from_pdf(b"")


def test_invalid():
    with pytest.raises(ValueError):
        extract_text_from_pdf(b"not a pdf")


def test_oversized():
    with pytest.raises(ValueError):
        extract_text_from_pdf(b"x" * (MAX_PDF_SIZE_BYTES + 1))
