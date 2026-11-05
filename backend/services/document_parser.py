# File: backend/services/document_parser.py
# Purpose: Extract raw text from PDF (3-tier: pdfplumber -> tesseract OCR -> fail)
# Version: 1.1.0
# Dependencies: pdfplumber, pytesseract, Pillow

import io
import logging
import pdfplumber

logger = logging.getLogger(__name__)

MAX_PDF_SIZE_BYTES = 20 * 1024 * 1024
MIN_TEXT_LENGTH = 5  # only enough to detect "not empty"


def _extract_with_pdfplumber(file_bytes):
    parts = []
    with pdfplumber.open(io.BytesIO(file_bytes)) as pdf:
        if not pdf.pages:
            raise ValueError("PDF has no pages")
        for page in pdf.pages:
            t = page.extract_text()
            if t:
                parts.append(t)
    return "\n".join(parts).strip()


def _extract_with_ocr(file_bytes):
    try:
        import pytesseract
        from PIL import Image
    except ImportError as exc:
        logger.warning("OCR libs missing: %s", exc)
        return ""
    try:
        parts = []
        with pdfplumber.open(io.BytesIO(file_bytes)) as pdf:
            for page in pdf.pages:
                img = page.to_image(resolution=200).original
                if isinstance(img, Image.Image):
                    parts.append(pytesseract.image_to_string(img))
        return "\n".join(parts).strip()
    except Exception as exc:
        logger.warning("OCR failed: %s", exc)
        return ""


def extract_text_from_pdf(file_bytes):
    if not file_bytes:
        raise ValueError("Empty PDF input")
    if len(file_bytes) > MAX_PDF_SIZE_BYTES:
        raise ValueError("PDF exceeds max size " + str(MAX_PDF_SIZE_BYTES) + " bytes")
    try:
        text = _extract_with_pdfplumber(file_bytes)
        if len(text) >= MIN_TEXT_LENGTH:
            return text

        logger.info("pdfplumber returned too little text - trying OCR")
        text_ocr = _extract_with_ocr(file_bytes)
        if len(text_ocr) >= MIN_TEXT_LENGTH:
            return text_ocr

        raise ValueError("No extractable text (pdfplumber + OCR both failed)")
    except ValueError:
        raise
    except Exception as exc:
        logger.exception("PDF parsing failed")
        raise ValueError("Could not parse PDF: " + str(exc))

def extract_tables_from_pdf(file_bytes):
    """
    Extract ALL tables from a PDF using pdfplumber.
    Returns list of tables, each a list of rows (list of cells).
    Every cell is a stripped string.
    """
    import io
    import pdfplumber
    if not file_bytes:
        raise ValueError("Empty PDF input")
    if len(file_bytes) > MAX_PDF_SIZE_BYTES:
        raise ValueError("PDF exceeds max size")
    tables = []
    try:
        with pdfplumber.open(io.BytesIO(file_bytes)) as pdf:
            for page_num, page in enumerate(pdf.pages):
                page_tables = page.extract_tables() or []
                for t_idx, table in enumerate(page_tables):
                    if not table:
                        continue
                    clean_rows = []
                    for row in table:
                        clean_row = []
                        for cell in row:
                            clean_row.append(str(cell).strip() if cell else "")
                        if any(clean_row):
                            clean_rows.append(clean_row)
                    if clean_rows:
                        tables.append({
                            "page": page_num + 1,
                            "index": t_idx,
                            "rows": clean_rows,
                            "row_count": len(clean_rows),
                            "col_count": max(len(r) for r in clean_rows),
                        })
        return tables
    except Exception as exc:
        logger.exception("Table extraction failed")
        raise ValueError("Could not extract tables: " + str(exc))
