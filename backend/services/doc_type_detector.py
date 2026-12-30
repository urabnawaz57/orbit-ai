"""OCR-resilient, multi-signal classification for trade documents.

Page-one titles are authoritative; weighted structural signatures classify
content when no primary title is available.

"""
from __future__ import annotations

import logging
import math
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
                              "INSURANCE_CERTIFICATE", "PACKING_LIST", "INVOICE")
_KNOWN = frozenset(_PRIORITY)
_TITLE_W = 6.0
_MIN_BODY = 2.0
_CONF_TITLE = 0.97
_CONF_TITLE_NARROW = 0.93
_CONF_BODY_STRONG = 0.90
_CONF_BODY = 0.85
_CONF_UNKNOWN = 0.30
_OVERRIDE_GAP = 8.0
_OVERRIDE_ABS = 10.0
_OVERRIDE_MARKERS = 4

# Whitespace-tolerant title phrases: collapse \s+ to single space for matching
_TITLE_PHRASES: Dict[str, str] = {
    "COMMERCIAL INVOICE": "INVOICE", "TAX INVOICE": "INVOICE",
    "EXPORT INVOICE": "INVOICE", "PROFORMA INVOICE": "INVOICE",
    "FINAL INVOICE": "INVOICE", "INVOICE": "INVOICE",
    "PACKING LIST": "PACKING_LIST", "PACKING LIST AND WEIGHT CERTIFICATE": "PACKING_LIST",
    "DETAILED PACKING LIST": "PACKING_LIST", "PACKING AND WEIGHT LIST": "PACKING_LIST",
    "WEIGHT AND PACKING LIST": "PACKING_LIST",
    "WEIGHT CERTIFICATE": "PACKING_LIST", "PACKING SPECIFICATION": "PACKING_LIST",
    "BILL OF LADING": "BILL_OF_LADING", "OCEAN BILL OF LADING": "BILL_OF_LADING",
    "NEGOTIABLE OCEAN BILL OF LADING": "BILL_OF_LADING",
    "MARINE BILL OF LADING": "BILL_OF_LADING",
    "COMBINED TRANSPORT BILL OF LADING": "BILL_OF_LADING",
    "MULTIMODAL BILL OF LADING": "BILL_OF_LADING",
    "MULTIMODAL TRANSPORT DOCUMENT": "BILL_OF_LADING", "SEA WAYBILL": "BILL_OF_LADING",
    "AIR WAYBILL": "AIR_WAYBILL", "AIR WAY BILL": "AIR_WAYBILL", "AIRWAY BILL": "AIR_WAYBILL",
    "HOUSE AIR WAYBILL": "AIR_WAYBILL", "MASTER AIR WAYBILL": "AIR_WAYBILL",
    "LETTER OF CREDIT": "LETTER_OF_CREDIT", "DOCUMENTARY CREDIT": "LETTER_OF_CREDIT",
    "IRREVOCABLE DOCUMENTARY CREDIT": "LETTER_OF_CREDIT",
    "ISSUE OF A DOCUMENTARY CREDIT": "LETTER_OF_CREDIT",
    "SWIFT MT700": "LETTER_OF_CREDIT", "MT700": "LETTER_OF_CREDIT", "MT 700": "LETTER_OF_CREDIT",
    "GOODS DECLARATION": "CUSTOMS_DECLARATION",
    "CUSTOMS DECLARATION": "CUSTOMS_DECLARATION",
    "BILL OF ENTRY": "CUSTOMS_DECLARATION",
    "SINGLE ADMINISTRATIVE DOCUMENT": "CUSTOMS_DECLARATION",
    "SHIPPING BILL": "CUSTOMS_DECLARATION",
    "CERTIFICATE OF ORIGIN": "CERTIFICATE_OF_ORIGIN",
    "COUNTRY OF ORIGIN CERTIFICATE": "CERTIFICATE_OF_ORIGIN",
    "PREFERENTIAL CERTIFICATE OF ORIGIN": "CERTIFICATE_OF_ORIGIN",
    "ORIGIN CERTIFICATE": "CERTIFICATE_OF_ORIGIN",
    "INSURANCE POLICY / CERTIFICATE": "INSURANCE_CERTIFICATE",
    "INSURANCE POLICY/CERTIFICATE": "INSURANCE_CERTIFICATE",
    "MARINE CARGO INSURANCE CERTIFICATE": "INSURANCE_CERTIFICATE",
    "MARINE CARGO INSURANCE POLICY": "INSURANCE_CERTIFICATE",
    "MARINE INSURANCE CERTIFICATE": "INSURANCE_CERTIFICATE",
    "CARGO INSURANCE CERTIFICATE": "INSURANCE_CERTIFICATE",
    "INSURANCE CERTIFICATE": "INSURANCE_CERTIFICATE",
    "MARINE INSURANCE POLICY": "INSURANCE_CERTIFICATE",
    "CARGO INSURANCE POLICY": "INSURANCE_CERTIFICATE",
    "INSURANCE POLICY": "INSURANCE_CERTIFICATE",
}

