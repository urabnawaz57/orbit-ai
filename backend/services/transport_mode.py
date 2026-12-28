"""FalcTrust - transport_mode.py (single source of truth, mandated semantics).

is_sea_shipment : True iff a BILL_OF_LADING slot with content exists and no
                  AIR_WAYBILL slot with content exists.
is_air_shipment : True iff an AIR_WAYBILL slot with content exists and no
                  BILL_OF_LADING slot with content exists.
A LETTER_OF_CREDIT (or any UNKNOWN-transport document) can NEVER flip these.
sea/air_rules_applicable gate rule families: sea rules run whenever a B/L
exists; air rules run whenever an AWB exists.
reconcile() heals cross-engine contradictions by recomputing ONLY the
affected verdicts on a transport-only view of the data (never fabricates).
"""
from __future__ import annotations
import re
from typing import Any, Callable, Dict

_BL_TOK = ("bill_of_lading", "ocean_bill")
_AW_TOK = ("air_waybill", "airwaybill")
_KEEP_SLOTS = ("bill_of_lading", "air_waybill", "invoice", "packing_list")

SEA_ONLY_CODES = frozenset({
    "PRESENCE_BILL_OF_LADING", "PRESENCE_BILL_OF_LADING_SECONDARY",
    "X12_CONTAINER", "X13_SEAL", "X14_VESSEL",
    "UCP_05_BL_SIGNED", "UCP_06_SHIPPED_ON_BOARD", "UCP_13_TO_ORDER_ENDORSE",
    "ISBP_12_CLEAN_ON_BOARD", "ISBP_13_NO_CHARTER_PARTY",
})
_AIR_ONLY_RE = re.compile(r"(?i)^(PRESENCE_AIR_WAYBILL|RULE_MC99|.*\bAIR\b)")


def _fields(res: Any) -> Dict[str, Any]:
    if not isinstance(res, dict):
        return {}
    f = res.get("fields")
    return f if isinstance(f, dict) else res


def _present(data: Any, tokens) -> bool:
    if not isinstance(data, dict):
        return False
    for k, v in data.items():
        lk = str(k).lower()
        if any(t in lk for t in tokens) and _fields(v):
            return True
    return False


def has_bill_of_lading(data: Any) -> bool:
    return _present(data, _BL_TOK)


def has_air_waybill(data: Any) -> bool:
    return _present(data, _AW_TOK)


def is_sea_shipment(data: Any) -> bool:
    return has_bill_of_lading(data) and not has_air_waybill(data)


def is_air_shipment(data: Any) -> bool:
    return has_air_waybill(data) and not has_bill_of_lading(data)


def sea_rules_applicable(data: Any) -> bool:
    return has_bill_of_lading(data)


def air_rules_applicable(data: Any) -> bool:
    return has_air_waybill(data)


def transport_label(data: Any) -> str:
    b, a = has_bill_of_lading(data), has_air_waybill(data)
    return "MULTIMODAL" if (b and a) else "SEA" if b else "AIR" if a else "UNKNOWN"


def code_of(c: Any) -> str:
    if not isinstance(c, dict):
        return ""
    return str(c.get("code") or c.get("rule_id") or c.get("rule") or "")


def is_air_only(code: str) -> bool:
    return bool(_AIR_ONLY_RE.match(str(code or "")))


def skipped_as_air(c: Any) -> bool:
    return (isinstance(c, dict) and str(c.get("status")) == "SKIP"
            and "air shipment" in str(c.get("message") or "").lower())


def skipped_as_sea(c: Any) -> bool:
    return (isinstance(c, dict) and str(c.get("status")) == "SKIP"
            and "sea shipment" in str(c.get("message") or "").lower())


def _resummary(out: Dict[str, Any]) -> None:
    checks = out.get("checks") or []
    errors = out.get("errors") or []
    fails = sum(1 for e in errors if str(e.get("type", "")).upper() == "CRITICAL_FAIL")
    warns = sum(1 for e in errors if str(e.get("type", "")).upper() in ("WARNING", "INFO"))
    if isinstance(out.get("executive_summary"), dict):
        out["executive_summary"] = {
            "passed": sum(1 for c in checks if str(c.get("status")) == "PASS"),
            "warnings": warns, "failures": fails,
            "skipped": sum(1 for c in checks if str(c.get("status")) == "SKIP")}
    if "status" in out:
        out["status"] = "FAILED" if fails else ("REVIEW" if warns else "PASSED")
    if "risk_score" in out:
        out["risk_score"] = min(100, fails * 30 + warns * 10)


