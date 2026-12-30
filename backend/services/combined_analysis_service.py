"""FalcTrust — combined_analysis_service.py (v9: NO-DROP, NO-FALSE-FAIL COMMANDER).
One job: orchestrate parse -> routing decision -> extract -> rules -> finalize.

v9 ROOT-CAUSE FIXES (the air-shipment report failures):
 F1 NO DOCUMENT IS EVER DROPPED FOR CLASSIFICATION: a slot mismatch is a ROUTING
    question, not a fatal error. Decision order per document:
      a) real input guard (size / page-count / password / empty) -> reject;
      b) the document's own TITLE matches the uploaded slot -> accept (body
         cross-references such as "Air Waybill No." / "Airport of Departure"
         printed on an invoice or packing list can never evict it);
      c) a standalone TITLE of another known type -> re-route to that type's
         slot (suffixed if occupied) and accept;
      d) no title, confident foreign type -> re-route to a unique slot;
      e) otherwise -> keep the user's slot, accept, and raise a transparent
         DOC_SLOT_REVIEW WARNING (never CRITICAL_FAIL).
 F2 HONEST MESSAGES: the parser's *success* decision_reason ("digital PDF
    deterministic sufficient; ZERO AWS; detector embedded") is NEVER used as a
    failure message. Guard rejections carry the real cap/password reason;
    routing decisions carry their own explanation.
 F3 RULES SEE REAL LABELS: the rules input retains each document in its actual
    slot, includes its detected type, and adds space-separated label keys
    ("airport of departure", "gross weight", ...). Air documents are never
    mirrored into the sea slot.
 F4 ONE FINDING, ONE ROW: summary/risk are computed from the full deduped error
    set, then display duplicates (same code+message already present in checks)
    are pruned so the report never prints the same finding twice.
 F5 TRANSPORT PRESENCE: DOCUMENTS_PRESENT no longer reports a missing Bill of
    Lading when an Air Waybill was supplied (and vice versa).

RETAINED: thread-safe Pass-1 (fresh copy_context per task, main-thread
aggregation), bounded semaphore + fork-safe pool, 60s monotonic budget, queue
release for every touched path in finally, LC-count rule, flat rules_input,
per-slot status profile, weakest-link confidence, SHA-256 seal, never-raise,
offline self-tests. Public signature and response keys unchanged (additive
profile keys only), so router / parser / extraction / rules need NO edits.
ROLLBACK: keep combined_analysis_service.py.bak; single-file swap restores v8.
"""
from __future__ import annotations

import contextvars
import gc
from decimal import Decimal, InvalidOperation
import hashlib
import json
import logging
import os
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutTimeout, as_completed
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

logger = logging.getLogger(__name__)

try:  # package-first, flat fallback (Render layout tolerant)
    from . import document_parser_v2 as parser
    from . import extraction_pipeline as xpipe
    from .doc_type_detector import (
        classify as _classify_type, detect as _detect_type, title_lock as _title_lock)
except Exception:  # pragma: no cover
    try:
        import document_parser_v2 as parser  # type: ignore
        import extraction_pipeline as xpipe  # type: ignore
        from doc_type_detector import (  # type: ignore
            classify as _classify_type, detect as _detect_type, title_lock as _title_lock)
    except Exception:
        parser = None  # type: ignore
        xpipe = None  # type: ignore
        _classify_type = None  # type: ignore
        _detect_type = None  # type: ignore
        _title_lock = None  # type: ignore

TOTAL_BUDGET = 60.0
_PASS1_WORKERS = int(os.getenv("COMMANDER_PASS1_WORKERS", "32"))
_PASS1_SEM = threading.BoundedSemaphore(2)
_ROUTE_MIN_CONF = 0.85

SLOT_EXPECTED: Dict[str, str] = {
    "invoice": "INVOICE",
    "packing_list": "PACKING_LIST",
    "bill_of_lading": "BILL_OF_LADING",
    "air_waybill": "AIR_WAYBILL",
    "letter_of_credit": "LETTER_OF_CREDIT",
    "customs_declaration": "CUSTOMS_DECLARATION",
    "certificate_of_origin": "CERTIFICATE_OF_ORIGIN",
    "insurance_certificate": "INSURANCE_CERTIFICATE",
}
_TYPE_SLOT: Dict[str, str] = {v: k for k, v in SLOT_EXPECTED.items()}
_TRANSPORT_SLOTS = ("bill_of_lading", "air_waybill")
_TRANSPORT_NAMES = {"bill of lading", "b/l", "air waybill", "awb"}

# Standard document titles (whole-line, punctuation-stripped). No client values.
_TITLE_PHRASES: Dict[str, str] = {
    "COMMERCIAL INVOICE": "INVOICE", "TAX INVOICE": "INVOICE",
    "PROFORMA INVOICE": "INVOICE", "INVOICE": "INVOICE",
    "PACKING LIST": "PACKING_LIST", "PACKING LIST AND WEIGHT CERTIFICATE": "PACKING_LIST",
    "WEIGHT CERTIFICATE": "PACKING_LIST", "PACKING SPECIFICATION": "PACKING_LIST",
    "BILL OF LADING": "BILL_OF_LADING", "OCEAN BILL OF LADING": "BILL_OF_LADING",
    "SEA WAYBILL": "BILL_OF_LADING", "MULTIMODAL BILL OF LADING": "BILL_OF_LADING",
    "AIR WAYBILL": "AIR_WAYBILL", "AIRWAY BILL": "AIR_WAYBILL",
    "HOUSE AIR WAYBILL": "AIR_WAYBILL", "MASTER AIR WAYBILL": "AIR_WAYBILL",
    "LETTER OF_CREDIT": "LETTER_OF_CREDIT", "LETTER OF CREDIT": "LETTER_OF_CREDIT",
    "DOCUMENTARY CREDIT": "LETTER_OF_CREDIT", "SWIFT MT700": "LETTER_OF_CREDIT",
    "MT700": "LETTER_OF_CREDIT",
    "INSURANCE POLICY / CERTIFICATE": "INSURANCE_CERTIFICATE",
    "MARINE CARGO INSURANCE CERTIFICATE": "INSURANCE_CERTIFICATE",
    "MARINE CARGO INSURANCE POLICY": "INSURANCE_CERTIFICATE",
    "MARINE INSURANCE CERTIFICATE": "INSURANCE_CERTIFICATE",
    "CARGO INSURANCE CERTIFICATE": "INSURANCE_CERTIFICATE",
    "INSURANCE CERTIFICATE": "INSURANCE_CERTIFICATE",
    "MARINE INSURANCE POLICY": "INSURANCE_CERTIFICATE",
    "CARGO INSURANCE POLICY": "INSURANCE_CERTIFICATE",
    "INSURANCE POLICY": "INSURANCE_CERTIFICATE",
}
# Real input guards (never re-routable).
_GUARD_RE = re.compile(
    r"(?i)(hard cap|outside \(0|page count|password[- ]protected|is empty|"
    r"cannot stat|no text|produced no text|exceeds)")
_LC_DETECT = re.compile(
    r"(UCP\s*600|subject\s+to\s+ucp|letter\s+of\s+credit|L/C\s*(No|Number)|MT\s*700)", re.I)
_COLL_DETECT = re.compile(
    r"(URC\s*522|COLLECTION\s+INSTRUCTION|DOCUMENTS\s+AGAINST\s+(PAYMENT|ACCEPTANCE)|\bD/P\b|\bD/A\b)", re.I)

_EXEC: Optional[ThreadPoolExecutor] = None
_EXEC_PID: int = -1
_EXEC_LOCK = threading.Lock()


def _emit(level: int, source: str, conf: float, reason: str, msg: str) -> None:
    """Mandatory audit log: source, confidence, decision_reason."""
    logger.log(level, "[commander] source=%s confidence=%.2f decision_reason=%s | %s",
               source, conf, reason, msg)


def release_queue(path: str) -> None:
    """Free the parser's bounded admission slot; never raises."""
    try:
        if parser is not None and hasattr(parser, "release_queue"):
            parser.release_queue(path)
    except Exception as e:
        _emit(logging.WARNING, "queue", 0.0, f"release failed: {e}", _base_name(path))


def _base_name(path: str) -> str:
    try:
        return os.path.basename(str(path or ""))
    except Exception:
        return ""


def _title_type(raw: str) -> str:
    """Return only an explicit page-one title, never a body reference."""
    try:
        if _title_lock is not None:
            return str(_title_lock(str(raw or ""), "") or "")
        return ""
    except Exception:
        return ""


def _real_input_guard(parsed: Dict[str, Any]) -> str:
    """Return the genuine guard reason, or '' when hard_reject was merely a
    classification verdict (F2: success text must never become a failure)."""
    reason = str(parsed.get("decision_reason") or "")
    if parsed.get("hard_reject") and _GUARD_RE.search(reason):
        return reason
    if not str(parsed.get("text") or "").strip() and not parsed.get("vision_fields"):
        return reason or "no text extracted from file"
    return ""