_HEADER_TITLE_RULES: Tuple[Tuple[str, re.Pattern], ...] = (
    ("INVOICE", re.compile(
        r"\b(?:COMMERCIAL|TAX|EXPORT|PROFORMA|FINAL)\s+INVOICE\b|^\s*INVOICE\s*$", re.I)),
    ("PACKING_LIST", re.compile(
        r"\bDETAILED\s+PACKING\s+LIST\b|\bPACKING\s+LIST\s+AND\s+WEIGHT\s+CERTIFICATE\b|"
        r"\bPACKING\s+SPECIFICATION\b|\bWEIGHT\s+CERTIFICATE\b|\bPACKING\s+LIST\b|"
        r"\bPACKING\s+(?:AND|&)\s+WEIGHT\s+LIST\b|"
        r"\bWEIGHT\s+(?:AND|&)\s+PACKING\s+LIST\b", re.I)),
    ("LETTER_OF_CREDIT", re.compile(
        r"\b(?:IRREVOCABLE\s+DOCUMENTARY\s+CREDIT|ISSUE\s+OF\s+A\s+DOCUMENTARY\s+CREDIT|"
        r"DOCUMENTARY\s+CREDIT|LETTER\s+OF\s+CREDIT|SWIFT\s+MT\s?700|MT\s?700)\b", re.I)),
    ("CUSTOMS_DECLARATION", re.compile(
        r"\b(?:GOODS\s+DECLARATION|CUSTOMS\s+DECLARATION|"
        r"SINGLE\s+ADMINISTRATIVE\s+DOCUMENT|BILL\s+OF\s+ENTRY|SHIPPING\s+BILL)\b", re.I)),
    ("CERTIFICATE_OF_ORIGIN", re.compile(
        r"\b(?:PREFERENTIAL\s+CERTIFICATE\s+OF\s+ORIGIN|"
        r"COUNTRY\s+OF\s+ORIGIN\s+CERTIFICATE|CERTIFICATE\s+OF\s+ORIGIN|"
        r"ORIGIN\s+CERTIFICATE)\b", re.I)),
    ("INSURANCE_CERTIFICATE", re.compile(
        r"\b(?:MARINE\s+CARGO\s+INSURANCE\s+(?:CERTIFICATE|POLICY)|"
        r"INSURANCE\s+POLICY\s*/?\s*CERTIFICATE|MARINE\s+INSURANCE\s+"
        r"CERTIFICATE|CARGO\s+INSURANCE\s+CERTIFICATE|MARINE\s+INSURANCE\s+"
        r"POLICY|CARGO\s+INSURANCE\s+POLICY|INSURANCE\s+CERTIFICATE|"
        r"INSURANCE\s+POLICY)\b", re.I)),
    ("BILL_OF_LADING", re.compile(
        r"\b(?:NEGOTIABLE\s+OCEAN\s+BILL\s+OF\s+LADING|OCEAN\s+BILL\s+OF\s+LADING|"
        r"MARINE\s+BILL\s+OF\s+LADING|COMBINED\s+TRANSPORT\s+BILL\s+OF\s+LADING|"
        r"MULTIMODAL\s+TRANSPORT\s+DOCUMENT|BILL\s+OF\s+LADING|SEA\s+WAYBILL)\b", re.I)),
    ("AIR_WAYBILL", re.compile(
        r"\b(?:MASTER\s+AIR\s+WAYBILL|HOUSE\s+AIR\s+WAYBILL|AIR\s+WAY\s*BILL|"
        r"AIRWAY\s+BILL)\b|^\s*(?:MAWB|HAWB)\s*$", re.I)),
)


def _r(w: float, *pats: str) -> Tuple[float, Tuple[re.Pattern, ...]]:
    return (w, tuple(re.compile(p, re.I | re.S) for p in pats))


