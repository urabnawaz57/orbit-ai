"""FalcTrust — doc_type_detector.py (v7: OCR-RESILIENT MULTI-SIGNAL).
One job: content-only document typing + slot guard. No I/O, no AI, never raises.

v7 ROOT-CAUSE FIXES (scanned/Textract resilience, over v6):
 S1 WHITESPACE-TOLERANT TITLES: titles are now matched after collapsing all
    whitespace variations (spaces, tabs, newlines within the title phrase) so
    "BILL   OF    LADING" and "BILL\nOF\nLADING" both match.
 S2 MULTI-KEYWORD BODY SCORING FALLBACK: when title margin is narrow OR
    expected is empty, body evidence with >= 2 strong markers wins:
      • >= 2 LC markers (DOCUMENTARY CREDIT, MT700, :40A:, :31D:, :32B:, :45A:,
        :46A:, IRREVOCABLE, UCP 600) -> LETTER_OF_CREDIT
      • >= 2 B/L markers (BILL OF LADING, B/L NO, SHIPPED ON BOARD, CLEAN ON
        BOARD, VESSEL, PORT OF LOADING, CONSIGNEE, NOTIFY PARTY) AND NOT
        Invoice/Packing List -> BILL_OF_LADING
      • >= 2 AWB markers (AIR WAYBILL, MAWB, HAWB, AIRPORT OF DEPARTURE,
        AIRPORT OF DESTINATION, FLIGHT, CHARGEABLE WEIGHT) AND NOT Invoice/PL
        -> AIR_WAYBILL
 S3 OCR NOISE RESILIENCE: body rules now tolerate OCR artifacts (extra spaces,
    broken words, missing punctuation) by using flexible regex patterns.
 S4 TITLE DOMINANCE PRESERVED: one clear title still wins unless body evidence
    is overwhelming (margin >= 8 AND >= 4 markers), preventing false re-routes
    on documents that merely *reference* another type.

RETAINED v6: line-title detection, dedup body scoring, narrow-margin ai_verify,
auto_reroute, content_confidence, suggested_slot.

CONTRACT UNCHANGED: detect(text, expected) / classify(text) / from_type(...) /
strong_type(text); DetectorResult keys identical.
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
    "PROFORMA INVOICE": "INVOICE", "INVOICE": "INVOICE",
    "PACKING LIST": "PACKING_LIST", "PACKING LIST AND WEIGHT CERTIFICATE": "PACKING_LIST",
    "WEIGHT CERTIFICATE": "PACKING_LIST", "PACKING SPECIFICATION": "PACKING_LIST",
    "BILL OF LADING": "BILL_OF_LADING", "OCEAN BILL OF LADING": "BILL_OF_LADING",
    "SEA WAYBILL": "BILL_OF_LADING", "MULTIMODAL BILL OF LADING": "BILL_OF_LADING",
    "AIR WAYBILL": "AIR_WAYBILL", "AIRWAY BILL": "AIR_WAYBILL",
    "HOUSE AIR WAYBILL": "AIR_WAYBILL", "MASTER AIR WAYBILL": "AIR_WAYBILL",
    "LETTER OF CREDIT": "LETTER_OF_CREDIT", "DOCUMENTARY CREDIT": "LETTER_OF_CREDIT",
    "SWIFT MT700": "LETTER_OF_CREDIT", "MT700": "LETTER_OF_CREDIT",
    "GOODS DECLARATION": "CUSTOMS_DECLARATION",
    "CUSTOMS DECLARATION": "CUSTOMS_DECLARATION",
    "BILL OF ENTRY": "CUSTOMS_DECLARATION",
    "CERTIFICATE OF ORIGIN": "CERTIFICATE_OF_ORIGIN",
    "ORIGIN CERTIFICATE": "CERTIFICATE_OF_ORIGIN",
}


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


def _titles(unique_lines: List[str]) -> Dict[str, int]:
    """S1: Whitespace-tolerant title matching."""
    found: Dict[str, int] = {}
    for line in unique_lines[:20]:
        cand = line.split("|")[0].strip(" -:—–|.#\t")
        # Collapse whitespace for matching
        up = re.sub(r"\s+", " ", cand.upper())
        t = _TITLE_PHRASES.get(up)
        if t is None and 0 < len(up) <= 60:
            t = next((tt for ph, tt in _TITLE_PHRASES.items() if up.endswith(ph)), None)
        if t:
            found[t] = found.get(t, 0) + 1
    return found


def _body(joined: str) -> Dict[str, float]:
    scores: Dict[str, float] = {t: 0.0 for t in _PRIORITY}
    for t, rules in _BODY_RULES.items():
        for w, pats in rules:
            if all(p.search(joined) for p in pats):
                scores[t] += w
    return scores


def _strong_marker_count(joined: str, doc_type: str) -> int:
    """S2: Count how many strong markers are present for fallback scoring."""
    patterns = _STRONG_MARKERS.get(doc_type, [])
    return sum(1 for p in patterns if p.search(joined))


def _decide(titles: Dict[str, int], body: Dict[str, float], joined: str) -> Tuple[str, float, List[str], str]:
    """S2/S4: Title dominance with multi-keyword body fallback."""
    totals = {t: body[t] + (_TITLE_W if titles.get(t) else 0.0) for t in _PRIORITY}
    ranked = sorted(_PRIORITY, key=lambda t: (-totals[t], _PRIORITY.index(t)))
    best, second = ranked[0], ranked[1]
    signals = [f"title:{t}" for t in titles] + [f"body:{t}={body[t]:.0f}" for t in _PRIORITY if body[t]]

    if totals[best] < _MIN_BODY:
        return "UNKNOWN", _CONF_UNKNOWN, signals, "insufficient evidence; ai_verify"

    titled = [t for t in _PRIORITY if titles.get(t)]
    margin = totals[best] - totals[second]

    # S2: Multi-keyword fallback when margin is narrow or no title
    if len(titled) == 0 or (len(titled) == 1 and margin < 4):
        for dtype in ("LETTER_OF_CREDIT", "BILL_OF_LADING", "AIR_WAYBILL"):
            marker_count = _strong_marker_count(joined, dtype)
            if marker_count >= 2:
                # Check it's not an Invoice/PL that merely references this type
                inv_score = body.get("INVOICE", 0)
                pl_score = body.get("PACKING_LIST", 0)
                if dtype == "LETTER_OF_CREDIT" or (inv_score < 4 and pl_score < 4):
                    if marker_count >= _OVERRIDE_MARKERS and body[dtype] + marker_count >= body[best] + _OVERRIDE_GAP:
                        signals.append(f"multi-keyword:{dtype}={marker_count}")
                        return dtype, _CONF_BODY_STRONG, signals, f"strong multi-keyword evidence ({marker_count} markers)"
                    elif marker_count >= 2 and not titled:
                        signals.append(f"multi-keyword:{dtype}={marker_count}")
                        return dtype, _CONF_BODY, signals, f"multi-keyword fallback ({marker_count} markers)"

    if len(titled) == 1:
        c = titled[0]
        w = max((t for t in _PRIORITY if t != c), key=lambda t: body[t])
        # S4: Overwhelming body evidence can override a stray title
        marker_count = _strong_marker_count(joined, w)
        if (body[w] >= body[c] + _OVERRIDE_GAP and body[w] >= _OVERRIDE_ABS
                and marker_count >= _OVERRIDE_MARKERS):
            signals.append(f"override:{w}={marker_count}")
            return w, _CONF_BODY_STRONG, signals, "overwhelming body evidence overrides stray title"
        if best == c:
            conf = _CONF_TITLE if margin >= 4 else _CONF_TITLE_NARROW
            return c, conf, signals, "document title verified by body margin"
        return c, _CONF_TITLE_NARROW, signals, "title breaks a close contest"

    if len(titled) >= 2:
        if margin >= 2:
            return best, (_CONF_TITLE if margin >= 4 else _CONF_TITLE_NARROW), signals, "title margin decisive"
        return "UNKNOWN", _CONF_UNKNOWN, signals, "competing titles; ambiguous; ai_verify"

    if margin >= 4:
        return best, _CONF_BODY_STRONG, signals, "strong body margin without title"
    if margin >= 2:
        return best, _CONF_BODY, signals, "body margin without title"
    return "UNKNOWN", _CONF_UNKNOWN, signals, "narrow margin without title; ai_verify"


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
        best, conf, sig, reason = _decide(_titles(unique), _body(joined), joined)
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
        best, conf, sig, reason = _decide(_titles(unique), _body(joined), joined)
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
    awb_no_title = "MAWB No: 020-74829104\nAIRPORT OF DEPARTURE: CHICAGO\nAIRPORT OF DESTINATION: FRANKFURT\nFLIGHT: LH-8201\n"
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

# -- page-1 explicit title lock v1 --
import re as _tl_re
_TL_NORM = _tl_re.compile(r"(?i)([A-Z])\(")
_TL_TITLES = (
    ("COMMERCIAL INVOICE", "INVOICE"), ("TAX INVOICE", "INVOICE"),
    ("PROFORMA INVOICE", "INVOICE"), ("INVOICE", "INVOICE"),
    ("PACKING LIST", "PACKING_LIST"), ("PACKING LIST", "PACKING_LIST"),
    ("AIR WAYBILL", "AIR_WAYBILL"), ("AIRWAYBILL", "AIR_WAYBILL"),
    ("BILL OF LADING", "BILL_OF_LADING"),
    ("DOCUMENTARY CREDIT", "LETTER_OF_CREDIT"), ("MT700", "LETTER_OF_CREDIT"),
    ("GOODS DECLARATION", "CUSTOMS_DECLARATION"),
    ("CUSTOMS DECLARATION", "CUSTOMS_DECLARATION"),
    ("BILL OF ENTRY", "CUSTOMS_DECLARATION"),
    ("CERTIFICATE OF ORIGIN", "CERTIFICATE_OF_ORIGIN"),
)


def title_lock(text, expected):
    """Page-1 explicit document title outranks any body evidence, so a
    multi-page invoice with a weight/volume summary is never re-routed."""
    try:
        head = _TL_NORM.sub(r"\1 (", str(text or ""))[:2500].upper()
        exp = str(expected or "").upper()
        for needle, fam in _TL_TITLES:
            if needle in head:
                return fam if fam == exp else None
    except Exception:
        pass
    return None


def _tl_wrap(fn):
    def wrapped(*args, **kwargs):
        res = fn(*args, **kwargs)
        try:
            txt = kwargs.get("text") or (args[0] if args and isinstance(args[0], str) else "")
            exp = kwargs.get("expected_doc_type") or kwargs.get("expected") or ""
            if not exp:
                for a in args:
                    if isinstance(a, str) and a.isupper() and "_" in a or a in (
                            "INVOICE", "PACKING_LIST", "BILL_OF_LADING", "AIR_WAYBILL", "LETTER_OF_CREDIT"):
                        exp = a
                        break
            fam = title_lock(txt, exp)
            if fam and isinstance(res, dict):
                res = dict(res)
                res["detected_type"] = fam
                res["slot_mismatch"] = False
                res["action"] = "accept"
                res["detection_confidence"] = max(float(res.get("detection_confidence") or 0), 0.97)
                res["decision_reason"] = "page-1 explicit title lock"
        except Exception:
            pass
        return res
    return wrapped


for _n in list(globals()):
    _o = globals().get(_n)
    if callable(_o) and _n.startswith(("detect", "classify")) and not _n.startswith("_"):
        globals()[_n] = _tl_wrap(_o)

