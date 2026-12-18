"""FalcTrust — combined_analysis_service.py (COMMANDER v3, 4 REVIEW FIXES).

Same commander as v2 with ONLY the four reviewed bugs fixed (rest unchanged):
  Bug1 (med-high): scanned wrong-type doc now FAILED, not REVIEW. Pass 1 derives
     detection from vision_fields when the parser (original contract) supplies no
     "detection" key, so the slot guard fires BEFORE extraction; plus a pass-2
     safety net: any pipeline result with _slot_mismatch.value=True appends a
     DOC_SLOT_GUARD CRITICAL_FAIL and drops the slot (FAILED per spec).
  Bug2 (minor): extraction_confidence normalized from parser's legacy "confidence"
     key, so logs / _pipeline.extraction_confidence are truthful (no fake 0.00).
  Bug3: "compliance" now filled with UCP_/ISBP_/LC_ checks (subset of cross_match
     .checks), so downstream compliance readers never get an empty list.
  Bug4: overall confidence = weakest link among slots that actually produced
     fields (empty/rejected slots no longer drag confidence to 0.0).

Unchanged disciplines: single parse per slot (parsed reused, NO double-vision /
double-detect), slot guard short-circuit, queue_for_batch => WARNING + never
PASSED, LC-count rule (LC rules only with a 4th LC doc or lc_mode="on"; D/P,D/A =>
Collection), 20s monotonic budget with honest partial results, defensive imports
of cross_matcher/rules_catalog, deterministic SHA-256 seal, never-raise,
purge_temp backward-compatible, offline self-tests, rollback = restore .bak.
Downstream contract: extracted[slot]["fields"]; run_cross_match(extracted,
all_text, dest, disabled); run_catalog_checks(extracted, all_text, lc_on, disabled).
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

try:  # package-first, flat fallback (Render layout tolerant)
    from . import document_parser_v2 as parser
    from . import extraction_pipeline as xpipe
    from .doc_type_detector import detect as _detect_type
except ImportError:  # pragma: no cover
    import document_parser_v2 as parser  # type: ignore
    import extraction_pipeline as xpipe  # type: ignore
    from doc_type_detector import detect as _detect_type  # type: ignore

TOTAL_BUDGET = 20.0
SLOT_EXPECTED: Dict[str, str] = {
    "invoice": "INVOICE",
    "packing_list": "PACKING_LIST",
    "bill_of_lading": "BILL_OF_LADING",
    "letter_of_credit": "LETTER_OF_CREDIT",
}
_LC_DETECT = re.compile(r"(UCP\s*600|subject\s+to\s+ucp|letter\s+of\s+credit|L/C\s*(No|Number)|MT\s*700)", re.I)
_COLL_DETECT = re.compile(r"(URC\s*522|COLLECTION\s+INSTRUCTION|DOCUMENTS\s+AGAINST\s+(PAYMENT|ACCEPTANCE)|\bD/P\b|\bD/A\b)", re.I)


def _emit(level: int, source: str, conf: float, reason: str, msg: str) -> None:
    logger.log(level, "[commander] source=%s confidence=%.2f decision_reason=%s | %s",
               source, conf, reason, msg)


def _safe_import(name: str) -> Optional[Any]:
    from importlib import import_module
    for prefix in ("backend.services.", "services.", ""):
        try:
            return import_module(f"{prefix}{name}")
        except ImportError:
            continue
        except Exception:
            return None
    return None


def _empty_response(analysis_id: str, reason: str, status: str = "FAILED") -> Dict[str, Any]:
    _emit(logging.ERROR, "commander", 0.0, reason, f"analysis={analysis_id} status={status}")
    return {"analysis_id": analysis_id, "overall": status, "confidence": 0.0,
            "ai_review": f"Analysis failed: {reason}", "detected_language": "en",
            "documents_count": 0, "extracted": {}, "compliance": [],
            "profile": {"lc_mode": "auto", "lc_effective": False, "transport_mode": "UNKNOWN"},
            "cross_match": {"overall_status": status,
                            "executive_summary": {"passed": 0, "warnings": 0, "failures": 0},
                            "checks": [], "errors": [{"type": "CRITICAL_FAIL", "field": "System",
                                                      "message": reason}]},
            "risk_score": 100, "reason": reason}


def _seal(obj: Any) -> str:
    """Deterministic SHA-256 tamper seal over the canonical analysis JSON."""
    canon = json.dumps(obj, sort_keys=True, default=str, ensure_ascii=False)
    return hashlib.sha256(canon.encode("utf-8")).hexdigest()


def _resolve_detection(parsed: Dict[str, Any], raw: str, expected: str) -> Dict[str, Any]:
    """FIX Bug1: single source of slot truth for pass 1.

    Order: parser-embedded detection -> regex detector on real text -> vision
    classification (scanned/image path where parser gives no detection key).
    A vision type different from the slot expectation is a reject, even if the
    vision hook omitted its _slot_mismatch flag.
    """
    det = parsed.get("detection") or {}
    if not det and raw.strip():
        det = _detect_type(raw, expected)
    if not det:
        vf = parsed.get("vision_fields") or {}
        if vf:
            v_doc = str(vf.get("document_type") or "UNKNOWN").upper()
            v_mis = bool(vf.get("_slot_mismatch", False)) or v_doc not in ("UNKNOWN", expected)
            det = {"detected_type": v_doc, "slot_mismatch": v_mis,
                   "action": "reject" if v_mis else "accept",
                   "detection_confidence": 0.85}
    if det:
        parsed["detection"] = det
    return det


def _compliance_subset(checks: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """FIX Bug3: UCP/ISBP/LC checks surfaced under the dedicated compliance key."""
    return [c for c in checks if str(c.get("code", "")).startswith(("UCP_", "ISBP_", "LC_"))]


def _weakest_confidence(extracted: Dict[str, Dict[str, Any]]) -> float:
    """FIX Bug4: weakest link among slots that actually produced fields."""
    vals = [(r or {}).get("confidence_avg", 0.0) for r in extracted.values() if (r or {}).get("fields")]
    return round(min(vals), 2) if vals else 0.0


def _detect_transport(extracted: Dict[str, Dict[str, Any]]) -> str:
    """vessel_name => SEA; flight_number => AIR; B/L doc => SEA; else UNKNOWN."""
    for slot, res in extracted.items():
        fields = (res or {}).get("fields") or {}
        if fields.get("vessel_name", {}).get("value"):
            return "SEA"
        if fields.get("flight_number", {}).get("value"):
            return "AIR"
    for slot, res in extracted.items():
        if (res or {}).get("document_type") == "BILL_OF_LADING":
            return "SEA"
        if (res or {}).get("document_type") == "AIR_WAYBILL":
            return "AIR"
    return "UNKNOWN"


def _detect_payment(all_text: str, extracted: Dict[str, Dict[str, Any]],
                    lc_effective: bool, coll_detected: bool) -> str:
    has_lc_number = any(((res or {}).get("fields") or {}).get("lc_number", {}).get("value")
                        for res in extracted.values())
    if coll_detected:
        return "COLLECTION"
    if lc_effective and (has_lc_number or bool(_LC_DETECT.search(all_text))):
        return "LC"
    return "OPEN_ACCOUNT"


def _compute_lc(lc_mode: str, all_text: str, lc_doc_present: bool
                ) -> Tuple[bool, bool, bool]:
    """Returns (lc_detected, coll_detected, lc_effective) per the LC-count rule."""
    lc_detected = bool(_LC_DETECT.search(all_text))
    coll_detected = bool(_COLL_DETECT.search(all_text))
    mode = (lc_mode or "auto").lower()
    if mode == "on":
        return lc_detected, coll_detected, True
    if mode == "off":
        return lc_detected, coll_detected, False
    return lc_detected, coll_detected, bool(lc_detected and lc_doc_present and not coll_detected)


def _guard_check(code: str, status: str, message: str) -> Dict[str, Any]:
    title = "Document Slot / Type Validation" if code == "DOC_SLOT_GUARD" else "Document Input Validation"
    return {"rule": title, "rule_id": code, "field": title, "name": title, "code": code,
            "status": status, "message": message, "confidence": 1.0}


def _finalize(checks: List[Dict[str, Any]], errors: List[Dict[str, Any]],
              review_flags: bool) -> Tuple[str, int, Dict[str, int]]:
    failures = len([e for e in errors if e.get("type") == "CRITICAL_FAIL"])
    warnings = len([e for e in errors if e.get("type") in ("WARNING", "INFO")])
    passed = sum(1 for c in checks if c.get("status") == "PASS")
    overall = "FAILED" if failures > 0 else ("REVIEW" if (warnings > 0 or review_flags) else "PASSED")
    return overall, min(100, failures * 30 + warnings * 10), \
        {"passed": passed, "warnings": warnings, "failures": failures}


def analyze_documents(invoice_path: Optional[str] = None,
                      packing_list_path: Optional[str] = None,
                      bill_of_lading_path: Optional[str] = None,
                      letter_of_credit_path: Optional[str] = None,
                      destination_country: str = "US",
                      disabled_rules: Optional[List[str]] = None,
                      lc_mode: str = "auto",
                      purge_temp: bool = True) -> Dict[str, Any]:
    """Commander: parse -> guard -> extract -> rules -> finalize, within 20s."""
    t0 = time.monotonic()
    deadline = t0 + TOTAL_BUDGET
    analysis_id = f"anl-{int(t0 * 1000)}"
    paths = {"invoice": invoice_path, "packing_list": packing_list_path,
             "bill_of_lading": bill_of_lading_path, "letter_of_credit": letter_of_credit_path}
    paths = {k: v for k, v in paths.items() if v}
    _emit(logging.INFO, "commander", 1.0, "analysis started",
          f"Started: {len(paths)} documents, destination={destination_country}, lc_mode={lc_mode}")
    if not paths:
        return _empty_response(analysis_id, "No documents provided")

    parsed_map: Dict[str, Dict[str, Any]] = {}
    all_text = ""
    checks: List[Dict[str, Any]] = []
    errors: List[Dict[str, Any]] = []
    queued: List[str] = []
    rejected: List[str] = []

    # ---- PASS 1: single parse per slot, slot guard, text aggregation ----
    for slot, path in paths.items():
        expected = SLOT_EXPECTED[slot]
        abs_path = ""
        try:
            abs_path = str(Path(path).resolve())
            if not os.path.exists(abs_path):
                errors.append({"type": "CRITICAL_FAIL", "field": slot, "message": f"missing file for slot {slot}"})
                checks.append(_guard_check("DOC_INPUT_GUARD", "CRITICAL_FAIL", f"missing file for slot {slot}"))
                continue
            parsed = parser.extract_text_any(abs_path, expected)
            # FIX Bug2: normalize legacy parser confidence key for logs/audit.
            if "extraction_confidence" not in parsed:
                parsed["extraction_confidence"] = parsed.get("confidence", 0.0)
            parsed_map[slot] = parsed
            raw = parsed.get("text", "") or ""
            all_text += f"\n\n===== {slot.upper()} =====\n{raw}"
            det = _resolve_detection(parsed, raw, expected)  # FIX Bug1 (pass 1)
            if parsed.get("hard_reject"):
                rejected.append(slot)
                msg = f"slot {slot}: {parsed.get('decision_reason', 'input guard')}"
                checks.append(_guard_check("DOC_INPUT_GUARD", "CRITICAL_FAIL", msg))
                errors.append({"type": "CRITICAL_FAIL", "field": slot, "message": msg})
                _emit(logging.ERROR, "input-guard", 0.0, msg, slot)
                continue
            if det.get("action") == "reject":
                rejected.append(slot)
                msg = (f"Slot '{slot}' expects {expected} but document is "
                       f"{det.get('detected_type', 'UNKNOWN')}.")
                checks.append(_guard_check("DOC_SLOT_GUARD", "CRITICAL_FAIL", msg))
                errors.append({"type": "CRITICAL_FAIL", "field": slot, "message": msg})
                _emit(logging.ERROR, "slot-guard", 0.0, msg, slot)
                continue
            if parsed.get("queue_for_batch"):
                queued.append(slot)
                msg = f"slot {slot}: vision exhausted; queued for batch review"
                checks.append(_guard_check("DOC_INPUT_GUARD", "WARNING", msg))
                errors.append({"type": "WARNING", "field": slot, "message": msg})
            _emit(logging.INFO, "parser", parsed.get("extraction_confidence", 0.0),
                  f"engine={parsed.get('engine')}", f"{slot}: {len(raw)} chars, "
                  f"scanned={parsed.get('is_scanned')}, type={det.get('detected_type')}")
        except Exception as e:
            logger.exception("[commander] pass1 slot error")
            errors.append({"type": "CRITICAL_FAIL", "field": slot, "message": f"[{slot}] parse error: {e}"})
        finally:
            if purge_temp and abs_path and os.path.exists(abs_path):
                try:
                    os.remove(abs_path)
                except Exception:
                    pass

    if not parsed_map:
        return _empty_response(analysis_id, "No documents parsed. Check files.")

    # ---- Modes (LC-count rule + transport/payment) ----
    present_types = [(p.get("detection") or {}).get("detected_type", "UNKNOWN")
                     for s, p in parsed_map.items() if s not in rejected]
    lc_doc_present = "letter_of_credit" in parsed_map or "LETTER_OF_CREDIT" in present_types
    lc_detected, coll_detected, lc_effective = _compute_lc(lc_mode, all_text, lc_doc_present)

    # ---- PASS 2: extraction with full shipment context ----
    extracted: Dict[str, Dict[str, Any]] = {}
    for slot, parsed in parsed_map.items():
        if slot in rejected or time.monotonic() >= deadline:
            if slot not in rejected:
                errors.append({"type": "WARNING", "field": slot, "message": f"[{slot}] skipped: time budget"})
                checks.append(_guard_check("DOC_INPUT_GUARD", "WARNING", f"[{slot}] skipped: time budget"))
            continue
        st = time.monotonic()
        try:
            res = xpipe.extract_document(
                path="", mime_type=parsed.get("mime_type", ""),
                local_text=parsed.get("text", "") or "",
                is_scanned=bool(parsed.get("is_scanned")),
                expected_doc_type=SLOT_EXPECTED[slot], slot=slot, parsed=parsed,
                lc_active=lc_effective, present_types=present_types)
            # FIX Bug1 safety net: pipeline-side guard (incl. LC-count reject)
            # must become CRITICAL_FAIL => FAILED, never a silent REVIEW.
            mism = (res or {}).get("_slot_mismatch") or {}
            if mism.get("value") is True:
                rejected.append(slot)
                msg = (f"Slot '{slot}' expects {SLOT_EXPECTED[slot]} but document is "
                       f"{(res or {}).get('document_type', 'UNKNOWN')} (pipeline guard).")
                checks.append(_guard_check("DOC_SLOT_GUARD", "CRITICAL_FAIL", msg))
                errors.append({"type": "CRITICAL_FAIL", "field": slot, "message": msg})
                _emit(logging.ERROR, "slot-guard", 0.0, msg, slot)
                continue
            extracted[slot] = res
            _emit(logging.INFO, "extractor", res.get("confidence_avg", 0.0),
                  f"review={res.get('_review_required')}",
                  f"{slot}: {len(res.get('fields', {}))} fields, "
                  f"confidence={res.get('confidence_avg', 0.0):.2f}, time={time.monotonic()-st:.1f}s")
        except Exception as e:
            logger.exception("[commander] pass2 slot error")
            errors.append({"type": "CRITICAL_FAIL", "field": slot, "message": f"[{slot}] extraction error: {e}"})

    if not extracted:
        extra = f" Rejected slots: {', '.join(rejected)}" if rejected else ""
        return _empty_response(analysis_id, "No documents extracted." + extra)

    transport = _detect_transport(extracted)
    payment = _detect_payment(all_text, extracted, lc_effective, coll_detected)
    _emit(logging.INFO, "modes", 0.95, f"lc_detected={lc_detected}, coll={coll_detected}",
          f"Mode: {transport} + {payment}" + (" (UCP 600)" if payment == "LC" else ""))

    # ---- Rules engines (defensive; budget-guarded) ----
    cross_res: Dict[str, Any] = {"status": "PASS", "risk_score": 0,
                                 "executive_summary": {"passed": 0, "warnings": 0, "failures": 0},
                                 "checks": [], "errors": []}
    if deadline - time.monotonic() >= 2.0:
        cm = _safe_import("cross_matcher")
        if cm and hasattr(cm, "run_cross_match"):
            try:
                cr = cm.run_cross_match(extracted, all_text, destination_country, disabled_rules)
                if isinstance(cr, dict):
                    cross_res = cr
            except Exception as e:
                logger.error("Cross-match error: %s", e)
                errors.append({"type": "WARNING", "field": "cross_matcher", "message": f"cross-match error: {e}"})
        rc = _safe_import("rules_catalog")
        if rc and hasattr(rc, "run_catalog_checks"):
            try:
                cat = rc.run_catalog_checks(extracted, all_text, lc_effective, disabled_rules)
                cross_res.setdefault("checks", []).extend(cat.get("checks", []))
                cross_res.setdefault("errors", []).extend(cat.get("errors", []))
            except Exception as e:
                logger.error("Catalog checks error: %s", e)
                errors.append({"type": "WARNING", "field": "rules_catalog", "message": f"catalog error: {e}"})
    else:
        msg = "time budget exhausted before rules engines; partial analysis"
        checks.append(_guard_check("DOC_INPUT_GUARD", "WARNING", msg))
        errors.append({"type": "WARNING", "field": "budget", "message": msg})

    checks.extend(cross_res.get("checks", []))
    errors.extend(cross_res.get("errors", []))

    cites = _safe_import("rule_citations")
    if cites and hasattr(cites, "cite_for"):
        for c in checks:
            c.setdefault("cite", cites.cite_for(c.get("code", "")))
        lc_only = getattr(cites, "LC_ONLY_CODES", {"X05_PRESENTATION_PERIOD"})
    else:
        lc_only = {"X05_PRESENTATION_PERIOD"}
    if not lc_effective:
        checks = [c for c in checks if c.get("code") not in lc_only and "To-Order" not in str(c.get("message", ""))]
        errors = [e for e in errors if "To-Order" not in str(e.get("message", ""))
                  and not any(c.get("code") in lc_only and c.get("message") == e.get("message")
                              for c in cross_res.get("checks", []))]

    seen: set = set()
    dchecks = []
    for c in checks:
        k = (c.get("rule"), c.get("status"), c.get("message"))
        if k not in seen:
            seen.add(k)
            dchecks.append(c)
    seen = set()
    derrors = []
    for e in errors:
        k = (e.get("rule", e.get("field")), e.get("type"), e.get("message"))
        if k not in seen:
            seen.add(k)
            derrors.append(e)
    checks, errors = dchecks, derrors

    review_flags = bool(queued) or any(
        (r or {}).get("_review_required") or (r or {}).get("_human_review") for r in extracted.values())
    overall, risk, summary = _finalize(checks, errors, review_flags)
    confidence = _weakest_confidence(extracted)  # FIX Bug4

    result: Dict[str, Any] = {
        "analysis_id": analysis_id, "overall": overall, "confidence": confidence,
        "ai_review": f"Analysis {overall}. {summary['passed']} passed, "
                     f"{summary['warnings']} warnings, {summary['failures']} failures.",
        "detected_language": "en", "documents_count": len(extracted),
        "extracted": extracted,
        "compliance": _compliance_subset(checks),  # FIX Bug3
        "profile": {"lc_mode": (lc_mode or "auto").lower(), "lc_effective": lc_effective,
                    "lc_detected": lc_detected, "collection_detected": coll_detected,
                    "payment_mode": payment, "transport_mode": transport,
                    "queued_slots": queued, "rejected_slots": rejected},
        "cross_match": {"overall_status": overall, "executive_summary": summary,
                        "checks": checks, "errors": errors},
        "risk_score": risk,
    }
    result["report_sha256"] = _seal({"extracted": extracted, "cross_match": result["cross_match"],
                                     "overall": overall, "risk_score": risk})
    _emit(logging.INFO, "commander", confidence, f"overall={overall}",
          f"Cross-match: {summary['passed']}/{summary['passed']+summary['warnings']+summary['failures']} PASS, "
          f"{summary['warnings']} WARNING")
    _emit(logging.INFO, "commander", confidence, f"risk={risk}",
          f"Final: {overall}, risk_score={risk}, time={time.monotonic()-t0:.1f}s")
    return result


def _self_test() -> None:
    """Offline unit tests: modes, LC gate, finalize math, seal, and the 4 fixes."""
    ex_sea = {"bill_of_lading": {"document_type": "BILL_OF_LADING",
                                 "fields": {"vessel_name": {"value": "MV X"}}}}
    ex_air = {"bill_of_lading": {"document_type": "AIR_WAYBILL",
                                 "fields": {"flight_number": {"value": "SV123"}}}}
    assert _detect_transport(ex_sea) == "SEA" and _detect_transport(ex_air) == "AIR"
    assert _detect_transport({}) == "UNKNOWN"
    ld, cd, le = _compute_lc("auto", "IRREVOCABLE LETTER OF CREDIT UCP 600", True)
    assert ld and le and not cd
    ld2, cd2, le2 = _compute_lc("auto", "IRREVOCABLE LETTER OF CREDIT UCP 600", False)
    assert ld2 and not le2, "3-doc shipment must NOT enable LC rules"
    ld3, cd3, le3 = _compute_lc("auto", "DOCUMENTS AGAINST PAYMENT D/P", True)
    assert cd3 and not le3
    assert _compute_lc("on", "", False)[2] is True and _compute_lc("off", "UCP 600", True)[2] is False
    assert _detect_payment("UCP 600 L/C No 123", {}, True, False) == "LC"
    assert _detect_payment("D/P", {}, False, True) == "COLLECTION"
    assert _detect_payment("", {}, False, False) == "OPEN_ACCOUNT"
    ok_checks = [{"rule": "a", "status": "PASS", "message": "m"}]
    o1, r1, s1 = _finalize(ok_checks, [], False)
    assert (o1, r1) == ("PASSED", 0)
    o2, r2, _ = _finalize(ok_checks, [{"type": "WARNING"}], False)
    assert (o2, r2) == ("REVIEW", 10)
    o3, r3, _ = _finalize(ok_checks, [{"type": "CRITICAL_FAIL"}] * 4, False)
    assert (o3, r3) == ("FAILED", 100), "risk must cap at 100"
    o4, _, _ = _finalize(ok_checks, [], True)
    assert o4 == "REVIEW", "review flags must block PASSED"
    h = _seal({"b": 1, "a": 2})
    assert h == _seal({"a": 2, "b": 1}) and len(h) == 64
    # FIX Bug1: scanned wrong-type (no detection key) must resolve to reject.
    p_scan = {"text": "", "is_scanned": True, "confidence": 0.85,
              "vision_fields": {"document_type": "BILL_OF_LADING", "_slot_mismatch": True}}
    d = _resolve_detection(p_scan, "", "INVOICE")
    assert d["action"] == "reject" and d["detected_type"] == "BILL_OF_LADING"
    p_scan2 = {"text": "", "vision_fields": {"document_type": "BILL_OF_LADING"}}
    assert _resolve_detection(p_scan2, "", "INVOICE")["action"] == "reject", "flag-less vision mismatch"
    p_ok = {"text": "", "vision_fields": {"document_type": "INVOICE"}}
    assert _resolve_detection(p_ok, "", "INVOICE")["action"] == "accept"
    o5, r5, _ = _finalize(ok_checks, [{"type": "CRITICAL_FAIL", "field": "invoice"}], True)
    assert (o5, r5) == ("FAILED", 30), "scanned wrong-type must be FAILED not REVIEW"
    # FIX Bug3: compliance subset.
    assert _compliance_subset([{"code": "UCP_07"}, {"code": "X01"}, {"code": "ISBP_14"}]) == \
        [{"code": "UCP_07"}, {"code": "ISBP_14"}]
    # FIX Bug4: empty slots must not drag confidence to 0.
    ex = {"a": {"fields": {"x": {}}, "confidence_avg": 0.97}, "b": {"fields": {}, "confidence_avg": 0.0}}
    assert _weakest_confidence(ex) == 0.97
    assert _weakest_confidence({"b": {"fields": {}}}) == 0.0
    print("combined_analysis_service self-test OK")


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    _self_test()