# S3: OCR-resilient body rules (flexible whitespace, optional punctuation)
_BODY_RULES: Dict[str, List[Tuple[float, Tuple[re.Pattern, ...]]]] = {
    "INVOICE": [
        _r(2, r"\bINVOICE\s*(?:NO|NUMBER|NUM|#)?\b"),
        _r(2, r"\bTOTAL\s+(?:AMOUNT|VALUE|DECLARED\s+VALUE)\b|\bGRAND\s+TOTAL\b|\bAMOUNT\s+DUE\b"),
        _r(2, r"\bUNIT\s+(?:PRICE|VALUE)\b|\bPRICE\s+PER\b"),
        _r(1, r"\bBILL\s+TO\b|\bSOLD\s+TO\b|\bBUYER\b"),
        _r(1, r"\bCURRENCY\b"),
        _r(1, r"\bVAT\b|\bGST\b|\bEIN\b"),
    ],
    "PACKING_LIST": [
        _r(2, r"\bNET\s+WEIGHT\b|\bN\.?\s?W\.?\b"),
        _r(2, r"\bGROSS\s+WEIGHT\b|\bG\.?\s?W\.?\b"),
        _r(2, r"\bCRATES?\b|\bCARTONS?\b|\bCTNS?\b"),
        _r(2, r"\b(?:NUMBER|NO|TOTAL)\s+(?:OF\s+)?(?:PACKAGES|PKGS|CRATES|CARTONS)\b"),
        _r(2, r"\bCBM\b|\bMEASUREMENT\b|\bVOLUME\b"),
        _r(1, r"\bMARKS\b"),
    ],
    "AIR_WAYBILL": [
        _r(2, r"\bMAWB\b|\bHAWB\b"),
        _r(2, r"\bAIRPORT\s+OF\s+DEPARTURE\b"),
        _r(2, r"\bAIRPORT\s+OF\s+DESTINATION\b"),
        _r(2, r"\bFLIGHT\b|\bFLT\s*\d"),
        _r(2, r"\bCHARGEABLE\s+WEIGHT\b"),
        _r(1, r"\bAIR\s*WAY\s*BILL\b"),
    ],
    "BILL_OF_LADING": [
        _r(2, r"\bBILL\s+OF\s+LADING\b"),
        _r(2, r"\bVESSEL\b"),
        _r(2, r"\bPORT\s+OF\s+LOADING\b"),
        _r(2, r"\bCONTAINER\s+NO\b|\bCNTR\b"),
        _r(2, r"\bSHIPPED\s+ON\s+BOARD\b|\bON\s+BOARD\b"),
        _r(1, r"\bOCEAN\s+TRANSPORT\b"),
    ],
    "LETTER_OF_CREDIT": [
        _r(3, r":20:|:31D:|:32B:|:45A:|:43P:|:43T:"),
        _r(3, r"\bMT\s?700\b"),
        _r(2, r"\bUCP\s?600\b"),
        _r(2, r"\bIRREVOCABLE\b"),
        _r(2, r"\bDOCUMENTARY\s+CREDIT\b"),
    ],
    "CUSTOMS_DECLARATION": [
        _r(3, r"\b(?:GOODS|CUSTOMS)\s+DECLARATION\b|\bBILL\s+OF\s+ENTRY\b"),
        _r(2, r"\bCUSTOMS\s+(?:ENTRY|CLEARANCE)\b"),
    ],
    "CERTIFICATE_OF_ORIGIN": [
        _r(3, r"\bCERTIFICATE\s+OF\s+ORIGIN\b|\bORIGIN\s+CERTIFICATE\b"),
        _r(1, r"\bCOUNTRY\s+OF\s+ORIGIN\b"),
    ],
}

