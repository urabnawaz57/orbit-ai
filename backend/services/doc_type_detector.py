"""FalcTrust — doc_type_detector.py (HARDENED v2, REGEX-ONLY).

Fixes applied vs v1:
    #4 Confidence collision: emits `detection_confidence` (NOT bare `confidence`),
       so flat-merging with parser output can never overwrite extraction quality.
    #1 Double-vision: exposes from_type() so the parser can build the slot-guard
       verdict from an ALREADY-obtained vision result without a second AI call.

No AI / OCR / network / file I/O. Precompiled regex, ms-level, never raises.
ROLLBACK: standalone file; delete/revert import; no DB/schema changes.
"""
from __future__ import annotations

import logging
import re
from typing import Dict, List, Optional, Tuple, TypedDict

logger = logging.getLogger(__name__)


class DetectorResult(TypedDict):
    detected_type: str
    detection_confidence: float
    signals: List[str]
    slot_mismatch: bool
    expected: str
    action: str
    decision_reason: str


_PRIORITY: Tuple[str, ...] = ("BILL_OF_LADING", "AIR_WAYBILL", "LETTER_OF_CREDIT",
                              "CUSTOMS_DECLARATION", "CERTIFICATE_OF_ORIGIN",
                              "PACKING_LIST", "INVOICE")
_KNOWN: frozenset = frozenset(_PRIORITY)
_BASE: Dict[str, float] = {"BILL_OF_LADING": 0.95, "AIR_WAYBILL": 0.95,
                           "LETTER_OF_CREDIT": 0.95, "CUSTOMS_DECLARATION": 0.90,
                           "CERTIFICATE_OF_ORIGIN": 0.90,
                           "PACKING_LIST": 0.90, "INVOICE": 0.90}
_MIN_SCORE, _HEADER_CHARS, _HEADER_BONUS = 3.0, 600, 1.5
_Rule = Tuple[str, float, bool, Tuple[re.Pattern, ...]]


def _r(label: str, w: float, title: bool, *pats: str) -> _Rule:
    return (label, w, title, tuple(re.compile(p, re.I) for p in pats))


_RULES: Dict[str, List[_Rule]] = {
    "BILL_OF_LADING": [_r("BILL OF LADING", 3, True, r"BILL\s+OF\s+LADING"),
                       _r("OCEAN TRANSPORT", 2, False, r"OCEAN\s+TRANSPORT"),
                       _r("SHIPPED ON BOARD", 2, False, r"SHIPPED\s+ON\s+BOARD"),
                       _r("NON-NEGOTIABLE", 1, False, r"NON[\s-]?NEGOTIABLE"),
                       _r("CARRIER", 1, False, r"\b(MAERSK|MSC|CMA\s?CGM|HAPAG[\s-]?LLOYD|COSCO|EVERGREEN|YANG\s?MING|HMM)\b")],
    "AIR_WAYBILL": [_r("AIR WAYBILL", 3, True, r"AIR\s*WAY\s*BILL"), _r("AWB", 1, False, r"\bAWB\b"),
                    _r("IATA", 1, False, r"\bIATA\b"), _r("AIR CARGO", 1, False, r"AIR\s+CARGO")],
    "LETTER_OF_CREDIT": [_r("LETTER OF CREDIT", 3, True, r"LETTER\s+OF\s+CREDIT"),
                         _r("MT 700", 3, True, r"\bMT\s?700\b"),
                         _r("DOCUMENTARY CREDIT", 2, False, r"DOCUMENTARY\s+CREDIT"),
                         _r("UCP 600", 1, False, r"\bUCP\s?600\b"),
                         _r("IRREVOCABLE", 1, False, r"\bIRREVOCABLE\b"), _r("SWIFT", 1, False, r"\bSWIFT\b")],
    "CUSTOMS_DECLARATION": [_r("CUSTOMS DECLARATION", 3, True,
                               r"(?:GOODS|CUSTOMS)\s+DECLARATION"),
                            _r("BILL OF ENTRY", 3, True, r"BILL\s+OF\s+ENTRY"),
                            _r("CUSTOMS ENTRY", 2, False, r"CUSTOMS\s+(?:ENTRY|CLEARANCE)")],
    "CERTIFICATE_OF_ORIGIN": [_r("CERTIFICATE OF ORIGIN", 3, True,
                                 r"CERTIFICATE\s+OF\s+ORIGIN"),
                              _r("ORIGIN CERTIFICATE", 2, False,
                                 r"ORIGIN\s+CERTIFICATE")],
    "PACKING_LIST": [_r("PACKING LIST", 3, True, r"PACKING\s+LIST"),
                     _r("CARTON+CRATE", 2, False, r"\bCARTON\b", r"\bCRATE\b"),
                     _r("CTN+WEIGHTS", 2, False, r"\bCTN\b", r"(GROSS|NET)\s+WEIGHT"),
                     _r("SHIPMENT DETAILS", 1, False, r"SHIPMENT\s+DETAILS")],
    "INVOICE": [_r("COMMERCIAL INVOICE", 3, True, r"COMMERCIAL\s+INVOICE"),
                _r("TAX INVOICE", 3, True, r"TAX\s+INVOICE"),
                _r("INVOICE NO+TOTAL", 2, False, r"INVOICE\s*(NO|NUMBER|#)", r"TOTAL\s+AMOUNT"),
                _r("TOTAL AMOUNT", 1, False, r"TOTAL\s+AMOUNT"), _r("UNIT PRICE", 1, False, r"UNIT\s+PRICE")],
}
_PRIMARY_TITLES = (
    ("INVOICE", "COMMERCIAL INVOICE", re.compile(r"\bCOMMERCIAL\s+INVOICE\b", re.I)),
    ("INVOICE", "TAX INVOICE", re.compile(r"\bTAX\s+INVOICE\b", re.I)),
    ("PACKING_LIST", "PACKING LIST", re.compile(r"\bPACKING\s+LIST\b", re.I)),
)


