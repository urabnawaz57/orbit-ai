"""FalcTrust — doc_type_detector.py (v5: REPETITION-PROOF, TITLE-FIRST).
One job: content-only document typing + slot guard. No I/O, no AI, never raises.
v5 ROOT-CAUSE FIXES (air-shipment false rejects, over v2/v3/v4):
  R1 REPETITION NEUTRAL: every body rule is evaluated ONCE over the
     de-duplicated text, so table rows repeated 5x can no longer inflate a
     foreign type's score (the exact mechanism that let "Air Waybill No. /
     Airport of Departure" rows out-vote a COMMERCIAL INVOICE title).
  R2 WHOLE-LINE TITLES ONLY: a title is a line whose first pipe-cell, after
     stripping punctuation, EQUALS (or ends with, for carrier letterheads like
     "LUFTHANSA CARGO — AIR WAYBILL") a known title phrase. Reference lines
     ("Air Waybill No.: x", "Packing List No.: x") can never become titles.
  R3 TITLE DOMINANCE WITH STRAY-OVERRIDE: one title wins unless another type's
     body evidence exceeds the titled body by >=6 AND >=8 absolute (mis-filed
     header). Two titles need margin >=2. No title needs body margin >=2.
  R4 NO UNKNOWN TRAP FOR UNTITLED TRANSPORT DOCS: an untitled AWB/B/L with a
     clear body leader (margin >=2) is typed at 0.85 instead of UNKNOWN, so a
     real transport document is never starved of its own field gate.
Contract unchanged: detect(text, expected) / classify(text) / from_type(...) /
strong_type(text); DetectorResult keys identical; additive content_confidence,
suggested_slot, auto_reroute.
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
                              "PACKING_LIST", "INVOICE")
_KNOWN = frozenset(_PRIORITY)
_TITLE_W = 6.0
_MIN_BODY = 2.0
_CONF_TITLE = 0.97
_CONF_TITLE_NARROW = 0.93
_CONF_BODY_STRONG = 0.90
_CONF_BODY = 0.85
_CONF_UNKNOWN = 0.30
_OVERRIDE_GAP = 6.0
_OVERRIDE_ABS = 8.0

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
}


def _r(w: float, *pats: str) -> Tuple[float, Tuple[re.Pattern, ...]]:
    return (w, tuple(re.compile(p, re.I) for p in pats))


_BODY_RULES: Dict[str, List[Tuple[float, Tuple[re.Pattern, ...]]]] = {
    "INVOICE": [
        _r(2, r"\bINVOICE\s*(?:NO|NUMBER|NUM|#)\b"),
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
    found: Dict[str, int] = {}
    for line in unique_lines[:20]:
        cand = line.split("|")[0].strip(" -:—–|.#\t")
        up = cand.upper()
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


def _decide(titles: Dict[str, int], body: Dict[str, float]) -> Tuple[str, float, List[str], str]:
    totals = {t: body[t] + (_TITLE_W if titles.get(t) else 0.0) for t in _PRIORITY}
    ranked = sorted(_PRIORITY, key=lambda t: (-totals[t], _PRIORITY.index(t)))
    best, second = ranked[0], ranked[1]
    signals = [f"title:{t}" for t in titles] + [f"body:{t}={body[t]:.0f}" for t in _PRIORITY if body[t]]
    if totals[best] < _MIN_BODY:
        return "UNKNOWN", _CONF_UNKNOWN, signals, "insufficient evidence; ai_verify"
    titled = [t for t in _PRIORITY if titles.get(t)]
    margin = totals[best] - totals[second]
    if len(titled) == 1:
        c = titled[0]
        w = max((t for t in _PRIORITY if t != c), key=lambda t: body[t])
        if body[w] >= body[c] + _OVERRIDE_GAP and body[w] >= _OVERRIDE_ABS:
            return w, _CONF_BODY_STRONG, signals, "body evidence overrides stray title"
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
        best, conf, sig, reason = _decide(_titles(unique), _body(joined))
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
        best, conf, sig, reason = _decide(_titles(unique), _body(joined))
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
    inv_us = ("COMMERCIAL INVOICE\n| Invoice number: AMD-2026-501 Currency: USD\n"
              "|Air Waybill No./ Tracking No.: 020-74829104 Airport of Departure: CHICAGO ORD "
              "Airport of Destination: FRANKFURT FRA\n"
              "|Air Waybill No./ Tracking No.: 020-74829104 Airport of Departure: CHICAGO ORD "
              "Airport of Destination: FRANKFURT FRA\n"
              "| Total declared value: USD 15,000.00\n"
              "Number of packages in shipment: 5 CRATES| Total Net Weight: 150.00 KGS| "
              "Total Gross Weight: 175.00 KGS\n")
    d = detect(inv_us, "INVOICE")
    assert d["detected_type"] == "INVOICE" and d["action"] == "accept", d
    pl_us = ("This Packing List must be completed in English.\nPACKING LIST\n"
             "|Ship Date: 18-DEC-2026 Air Waybill No./ Tracking No.: 020-74829104 Invoice No.: AMD-2026-501\n"
             "|Ship Date: 18-DEC-2026 Air Waybill No./ Tracking No.: 020-74829104 Invoice No.: AMD-2026-501\n"
             "| Total Pkgs: 5 CRATES | Total Net Weight(KGS): 150.00 | Total Gross Weight(KGS): 175.00 "
             "| Total Volume: 1.20 CBM\nMarks: RCG FRA 1-5\n")
    d2 = detect(pl_us, "PACKING_LIST")
    assert d2["detected_type"] == "PACKING_LIST" and d2["action"] == "accept", d2
    awb = ("LUFTHANSA CARGO — AIR WAYBILL | MAWB No: 020-74829104\n"
           "Airport of Departure: CHICAGO(ORD) Airport of Destination: FRANKFURT(FRA)\n"
           "Flight/ Date: LH-8201/ 15-DEC-2026\n| 5 CRATES |175.00 KGS |200.00 KGS\n"
           "Chargeable Weight 200.00 KGS\nExecuted on(Date): 15-DEC-2026| Originals: 3\n")
    d3 = detect(awb, "AIR_WAYBILL")
    assert d3["detected_type"] == "AIR_WAYBILL" and d3["action"] == "accept", d3
    d3b = detect(awb, "BILL_OF_LADING")
    assert d3b["auto_reroute"] is True and d3b["suggested_slot"] == "AIR_WAYBILL"
    bl = ("OCEAN BILL OF LADING\nVESSEL MSC AURORA/ V.412W PORT OF LOADING SHANGHAI, CHINA\n"
          "CONTAINER NO MSCU5284710 SHIPPED ON BOARD 22 NOVEMBER 2026\n")
    assert detect(bl, "BILL_OF_LADING")["detected_type"] == "BILL_OF_LADING"
    lc = ":20: DEMO261102001\n:31D: 261221 ZURICH\n:32B: USD 50,000.00\nUCP 600 IRREVOCABLE\n"
    assert detect(lc, "LETTER_OF_CREDIT")["detected_type"] == "LETTER_OF_CREDIT"
    assert classify("Screenshot 2026-12-25 at 10.42.31\nrandom pixels\n")["detected_type"] == "UNKNOWN"
    assert detect("", "INVOICE")["detected_type"] == "UNKNOWN"
    f = from_type("BILL_OF_LADING", "INVOICE", 0.95, [], "vision")
    assert f["slot_mismatch"] is True and f["action"] == "reject"
    assert strong_type(inv_us) == "INVOICE" and strong_type("noise only") is None
    print("doc_type_detector self-test OK")


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    _self_test()

# -- detector hardening v6: carrier-letterhead titles + LC/BL body strength --
def _titles(unique_lines):
    """Title = any dash/paren-split segment of the first pipe-cell that equals
    or ends with a known document title (handles 'OCEAN BILL OF LADING — MSC...'
    and 'GULF EXAMPLE BANK — ISSUE OF A DOCUMENTARY CREDIT(SWIFT MT700)')."""
    found = {}
    for line in (unique_lines or [])[:20]:
        cell = line.split("|")[0].strip(" -:—–|.#\t")
        if not cell or len(cell) > 90:
            continue
        parts = [cell]
        for sep in ("(", "—", "–"):
            extra = []
            for p in list(parts):
                if sep in p:
                    a, b = p.split(sep, 1)
                    extra += [a.strip(), b.strip()]
            parts += [x for x in extra if x]
        for cand in parts:
            up = re.sub(r"\s+", " ", cand.upper()).strip(" .,:;")
            if not up or len(up) > 60:
                continue
            t = _TITLE_PHRASES.get(up)
            if t is None:
                t = next((tt for ph, tt in _TITLE_PHRASES.items() if up.endswith(ph)), None)
            if t:
                found[t] = found.get(t, 0) + 1
                break
    return found

_BODY_RULES["BILL_OF_LADING"] = _BODY_RULES["BILL_OF_LADING"] + [
    _r(2, r"\bB/L\s*(?:NO|NUMBER)\b"),
    _r(2, r"\bSHIPPED\s+ON\s+BOARD\b"),
]
_BODY_RULES["LETTER_OF_CREDIT"] = _BODY_RULES["LETTER_OF_CREDIT"] + [
    _r(3, r"ISSUE\s+OF\s+A?\s*DOCUMENTARY\s+CREDIT"),
    _r(3, r"\bSWIFT\s*MT\s*700\b"),
    _r(2, r":40A:|:46A:|:47A:|:48:"),
]