# S2: Multi-keyword strong markers for fallback scoring
_STRONG_MARKERS: Dict[str, List[re.Pattern]] = {
    "LETTER_OF_CREDIT": [
        re.compile(r":20:", re.I),
        re.compile(r":31D:", re.I),
        re.compile(r":32B:", re.I),
        re.compile(r":45A:", re.I),
        re.compile(r":46A:", re.I),
        re.compile(r"\bDOCUMENTARY\s+CREDIT\b", re.I),
        re.compile(r"\bMT\s?700\b", re.I),
        re.compile(r"\bIRREVOCABLE\b", re.I),
        re.compile(r"\bUCP\s?600\b", re.I),
    ],
    "BILL_OF_LADING": [
        re.compile(r"\bBILL\s+OF\s+LADING\b", re.I),
        re.compile(r"\bB/L\s+NO\b", re.I),
        re.compile(r"\bSHIPPED\s+ON\s+BOARD\b", re.I),
        re.compile(r"\bCLEAN\s+ON\s+BOARD\b", re.I),
        re.compile(r"\bVESSEL\b", re.I),
        re.compile(r"\bPORT\s+OF\s+LOADING\b", re.I),
        re.compile(r"\bCONSIGNEE\b", re.I),
        re.compile(r"\bNOTIFY\s+PARTY\b", re.I),
        re.compile(r"\bON\s+BOARD\s+DATE\b", re.I),
    ],
    "AIR_WAYBILL": [
        re.compile(r"\bAIR\s+WAYBILL\b", re.I),
        re.compile(r"\bMAWB\b", re.I),
        re.compile(r"\bHAWB\b", re.I),
        re.compile(r"\bAIRPORT\s+OF\s+DEPARTURE\b", re.I),
        re.compile(r"\bAIRPORT\s+OF\s+DESTINATION\b", re.I),
        re.compile(r"\bFLIGHT\b", re.I),
        re.compile(r"\bCHARGEABLE\s+WEIGHT\b", re.I),
        re.compile(r"\bAWB\s+NO\b", re.I),
    ],
}


def from_type(detected: str, expected: str, confidence: float,
              signals: List[str], reason: str) -> DetectorResult:
    detected = (detected or "UNKNOWN").strip().upper()
    expected = (expected or "").strip().upper()
    if detected not in _KNOWN:
        detected, confidence = "UNKNOWN", min(confidence, _CONF_UNKNOWN)
    mismatch = bool(expected) and detected != "UNKNOWN" and detected != expected
    action = "reject" if mismatch else ("ai_verify" if detected == "UNKNOWN" else "accept")
    logger.info("[detector] source=regex confidence=%.2f decision_reason=%s | Expected: %s | Detected: %s | Match: %s",
                confidence, reason, expected, detected, not mismatch)
    if mismatch:
        logger.warning("[detector] MISMATCH -> Rejecting file (expected=%s detected=%s)", expected, detected)
    return {"detected_type": detected, "detection_confidence": round(confidence, 2),
            "signals": signals, "slot_mismatch": mismatch, "expected": expected,
            "action": action, "decision_reason": reason}


_PAGE_TWO_MARKER_RE = re.compile(r"(?im)^\s*(?:={3,}\s*)?PAGE\s*2\b[^\n]*$")
_TITLE_FIELD_RE = re.compile(
    r"^\s*(?:(?:(?:COMMERCIAL|TAX|EXPORT|PROFORMA|FINAL)\s+)?INVOICE|"
    r"PACKING\s+LIST|AIR\s+WAY\s*BILL|BILL\s+OF\s+LADING|LETTER\s+OF\s+CREDIT|"
    r"OCEAN\s+BILL\s+OF\s+LADING|INSURANCE\s+(?:POLICY|CERTIFICATE)|"
    r"MAWB|HAWB|B/?L)\s*(?:NO|NUMBER|REF|REFERENCE)\b", re.I)
_SHORT_AWB_TITLE_RE = re.compile(r"^\s*(?:MAWB|HAWB)(?:\s*[:#]\s*[A-Z0-9/-]+)?\s*$", re.I)


def _normalize_title_line(line: str) -> str:
    up = str(line or "").replace("\u00a0", " ").upper().strip()
    groups = re.split(r"[ \t]{2,}", up)
    repaired = []
    for group in groups:
        group = re.sub(r"[ \t]+", " ", group).strip()
        tokens = group.split()
        if len(tokens) >= 3 and all(len(token) == 1 and token.isalpha() for token in tokens):
            repaired.append("".join(tokens))
        else:
            repaired.append(group)
    return " ".join(repaired)


def _primary_title(text: str) -> Optional[Tuple[str, str]]:
    """Return a title anchored in the top quarter of page one, if present."""
    page_one = _PAGE_TWO_MARKER_RE.split(str(text or "").split("\f", 1)[0], maxsplit=1)[0]
    lines = [line.strip() for line in page_one.splitlines() if line.strip()]
    if not lines:
        return None
    header = lines[:max(1, math.ceil(len(lines) * 0.25))]
    for line in header:
        for segment in line.split("|"):
            normalized = _normalize_title_line(segment).strip(" -:—–|.#\t")
            if not normalized or _TITLE_FIELD_RE.search(normalized):
                continue
            short_awb = _SHORT_AWB_TITLE_RE.fullmatch(normalized)
            if short_awb:
                return "AIR_WAYBILL", short_awb.group(0).strip()
            if (_REFERENCE_LINE_RE.search(normalized)
                    or _VESSEL_FLIGHT_LINE_RE.search(normalized)):
                continue
            for doc_type, pattern in _HEADER_TITLE_RULES:
                match = pattern.search(normalized)
                if match and re.fullmatch(
                        r"\s*(?:[:#-]\s*(?:ORIGINAL|COPY|DUPLICATE)?)?"
                        r"|\s*(?:NO\.?|NUMBER|REF(?:ERENCE)?)\s*[:#-]?\s*[A-Z0-9/-]*",
                        normalized[match.end():], re.I):
                    label = re.sub(r"\s+", " ", match.group(0)).strip()
                    return doc_type, label
    return None


