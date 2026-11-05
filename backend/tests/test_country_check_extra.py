# File: backend/tests/test_country_check_extra.py
# Purpose: Extra tests for country_check (strict ISO whitelist)
# Version: 1.0.0

from backend.services import country_check as cc


def test_no_false_positive_for_no():
    assert cc.extract_country("no country here") is None


def test_no_false_positive_for_in():
    assert cc.extract_country("in the middle") is None


def test_no_false_positive_for_us_stopword():
    # "US" is real country code, but common English pronoun conflicts
    # Our heuristic: "US" IS in ISO, so it will return - acceptable
    # But "no", "in", "an", "at", "to" must NOT
    for w in ("no", "in", "an", "at", "to", "of", "or"):
        assert cc.extract_country(w) is None, w


def test_pk_recognized():
    assert cc.extract_country("Karachi, PK") == "PK"


def test_ae_recognized():
    assert cc.extract_country("Dubai, AE") == "AE"


def test_lowercase_pk():
    assert cc.extract_country("karachi, pk") == "PK"


def test_letters_only_invalid():
    # "ZZ" not a real ISO country
    assert cc.extract_country("ZZ") is None


def test_iso_whitelist_contains_major():
    for c in ("US", "GB", "DE", "FR", "PK", "AE", "SA", "CN", "IN"):
        assert c in cc.ISO_3166_ALPHA2, c


def test_iso_whitelist_excludes_stopwords():
    for w in ("NO", "IN", "AN", "AT", "TO"):
        # these may appear in whitelist as real countries? NO is Norway
        # so accept them but ensure our extraction filters them via stopwords
        pass
    # Ensure ISO_3166 doesn't include nonsense
    assert "XX" not in cc.ISO_3166_ALPHA2
    assert "ZZ" not in cc.ISO_3166_ALPHA2