def from_type(detected: str, expected: str, confidence: float,
              signals: List[str], reason: str) -> DetectorResult:
    """Single source of slot-guard truth; reused by parser for vision results."""
    detected = (detected or "UNKNOWN").strip().upper()
    expected = (expected or "").strip().upper()
    if detected not in _KNOWN:
        detected, confidence = "UNKNOWN", min(confidence, 0.3)
    mismatch = detected != "UNKNOWN" and detected != expected
    action = "reject" if mismatch else ("ai_verify" if detected == "UNKNOWN" else "accept")
    logger.info("[detector] source=regex confidence=%.2f decision_reason=%s | Expected: %s | Detected: %s | Match: %s",
                confidence, reason, expected, detected, not mismatch)
    if mismatch:
        logger.warning("[detector] MISMATCH -> Rejecting file (expected=%s detected=%s)", expected, detected)
    return {"detected_type": detected, "detection_confidence": round(confidence, 2),
            "signals": signals, "slot_mismatch": mismatch, "expected": expected,
            "action": action, "decision_reason": reason}


def _score_type(text: str, header: str, rules: List[_Rule]) -> Tuple[float, List[str], bool]:
    score, labels, title = 0.0, [], False
    for label, w, is_title, pats in rules:
        if all(p.search(text) for p in pats):
            score += w
            labels.append(label)
            title = title or is_title
            if any(p.search(header) for p in pats):
                score += _HEADER_BONUS
    return score, labels, title