def _titles(unique_lines: List[str], text: Optional[str] = None) -> Dict[str, int]:
    """Tier 1: only a page-one title in its top-quarter header is authoritative."""
    source = text if text is not None else "\n".join(unique_lines)
    primary = _primary_title(source)
    return {primary[0]: 1} if primary else {}


_STRUCTURAL_MARKERS: Dict[str, Tuple[Tuple[float, re.Pattern], ...]] = {
    "INVOICE": tuple((weight, re.compile(pattern, re.I)) for weight, pattern in (
        (2, r"\bUNIT\s+PRICE\b"),
        (2, r"\b(?:TOTAL\s+(?:AMOUNT|VALUE|DECLARED\s+VALUE)|INVOICE\s+VALUE|GRAND\s+TOTAL)\b"),
        (1, r"\bINCOTERMS?\b"), (1, r"\b(?:USD|EUR|GBP)\b"),
        (1, r"\bPAYMENT\s+TERMS?\b"), (1, r"\bHS\s*(?:CODE|NO\.?)\b"))),
    "PACKING_LIST": tuple((weight, re.compile(pattern, re.I)) for weight, pattern in (
        (2, r"\b(?:CARTON\s+RANGE|BOX\s+NO\.?|PACKAGE\s+NO\.?|PKG\s+NO\.?)\b"),
        (2, r"\bNET\s+WEIGHT\b|\bN\.?\s?W\.?\b"),
        (2, r"\bGROSS\s+WEIGHT\b|\bG\.?\s?W\.?\b"),
        (1, r"\bDIMENSIONS?\b|\bCBM\b|\bMEASUREMENT\b|\bVOLUME\b"))),
    "AIR_WAYBILL": tuple((weight, re.compile(pattern, re.I)) for weight, pattern in (
        (2, r"\b(?:MAWB|HAWB)\b"), (2, r"\b\d{3}-\d{8}\b"),
        (2, r"\bAIRPORT\s+OF\s+DEPARTURE\b"), (2, r"\bAIRPORT\s+OF\s+DESTINATION\b"),
        (2, r"\bCHARGEABLE\s+WEIGHT\b"), (1, r"\bFLIGHT\s*/\s*DATE\b"),
        (1, r"\bHANDLING\s+INFORMATION\b"),
        (1, r"\bNATURE\s+AND\s+QUANTITY\s+OF\s+GOODS\b"))),
    "BILL_OF_LADING": tuple((weight, re.compile(pattern, re.I)) for weight, pattern in (
        (2, r"\bSHIPPED\s+ON\s+BOARD\b"), (2, r"\bCLEAN\s+ON\s+BOARD\b"),
        (1, r"\bVESSEL\b"), (1, r"\bVOYAGE\b"),
        (1, r"\bPORT\s+OF\s+(?:LOADING|DISCHARGE)\b"),
        (1, r"\bCONTAINER\b"), (1, r"\bSEAL\b"), (2, r"\bNOTIFY\s+PARTY\b"),
        (1, r"\bCARRIER\b"), (1, r"\bORIGINALS?\b"))),
    "CUSTOMS_DECLARATION": tuple((weight, re.compile(pattern, re.I)) for weight, pattern in (
        (2, r"\bHS\s*(?:CODE|NO\.?)\b|\bTARIFF\b"),
        (2, r"\b(?:CUSTOMS|ASSESSED)\s+VALUE\b"), (1, r"\bDUTY\b|\bTAX\b"),
        (2, r"\bDECLARANT\b"), (2, r"\b(?:IMPORTER|EXPORTER)\s+CODE\b"))),
    "CERTIFICATE_OF_ORIGIN": tuple((weight, re.compile(pattern, re.I)) for weight, pattern in (
        (2, r"\bCHAMBER\s+OF\s+COMMERCE\b"),
        (2, r"\bCERTIFY\s+THAT\s+THE\s+GOODS\b"), (2, r"\bORIGIN\s+CRITERIA\b"),
        (1, r"\bCOUNTRY\s+OF\s+ORIGIN\b"))),
    "INSURANCE_CERTIFICATE": tuple((weight, re.compile(pattern, re.I)) for weight, pattern in (
        (2, r"\b(?:POLICY|CERTIFICATE)\s+(?:NO|NUMBER|REF)\b"),
        (2, r"\b(?:INSURED|COVERED)\s+AMOUNT\b|\bSUM\s+INSURED\b"),
        (2, r"\bINSURER\b|\bUNDERWRITER\b|\bINSURANCE\s+COMPANY\b"),
        (1, r"\bMARINE\s+RISKS?\b|\bCARGO\s+INSURANCE\b"),
        (1, r"\bINSTITUTE\s+CARGO\s+CLAUSES?\b"))),
}
_LC_TAGS = ("40A", "20", "31C", "31D", "32B", "44E", "44F", "45A", "46A", "48")
_LC_WORD_MARKERS = tuple(re.compile(p, re.I) for p in (
    r"\bIRREVOCABLE\b", r"\bAPPLICANT\b", r"\bBENEFICIARY\b", r"\bEXPIRY\b"))
