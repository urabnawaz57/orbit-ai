# File: backend/tests/test_language_detection.py
# Purpose: Tests for language_detection_service
# Version: 1.0.0

from backend.services import language_detection_service as ld


def test_empty_text():
    r = ld.detect_language("")
    assert r["lang"] == "unknown"
    assert r["fallback"] is True


def test_none_text():
    r = ld.detect_language(None)
    assert r["lang"] == "unknown"


def test_english_document():
    r = ld.detect_language(
        "Commercial Invoice packing list quantity description total amount seller buyer"
    )
    assert r["lang"] == "en"
    assert r["method"] == "keyword"


def test_arabic_script():
    r = ld.detect_language("فاتورة تجارية للشحن")
    assert r["lang"] == "ar"
    assert r["method"] == "script"


def test_chinese_script():
    r = ld.detect_language("商业发票 装箱单")
    assert r["lang"] == "zh"


def test_japanese_script():
    r = ld.detect_language("これはテストです")
    assert r["lang"] == "ja"


def test_russian_script():
    r = ld.detect_language("Это тест")
    assert r["lang"] == "ru"


def test_hindi_script():
    r = ld.detect_language("यह एक परीक्षण है")
    assert r["lang"] == "hi"


def test_french_keywords():
    r = ld.detect_language("Facture livraison description montant")
    assert r["lang"] == "fr"


def test_german_keywords():
    r = ld.detect_language("Rechnung Lieferung Beschreibung Betrag")
    assert r["lang"] == "de"


def test_spanish_keywords():
    r = ld.detect_language("Factura entrega descripcion importe")
    assert r["lang"] == "es"


def test_unknown_defaults_to_english():
    r = ld.detect_language("xyz abc")
    assert r["lang"] == "en"
    assert r["fallback"] is True


def test_is_supported():
    assert ld.is_supported("en") is True
    assert ld.is_supported("ar") is True
    assert ld.is_supported("xx") is False


def test_supported_languages_count():
    langs = ld.supported_languages()
    assert len(langs) >= 15
    for l in ["en", "ar", "zh", "ur", "hi", "ru"]:
        assert l in langs
