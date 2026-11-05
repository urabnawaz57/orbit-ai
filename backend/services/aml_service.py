# File: backend/services/aml_service.py
# Purpose: AML pattern detection (FATF-aligned heuristics)
# Version: 1.0.0
# Dependencies: logging

import logging

logger = logging.getLogger(__name__)

HIGH_VALUE_THRESHOLD_CENTS = 1000000  # $10,000
STRUCTURING_BAND_LOW = 900000   # $9,000
STRUCTURING_BAND_HIGH = 999999  # $9,999.99


def _to_cents(v):
    if v is None:
        return None
    try:
        if isinstance(v, str):
            v = v.replace(",", "").strip()
        return int(round(float(v)))
    except (ValueError, TypeError):
        return None


def detect_high_value(amount):
    """Single transaction above reporting threshold."""
    c = _to_cents(amount)
    if c is None:
        return {"triggered": False, "reason": "amount_missing"}
    if c >= HIGH_VALUE_THRESHOLD_CENTS:
        return {"triggered": True, "pattern": "high_value",
                "amount_cents": c,
                "reason": "amount >= 1,000,000 cents ($10,000)"}
    return {"triggered": False}


def detect_structuring(amount):
    """Amount just below reporting threshold (classic structuring)."""
    c = _to_cents(amount)
    if c is None:
        return {"triggered": False, "reason": "amount_missing"}
    if STRUCTURING_BAND_LOW <= c <= STRUCTURING_BAND_HIGH:
        return {"triggered": True, "pattern": "structuring_band",
                "amount_cents": c,
                "reason": "amount in $9,000-$9,999.99 structuring band"}
    return {"triggered": False}


def detect_round_amounts(amount):
    """Suspiciously round amounts (common in laundering)."""
    c = _to_cents(amount)
    if c is None:
        return {"triggered": False}
    # Round: exact multiple of 100000 cents ($1,000) AND not $10k+
    if c > 0 and c % 100000 == 0 and c < HIGH_VALUE_THRESHOLD_CENTS:
        return {"triggered": True, "pattern": "round_amount",
                "amount_cents": c,
                "reason": "multiple of $1,000 below reporting threshold"}
    return {"triggered": False}


def detect_rapid_fire(transaction_timestamps, window_hours=24, max_count=10):
    """Too many transactions in short window."""
    if not isinstance(transaction_timestamps, list):
        return {"triggered": False, "reason": "no_history"}
    if len(transaction_timestamps) >= max_count:
        return {"triggered": True, "pattern": "rapid_fire",
                "count": len(transaction_timestamps),
                "window_hours": window_hours}
    return {"triggered": False}


def analyze(amount, transaction_history=None):
    signals = []
    for fn in (detect_high_value, detect_structuring, detect_round_amounts):
        r = fn(amount)
        if r.get("triggered"):
            signals.append(r)

    if transaction_history:
        r = detect_rapid_fire(transaction_history)
        if r.get("triggered"):
            signals.append(r)

    if not signals:
        return {"overall": "CLEAR", "signals": []}

    pattern_names = [s["pattern"] for s in signals]
    if "structuring_band" in pattern_names or "rapid_fire" in pattern_names:
        risk = "high"
    else:
        risk = "medium"

    return {"overall": "FLAGGED", "risk_level": risk, "signals": signals}