_REFERENCE_LINE_RE = re.compile(
    r"(?i)\b(?:AIR\s+WAYBILL|AWB|MAWB|HAWB|B/?L|BILL\s+OF\s+LADING)\s*"
    r"(?:(?:NO\.?|NUMBER|REF(?:ERENCE)?|TRACKING)\b|[:#])")
_VESSEL_FLIGHT_LINE_RE = re.compile(r"(?i)\bVESSEL\s*/\s*FLIGHT\b")


def _signature_text(joined: str) -> str:
    lines = []
    for line in str(joined or "").splitlines():
        if _VESSEL_FLIGHT_LINE_RE.search(line) or _REFERENCE_LINE_RE.search(line):
            continue
        lines.append(line)
    return "\n".join(lines)


def _body(joined: str) -> Dict[str, float]:
    """Tier 2: count structural field signatures, not cross-document references."""
    text = _signature_text(joined)
    scores = {doc_type: float(sum(weight for weight, marker in markers if marker.search(text)))
              for doc_type, markers in _STRUCTURAL_MARKERS.items()}
    swift_tags = {tag for tag in _LC_TAGS
                  if re.search(rf":{tag}:", text, re.I)}
    lc_words = sum(bool(marker.search(text)) for marker in _LC_WORD_MARKERS)
    scores["LETTER_OF_CREDIT"] = float(len(swift_tags) + lc_words)

    invoice_core = _STRUCTURAL_MARKERS["INVOICE"][:2]
    if any(pattern.search(text) for _, pattern in invoice_core):
        scores["PACKING_LIST"] = 0.0
    return scores


def _strong_marker_count(joined: str, doc_type: str) -> int:
    """S2: Count how many strong markers are present for fallback scoring."""
    patterns = _STRONG_MARKERS.get(doc_type, [])
    return sum(1 for p in patterns if p.search(joined))


def _decide(titles: Dict[str, int], body: Dict[str, float], joined: str) -> Tuple[str, float, List[str], str]:
    """Tier 1 title lock; otherwise require multiple structural signals."""
    if titles:
        doc_type = next(iter(titles))
        return doc_type, 0.99, [f"primary-header:{doc_type}"], "page-one top-quarter title lock"

    signals = [f"signature:{doc_type}={count:.0f}"
               for doc_type, count in body.items() if count]
    lc_count = body.get("LETTER_OF_CREDIT", 0.0)
    if lc_count >= 3:
        return "LETTER_OF_CREDIT", 0.98, signals, "three or more SWIFT/credit markers"

    signature_text = _signature_text(joined)
    marker_counts = {
        doc_type: sum(bool(marker.search(signature_text)) for _, marker in markers)
        for doc_type, markers in _STRUCTURAL_MARKERS.items()
    }
    minimum = {"INVOICE": 3, "PACKING_LIST": 4, "AIR_WAYBILL": 4,
               "BILL_OF_LADING": 4, "CUSTOMS_DECLARATION": 4,
               "CERTIFICATE_OF_ORIGIN": 3, "INSURANCE_CERTIFICATE": 4}
    minimum_markers = {"INVOICE": 2, "PACKING_LIST": 3, "AIR_WAYBILL": 3,
                       "BILL_OF_LADING": 3, "CUSTOMS_DECLARATION": 3,
                       "CERTIFICATE_OF_ORIGIN": 3, "INSURANCE_CERTIFICATE": 3}
    eligible = [(count, doc_type) for doc_type, count in body.items()
                if count >= minimum.get(doc_type, 3)
                and marker_counts.get(doc_type, 0) >= minimum_markers.get(doc_type, 3)]
    eligible.sort(key=lambda item: (-item[0], _PRIORITY.index(item[1])))
    if not eligible:
        return "UNKNOWN", _CONF_UNKNOWN, signals, "insufficient structural evidence; ai_verify"
    best_score, best_type = eligible[0]
    second_score = eligible[1][0] if len(eligible) > 1 else 0.0
    if best_score - second_score < 1:
        return "UNKNOWN", _CONF_UNKNOWN, signals, "conflicting structural signatures; ai_verify"
    confidence = 0.96 if best_score >= 4 else 0.88
    return best_type, confidence, signals, "multi-signal structural signature"


