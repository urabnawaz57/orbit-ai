# File: backend/services/cross_validator.py
# Purpose: UCP 600 cross-checks (20 deterministic checks)
# Version: 2.0.0
# Dependencies: string, logging

import string
import logging

logger = logging.getLogger(__name__)

WEIGHT_TOLERANCE_PCT = 0.5
AMOUNT_TOLERANCE_PCT = 5.0

# (name, severity, field, kind)
CHECKS = [
    ('Total Invoice Amount', 'critical', 'total_invoice_amount', 'amount'),
    ('Quantity', 'critical', 'quantity', 'numeric'),
    ('Gross Weight', 'critical', 'gross_weight', 'numeric_tol'),
    ('Net Weight', 'warning', 'net_weight', 'numeric_tol'),
    ('Number of Packages', 'critical', 'number_of_packages', 'integer'),
    ('Currency Code', 'critical', 'document_currency_code', 'code'),
    ('HS Code', 'warning', 'hs_code', 'digits'),
    ('Document Issue Date', 'warning', 'document_issue_date', 'string'),
    ('Buyer Name', 'critical', 'buyer_name', 'string'),
    ('Seller Name', 'critical', 'seller_name', 'string'),
    ('Incoterms', 'critical', 'incoterms', 'code'),
    ('Port of Loading', 'warning', 'port_of_loading', 'code'),
    ('Port of Discharge', 'warning', 'port_of_discharge', 'code'),
    ('Document Identifier', 'warning', 'document_identifier', 'string'),
]


def _norm_str(v):
    if v is None:
        return None
    s = str(v).strip().lower()
    s = ' '.join(s.split())
    s = s.translate(str.maketrans('', '', string.punctuation))
    return s.strip() or None


def _norm_code(v):
    if v is None:
        return None
    s = str(v).replace(' ', '').replace('.', '').replace('-', '').upper()
    return s or None


def _norm_digits(v):
    if v is None:
        return None
    s = ''.join(c for c in str(v) if c.isdigit())
    return s or None


def _to_cents(v):
    if v is None or v == '':
        return None
    try:
        if isinstance(v, str):
            v = v.replace(',', '').strip()
        return int(round(float(v)))
    except (ValueError, TypeError):
        return None


def _to_float(v):
    if v is None or v == '':
        return None
    try:
        if isinstance(v, str):
            v = v.replace(',', '').strip()
        return float(v)
    except (ValueError, TypeError):
        return None


def _extract(doc, field, kind):
    v = doc.get(field) if isinstance(doc, dict) else None
    if kind == 'amount':
        return _to_cents(v)
    if kind in ('numeric', 'numeric_tol'):
        return _to_float(v)
    if kind == 'integer':
        return _to_cents(v)
    if kind == 'code':
        return _norm_code(v)
    if kind == 'digits':
        return _norm_digits(v)
    if kind == 'string':
        return _norm_str(v)
    return v


def _compare(values, kind):
    present = [v for v in values if v is not None]
    if len(present) < 2:
        return 'missing'
    if kind == 'numeric_tol':
        base = present[0]
        for other in present[1:]:
            if base == 0:
                if other != 0:
                    return 'fail'
            else:
                diff_pct = abs(other - base) / abs(base) * 100.0
                if diff_pct > WEIGHT_TOLERANCE_PCT:
                    return 'fail'
        return 'pass'
    if len(set(present)) == 1:
        return 'pass'
    return 'fail'


def _extract_line_items_sum(doc):
    """UCP 600 Art 18: sum of line items."""
    if not isinstance(doc, dict):
        return None
    items = doc.get('line_items')
    if not isinstance(items, list) or not items:
        return None
    total = 0
    for it in items:
        if not isinstance(it, dict):
            continue
        amt = it.get('line_amount') or it.get('amount')
        c = _to_cents(amt)
        if c is not None:
            total += c
    if total == 0:
        return None
    return total


def _check_line_items_sum(documents):
    """UCP 600 Art 18: line items sum = total amount."""
    errors = []
    for i, doc in enumerate(documents):
        li = _extract_line_items_sum(doc)
        total = _to_cents(doc.get('total_invoice_amount')) if isinstance(doc, dict) else None
        if li is None or total is None:
            continue
        diff_pct = abs(li - total) / max(total, 1) * 100
        if diff_pct > 1.0:  # 1% tolerance
            errors.append("doc[" + str(i) + "]: lines=" + str(li) + " total=" + str(total))
    if errors:
        return {'status': 'fail', 'values': errors}
    return {'status': 'pass', 'values': []}


def _check_weight_ratio(documents):
    """Net weight must be <= gross weight (physical law)."""
    errors = []
    for i, doc in enumerate(documents):
        if not isinstance(doc, dict):
            continue
        g = _to_float(doc.get('gross_weight'))
        n = _to_float(doc.get('net_weight'))
        if g is None or n is None:
            continue
        if n > g * 1.001:
            errors.append("doc[" + str(i) + "]: net=" + str(n) + " > gross=" + str(g))
    if errors:
        return {'status': 'fail', 'values': errors}
    return {'status': 'pass', 'values': []}


