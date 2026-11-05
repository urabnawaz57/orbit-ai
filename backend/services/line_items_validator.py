# File: backend/services/line_items_validator.py
# Purpose: Validate line items sum == total, quantity * price == amount
# Version: 1.0.0

import logging
from decimal import Decimal, InvalidOperation

logger = logging.getLogger(__name__)

TOLERANCE_CENTS = 1  # ±1 cent


def _to_cents(v):
    if v is None or v == "":
        return None
    try:
        if isinstance(v, str):
            v = v.replace(",", "").strip()
        return int(round(float(v) * 100)) if "." in str(v) else int(v)
    except (ValueError, TypeError):
        return None


def _to_float(v):
    if v is None or v == "":
        return None
    try:
        if isinstance(v, str):
            v = v.replace(",", "").strip()
        return float(v)
    except (ValueError, TypeError):
        return None


def validate_line_items(line_items, total_invoice_amount, quantity=None):
    """
    Validate:
      1. Sum of line_items[*].line_amount == total_invoice_amount
      2. For each line: quantity * unit_price == line_amount
    Returns { ok, errors, sum_cents, total_cents, item_count }
    """
    errors = []
    if not isinstance(line_items, list):
        return {"ok": False, "errors": ["line_items_not_list"], "item_count": 0}

    total_cents = _to_cents(total_invoice_amount)
    sum_cents = 0
    valid_items = 0

    for idx, item in enumerate(line_items):
        if not isinstance(item, dict):
            continue
        line_amt = _to_cents(item.get("line_amount") or item.get("amount"))
        if line_amt is not None:
            sum_cents += line_amt
            valid_items += 1

        # Per-line check: quantity * unit_price == line_amount
        q = _to_float(item.get("quantity"))
        p = _to_float(item.get("unit_price") or item.get("price"))
        if q is not None and p is not None and line_amt is not None:
            expected = int(round(q * p * 100))
            if abs(expected - line_amt) > TOLERANCE_CENTS:
                errors.append("line[{}]: qty*price={} != amount={}".format(
                    idx, expected, line_amt))

    if total_cents is not None and valid_items > 0:
        if abs(sum_cents - total_cents) > TOLERANCE_CENTS:
            errors.append("sum({}) != total({})".format(sum_cents, total_cents))

    return {
        "ok": len(errors) == 0,
        "errors": errors,
        "sum_cents": sum_cents,
        "total_cents": total_cents,
        "item_count": valid_items,
    }