def _prepare(text: str) -> Tuple[List[str], str]:
    lines = [ln.strip() for ln in str(text or "").splitlines()]
    unique: List[str] = []
    seen = set()
    for ln in lines:
        if ln and ln not in seen:
            seen.add(ln)
            unique.append(ln)
    return unique, "\n".join(unique)


def classify(text: str) -> DetectorResult:
    try:
        if not text or not text.strip():
            return from_type("UNKNOWN", "", 0.0, [], "empty text; vision verification required")
        unique, joined = _prepare(text)
        best, conf, sig, reason = _decide(_titles(unique, text), _body(joined), joined)
        res = from_type(best, best if best != "UNKNOWN" else "", conf, sig,
                        f"content classification: {reason}")
        res["content_confidence"] = round(conf, 2)
        res["suggested_slot"] = best if best != "UNKNOWN" else ""
        res["auto_reroute"] = False
        return res
    except Exception as e:
        logger.exception("[detector] classification error")
        return from_type("UNKNOWN", "", _CONF_UNKNOWN, [], f"internal classification error: {e}")


def detect(text: str, expected_type: str) -> DetectorResult:
    expected = str(expected_type or "").strip().upper()
    try:
        if not text or not text.strip():
            return from_type("UNKNOWN", expected, 0.0, [], "empty text; vision verification required")
        if expected and expected not in _KNOWN:
            return from_type("UNKNOWN", expected, _CONF_UNKNOWN, [], f"invalid slot '{expected_type}'")
        unique, joined = _prepare(text)
        best, conf, sig, reason = _decide(_titles(unique, text), _body(joined), joined)
        if best == "UNKNOWN" and expected:
            best, conf = expected, 0.60
            sig = list(sig) + [f"selected-slot-fallback:{expected}"]
            reason = "selected document type used because content evidence was insufficient"
        res = from_type(best, expected, conf, sig, f"line-title + dedup body evidence: {reason}")
        res["content_confidence"] = round(conf, 2)
        res["suggested_slot"] = best if best != "UNKNOWN" else ""
        res["auto_reroute"] = bool(best != "UNKNOWN" and expected and best != expected and conf >= 0.85)
        return res
    except Exception as e:
        logger.exception("[detector] internal error")
        return from_type("UNKNOWN", expected, _CONF_UNKNOWN, [], f"internal detector error: {e}")


def strong_type(text: str) -> Optional[str]:
    try:
        res = classify(text)
        if res["detected_type"] != "UNKNOWN" and res["content_confidence"] >= 0.85:
            return res["detected_type"]
        return None
    except Exception:
        return None