def _spaced_labels(fields: Dict[str, Any]) -> Dict[str, Any]:
    """F3: add human-readable label keys alongside canonical underscore keys."""
    out: Dict[str, Any] = dict(fields)
    for key, entry in list(fields.items()):
        if isinstance(entry, dict) and entry.get("value") not in (None, "", []):
            label = key.replace("_", " ")
            if label != key and label not in out:
                out[label] = entry
    return out


def _rules_input(extracted: Dict[str, Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    """Flat per-slot field map for cross_matcher / rules_catalog."""
    out: Dict[str, Dict[str, Any]] = {}
    for slot, res in (extracted or {}).items():
        document = res or {}
        fields = _spaced_labels(dict(document.get("fields") or {}))
        doc_type = str(document.get("document_type") or
                       document.get("_document_type") or "").upper()
        if doc_type:
            fields["document_type"] = doc_type
        out[slot] = fields
    return out


def _field_value(document: Dict[str, Any], field: str) -> str:
    entry = document.get(field) or document.get(field.replace("_", " "))
    if isinstance(entry, dict):
        entry = entry.get("value")
    return str(entry).strip() if entry not in (None, "", []) else ""


def _decimal_value(value: str) -> Optional[Decimal]:
    cleaned = re.sub(r"[^0-9.,+-]", "", value or "").replace(",", "")
    try:
        return Decimal(cleaned) if cleaned else None
    except InvalidOperation:
        return None


def _supplemental_trade_checks(data: Dict[str, Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    checks: List[Dict[str, Any]] = []
    errors: List[Dict[str, Any]] = []

    def fail(code: str, message: str) -> None:
        check = _guard_check(code, "CRITICAL_FAIL", message)
        checks.append(check)
        errors.append({"type": "CRITICAL_FAIL", "field": code, "code": code,
                       "message": message})

    invoice = data.get("invoice", {})
    customs = data.get("customs_declaration", {})
    origin_certificate = data.get("certificate_of_origin", {})
    insurance = data.get("insurance_certificate", {})

    comparisons = (
        ("hs_code", "Declared HS code differs from the commercial invoice.", "RKC_HS_CODE"),
        ("country_of_origin", "Declared country of origin differs from the commercial invoice.",
         "RKC_COUNTRY_OF_ORIGIN"),
        ("gross_weight", "Declared gross weight differs from the commercial documents.",
         "RKC_GROSS_WEIGHT"),
        ("net_weight", "Declared net weight differs from the commercial documents.",
         "RKC_NET_WEIGHT"),
        ("number_of_packages", "Declared package count differs from the commercial documents.",
         "RKC_PACKAGE_COUNT"),
    )
    for field, message, code in comparisons:
        declared, commercial = _field_value(customs, field), _field_value(invoice, field)
        if not commercial:
            commercial = _field_value(data.get("packing_list", {}), field)
        if not declared or not commercial:
            continue
        if field in ("hs_code", "country_of_origin"):
            same = re.sub(r"[^A-Z0-9]", "", declared.upper()) == \
                re.sub(r"[^A-Z0-9]", "", commercial.upper())
        else:
            left, right = _decimal_value(declared), _decimal_value(commercial)
            same = left is not None and right is not None and left == right
        if not same:
            fail(code, message)

    customs_value = _field_value(customs, "customs_value")
    invoice_value = _field_value(invoice, "total_amount")
    left, right = _decimal_value(customs_value), _decimal_value(invoice_value)
    customs_currency = _field_value(customs, "currency").upper()
    invoice_currency = _field_value(invoice, "currency").upper()
    if left is not None and right is not None and customs_currency and \
            customs_currency == invoice_currency and left != right:
        fail("RKC_CUSTOMS_VALUE", "Declared customs value differs from the commercial invoice value.")

    certified_origin = _field_value(origin_certificate, "country_of_origin")
    invoice_origin = _field_value(invoice, "country_of_origin") or \
        _field_value(customs, "country_of_origin")
    if certified_origin and invoice_origin and \
            re.sub(r"[^A-Z0-9]", "", certified_origin.upper()) != \
            re.sub(r"[^A-Z0-9]", "", invoice_origin.upper()):
        fail("RKC_CERTIFICATE_ORIGIN",
             "Certificate of origin differs from the commercial invoice country of origin.")

    terms = _field_value(invoice, "incoterms").upper()
    if re.search(r"\b(?:CIF|CIP)\b", terms):
        insured = _field_value(insurance, "coverage_amount") or \
            _field_value(insurance, "insurance_amount") or \
            _field_value(invoice, "insurance_amount")
        total = _field_value(invoice, "total_amount")
        insured_value, total_value = _decimal_value(insured), _decimal_value(total)
        insured_currency = _field_value(insurance, "currency").upper()
        invoice_currency = _field_value(invoice, "currency").upper()
        if insured_value is not None and total_value is not None and \
                insured_currency and invoice_currency and insured_currency == invoice_currency and \
                insured_value < total_value * Decimal("1.10"):
            fail("INSURANCE_110_CIF_CIP",
                 "Insurance coverage is below 110% of the commercial invoice value for CIF/CIP.")

    return checks, errors


def _suppress_duplicate_rkc_warnings(checks, errors):
    primary_by_warning = {
        "RULE_RKC_01": "DECLARANT_ACCURACY",
        "RULE_RKC_06": "WHOLLY_OBTAINED_ORIGIN",
    }
    primary_codes = {
        str(item.get("code") or item.get("rule_id") or "").upper()
        for item in checks if isinstance(item, dict)
    }
    suppressed = {
        warning for warning, primary in primary_by_warning.items()
        if primary in primary_codes
    }
    if not suppressed:
        return checks, errors
    checks = [
        item for item in checks
        if not (
            isinstance(item, dict)
            and str(item.get("code") or item.get("rule_id") or "").upper() in suppressed
            and str(item.get("status") or item.get("type") or "").upper() == "WARNING"
        )
    ]
    errors = [
        item for item in errors
        if not (
            isinstance(item, dict)
            and str(item.get("code") or item.get("rule_id") or "").upper() in suppressed
            and str(item.get("type") or item.get("status") or "").upper() == "WARNING"
        )
    ]
    return checks, errors


def _get_exec() -> ThreadPoolExecutor:
    global _EXEC, _EXEC_PID
    pid = os.getpid()
    if _EXEC is not None and _EXEC_PID == pid:
        return _EXEC
    with _EXEC_LOCK:
        if _EXEC is None or _EXEC_PID != pid:
            _EXEC = ThreadPoolExecutor(max_workers=_PASS1_WORKERS,
                                       thread_name_prefix=f"ft-cmd-{pid}")
            _EXEC_PID = pid
        return _EXEC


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


def _profile_stub(lc_mode: str = "auto", rejected: Optional[List[str]] = None,
                  queued: Optional[List[str]] = None) -> Dict[str, Any]:
    return {"lc_mode": (lc_mode or "auto").lower(), "lc_effective": False,
            "lc_detected": False, "collection_detected": False,
            "payment_mode": "UNKNOWN", "transport_mode": "UNKNOWN",
            "queued_slots": list(queued or []), "queued_paths": {},
            "rejected_slots": list(rejected or []), "rerouted_slots": [],
            "review_slots": [], "textract_called": [], "textract_called_rejected": [],
            "preserved_files": [], "purged_files": [], "failed_slots": [],
            "errored_slots": [], "parse_error_reasons": {}}


def _empty_response(analysis_id: str, reason: str, status: str = "FAILED",
                    lc_mode: str = "auto", rejected: Optional[List[str]] = None,
                    queued: Optional[List[str]] = None) -> Dict[str, Any]:
    _emit(logging.ERROR, "commander", 0.0, reason, f"analysis={analysis_id} status={status}")
    return {"analysis_id": analysis_id, "overall": status, "confidence": 0.0,
            "ai_review": f"Analysis failed: {reason}", "detected_language": "en",
            "documents_count": 0, "extracted": {}, "compliance": [],
            "profile": _profile_stub(lc_mode, rejected, queued),
            "cross_match": {"overall_status": status,
                            "executive_summary": {"passed": 0, "warnings": 0,
                                                  "failures": 1, "skipped": 0},
                            "checks": [], "errors": [{"type": "CRITICAL_FAIL",
                                                      "field": "System", "message": reason}]},
            "risk_score": 100, "reason": reason, "report_sha256": ""}


def _seal(obj: Any) -> str:
    canon = json.dumps(obj, sort_keys=True, default=str, ensure_ascii=False)
    return hashlib.sha256(canon.encode("utf-8")).hexdigest()


def _resolve_detection(parsed: Dict[str, Any], raw: str, expected: str) -> Dict[str, Any]:
    """Single slot truth: embedded detection -> regex detector -> vision type."""
    det = dict(parsed.get("detection") or {})
    if not det and raw.strip():
        fn = _detect_type or _classify_type
        if fn is not None:
            try:
                det = dict(fn(raw, expected) if fn is _detect_type else fn(raw)) or {}
            except Exception as e:
                _emit(logging.WARNING, "detector", 0.0, f"detector failed: {e}", expected)
    vf = parsed.get("vision_fields") or {}
    if not det and vf:
        det = {"detected_type": str(vf.get("document_type") or "UNKNOWN").upper(),
               "detection_confidence": 0.85}
    if det:
        det.setdefault("detected_type", "UNKNOWN")
        det["detected_type"] = str(det["detected_type"]).upper()
        det["expected"] = expected
        det.setdefault("detection_confidence", 0.85)
        parsed["detection"] = det
    return det


def _accept_as(parsed: Dict[str, Any], doc_type: str, confidence: float, reason: str) -> None:
    """Commander owns the routing verdict: align detection with the chosen slot
    so the extraction pipeline cannot re-reject the same document."""
    parsed["detection"] = {"detected_type": doc_type, "expected": doc_type,
                           "slot_mismatch": False, "action": "accept",
                           "detection_confidence": round(float(confidence), 2),
                           "decision_reason": reason, "signals": []}
    vf = parsed.get("vision_fields")
    if isinstance(vf, dict):
        vf["_slot_mismatch"] = False
        vf["document_type"] = doc_type
    parsed["hard_reject"] = False


def _slot_verdict(parsed: Dict[str, Any], det: Dict[str, Any]) -> Tuple[str, str]:
    """Guards and queue only; classification is handled by the router (F1)."""
    guard = _real_input_guard(parsed)
    if guard:
        return "reject", guard
    if parsed.get("queue_for_batch") or parsed.get("queue_overflow"):
        return "queue", str(parsed.get("decision_reason") or "queued for batch review")
    return "accept", "slot accepted"


def _should_purge(purge_temp: bool, verdict: str, queued: bool, overflow: bool) -> bool:
    return bool(purge_temp and verdict == "accept" and not queued and not overflow)


def _compliance_subset(checks: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    return [c for c in checks
            if str(c.get("code", "")).startswith(("UCP_", "ISBP_", "LC_"))]


def _weakest_confidence(extracted: Dict[str, Dict[str, Any]]) -> float:
    vals = [float((r or {}).get("confidence_avg", 0.0) or 0.0) for r in extracted.values()]
    return round(min(vals), 2) if vals else 0.0


def _detect_transport(extracted: Dict[str, Dict[str, Any]]) -> str:
    """Choose mode from the uploaded transport document type, not body wording."""
    slot_types = {
        "BILL_OF_LADING" if slot == "bill_of_lading" else
        "AIR_WAYBILL" if slot == "air_waybill" else ""
        for slot in extracted
    }
    if "bill_of_lading" in extracted:
        slot_types.add("BILL_OF_LADING")
    if "air_waybill" in extracted:
        slot_types.add("AIR_WAYBILL")
    for res in extracted.values():
        doc_type = str((res or {}).get("document_type") or
                       (res or {}).get("_document_type") or "").upper()
        if doc_type in ("BILL_OF_LADING", "AIR_WAYBILL"):
            slot_types.add(doc_type)
    has_sea = "BILL_OF_LADING" in slot_types
    has_air = "AIR_WAYBILL" in slot_types
    if has_sea and has_air:
        return "MULTIMODAL"
    if has_sea:
        return "SEA"
    if has_air:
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


def _compute_lc(lc_mode: str, all_text: str, lc_doc_present: bool) -> Tuple[bool, bool, bool]:
    lc_detected = bool(_LC_DETECT.search(all_text))
    coll_detected = bool(_COLL_DETECT.search(all_text))
    mode = (lc_mode or "auto").lower()
    if mode == "on":
        return lc_detected, coll_detected, True
    if mode == "off":
        return lc_detected, coll_detected, False
    return lc_detected, coll_detected, bool(lc_detected and lc_doc_present and not coll_detected)


def _guard_check(code: str, status: str, message: str) -> Dict[str, Any]:
    titles = {"DOC_SLOT_GUARD": "Document Slot / Type Validation",
              "DOC_SLOT_REVIEW": "Document Classification Review"}
    title = titles.get(code, "Document Input Validation")
    return {"rule": title, "rule_id": code, "field": title, "name": title, "code": code,
            "status": status, "message": message, "confidence": 1.0}


def _finalize(checks: List[Dict[str, Any]], errors: List[Dict[str, Any]],
              review_flags: bool) -> Tuple[str, int, Dict[str, int]]:
    failures = len([e for e in errors if e.get("type") == "CRITICAL_FAIL"])
    warnings = len([e for e in errors if e.get("type") in ("WARNING", "INFO")])
    passed = sum(1 for c in checks if c.get("status") == "PASS")
    skipped = sum(1 for c in checks if c.get("status") == "SKIP")
    overall = "FAILED" if failures > 0 else ("REVIEW" if (warnings > 0 or review_flags) else "PASSED")
    return overall, min(100, failures * 30 + warnings * 10), \
        {"passed": passed, "warnings": warnings, "failures": failures, "skipped": skipped}


def _fix_transport_presence(entries: List[Dict[str, Any]], has_transport: bool,
                            is_check: bool) -> List[Dict[str, Any]]:
    """F5: a supplied transport document satisfies transport presence."""
    if not has_transport:
        return entries
    out: List[Dict[str, Any]] = []
    for entry in entries:
        code = entry.get("code", entry.get("rule_id"))
        message = str(entry.get("message") or "")
        if code != "DOCUMENTS_PRESENT" or not message.startswith("Not uploaded:"):
            out.append(entry)
            continue
        names = [n.strip().rstrip(".") for n in message.split(":", 1)[1].split(",")]
        remaining = [n for n in names if n.casefold() not in _TRANSPORT_NAMES]
        updated = dict(entry)
        if remaining:
            updated["message"] = "Not uploaded: " + ", ".join(remaining) + "."
            out.append(updated)
        elif is_check:
            updated["status"] = "PASS"
            updated["message"] = "Invoice, packing list and transport document supplied."
            out.append(updated)
    return out


def _worker_parse(path: str, expected: str) -> Dict[str, Any]:
    """Worker thread: parse only, never mutate shared state."""
    try:
        with _PASS1_SEM:
            return parser.extract_text_any(path, expected_doc_type=expected)
    except Exception as e:
        return {"_worker_error": str(e)}
    finally:
        gc.collect()


def analyze_documents(invoice_path: Optional[str] = None,
                      packing_list_path: Optional[str] = None,
                      bill_of_lading_path: Optional[str] = None,
                      letter_of_credit_path: Optional[str] = None,
                      destination_country: str = "US",
                      disabled_rules: Optional[List[str]] = None,
                      lc_mode: str = "auto",
                      purge_temp: bool = True,
                      air_waybill_path: Optional[str] = None,
                      additional_documents: Optional[List[Dict[str, str]]] = None) -> Dict[str, Any]:
    """Commander: parallel parse -> routing -> extract -> rules -> finalize.
    Never raises; never drops a document for classification; never reports a
    parser success message as a failure."""
    t0 = time.monotonic()
    deadline = t0 + TOTAL_BUDGET
    analysis_id = f"anl-{int(time.time() * 1000)}"
    mode = (lc_mode or "auto").lower()
    paths = {"invoice": invoice_path, "packing_list": packing_list_path,
             "bill_of_lading": bill_of_lading_path, "air_waybill": air_waybill_path,
             "letter_of_credit": letter_of_credit_path}
    paths = {k: v for k, v in paths.items() if v}
    route_tags = {"invoice": "invoice", "packing_list": "packing_list",
                  "bl": "bill_of_lading", "bill_of_lading": "bill_of_lading",
                  "awb": "air_waybill", "air_waybill": "air_waybill",
                  "lc": "letter_of_credit", "letter_of_credit": "letter_of_credit",
                  "customs_declaration": "customs_declaration",
                  "certificate_of_origin": "certificate_of_origin",
                  "insurance_certificate": "insurance_certificate",
                  "insurance": "insurance_certificate"}
    specs: List[Tuple[str, str, str, bool]] = [
        (slot, path, SLOT_EXPECTED[slot], False) for slot, path in paths.items()]
    used: Set[str] = set(paths)
    for index, document in enumerate(additional_documents or []):
        path = str((document or {}).get("path") or "")
        if not path:
            continue
        tag = str((document or {}).get("tag") or "auto").strip().lower()
        routed = route_tags.get(tag)
        base = routed or str((document or {}).get("document_id") or f"auto_{index + 1}")
        expected = SLOT_EXPECTED[routed] if routed else ""
        key, suffix = base, 2
        while key in used:
            key = f"{base}_{suffix}"
            suffix += 1
        used.add(key)
        specs.append((key, path, expected, routed is None))
    reserved_records = {record for record, _, _, _ in specs}
    _emit(logging.INFO, "commander", 1.0, "analysis started",
          f"Started: {len(specs)} documents, destination={destination_country}, lc_mode={mode}")
    if not specs:
        return _empty_response(analysis_id, "No documents provided", lc_mode=mode)
    if parser is None or xpipe is None:
        return _empty_response(analysis_id, "Parser or Extraction pipeline missing", lc_mode=mode)

    touched: List[str] = []
    purge_candidates: Dict[str, str] = {}
    parsed_map: Dict[str, Dict[str, Any]] = {}
    text_by_slot: Dict[str, str] = {}
    expected_by_record: Dict[str, str] = {}
    checks: List[Dict[str, Any]] = []
    errors: List[Dict[str, Any]] = []
    queued: List[str] = []
    queued_full: Dict[str, str] = {}
    rejected: List[str] = []
    rerouted: List[str] = []
    review_slots: List[str] = []
    tex_ok: List[str] = []
    tex_rejected: List[str] = []
    purged_full: List[str] = []
    slot_status: Dict[str, str] = {}
    parse_error_reasons: Dict[str, str] = {}
    claimed: Set[str] = set()

    def _free_key(base: str, current_record: str = "") -> str:
        key, suffix = base, 2
        while (key in claimed or key in parsed_map
               or (key in reserved_records and key != current_record)):
            key = f"{base}_{suffix}"
            suffix += 1
        return key

    try:
        try:
            if hasattr(parser, "set_shipment_deadline"):
                parser.set_shipment_deadline(deadline)
        except Exception:
            pass

        def _handle(record: str, abs_path: str, parsed: Optional[Dict[str, Any]],
                    expected: str, auto_detect: bool = False, err: str = "") -> None:
            """Main thread only: routing decision, then aggregation."""
            if err or not isinstance(parsed, dict) or parsed.get("_worker_error"):
                msg = f"[{record}] parse error: {err or (parsed or {}).get('_worker_error', 'no result')}"
                errors.append({"type": "CRITICAL_FAIL", "field": record, "message": msg})
                checks.append(_guard_check("DOC_INPUT_GUARD", "CRITICAL_FAIL", msg))
                slot_status[record] = "parse_error_slot"
                parse_error_reasons[record] = msg
                return
            if "extraction_confidence" not in parsed:
                parsed["extraction_confidence"] = parsed.get("confidence", 0.0)
            raw = str(parsed.get("text") or "")
            det = _resolve_detection(parsed, raw, expected)
            verdict, reason = _slot_verdict(parsed, det)
            called = bool(parsed.get("textract_called"))
            if verdict == "reject":
                rejected.append(record)
                if called:
                    tex_rejected.append(record)
                msg = f"Document '{_base_name(abs_path)}' rejected: {reason}"
                checks.append(_guard_check("DOC_INPUT_GUARD", "CRITICAL_FAIL", msg))
                errors.append({"type": "CRITICAL_FAIL", "field": record, "message": msg})
                _emit(logging.ERROR, "input-guard", 0.0, reason, abs_path)
                slot_status[record] = "rejected_slot"
                return

            detected = str(det.get("detected_type") or "UNKNOWN").upper()
            dconf = float(det.get("detection_confidence", 0.0) or 0.0)
            title = _title_type(raw)
            slot, final_type, note = record, expected, ""
            if auto_detect or not expected:
                final_type = title or (detected if detected != "UNKNOWN" else "")
                if final_type:
                    slot = _free_key(_TYPE_SLOT.get(final_type, record), record)
                    note = f"auto-classified as {final_type}"
                else:
                    final_type = expected or "UNKNOWN"
                    note = "type unresolved; retained for review"
            elif title and title == expected:
                final_type = expected
                note = "document title confirms uploaded slot"
            elif title and title != expected:
                target = _TYPE_SLOT.get(title, record)
                slot = _free_key(target, record)
                final_type = title
                note = f"title shows {title}; re-routed to {slot}"
            elif detected not in ("UNKNOWN", expected) and dconf >= _ROUTE_MIN_CONF:
                target = _TYPE_SLOT.get(detected, record)
                if target != record:
                    slot = _free_key(target, record)
                    final_type = detected
                    note = f"content indicates {detected}; re-routed to {slot}"
                else:
                    final_type = expected
                    note = (f"content also matches {detected}; retained in {record} "
                            f"(cross-references are not a mismatch)")
            else:
                final_type = expected or (detected if detected != "UNKNOWN" else "UNKNOWN")

            if final_type and final_type != "UNKNOWN":
                _accept_as(parsed, final_type, max(dconf, 0.60), note or "slot accepted")
            if slot != record:
                rerouted.append(slot)
            if "review" in note:
                review_slots.append(slot)
                msg = f"Document '{_base_name(abs_path)}': {note}."
                checks.append(_guard_check("DOC_SLOT_REVIEW", "WARNING", msg))
                errors.append({"type": "WARNING", "field": slot, "message": msg})
            claimed.add(slot)
            expected_by_record[slot] = final_type
            parsed_map[slot] = parsed
            text_by_slot[slot] = f"\n\n===== {slot.upper()} =====\n{raw}"
            if called:
                tex_ok.append(slot)
            if verdict == "queue":
                queued.append(slot)
                queued_full[slot] = abs_path
                msg = f"slot {slot}: {reason}"
                checks.append(_guard_check("DOC_INPUT_GUARD", "WARNING", msg))
                errors.append({"type": "WARNING", "field": slot, "message": msg})
                slot_status[slot] = "queued_slot"
            else:
                slot_status[slot] = "parsed_ok"
            if _should_purge(purge_temp, verdict, verdict == "queue",
                             bool(parsed.get("queue_overflow"))):
                purge_candidates[slot] = abs_path
            _emit(logging.INFO, "router", float(parsed.get("extraction_confidence", 0.0) or 0.0),
                  note or "slot accepted",
                  f"{record}->{slot}: {len(raw)} chars, scanned={parsed.get('is_scanned')}, "
                  f"detected={detected}, title={title or 'none'}")

        futures: Dict[Any, Tuple[str, str, str, bool]] = {}
        exec_ = _get_exec()
        for record, path, expected, auto_detect in specs:
            abs_path = str(Path(path).resolve())
            if not os.path.exists(abs_path):
                msg = f"missing file for slot {record}"
                errors.append({"type": "CRITICAL_FAIL", "field": record, "message": msg})
                checks.append(_guard_check("DOC_INPUT_GUARD", "CRITICAL_FAIL", msg))
                slot_status[record] = "parse_error_slot"
                parse_error_reasons[record] = msg
                continue
            touched.append(abs_path)
            if time.monotonic() >= deadline - 1.0:
                msg = f"[{record}] skipped: shipment budget before parse"
                errors.append({"type": "WARNING", "field": record, "message": msg})
                checks.append(_guard_check("DOC_INPUT_GUARD", "WARNING", msg))
                slot_status[record] = "budget_skipped"
                continue
            ctx = contextvars.copy_context()
            fut = exec_.submit(ctx.run, _worker_parse, abs_path, expected)
            futures[fut] = (record, abs_path, expected, auto_detect)
        done: Set[Any] = set()
        try:
            for fut in as_completed(futures, timeout=max(0.2, deadline - time.monotonic())):
                done.add(fut)
                record, abs_path, expected, auto_detect = futures[fut]
                try:
                    _handle(record, abs_path, fut.result(timeout = 30), expected, auto_detect)
                except Exception as e:
                    _handle(record, abs_path, None, expected, auto_detect, str(e))
        except FutTimeout:
            pass
        for fut, (record, abs_path, expected, auto_detect) in futures.items():
            if fut in done:
                continue
            if fut.cancel():
                msg = f"[{record}] parse timeout; file preserved for retry"
                errors.append({"type": "WARNING", "field": record, "message": msg})
                checks.append(_guard_check("DOC_INPUT_GUARD", "WARNING", msg))
                slot_status[record] = "parse_error_slot"
                parse_error_reasons[record] = msg
                continue
            try:
                _handle(record, abs_path, fut.result(timeout=max(0.2, deadline - time.monotonic())),
                        expected, auto_detect)
            except Exception as e:
                _handle(record, abs_path, None, expected, auto_detect, str(e))
        if not parsed_map:
            return _empty_response(analysis_id, "No documents parsed. Check files.",
                                   lc_mode=mode, rejected=rejected, queued=queued)

        pre_text = "".join(text_by_slot.values())
        present_types = [(p.get("detection") or {}).get("detected_type", "UNKNOWN")
                         for p in parsed_map.values()]
        lc_doc_present = ("LETTER_OF_CREDIT" in present_types
                          or any(v == "LETTER_OF_CREDIT" for v in expected_by_record.values()))
        lc_detected, coll_detected, lc_effective = _compute_lc(mode, pre_text, lc_doc_present)

        extracted: Dict[str, Dict[str, Any]] = {}
        for slot, parsed in parsed_map.items():
            if time.monotonic() >= deadline:
                msg = f"[{slot}] skipped: time budget"
                errors.append({"type": "WARNING", "field": slot, "message": msg})
                checks.append(_guard_check("DOC_INPUT_GUARD", "WARNING", msg))
                slot_status[slot] = "budget_skipped"
                continue
            st = time.monotonic()
            expected = expected_by_record.get(slot, "")
            try:
                res = xpipe.extract_document(
                    path="", mime_type=parsed.get("mime_type", ""),
                    local_text=parsed.get("text", "") or "",
                    is_scanned=bool(parsed.get("is_scanned")),
                    expected_doc_type=expected, slot=slot, parsed=parsed,
                    lc_active=lc_effective, present_types=present_types)
                mism = (res or {}).get("_slot_mismatch") or {}
                if mism.get("value") is True:
                    # F1: pipeline disagreement is a review item, never a drop.
                    _accept_as(parsed, expected or "UNKNOWN", 0.60,
                               "commander retained slot after pipeline disagreement")
                    res = xpipe.extract_document(
                        path="", mime_type=parsed.get("mime_type", ""),
                        local_text=parsed.get("text", "") or "",
                        is_scanned=bool(parsed.get("is_scanned")),
                        expected_doc_type=expected, slot=slot, parsed=parsed,
                        lc_active=lc_effective, present_types=present_types)
                    msg = (f"Document in slot '{slot}' needed a second classification pass; "
                           f"retained for review.")
                    checks.append(_guard_check("DOC_SLOT_REVIEW", "WARNING", msg))
                    errors.append({"type": "WARNING", "field": slot, "message": msg})
                    review_slots.append(slot)
                extracted[slot] = res
                _emit(logging.INFO, "extractor", res.get("confidence_avg", 0.0),
                      f"review={res.get('_review_required')}",
                      f"{slot}: {len(res.get('fields', {}))} fields, "
                      f"confidence={res.get('confidence_avg', 0.0):.2f}, "
                      f"time={time.monotonic() - st:.1f}s")
            except Exception as e:
                logger.exception("[commander] pass2 slot error")
                errors.append({"type": "CRITICAL_FAIL", "field": slot,
                               "message": f"[{slot}] extraction error: {e}"})
                slot_status[slot] = "pipeline_rejected_slot"
                parse_error_reasons[slot] = str(e)
        if not extracted:
            return _empty_response(analysis_id, "No documents extracted.",
                                   lc_mode=mode, rejected=rejected, queued=queued)

        all_text = "".join(text_by_slot.get(s, "") for s in extracted)
        transport = _detect_transport(extracted)
        payment = _detect_payment(all_text, extracted, lc_effective, coll_detected)
        has_transport = any(s in extracted for s in _TRANSPORT_SLOTS) or transport != "UNKNOWN"
        _emit(logging.INFO, "modes", 0.95, f"lc_detected={lc_detected}, coll={coll_detected}",
              f"Mode: {transport} + {payment}" + (" (UCP 600)" if payment == "LC" else ""))
        rules_input = _rules_input(extracted)
        _emit(logging.INFO, "rules-input", 1.0,
              "slot-aligned document types + readable labels",
              f"slots={len(rules_input)} fields={sum(len(v) for v in rules_input.values())}")

        cross_res: Dict[str, Any] = {"status": "PASS", "risk_score": 0,
                                     "executive_summary": {"passed": 0, "warnings": 0, "failures": 0},
                                     "checks": [], "errors": []}
        if deadline - time.monotonic() >= 2.0:
            cm = _safe_import("cross_matcher")
            if cm and hasattr(cm, "run_cross_match"):
                try:
                    cr = cm.run_cross_match(rules_input, all_text, destination_country, disabled_rules)
                    if isinstance(cr, dict):
                        cross_res = cr
                except Exception as e:
                    logger.error("Cross-match error: %s", e)
                    errors.append({"type": "WARNING", "field": "cross_matcher",
                                   "message": f"cross-match error: {e}"})
            rc = _safe_import("rules_catalog")
            if rc and hasattr(rc, "run_catalog_checks"):
                try:
                    cat = rc.run_catalog_checks(rules_input, all_text, lc_effective, disabled_rules)
                    cross_res.setdefault("checks", []).extend(cat.get("checks", []))
                    cross_res.setdefault("errors", []).extend(cat.get("errors", []))
                except Exception as e:
                    logger.error("Catalog checks error: %s", e)
                    errors.append({"type": "WARNING", "field": "rules_catalog",
                                   "message": f"catalog error: {e}"})
        else:
            msg = "time budget exhausted before rules engines; partial analysis"
            checks.append(_guard_check("DOC_INPUT_GUARD", "WARNING", msg))
            errors.append({"type": "WARNING", "field": "budget", "message": msg})

        cross_res["checks"] = _fix_transport_presence(cross_res.get("checks", []), has_transport, True)
        cross_res["errors"] = _fix_transport_presence(cross_res.get("errors", []), has_transport, False)
        checks.extend(cross_res.get("checks", []))
        errors.extend(cross_res.get("errors", []))
        supplemental_checks, supplemental_errors = _supplemental_trade_checks(rules_input)
        checks.extend(supplemental_checks)
        errors.extend(supplemental_errors)
        checks, errors = _suppress_duplicate_rkc_warnings(checks, errors)

        cites = _safe_import("rule_citations")
        if cites and hasattr(cites, "cite_for"):
            for c in checks:
                c.setdefault("cite", cites.cite_for(c.get("code", "")))
            lc_only = getattr(cites, "LC_ONLY_CODES", {"X05_PRESENTATION_PERIOD"})
        else:
            lc_only = {"X05_PRESENTATION_PERIOD"}
        if not lc_effective:
            checks = [c for c in checks if c.get("code") not in lc_only
                      and "To-Order" not in str(c.get("message", ""))]
            errors = [e for e in errors if "To-Order" not in str(e.get("message", ""))]

        seen_c: Set[Tuple[Any, Any, Any]] = set()
        dchecks: List[Dict[str, Any]] = []
        for c in checks:
            key = (c.get("code") or c.get("rule"), c.get("status"), c.get("message"))
            if key not in seen_c:
                seen_c.add(key)
                dchecks.append(c)
        seen_e: Set[Tuple[Any, Any, Any]] = set()
        derrors: List[Dict[str, Any]] = []
        for e in errors:
            key = (e.get("code") or e.get("rule") or e.get("field"), e.get("type"), e.get("message"))
            if key not in seen_e:
                seen_e.add(key)
                derrors.append(e)
        checks, errors = dchecks, derrors

        for slot, abs_path in list(purge_candidates.items()):
            if slot in extracted and slot not in queued and slot not in rejected:
                try:
                    os.remove(abs_path)
                    purged_full.append(abs_path)
                    _emit(logging.INFO, "purge", 1.0, "accepted slot auto-purged", abs_path)
                except Exception as e:
                    _emit(logging.WARNING, "purge", 0.0, f"purge failed: {e}", abs_path)
        preserved_full = [p for p in touched if p not in purged_full]
        review_flags = bool(queued) or bool(review_slots) or any(
            (r or {}).get("_review_required") or (r or {}).get("_human_review")
            for r in extracted.values())
        overall, risk, summary = _finalize(checks, errors, review_flags)
        confidence = _weakest_confidence(extracted)

        # F4: summary/risk already computed; prune display duplicates only.
        rendered = {(c.get("code") or c.get("rule"), c.get("message")) for c in checks}
        display_errors = [e for e in errors
                          if (e.get("code") or e.get("rule") or e.get("field"),
                              e.get("message")) not in rendered]

        result: Dict[str, Any] = {
            "analysis_id": analysis_id, "overall": overall, "confidence": confidence,
            "ai_review": f"Analysis {overall}. {summary['passed']} passed, "
                         f"{summary['warnings']} warnings, {summary['failures']} failures.",
            "detected_language": "en", "documents_count": len(extracted),
            "extracted": extracted, "compliance": _compliance_subset(checks),
            "profile": {"lc_mode": mode, "lc_effective": lc_effective,
                        "lc_detected": lc_detected, "collection_detected": coll_detected,
                        "payment_mode": payment, "transport_mode": transport,
                        "queued_slots": queued,
                        "queued_paths": {s: _base_name(p) for s, p in queued_full.items()},
                        "rejected_slots": rejected, "rerouted_slots": rerouted,
                        "review_slots": sorted(set(review_slots)),
                        "textract_called": tex_ok, "textract_called_rejected": tex_rejected,
                        "preserved_files": [_base_name(p) for p in preserved_full],
                        "purged_files": [_base_name(p) for p in purged_full],
                        "failed_slots": [s for s, st in slot_status.items()
                                         if st in ("parse_error_slot", "pipeline_rejected_slot")],
                        "errored_slots": [s for s, st in slot_status.items()
                                          if st == "parse_error_slot"],
                        "parse_error_reasons": parse_error_reasons},
            "cross_match": {"overall_status": overall, "executive_summary": summary,
                            "checks": checks, "errors": display_errors},
            "risk_score": risk,
        }
        result["report_sha256"] = _seal({"extracted": extracted,
                                         "cross_match": result["cross_match"],
                                         "overall": overall, "risk_score": risk})
        _emit(logging.INFO, "commander", confidence, f"overall={overall}",
              f"Cross-match: {summary['passed']} PASS, {summary['warnings']} WARNING, "
              f"{summary['failures']} FAIL, {summary['skipped']} SKIP")
        _emit(logging.INFO, "commander", confidence, f"risk={risk}",
              f"Final: {overall}, risk_score={risk}, time={time.monotonic() - t0:.1f}s "
              f"preserved={len(preserved_full)} purged={len(purged_full)} rerouted={rerouted}")
        return result
    except Exception as e:
        logger.exception("[commander] fatal")
        return _empty_response(analysis_id, f"internal commander error: {e}",
                               lc_mode=mode, rejected=rejected, queued=queued)
    finally:
        for p in touched:
            release_queue(p)
        try:
            if hasattr(parser, "set_shipment_deadline"):
                parser.set_shipment_deadline(None)
        except Exception:
            pass


def _self_test() -> None:
    """Offline: no network, no AWS; proves the air-shipment failures are gone."""
    import tempfile
    from types import SimpleNamespace
    from unittest.mock import patch

    assert SLOT_EXPECTED["air_waybill"] == "AIR_WAYBILL"
    assert _TYPE_SLOT["AIR_WAYBILL"] == "air_waybill"
    # F1b: cross-references never evict a titled document.
    inv = ("COMMERCIAL INVOICE\nInvoice number: AMD-2026-501\n"
           "Air Waybill No./ Tracking No.: 020-74829104 Airport of Departure: CHICAGO ORD\n")
    assert _title_type(inv) == "INVOICE"
    pl = "PACKING LIST\nThis document must be completed in English.\nEXPORTER: APEX\n"
    assert _title_type(pl) == "PACKING_LIST"
    awb = "LUFTHANSA CARGO — AIR WAYBILL | MAWB No: 020-74829104\n"
    assert _title_type(awb) == "AIR_WAYBILL"
    assert _title_type("Air Waybill No.: 020-74829104\nrandom\n") == ""
    # F2: success text is not a guard.
    ok = {"text": "COMMERCIAL INVOICE", "hard_reject": True,
          "decision_reason": "digital PDF deterministic sufficient; ZERO AWS; detector embedded"}
    assert _real_input_guard(ok) == ""
    assert _slot_verdict(ok, {})[0] == "accept"
    bad = {"text": "", "hard_reject": True,
           "decision_reason": "page count 30 > 20 hard cap"}
    assert _slot_verdict(bad, {})[0] == "reject"
    # F3: readable labels remain within their real document slot.
    ri = _rules_input({"air_waybill": {"fields": {
        "airport_of_departure": {"value": "CHICAGO(ORD)"},
        "airport_of_destination": {"value": "FRANKFURT(FRA)"},
        "gross_weight": {"value": "175.00"}}}})
    assert "bill_of_lading" not in ri
    assert ri["air_waybill"]["airport_of_departure"]["value"] == "CHICAGO(ORD)"
    assert ri["air_waybill"]["airport of departure"]["value"] == "CHICAGO(ORD)"
    # F5: transport presence.
    entry = {"code": "DOCUMENTS_PRESENT", "status": "WARNING",
             "message": "Not uploaded: Bill of Lading."}
    fixed = _fix_transport_presence([entry], True, True)
    assert fixed and fixed[0]["status"] == "PASS"
    keep = _fix_transport_presence([{"code": "DOCUMENTS_PRESENT", "status": "WARNING",
                                     "message": "Not uploaded: Packing List, Bill of Lading."}], True, True)
    assert keep[0]["message"] == "Not uploaded: Packing List."
    # F4: one finding, one row.
    chk = [{"code": "RULE_MC99_01", "rule": "AWB", "status": "WARNING", "message": "m"}]
    err = [{"code": "RULE_MC99_01", "rule": "AWB", "type": "WARNING", "message": "m"}]
    overall, risk, summary = _finalize(chk, err, False)
    assert (overall, risk, summary["warnings"]) == ("REVIEW", 10, 1)
    rendered = {(c.get("code"), c.get("message")) for c in chk}
    assert [e for e in err if (e.get("code"), e.get("message")) not in rendered] == []
    # retained gates.
    assert _should_purge(True, "accept", False, False) is True
    assert _should_purge(True, "queue", True, False) is False
    assert _compute_lc("auto", "LETTER OF CREDIT UCP 600", True)[2] is True
    assert _compute_lc("auto", "LETTER OF CREDIT UCP 600", False)[2] is False
    assert _compute_lc("auto", "DOCUMENTS AGAINST PAYMENT D/P", True)[2] is False
    assert SLOT_EXPECTED["air_waybill"] == "AIR_WAYBILL"
    if _classify_type is not None:
        awb_detection = _classify_type("AIR WAYBILL\nAWB No: 123-12345678\nAIR CARGO")
        assert awb_detection["detected_type"] == "AIR_WAYBILL"
        assert not awb_detection["slot_mismatch"]
        import tempfile
        from unittest.mock import patch

        fixtures = [
            "COMMERCIAL INVOICE\nINVOICE NO: INV-1\nTOTAL AMOUNT: 100.00",
            "COMMERCIAL INVOICE\nINVOICE NO: INV-2\nTOTAL AMOUNT: 200.00",
            "PACKING LIST\nCTN 2\nNET WEIGHT: 100 KGS",
            "AIR WAYBILL\nAWB No: 123-12345678\nAIR CARGO",
            "LETTER OF CREDIT\nUCP 600\nMT 700",
            "GOODS DECLARATION\nDeclaration No: GD-1",
            "CERTIFICATE OF ORIGIN\nCountry of Origin: China",
        ]
        fixture_paths: Dict[str, str] = {}
        try:
            for content in fixtures:
                with tempfile.NamedTemporaryFile(mode="w", suffix=".txt",
                                                 encoding="utf-8", delete=False) as stream:
                    stream.write(content)
                    fixture_paths[stream.name] = content

            from types import SimpleNamespace

            def fake_parse(path: str, expected_doc_type: str = "") -> Dict[str, Any]:
                return {"text": fixture_paths[path], "mime_type": "text/plain",
                        "extraction_confidence": 0.95, "confidence": 0.95}

            def fake_extract(**kwargs: Any) -> Dict[str, Any]:
                expected = kwargs["expected_doc_type"]
                return {"document_type": expected, "fields": {}, "confidence_avg": 0.95,
                        "_slot_mismatch": {"value": False}}

            def fake_cross(*args: Any, **kwargs: Any) -> Dict[str, Any]:
                check = {"rule": "Documents Uploaded", "field": "Documents Uploaded",
                         "code": "DOCUMENTS_PRESENT", "status": "WARNING",
                         "message": "Not uploaded: Bill of Lading."}
                return {"status": "REVIEW", "risk_score": 10,
                        "executive_summary": {"passed": 0, "warnings": 1,
                                              "failures": 0, "skipped": 0},
                        "checks": [check],
                        "errors": [{"code": "DOCUMENTS_PRESENT", "type": "WARNING",
                                    "message": check["message"]}]}

            def fake_import(name: str) -> Any:
                return SimpleNamespace(run_cross_match=fake_cross) if name == "cross_matcher" else None

            docs = [{"document_id": f"auto-{i}", "path": path, "tag": "auto"}
                    for i, path in enumerate(fixture_paths)]
            with patch.object(parser, "extract_text_any", side_effect=fake_parse), \
                    patch.object(xpipe, "extract_document", side_effect=fake_extract), \
                    patch(__name__ + "._safe_import", side_effect=fake_import):
                batch = analyze_documents(
                    additional_documents=[docs[i] for i in (0, 2, 3, 4)], purge_temp=False)
                assert batch["documents_count"] == 4
                assert set(batch["extracted"]) == {
                    "invoice", "packing_list", "air_waybill", "letter_of_credit"}
                presence = next(c for c in batch["cross_match"]["checks"]
                                if c.get("code") == "DOCUMENTS_PRESENT")
                assert presence["status"] == "PASS"
                duplicates = analyze_documents(
                    additional_documents=[docs[0], docs[1]], purge_temp=False)
                assert duplicates["documents_count"] == 2
                assert set(duplicates["extracted"]) == {"invoice", "invoice_2"}
                assert any(e.get("message") == "Not uploaded: Bill of Lading."
                           for e in duplicates["cross_match"]["checks"])
                customs_batch = analyze_documents(
                    additional_documents=[docs[i] for i in (0, 2, 3, 4, 5, 6)],
                    purge_temp=False)
                assert customs_batch["documents_count"] == 6
                assert set(customs_batch["extracted"]) == {
                    "invoice", "packing_list", "air_waybill", "letter_of_credit",
                    "customs_declaration", "certificate_of_origin"}
        finally:
            for path in fixture_paths:
                try:
                    os.remove(path)
                except OSError:
                    pass
    assert _detect_transport({"b": {"document_type": "BILL_OF_LADING", "fields": {}}}) == "SEA"
    assert _detect_transport({
        "bill_of_lading": {"document_type": "UNKNOWN"},
        "air_waybill": {"document_type": "AIR_WAYBILL"}}) == "MULTIMODAL"
    assert _detect_transport({"air_waybill": {"document_type": "UNKNOWN"}}) == "AIR"
    assert _detect_transport({"b": {"document_type": "AIR_WAYBILL", "fields": {}}}) == "AIR"
    assert _detect_payment("D/P", {}, False, True) == "COLLECTION"
    assert _compliance_subset([{"code": "UCP_07"}, {"code": "X01"}]) == [{"code": "UCP_07"}]
    assert _seal({"b": 1, "a": 2}) == _seal({"a": 2, "b": 1})
    assert _base_name("/var/tmp/x/invoice_a.pdf") == "invoice_a.pdf"
    assert _get_exec() is _get_exec()
    release_queue("/tmp/does-not-matter.pdf")

    # ---- End-to-end air shipment: the exact reported failure must not recur ----
    texts = {
        "invoice": inv,
        "packing_list": pl,
        "bill_of_lading": awb + "Airport of Departure: CHICAGO(ORD)\nGross Weight 175.00 KGS\n",
    }
    fixtures: Dict[str, str] = {}
    try:
        for slot, content in texts.items():
            with tempfile.NamedTemporaryFile(mode="w", suffix=".txt", encoding="utf-8",
                                             delete=False) as stream:
                stream.write(content)
                fixtures[stream.name] = slot
        captured: Dict[str, Any] = {}

        def fake_parse(path: str, expected_doc_type: str = "") -> Dict[str, Any]:
            slot = fixtures[path]
            # Reproduce the bug: everything looks like AIR_WAYBILL to the detector.
            return {"text": texts[slot], "mime_type": "text/plain", "confidence": 0.99,
                    "extraction_confidence": 0.99, "hard_reject": True,
                    "decision_reason": "digital PDF deterministic sufficient; ZERO AWS; detector embedded",
                    "detection": {"detected_type": "AIR_WAYBILL", "detection_confidence": 0.95,
                                  "slot_mismatch": True, "action": "reject"}}

        def fake_extract(**kwargs: Any) -> Dict[str, Any]:
            expected = kwargs["expected_doc_type"]
            return {"document_type": expected, "confidence_avg": 0.95,
                    "fields": {"gross_weight": {"value": "175.00"},
                               "airport_of_departure": {"value": "CHICAGO(ORD)"}},
                    "_slot_mismatch": {"value": False}}

        def fake_cross(*args: Any, **kwargs: Any) -> Dict[str, Any]:
            check = {"rule": "Documents Uploaded", "code": "DOCUMENTS_PRESENT",
                     "status": "WARNING", "message": "Not uploaded: Bill of Lading."}
            return {"status": "REVIEW", "risk_score": 10,
                    "executive_summary": {"passed": 0, "warnings": 1, "failures": 0, "skipped": 0},
                    "checks": [check],
                    "errors": [{"code": "DOCUMENTS_PRESENT", "type": "WARNING",
                                "message": check["message"]}]}

        def fake_catalog(data: Dict[str, Any], *args: Any, **kwargs: Any) -> Dict[str, Any]:
            captured["rules_input"] = data
            return {"checks": [], "errors": [], "skipped": 0}

        def fake_import(name: str) -> Any:
            if name == "cross_matcher":
                return SimpleNamespace(run_cross_match=fake_cross)
            if name == "rules_catalog":
                return SimpleNamespace(run_catalog_checks=fake_catalog)
            return None

        with patch.object(parser, "extract_text_any", side_effect=fake_parse), \
                patch.object(xpipe, "extract_document", side_effect=fake_extract), \
                patch(__name__ + "._safe_import", side_effect=fake_import):
            batch = analyze_documents(
                invoice_path=[p for p, s in fixtures.items() if s == "invoice"][0],
                packing_list_path=[p for p, s in fixtures.items() if s == "packing_list"][0],
                bill_of_lading_path=[p for p, s in fixtures.items() if s == "bill_of_lading"][0],
                purge_temp=False)
        assert set(batch["extracted"]) == {"invoice", "packing_list", "air_waybill"}, batch["extracted"].keys()
        assert batch["documents_count"] == 3
        assert not batch["profile"]["rejected_slots"]
        codes = {c.get("code") for c in batch["cross_match"]["checks"]}
        assert "DOC_SLOT_GUARD" not in codes
        presence = next(c for c in batch["cross_match"]["checks"]
                        if c.get("code") == "DOCUMENTS_PRESENT")
        assert presence["status"] == "PASS"
        assert "bill_of_lading" not in captured["rules_input"]
        assert "airport of departure" in captured["rules_input"]["air_waybill"]
        assert batch["profile"]["transport_mode"] == "AIR"
    finally:
        for path in fixtures:
            try:
                os.remove(path)
            except OSError:
                pass
            release_queue(path)
    print("combined_analysis_service self-test OK")


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    _self_test()

# -- report sync v10: every FAIL/WARN check + internal validation reaches errors/table --
def _sync_report(result):
    """Guarantee: summary counts, cross_match.errors and the PDF Issues table
    can never contradict each other. Every CRITICAL_FAIL/WARNING check gets an
    error row; internal validation issues (e.g. container checksum invalid)
    surface as WARNING rows instead of silently forcing status=FAILED."""
    if not isinstance(result, dict):
        return result
    cm = result.get("cross_match") or {}
    checks = list(cm.get("checks") or [])
    errors = list(cm.get("errors") or [])
    have = {(str(e.get("code") or e.get("rule")), str(e.get("message"))) for e in errors}
    for c in checks:
        st = str(c.get("status") or "")
        if st in ("CRITICAL_FAIL", "FAIL", "WARNING"):
            code = str(c.get("code") or c.get("rule_id") or c.get("rule") or "")
            msg = str(c.get("message") or "")
            if (code, msg) not in have:
                errors.append({"rule": code, "code": code,
                               "field": c.get("field", code),
                               "type": "CRITICAL_FAIL" if st in ("CRITICAL_FAIL", "FAIL") else "WARNING",
                               "message": msg, "confidence": c.get("confidence", 1.0)})
                have.add((code, msg))
    for slot, res in (result.get("extracted") or {}).items():
        issues = (((res or {}).get("_pipeline") or {}).get("math") or {}).get("issues") or []
        for issue in issues:
            msg = f"[{slot}] internal validation: {issue}"
            if ("INTERNAL_VALIDATION", msg) not in have:
                errors.append({"rule": "INTERNAL_VALIDATION", "code": "INTERNAL_VALIDATION",
                               "field": slot, "type": "WARNING", "message": msg,
                               "confidence": 0.5})
                have.add(("INTERNAL_VALIDATION", msg))
    failures = sum(1 for e in errors if e.get("type") == "CRITICAL_FAIL")
    warnings = sum(1 for e in errors if e.get("type") in ("WARNING", "INFO"))
    passed = sum(1 for c in checks if c.get("status") == "PASS")
    skipped = sum(1 for c in checks if c.get("status") == "SKIP")
    overall = "FAILED" if failures else ("REVIEW" if warnings else "PASSED")
    cm["checks"] = checks
    cm["errors"] = errors
    cm["executive_summary"] = {"passed": passed, "warnings": warnings,
                               "failures": failures, "skipped": skipped}
    cm["overall_status"] = overall
    result["cross_match"] = cm
    result["overall"] = overall
    result["risk_score"] = min(100, failures * 30 + warnings * 10)
    return result


_PREV_ANALYZE_V10 = analyze_documents


def analyze_documents(*args, **kwargs):
    res = _PREV_ANALYZE_V10(*args, **kwargs)
    try:
        return _sync_report(res)
    except Exception:
        return res


# -- single-report dedup v3 (container + seal): ONE non-invasive final wrapper --
def _dedup_findings(res):
    """Single-report rule, additive only:
      * X12_CONTAINER already flagged  -> drop per-document
        'internal validation: container checksum invalid' duplicates.
      * X13_SEAL already flagged       -> drop superseded SEAL_NUMBER /
        ISBP_11_SEAL entries describing the SAME seal mismatch.
    The authoritative rule stays visible. Nothing to drop => byte-identical.
    Counts are recomputed from CHECKS (errors mirror checks), so one rule
    is never counted twice."""
    if not isinstance(res, dict):
        return res
    lists = {k: res[k] for k in ("checks", "errors", "warnings", "issues", "findings")
             if isinstance(res.get(k), list)}
    if not lists:
        return res

    def code(e):
        return str(e.get("code") or e.get("rule_id") or e.get("rule") or "").upper() \
            if isinstance(e, dict) else ""

    def msg(e):
        return str(e.get("message") or e.get("msg") or "") if isinstance(e, dict) else str(e)

    def sev(e):
        return str(e.get("status") or e.get("type") or e.get("severity") or "").upper() \
            if isinstance(e, dict) else ""

    flat = [e for v in lists.values() for e in v]
    x12 = any(code(e).startswith("X12_CONTAINER") and sev(e) in
              ("CRITICAL_FAIL", "FAIL", "WARNING", "ERROR") for e in flat)
    x13 = any(code(e).startswith("X13_SEAL") and sev(e) in
              ("CRITICAL_FAIL", "FAIL", "ERROR") for e in flat)

    def is_dup(e):
        c, m = code(e), msg(e).lower()
        if c.startswith(("X12_CONTAINER", "X13_SEAL")):
            return False
        if x12 and "container checksum invalid" in m and (isinstance(e, str) or "internal validation" in m):
            return True
        if x13 and c.startswith(("SEAL_NUMBER", "ISBP_11_SEAL")) and "seal" in m \
                and any(w in m for w in ("mismatch", "differ", "conflict", "!=")):
            return True
        return False

    if not any(is_dup(e) for e in flat):
        return res
    out = dict(res)
    for k, v in lists.items():
        out[k] = [e for e in v if not is_dup(e)]
    checks = out.get("checks") if isinstance(out.get("checks"), list) else None
    base = checks if checks is not None else out.get("errors")
    if isinstance(base, list):
        fails = sum(1 for c in base if sev(c) in ("CRITICAL_FAIL", "FAIL", "ERROR"))
        warns = sum(1 for c in base if sev(c) in ("WARNING", "INFO"))
        if isinstance(out.get("executive_summary"), dict):
            es = dict(out["executive_summary"])
            es["failures"], es["warnings"] = fails, warns
            if checks is not None:
                es["passed"] = sum(1 for c in checks if sev(c) == "PASS")
                es["skipped"] = sum(1 for c in checks if sev(c) == "SKIP")
            out["executive_summary"] = es
        if "status" in out and fails:
            out["status"] = "FAILED"
        if "risk_score" in out:
            out["risk_score"] = min(100, fails * 30 + warns * 10)
    return out


def _dedup_container_warnings(res):
    """Back-compat alias (older verification scripts call this name)."""
    return _dedup_findings(res)


def _dedup_seal_warnings(res):
    """Back-compat alias (older verification scripts call this name)."""
    return _dedup_findings(res)


_CA_PREV_ANALYZE = analyze_documents


def analyze_documents(*args, **kwargs):
    """Original pipeline (incl. report-sync v10) + single-report dedup."""
    return _dedup_findings(_CA_PREV_ANALYZE(*args, **kwargs))

# -- seal/container dedup v2: TITLE-normalised rule codes --
def _dedup_findings(res):
    """v2: catalogue rows identify rules by TITLE ('Seal Number'), cross-match
    rows by CODE ('SEAL_NUMBER'). Normalising both to alphanumerics is what
    makes the duplicate actually match. X13_SEAL / X12_CONTAINER stay visible."""
    if not isinstance(res, dict):
        return res
    lists = {k: res[k] for k in ("checks", "errors", "warnings", "issues", "findings")
             if isinstance(res.get(k), list)}
    if not lists:
        return res

    def nc(e):
        raw = ""
        if isinstance(e, dict):
            raw = str(e.get("code") or e.get("rule_id") or e.get("rule") or e.get("name") or "")
        return re.sub(r"[^A-Z0-9]", "", raw.upper())

    def msg(e):
        return str(e.get("message") or e.get("msg") or "") if isinstance(e, dict) else str(e)

    def sev(e):
        return str(e.get("status") or e.get("type") or e.get("severity") or "").upper() \
            if isinstance(e, dict) else ""

    flat = [e for v in lists.values() for e in v]
    x12 = any(nc(e).startswith("X12CONTAINER") and sev(e) in
              ("CRITICAL_FAIL", "FAIL", "WARNING", "ERROR") for e in flat)
    x13 = any(nc(e).startswith("X13SEAL") and sev(e) in
              ("CRITICAL_FAIL", "FAIL", "ERROR") for e in flat)

    def is_dup(e):
        c, m = nc(e), msg(e).lower()
        if c.startswith(("X12CONTAINER", "X13SEAL")):
            return False
        if x12 and "container checksum invalid" in m and (isinstance(e, str) or "internal validation" in m):
            return True
        if x13 and c.startswith(("SEALNUMBER", "ISBP11SEAL")) and "seal" in m \
                and any(w in m for w in ("mismatch", "differ", "conflict", "!=")):
            return True
        return False

    if not any(is_dup(e) for e in flat):
        return res
    out = dict(res)
    for k, v in lists.items():
        out[k] = [e for e in v if not is_dup(e)]
    checks = out.get("checks") if isinstance(out.get("checks"), list) else None
    base = checks if checks is not None else out.get("errors")
    if isinstance(base, list):
        fails = sum(1 for c in base if sev(c) in ("CRITICAL_FAIL", "FAIL", "ERROR"))
        warns = sum(1 for c in base if sev(c) in ("WARNING", "INFO"))
        if isinstance(out.get("executive_summary"), dict):
            es = dict(out["executive_summary"])
            es["failures"], es["warnings"] = fails, warns
            if checks is not None:
                es["passed"] = sum(1 for c in checks if sev(c) == "PASS")
                es["skipped"] = sum(1 for c in checks if sev(c) == "SKIP")
            out["executive_summary"] = es
        if "status" in out and fails:
            out["status"] = "FAILED"
        if "risk_score" in out:
            out["risk_score"] = min(100, fails * 30 + warns * 10)
    return out

# -- SEAL_NUMBER/X13_SEAL single-report dedup (TITLE-normalised) --
import re as _sm_re


def _dedup_findings(res):
    """Catalogue rows carry a TITLE ('Seal Number'); cross-match rows carry a
    CODE ('SEAL_NUMBER'). Normalising both to alphanumerics is what makes the
    duplicate match. X13_SEAL stays fully visible; nothing else is touched."""
    if not isinstance(res, dict):
        return res
    lists = {k: res[k] for k in ("checks", "errors", "warnings", "issues", "findings")
             if isinstance(res.get(k), list)}
    if not lists:
        return res

    def nc(e):
        raw = str(e.get("code") or e.get("rule_id") or e.get("rule") or e.get("name") or "") \
            if isinstance(e, dict) else ""
        return _sm_re.sub(r"[^A-Z0-9]", "", raw.upper())

    def msg(e):
        return str(e.get("message") or e.get("msg") or "") if isinstance(e, dict) else str(e)

    def sev(e):
        return str(e.get("status") or e.get("type") or e.get("severity") or "").upper() \
            if isinstance(e, dict) else ""

    flat = [e for v in lists.values() for e in v]
    x13 = any(nc(e).startswith("X13SEAL") and sev(e) in ("CRITICAL_FAIL", "FAIL", "ERROR") for e in flat)
    x12 = any(nc(e).startswith("X12CONTAINER") and sev(e) in ("CRITICAL_FAIL", "FAIL", "WARNING", "ERROR") for e in flat)

    def dup(e):
        c, m = nc(e), msg(e).lower()
        if c.startswith(("X13SEAL", "X12CONTAINER")):
            return False
        if x13 and c.startswith(("SEALNUMBER", "ISBP11SEAL")) and "seal" in m \
                and any(w in m for w in ("mismatch", "differ", "conflict", "!=")):
            return True
        if x12 and "container checksum invalid" in m and (isinstance(e, str) or "internal validation" in m):
            return True
        return False

    if not any(dup(e) for e in flat):
        return res
    out = dict(res)
    for k, v in lists.items():
        out[k] = [e for e in v if not dup(e)]
    checks = out.get("checks") if isinstance(out.get("checks"), list) else None
    base = checks if checks is not None else out.get("errors")
    if isinstance(base, list):
        fails = sum(1 for c in base if sev(c) in ("CRITICAL_FAIL", "FAIL", "ERROR"))
        warns = sum(1 for c in base if sev(c) in ("WARNING", "INFO"))
        if isinstance(out.get("executive_summary"), dict):
            es = dict(out["executive_summary"])
            es["failures"], es["warnings"] = fails, warns
            if checks is not None:
                es["passed"] = sum(1 for c in checks if sev(c) == "PASS")
                es["skipped"] = sum(1 for c in checks if sev(c) == "SKIP")
            out["executive_summary"] = es
        if "status" in out and fails:
            out["status"] = "FAILED"
        if "risk_score" in out:
            out["risk_score"] = min(100, fails * 30 + warns * 10)
    return out


_SM_PREV_ANALYZE = analyze_documents


def analyze_documents(*args, **kwargs):
    """Original pipeline + single-report dedup (no renames, capture at end)."""
    return _dedup_findings(_SM_PREV_ANALYZE(*args, **kwargs))

# -- authoritative OCR limits: 10 pages / 30s --
OCR_MAX_PAGES = 10
OCR_TIMEOUT_S = 30
OCR_MIN_TIMEOUT_S = 25


def _limit_pages(items):
    """Up to 10 pages; beyond that always keep first 2 + the final page."""
    try:
        seq = list(items)
    except Exception:
        return items
    if len(seq) <= OCR_MAX_PAGES:
        return seq
    return seq[:OCR_MAX_PAGES - 1] + [seq[-1]]

