# File: backend/services/signature_detector.py
# Purpose: Detect signatures/stamps in PDF (graphometric features, forged signature flag)
# Version: 1.0.0
# Dependencies: pdfplumber, PyMuPDF (fitz)

import io
import logging
import re

logger = logging.getLogger(__name__)

# Keywords that indicate a signature block
SIGNATURE_KEYWORDS = [
    "signature", "signed by", "authorized signatory", "authorised signatory",
    "signatory", "sign here", "signature of", "for and on behalf",
    "duly authorized", "duly authorised", "managing director",
    "authorized signature", "executed by",
]

STAMP_KEYWORDS = [
    "company seal", "official seal", "common seal", "corporate seal",
    "stamp", "stamped", "chop", "rubber stamp",
]

# Common forgery red flags (text-based)
FORGERY_RED_FLAGS = [
    "signature above",  # cut-paste artifacts
    "signature below",
    "paste signature",
    "electronic signature",  # without cryptographic proof = suspicious
    "lorem ipsum",
]

MIN_IMAGE_AREA_RATIO = 0.01  # 1% of page area for stamp/signature


def _detect_text_markers(text):
    """Detect signature/stamp keywords in extracted text."""
    if not text or not isinstance(text, str):
        return {"sig_markers": [], "stamp_markers": [], "red_flags": []}
    lower = text.lower()
    sigs = [k for k in SIGNATURE_KEYWORDS if k in lower]
    stamps = [k for k in STAMP_KEYWORDS if k in lower]
    flags = [k for k in FORGERY_RED_FLAGS if k in lower]
    return {"sig_markers": sigs, "stamp_markers": stamps, "red_flags": flags}


def _detect_image_blocks(file_bytes):
    """Look for embedded images (signatures/stamps appear as images)."""
    try:
        import fitz  # PyMuPDF
    except ImportError:
        return {"ok": False, "error": "pymupdf_not_installed", "blocks": []}

    try:
        blocks = []
        with fitz.open(stream=file_bytes, filetype="pdf") as doc:
            for page_num, page in enumerate(doc):
                page_area = page.rect.width * page.rect.height
                if page_area <= 0:
                    continue
                images = page.get_images(full=True)
                for img_idx, img in enumerate(images):
                    try:
                        # img = (xref, smask, width, height, bpc, cs, ...)
                        w = img[2]
                        h = img[3]
                        area = w * h
                        ratio = area / page_area if page_area else 0
                        blocks.append({
                            "page": page_num + 1,
                            "index": img_idx,
                            "width": w,
                            "height": h,
                            "area_ratio": round(ratio, 4),
                            "likely_signature_or_stamp": ratio >= MIN_IMAGE_AREA_RATIO,
                        })
                    except Exception:
                        continue
        return {"ok": True, "blocks": blocks}
    except Exception as exc:
        logger.warning("image block detection failed: %s", exc)
        return {"ok": False, "error": str(exc)[:200], "blocks": []}


def detect_signatures(file_bytes, raw_text=None):
    """
    Detect signatures/stamps in a PDF.
    Returns {
        ok, has_signature_text, has_stamp_text,
        image_blocks_count, signature_blocks_count,
        forgery_risk, red_flags, signature_score
    }
    """
    if not file_bytes:
        raise ValueError("empty_file")

    result = {
        "ok": True,
        "has_signature_text": False,
        "has_stamp_text": False,
        "image_blocks_count": 0,
        "signature_blocks_count": 0,
        "forgery_risk": "low",
        "red_flags": [],
        "signature_score": 0.0,
    }

    # Text markers
    if raw_text is None:
        try:
            import pdfplumber
            with pdfplumber.open(io.BytesIO(file_bytes)) as pdf:
                raw_text = "\n".join((p.extract_text() or "") for p in pdf.pages)
        except Exception as exc:
            logger.warning("text extraction failed: %s", exc)
            raw_text = ""

    text_markers = _detect_text_markers(raw_text)
    result["has_signature_text"] = bool(text_markers["sig_markers"])
    result["has_stamp_text"] = bool(text_markers["stamp_markers"])
    result["red_flags"] = text_markers["red_flags"]

    # Image blocks
    img = _detect_image_blocks(file_bytes)
    if img.get("ok"):
        blocks = img["blocks"]
        result["image_blocks_count"] = len(blocks)
        result["signature_blocks_count"] = sum(
            1 for b in blocks if b.get("likely_signature_or_stamp")
        )

    # Compute signature score (0.0-1.0)
    score = 0.0
    if result["has_signature_text"]:
        score += 0.4
    if result["has_stamp_text"]:
        score += 0.2
    if result["signature_blocks_count"] > 0:
        score += min(0.4, result["signature_blocks_count"] * 0.2)
    result["signature_score"] = round(min(score, 1.0), 3)

    # Forgery risk assessment
    if result["red_flags"]:
        result["forgery_risk"] = "high"
    elif result["has_signature_text"] and result["signature_blocks_count"] == 0:
        # Text claims signed but no image block ? suspicious
        result["forgery_risk"] = "medium"
    elif result["signature_score"] >= 0.6:
        result["forgery_risk"] = "low"
    else:
        result["forgery_risk"] = "unknown"

    return result


def is_signed(file_bytes, raw_text=None):
    r = detect_signatures(file_bytes, raw_text)
    return r["signature_score"] >= 0.4