def reconcile(res: Any, data: Any, rerun: Callable[[Dict[str, Any]], Any]) -> Any:
    """If a sea-only rule was skipped as 'air shipment' while a B/L is present
    (or an air-only rule skipped as 'sea' while an AWB is present), recompute
    ONLY those verdicts on a transport-only view of the data and prefer them.
    Untouched codes pass through byte-identical; nothing is invented."""
    if not isinstance(res, dict):
        return res
    hb, ha = has_bill_of_lading(data), has_air_waybill(data)
    checks = list(res.get("checks") or [])
    contra_sea = hb and not ha and any(
        skipped_as_air(c) and code_of(c) in SEA_ONLY_CODES for c in checks)
    contra_air = ha and not hb and any(
        skipped_as_sea(c) and is_air_only(code_of(c)) for c in checks)
    if not (contra_sea or contra_air):
        return res
    clean = {k: v for k, v in (data or {}).items() if str(k).lower() in _KEEP_SLOTS}
    try:
        second = rerun(clean)
    except Exception:
        return res
    if not isinstance(second, dict):
        return res
    want = set()
    for c in checks:
        cd = code_of(c)
        if contra_sea and cd in SEA_ONLY_CODES and skipped_as_air(c):
            want.add(cd)
        if contra_air and is_air_only(cd) and skipped_as_sea(c):
            want.add(cd)
    sec_checks = {code_of(c): c for c in (second.get("checks") or []) if code_of(c)}
    new_checks, msgs = [], set()
    for c in checks:
        cd = code_of(c)
        if cd in want and cd in sec_checks:
            new_checks.append(sec_checks[cd])
            msgs.add(str(sec_checks[cd].get("message")))
        else:
            new_checks.append(c)
    have = {code_of(c) for c in new_checks}
    for cd in want:
        if cd not in have and cd in sec_checks:
            new_checks.append(sec_checks[cd])
            msgs.add(str(sec_checks[cd].get("message")))
    new_errors = [e for e in (res.get("errors") or []) if code_of(e) not in want]
    for e in (second.get("errors") or []):
        if code_of(e) in want or str(e.get("message")) in msgs:
            new_errors.append(e)
    out = dict(res)
    out["checks"], out["errors"] = new_checks, new_errors
    _resummary(out)
    return out


def _self_test() -> None:
    sea = {"bill_of_lading": {"vessel_name": {"value": "MSC AURORA"}},
           "letter_of_credit": {"lc_number": {"value": "D1"}},
           "invoice": {"invoice_number": {"value": "I1"}}}
    air = {"air_waybill": {"mawb_number": {"value": "020-1"}},
           "letter_of_credit": {"lc_number": {"value": "D1"}}}
    both = {"bill_of_lading": {"vessel_name": {"value": "V"}},
            "air_waybill": {"mawb_number": {"value": "M"}}}
    lc_only = {"letter_of_credit": {"lc_number": {"value": "D"}}}
    assert is_sea_shipment(sea) and not is_air_shipment(sea)
    assert is_air_shipment(air) and not is_sea_shipment(air)
    assert not is_sea_shipment(both) and not is_air_shipment(both)
    assert transport_label(both) == "MULTIMODAL" and transport_label({}) == "UNKNOWN"
    assert not is_air_shipment(lc_only) and not is_sea_shipment(lc_only)
    assert sea_rules_applicable(sea) and sea_rules_applicable(both)
    assert air_rules_applicable(air) and air_rules_applicable(both)
    sk = {"code": "X12_CONTAINER", "status": "SKIP", "message": "Not applicable: air shipment."}
    assert skipped_as_air(sk) and code_of(sk) in SEA_ONLY_CODES
    print("transport_mode self-test OK (single source of truth)")


if __name__ == "__main__":
    _self_test()