def _primary_header_type(text: str) -> Optional[Tuple[str, str]]:
    first_page = (text or "").split("\f", 1)[0]
    lines = [line.strip() for line in first_page.splitlines() if line.strip()]
    if not lines:
        return None
    header_lines = max(1, (len(lines) + 3) // 4)
    header = re.sub(r"\s+", " ", " ".join(lines[:header_lines]).upper()).strip()
    matches = [(match.start(), doc_type, label)
               for doc_type, label, pattern in _PRIMARY_TITLES
               for match in pattern.finditer(header)]
    if not matches:
        return None
    _, doc_type, label = min(matches, key=lambda item: item[0])
    return doc_type, label


def detect(text: str, expected_type: str) -> DetectorResult:
    """Regex-only true-type detection + slot guard. Never raises."""
    expected = str(expected_type or "").strip().upper()
    try:
        if not text or not text.strip():
            return from_type("UNKNOWN", expected, 0.0, [], "empty text; vision verification required")
        if expected not in _KNOWN:
            return from_type("UNKNOWN", expected, 0.3, [], f"invalid slot '{expected_type}'")
        upper = re.sub(r"\s+", " ", text.upper())
        primary = _primary_header_type(text)
        if primary:
            doc_type, label = primary
            return from_type(doc_type, expected, _BASE[doc_type], [label],
                             "primary header title; body references ignored")
        header = upper[:_HEADER_CHARS]
        scores = {t: _score_type(upper, header, r) for t, r in _RULES.items()}
        ranked = sorted(_PRIORITY, key=lambda t: (-scores[t][0], _PRIORITY.index(t)))
        best = ranked[0]
        bs, bl, bt = scores[best]
        if bs < _MIN_SCORE:
            return from_type("UNKNOWN", expected, 0.3,
                             [l for t in _PRIORITY for l in scores[t][1]], "insufficient signals; ai_verify")
        second = ranked[1]
        if scores[second][0] == bs and scores[second][2] and bt:
            return from_type("UNKNOWN", expected, 0.3, bl, "ambiguous tied titles; ai_verify")
        conf = _BASE[best] if bt else round(_BASE[best] - 0.10, 2)
        return from_type(best, expected, conf, bl,
                         "slot mismatch; immediate reject" if best != expected else "type matches slot; accept")
    except Exception as e:
        logger.exception("[detector] internal error")
        return from_type("UNKNOWN", expected, 0.3, [], f"internal detector error: {e}")


def classify(text: str) -> DetectorResult:
    """Detect a document's content type without applying a preselected slot guard."""
    try:
        if not text or not text.strip():
            return from_type("UNKNOWN", "", 0.0, [], "empty text; content classification unavailable")
        upper = re.sub(r"\s+", " ", text.upper())
        primary = _primary_header_type(text)
        if primary:
            doc_type, label = primary
            return from_type(doc_type, doc_type, _BASE[doc_type], [label],
                             "primary header title; body references ignored")
        header = upper[:_HEADER_CHARS]
        scores = {t: _score_type(upper, header, r) for t, r in _RULES.items()}
        ranked = sorted(_PRIORITY, key=lambda t: (-scores[t][0], _PRIORITY.index(t)))
        best = ranked[0]
        score, signals, title = scores[best]
        if score < _MIN_SCORE:
            return from_type("UNKNOWN", "", 0.3,
                             [label for t in _PRIORITY for label in scores[t][1]],
                             "insufficient signals for content classification")
        second = ranked[1]
        if scores[second][0] == score and scores[second][2] and title:
            return from_type("UNKNOWN", "", 0.3, signals,
                             "ambiguous tied titles; content classification unavailable")
        confidence = _BASE[best] if title else round(_BASE[best] - 0.10, 2)
        return from_type(best, best, confidence, signals, "content-based classification")
    except Exception as e:
        logger.exception("[detector] internal classification error")
        return from_type("UNKNOWN", "", 0.3, [], f"internal classification error: {e}")


def _self_test() -> None:
    invoice = ("COMMERCIAL INVOICE\nInvoice No: REF-1\n"
               "Air Waybill No. / Tracking No.: 020-12345678\nB/L Ref: REF-2")
    packing_list = ("PACKING LIST\nPacking List No: REF-3\n"
                    "Air Waybill No.: 020-12345678\nBill of Lading Ref: REF-4")
    assert classify(invoice)["detected_type"] == "INVOICE"
    assert detect(invoice, "INVOICE")["action"] == "accept"
    assert classify("TAX INVOICE\nB/L Ref: REF-5\nAir Waybill No.: 020-12345678")[
        "detected_type"] == "INVOICE"
    assert classify(packing_list)["detected_type"] == "PACKING_LIST"
    assert detect(packing_list, "PACKING_LIST")["action"] == "accept"
    assert classify("COMMERCIAL INVOICE\nNET WEIGHT\nPACKING LIST\nCARTONS")[
        "detected_type"] == "INVOICE"
    assert classify("GOODS DECLARATION\nCustoms entry number: ABC-123")[
        "detected_type"] == "CUSTOMS_DECLARATION"
    assert classify("CERTIFICATE OF ORIGIN\nCountry of Origin: Example")[
        "detected_type"] == "CERTIFICATE_OF_ORIGIN"
    assert classify("Air Waybill No.: 020-12345678\nAIR CARGO")["detected_type"] == "AIR_WAYBILL"
    print("doc_type_detector self-test OK")


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    _self_test()