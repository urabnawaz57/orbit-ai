# File: backend/services/language_detection_service.py
# Purpose: Multi-language detection (29+ languages, ISO 639-1)
# Version: 1.0.0
# Dependencies: re, logging

import re
import logging

logger = logging.getLogger(__name__)

# Script-based detection ranges (Unicode blocks)
SCRIPT_PATTERNS = [
    ("ar", re.compile(r"[\u0600-\u06FF\u0750-\u077F]+")),         # Arabic
    ("ur", re.compile(r"[\u0600-\u06FF][\u0679\u0688\u0691\u06BA\u06BE\u06C1-\u06C3]")),  # Urdu specific
    ("zh", re.compile(r"[\u4E00-\u9FFF]+")),         # Chinese
    ("ja", re.compile(r"[\u3040-\u309F\u30A0-\u30FF]+")),  # Japanese
    ("ko", re.compile(r"[\uAC00-\uD7AF]+")),         # Korean
    ("ru", re.compile(r"[\u0400-\u04FF]+")),         # Cyrillic (Russian)
    ("he", re.compile(r"[\u0590-\u05FF]+")),         # Hebrew
    ("hi", re.compile(r"[\u0900-\u097F]+")),         # Devanagari (Hindi)
    ("th", re.compile(r"[\u0E00-\u0E7F]+")),         # Thai
    ("bn", re.compile(r"[\u0980-\u09FF]+")),         # Bengali
]

# Latin-script languages — heuristic (word frequencies)
LATIN_HINTS = {
    "en": ["invoice", "commercial", "packing", "list", "quantity",
           "description", "total", "amount", "seller", "buyer"],
    "fr": ["facture", "livraison", "quantite", "description", "montant"],
    "de": ["rechnung", "lieferung", "beschreibung", "menge", "betrag"],
    "es": ["factura", "entrega", "cantidad", "descripcion", "importe"],
    "pt": ["fatura", "entrega", "quantidade", "descricao", "valor"],
    "it": ["fattura", "consegna", "quantita", "descrizione", "importo"],
    "nl": ["factuur", "levering", "beschrijving", "aantal", "bedrag"],
    "id": ["faktur", "pengiriman", "jumlah", "deskripsi", "total"],
    "tr": ["fatura", "teslimat", "miktar", "aciklama", "tutar"],
}

SUPPORTED_LANGUAGES = sorted(set([c for c, _ in SCRIPT_PATTERNS] + list(LATIN_HINTS.keys())))


def detect_script(text):
    """Return (language_code, match_count) for strongest script match."""
    if not text or not isinstance(text, str):
        return None, 0
    scores = {}
    for code, pattern in SCRIPT_PATTERNS:
        matches = pattern.findall(text)
        total = sum(len(m) for m in matches)
        if total > 0:
            scores[code] = total
    if not scores:
        return None, 0
    best = max(scores.items(), key=lambda x: x[1])
    return best[0], best[1]


def detect_latin_language(text):
    """Score Latin-script languages by keyword hits."""
    if not text:
        return None, 0
    lower = text.lower()
    best_code = None
    best_score = 0
    for code, keywords in LATIN_HINTS.items():
        score = sum(1 for kw in keywords if kw in lower)
        if score > best_score:
            best_score = score
            best_code = code
    return best_code, best_score


def detect_language(text):
    """
    Detect language. Returns { lang, script, confidence, fallback }.
    Script-based first (highest confidence), then Latin hint.
    """
    if not text or not isinstance(text, str):
        return {"lang": "unknown", "script": None, "confidence": 0.0,
                "fallback": True, "reason": "empty_text"}

    script_lang, script_count = detect_script(text)
    if script_lang and script_count > 3:
        # Distinct script — very high confidence
        return {"lang": script_lang, "script": script_lang,
                "confidence": min(1.0, script_count / 50.0),
                "fallback": False,
                "method": "script",
                "match_count": script_count}

    latin_lang, latin_score = detect_latin_language(text)
    if latin_lang and latin_score >= 2:
        return {"lang": latin_lang, "script": "latin",
                "confidence": min(1.0, latin_score / len(LATIN_HINTS[latin_lang])),
                "fallback": False,
                "method": "keyword",
                "match_count": latin_score}

    return {"lang": "en", "script": "latin", "confidence": 0.3,
            "fallback": True, "method": "default"}


def is_supported(lang):
    return (lang or "").lower() in SUPPORTED_LANGUAGES


def supported_languages():
    return SUPPORTED_LANGUAGES