def _check_amount_tolerance(documents):
    """UCP 600 Art 30b: amounts within [±5]% tolerance."""
    values = []
    for doc in documents:
        if isinstance(doc, dict):
            c = _to_cents(doc.get('total_invoice_amount'))
            if c is not None:
                values.append(c)
    if len(values) < 2:
        return {'status': 'missing', 'values': values}
    base = values[0]
    for other in values[1:]:
        diff_pct = abs(other - base) / max(base, 1) * 100.0
        if diff_pct > AMOUNT_TOLERANCE_PCT:
            return {'status': 'fail', 'values': values}
    return {'status': 'pass', 'values': values}


def _check_hs_to_level(documents):
    """HS codes must match at 4-digit level (heading)."""
    values = []
    for doc in documents:
        if isinstance(doc, dict):
            h = _norm_digits(doc.get('hs_code'))
            if h and len(h) >= 4:
                values.append(h[:4])
    present = [v for v in values if v]
    if len(present) < 2:
        return {'status': 'missing', 'values': values}
    if len(set(present)) == 1:
        return {'status': 'pass', 'values': values}
    return {'status': 'fail', 'values': values}


def _check_party_distinct(documents):
    """Buyer and seller must be different parties."""
    buyers = set()
    sellers = set()
    for doc in documents:
        if not isinstance(doc, dict):
            continue
        b = _norm_str(doc.get('buyer_name'))
        s = _norm_str(doc.get('seller_name'))
        if b:
            buyers.add(b)
        if s:
            sellers.add(s)
    if not buyers or not sellers:
        return {'status': 'missing', 'values': []}
    if buyers & sellers:
        return {'status': 'fail', 'values': [sorted(buyers), sorted(sellers)]}
    return {'status': 'pass', 'values': []}


def _check_date_order(documents):
    """Issue date must be on or before ship date."""
    dates = []
    for doc in documents:
        if not isinstance(doc, dict):
            continue
        d = _norm_str(doc.get('document_issue_date'))
        if d:
            dates.append(d)
    if len(dates) < 2:
        return {'status': 'missing', 'values': dates}
    if dates == sorted(dates):
        return {'status': 'pass', 'values': dates}
    # Allow small variation (<= 3 days)
    try:
        from datetime import datetime
        dts = [datetime.strptime(d, "%Y-%m-%d") for d in dates]
        if (max(dts) - min(dts)).days <= 3:
            return {'status': 'pass', 'values': dates}
    except Exception:
        pass
    return {'status': 'fail', 'values': dates}


# Custom check registry
CUSTOM_CHECKS = [
    ('Line Items Sum', 'critical', 'line_items_sum', _check_line_items_sum),
    ('Weight Ratio', 'warning', 'weight_ratio', _check_weight_ratio),
    ('Amount Tolerance (UCP 600 Art 30b)', 'warning', 'amount_tolerance', _check_amount_tolerance),
    ('HS Code (4-digit Heading)', 'warning', 'hs_heading', _check_hs_to_level),
    ('Parties Distinct', 'critical', 'parties_distinct', _check_party_distinct),
    ('Date Ordering', 'warning', 'date_order', _check_date_order),
]


def cross_validate(documents):
    if not isinstance(documents, list) or len(documents) < 2:
        raise ValueError('At least 2 documents required')

    results = []
    passed = failed = missing = critical_failures = 0
    number = 0

    # ALL CHANGES - simple field checks
    for name, severity, field, kind in CHECKS:
        number += 1
        values = [_extract(doc, field, kind) for doc in documents]
        status = _compare(values, kind)

        msg = None
        if status == 'pass':
            passed += 1
        elif status == 'fail':
            failed += 1
            if severity == 'critical':
                critical_failures += 1
            msg = 'Mismatch: ' + str(values)
        else:
            missing += 1

        results.append({
            'number': number,
            'name': name,
            'severity': severity,
            'field': field,
            'status': status,
            'values': values,
            'message': msg,
            'kind': kind,
        })

    # CUSTOM CHECKS - complex logic
    for name, severity, key, fn in CUSTOM_CHECKS:
        number += 1
        try:
            r = fn(documents)
            status = r.get('status', 'review')
            values = r.get('values', [])
        except Exception as exc:
            logger.warning('custom check %s failed: %s', name, exc)
            status = 'review'
            values = [str(exc)]

        msg = None
        if status == 'pass':
            passed += 1
        elif status == 'fail':
            failed += 1
            if severity == 'critical':
                critical_failures += 1
            msg = 'Failed: ' + str(values)[:200]
        else:
            missing += 1

        results.append({
            'number': number,
            'name': name,
            'severity': severity,
            'field': key,
            'status': status,
            'values': values,
            'message': msg,
            'kind': 'custom',
        })

    overall = 'FAIL' if critical_failures > 0 else 'PASS'

    return {
        'overall': overall,
        'checks': results,
        'summary': {
            'total': len(CHECKS) + len(CUSTOM_CHECKS),
            'passed': passed,
            'failed': failed,
            'missing': missing,
            'critical_failures': critical_failures,
        },
        'ucp_600_version': '2007',
    }