def _self_test() -> None:
    # S1: Whitespace-tolerant titles
    inv_ws = "COMMERCIAL   INVOICE\n| Invoice number: AMD-2026-501\n| Total amount: USD 15,000.00\n"
    d = detect(inv_ws, "INVOICE")
    assert d["detected_type"] == "INVOICE" and d["action"] == "accept", d

    # S2: Multi-keyword LC fallback (no title, strong markers)
    lc_no_title = ":20: DEMO261102001\n:31D: 261221 ZURICH\n:32B: USD 50,000.00\nUCP 600 IRREVOCABLE\n"
    d2 = detect(lc_no_title, "")
    assert d2["detected_type"] == "LETTER_OF_CREDIT", d2

    # S2: Multi-keyword B/L fallback
    bl_no_title = "VESSEL MSC AURORA\nPORT OF LOADING SHANGHAI\nSHIPPED ON BOARD 22 NOVEMBER 2026\nCONSIGNEE: TO ORDER\n"
    d3 = detect(bl_no_title, "")
    assert d3["detected_type"] == "BILL_OF_LADING", d3

    # S2: Multi-keyword AWB fallback
    awb_no_title = ("MAWB No: 020-74829104\nAIRPORT OF DEPARTURE: CHICAGO\n"
                    "AIRPORT OF DESTINATION: FRANKFURT\nFLIGHT / DATE: LH-8201 / 22 NOV 2026\n"
                    "CHARGEABLE WEIGHT: 200.00 KGS\n")
    d4 = detect(awb_no_title, "")
    assert d4["detected_type"] == "AIR_WAYBILL", d4

    # S3: OCR noise resilience (extra spaces, broken words)
    inv_ocr = "C O M M E R C I A L   I N V O I C E\nInvoice   number:   AMD-2026-501\nTotal   amount:   USD   15,000.00\n"
    d5 = detect(inv_ocr, "INVOICE")
    assert d5["detected_type"] == "INVOICE", d5

    # S4: Title dominance preserved (invoice referencing B/L)
    inv_ref_bl = "COMMERCIAL INVOICE\nInvoice No: INV-001\nBill of Lading No: MSCU1234567\nTotal: USD 5000\n"
    d6 = detect(inv_ref_bl, "INVOICE")
    assert d6["detected_type"] == "INVOICE", d6

    # Standard cases
    inv_us = ("COMMERCIAL INVOICE\n| Invoice number: AMD-2026-501 Currency: USD\n"
              "| Total declared value: USD 15,000.00\nNumber of packages: 5 CRATES\n")
    d7 = detect(inv_us, "INVOICE")
    assert d7["detected_type"] == "INVOICE" and d7["action"] == "accept", d7

    pl_us = ("PACKING LIST\n|Ship Date: 18-DEC-2026 Air Waybill No.: 020-74829104\n"
             "| Total Pkgs: 5 CRATES | Total Net Weight: 150.00 KGS\n")
    d8 = detect(pl_us, "PACKING_LIST")
    assert d8["detected_type"] == "PACKING_LIST" and d8["action"] == "accept", d8

    awb = ("LUFTHANSA CARGO — AIR WAYBILL | MAWB No: 020-74829104\n"
           "Airport of Departure: CHICAGO(ORD) Airport of Destination: FRANKFURT(FRA)\n"
           "Flight: LH-8201\nChargeable Weight 200.00 KGS\n")
    d9 = detect(awb, "AIR_WAYBILL")
    assert d9["detected_type"] == "AIR_WAYBILL" and d9["action"] == "accept", d9

    bl = ("OCEAN BILL OF LADING\nVESSEL MSC AURORA PORT OF LOADING SHANGHAI\n"
          "CONTAINER NO MSCU5284710 SHIPPED ON BOARD 22 NOVEMBER 2026\n")
    assert detect(bl, "BILL_OF_LADING")["detected_type"] == "BILL_OF_LADING"

    lc = ":20: DEMO261102001\n:31D: 261221 ZURICH\n:32B: USD 50,000.00\nUCP 600 IRREVOCABLE\n"
    assert detect(lc, "LETTER_OF_CREDIT")["detected_type"] == "LETTER_OF_CREDIT"

    gd = "GOODS DECLARATION\nDeclaration reference: GD-1\n"
    coo = "CERTIFICATE OF ORIGIN\nCountry of Origin: Country X\n"
    assert detect(gd, "CUSTOMS_DECLARATION")["action"] == "accept"
    assert classify(coo)["detected_type"] == "CERTIFICATE_OF_ORIGIN"

    assert classify("Screenshot 2026-12-25 at 10.42.31\nrandom pixels\n")["detected_type"] == "UNKNOWN"
    assert detect("", "INVOICE")["detected_type"] == "UNKNOWN"

    f = from_type("BILL_OF_LADING", "INVOICE", 0.95, [], "vision")
    assert f["slot_mismatch"] is True and f["action"] == "reject"

    assert strong_type(inv_us) == "INVOICE" and strong_type("noise only") is None
    print("doc_type_detector self-test OK")


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    _self_test()

def title_lock(text, expected=""):
    """Return page-one's primary title family, regardless of the uploaded slot."""
    try:
        primary = _primary_title(str(text or ""))
        return primary[0] if primary else None
    except Exception:
        return None

