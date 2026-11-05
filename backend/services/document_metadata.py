# File: backend/services/document_metadata.py
# Purpose: PDF metadata extraction + scanned/OCR detection
# Version: 1.0.0
# Dependencies: pdfplumber, io, logging

import io
import logging

logger = logging.getLogger(__name__)

MIN_TEXT_CHARS_PER_PAGE = 50  # below this → likely scanned


def extract_metadata(file_bytes):
    """
    Extract PDF metadata + scan detection.
    Returns {
        ok, page_count, producer, creator, title, author,
        creation_date, mod_date, is_scanned, text_chars_per_page,
        has_forms, has_javascript, encrypted
    }
    """
    if not file_bytes:
        raise ValueError("empty_file")
    try:
        import pdfplumber
    except ImportError:
        return {"ok": False, "error": "pdfplumber_not_installed"}

    try:
        with pdfplumber.open(io.BytesIO(file_bytes)) as pdf:
            meta = dict(pdf.metadata or {})
            pages = pdf.pages
            page_count = len(pages)

            text_chars = 0
            for page in pages:
                t = page.extract_text() or ""
                text_chars += len(t.strip())

            cpp = text_chars / page_count if page_count > 0 else 0
            is_scanned = cpp < MIN_TEXT_CHARS_PER_PAGE

            return {
                "ok": True,
                "page_count": page_count,
                "producer": meta.get("Producer"),
                "creator": meta.get("Creator"),
                "title": meta.get("Title"),
                "author": meta.get("Author"),
                "creation_date": meta.get("CreationDate"),
                "mod_date": meta.get("ModDate"),
                "is_scanned": is_scanned,
                "text_chars_per_page": round(cpp, 1),
                "total_text_chars": text_chars,
            }
    except Exception as exc:
        logger.warning("metadata extraction failed: %s", exc)
        return {"ok": False, "error": str(exc)[:200]}


def is_likely_scanned(file_bytes):
    m = extract_metadata(file_bytes)
    return m.get("is_scanned", False) if m.get("ok") else False