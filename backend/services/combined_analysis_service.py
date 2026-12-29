"""FalcTrust — combined_analysis_service.py (v7: THREAD-SAFE COMMANDER).

Orchestrates the whole chain exactly once per document with THREAD-SAFE
concurrency, proper ContextVar propagation, and robust queue management.

v7 CRITICAL FIXES:
  C9 THREAD-SAFE CONCURRENCY: Each Pass-1 task gets its own fresh copy_context().
     Workers ONLY parse and return results; ALL shared state mutation happens on
     the main request thread in the as_completed loop. No ContextVar collision.
  C10 SCALE BOTTLENECK: Pass-1 executor configurable via COMMANDER_PASS1_WORKERS
     (default 32, fork-safe per-PID). Global BoundedSemaphore(24) around parse
     tasks prevents memory/CPU exhaustion. as_completed respects hard 60s deadline.
  C11 QUEUE RELEASE: Every touched path is released after the batch; retry files
     remain preserved on disk without retaining bounded in-memory queue entries.
  C12 SILENT DROP / FAILURE TRANSPARENCY: Per-slot status tracking (parsed_ok,
     rejected_slot, queued_slot, overflow_slot, parse_error_slot,
     pipeline_rejected_slot, budget_skipped). Additive profile keys: failed_slots,
     errored_slots, parse_error_reasons.
  C13 DEADLINE / CONTEXT PROPAGATION: parser.set_shipment_deadline(deadline) called
     in main context BEFORE spawning tasks. Each task gets fresh copy_context() so
     parser._DEADLINE and vision_extractor._SHIPMENT_DEADLINE are visible. Finally
     block ALWAYS clears deadline to avoid stale ContextVar on reused threads.

RETAINED FROM v6: C8 flat rules_input, try/finally always clears deadline and
releases touched queue entries, guard BEFORE aggregation, no destructive purge (queued/
rejected/errored files preserved), basenames only in responses, adapter
_slot_mismatch OR-ed, final all_text from surviving slots, no dual timeout
reporting, complete profile/_pipeline keys on every exit, parallel bounded
fork-safe Pass 1 with as_completed + copied context, LC-count rule, 60s monotonic
budget, dedup, finalize math, SHA-256 seal, weakest-link confidence incl. 0-field
slots, textract_called for accepted slots only, never-raise, offline self-tests.

ROLLBACK: restore combined_analysis_service.py.bak (keys are a superset).
"""
from __future__ import annotations

import contextvars
import hashlib
import json
import logging
import os
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutTimeout, as_completed
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

try:  # package-first, flat fallback (Render layout tolerant)
    from . import document_parser_v2 as parser
    from . import extraction_pipeline as xpipe
    from .doc_type_detector import classify as _classify_type, detect as _detect_type
except Exception:  # pragma: no cover
    try:
        import document_parser_v2 as parser  # type: ignore
        import extraction_pipeline as xpipe  # type: ignore
        from doc_type_detector import classify as _classify_type, detect as _detect_type  # type: ignore
    except Exception:
        parser = None  # type: ignore
        xpipe = None  # type: ignore
        _classify_type = None  # type: ignore
        _detect_type = None  # type: ignore

TOTAL_BUDGET = 60.0
_PASS1_WORKERS = int(os.getenv("COMMANDER_PASS1_WORKERS", "32"))
_PASS1_SEM = threading.BoundedSemaphore(24)  # C10: global concurrency cap
SLOT_EXPECTED: Dict[str, str] = {
    "invoice": "INVOICE",
    "packing_list": "PACKING_LIST",
    "bill_of_lading": "BILL_OF_LADING",
    "air_waybill": "AIR_WAYBILL",
    "letter_of_credit": "LETTER_OF_CREDIT",
    "customs_declaration": "CUSTOMS_DECLARATION",
    "certificate_of_origin": "CERTIFICATE_OF_ORIGIN",
}
_LC_DETECT = re.compile(r"(UCP\s*600|subject\s+to\s+ucp|letter\s+of\s+credit|L/C\s*(No|Number)|MT\s*700)", re.I)
_COLL_DETECT = re.compile(r"(URC\s*522|COLLECTION\s+INSTRUCTION|DOCUMENTS\s+AGAINST\s+(PAYMENT|ACCEPTANCE)|\bD/P\b|\bD/A\b)", re.I)
_EXEC: Optional[ThreadPoolExecutor] = None
_EXEC_PID: int = -1
_EXEC_LOCK = threading.Lock()


def _emit(level: int, source: str, conf: float, reason: str, msg: str) -> None:
    """Mandatory audit log: source, confidence, decision_reason."""
    logger.log(level, "[commander] source=%s confidence=%.2f decision_reason=%s | %s",
               source, conf, reason, msg)


def release_queue(path: str) -> None:
    """Public slot-release for the batch worker (forwards to the parser).

    The parser's queue is a bounded in-memory admission gate; durable retry state
    lives in the preserved files + profile.queued_paths. Call this after a queued
    document has been reprocessed (or abandoned) so the gate never saturates.
    """
    try:
        if parser is not None and hasattr(parser, "release_queue"):
            parser.release_queue(path)
    except Exception as e:
        _emit(logging.WARNING, "queue", 0.0, f"release failed: {e}", _base_name(path))


def _base_name(path: str) -> str:
    """Only basenames may leave the service in an API response."""
    try:
        return os.path.basename(str(path or ""))
    except Exception:
        return ""


def _rules_input(extracted: Dict[str, Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    """C8: flat per-slot field map for cross_matcher / rules_catalog.

    Those engines read doc[key] at the TOP level (gv / _gv), while the pipeline
    nests fields under "fields". Without this flattening every rule sees an empty
    document and every shipment fails.
    """
    return {s: dict((r or {}).get("fields") or {}) for s, r in (extracted or {}).items()}


def _get_exec() -> ThreadPoolExecutor:
    """C10: lazy, fork-safe, bounded per-process pool for Pass 1."""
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
    """Defensive optional-module import (rules engines / citations)."""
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
    """Complete additive profile keys (with known slots) on EVERY exit."""
    return {"lc_mode": (lc_mode or "auto").lower(), "lc_effective": False,
            "lc_detected": False, "collection_detected": False,
            "payment_mode": "UNKNOWN", "transport_mode": "UNKNOWN",
            "queued_slots": list(queued or []), "queued_paths": {},
            "rejected_slots": list(rejected or []),
            "textract_called": [], "textract_called_rejected": [],
            "preserved_files": [], "purged_files": [],
            "failed_slots": [], "errored_slots": [], "parse_error_reasons": {}}


def _empty_response(analysis_id: str, reason: str, status: str = "FAILED",
                    lc_mode: str = "auto", rejected: Optional[List[str]] = None,
                    queued: Optional[List[str]] = None) -> Dict[str, Any]:
    """Never-raise safe failure response with the full contract."""
    _emit(logging.ERROR, "commander", 0.0, reason, f"analysis={analysis_id} status={status}")
    return {"analysis_id": analysis_id, "overall": status, "confidence": 0.0,
            "ai_review": f"Analysis failed: {reason}", "detected_language": "en",
            "documents_count": 0, "extracted": {}, "compliance": [],
            "profile": _profile_stub(lc_mode, rejected, queued),
            "cross_match": {"overall_status": status,
                            "executive_summary": {"passed": 0, "warnings": 0,
                                                  "failures": 1, "skipped": 0},
                            "checks": [], "errors": [{"type": "CRITICAL_FAIL", "field": "System",
                                                      "message": reason}]},
            "risk_score": 100, "reason": reason, "report_sha256": ""}


def _seal(obj: Any) -> str:
    """Deterministic SHA-256 tamper seal over the canonical analysis JSON."""
    canon = json.dumps(obj, sort_keys=True, default=str, ensure_ascii=False)
    return hashlib.sha256(canon.encode("utf-8")).hexdigest()


def _resolve_detection(parsed: Dict[str, Any], raw: str, expected: str) -> Dict[str, Any]:
    """Single slot truth: embedded detection -> regex detector -> vision type.

    The adapter's _slot_mismatch is ALWAYS OR-ed in, even when a detection dict
    already exists, so Pass 1 and Pass 2 can never disagree. `expected` is always
    present for complete slot-guard messages.
    """
    det = dict(parsed.get("detection") or {})
    if not det and raw.strip() and _detect_type is not None:
        try:
            det = dict(_detect_type(raw, expected) or {})
        except Exception as e:
            _emit(logging.WARNING, "detector", 0.0, f"detector failed: {e}", expected)
    vf = parsed.get("vision_fields") or {}
    if not det and vf:
        v_doc = str(vf.get("document_type") or "UNKNOWN").upper()
        det = {"detected_type": v_doc, "detection_confidence": 0.85}
    if det:
        v_mis = bool(vf.get("_slot_mismatch", False))
        v_doc = str(vf.get("document_type") or det.get("detected_type") or "UNKNOWN").upper()
        if expected:
            v_mis = v_mis or (bool(vf) and v_doc not in ("UNKNOWN", expected))
        det["slot_mismatch"] = bool(det.get("slot_mismatch")) or v_mis
        det["action"] = "reject" if det["slot_mismatch"] else det.get("action", "accept")
        det.setdefault("detected_type", "UNKNOWN")
        det["expected"] = expected
        parsed["detection"] = det
    return det


def _slot_verdict(parsed: Dict[str, Any], det: Dict[str, Any]) -> Tuple[str, str]:
    """Decide BEFORE aggregation. accept | queue | reject."""
    if parsed.get("hard_reject"):
        return "reject", str(parsed.get("decision_reason") or "input guard")
    if det.get("action") == "reject" or det.get("slot_mismatch"):
        return "reject", (f"expects {det.get('expected', 'UNKNOWN')} but is "
                          f"{det.get('detected_type', 'UNKNOWN')}")
    if parsed.get("queue_for_batch") or parsed.get("queue_overflow"):
        return "queue", str(parsed.get("decision_reason") or "queued for batch review")
    return "accept", "slot accepted"


def _should_purge(purge_temp: bool, verdict: str, queued: bool, overflow: bool) -> bool:
    """Keep files for anything that may need batch review or retry."""
    return bool(purge_temp and verdict == "accept" and not queued and not overflow)


def _compliance_subset(checks: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """UCP/ISBP/LC checks surfaced under the dedicated compliance key."""
    return [c for c in checks if str(c.get("code", "")).startswith(("UCP_", "ISBP_", "LC_"))]


def _weakest_confidence(extracted: Dict[str, Dict[str, Any]]) -> float:
    """Weakest link across ALL slots, including 0-field failures."""
    vals = [float((r or {}).get("confidence_avg", 0.0) or 0.0) for r in extracted.values()]
    return round(min(vals), 2) if vals else 0.0


def _detect_transport(extracted: Dict[str, Dict[str, Any]]) -> str:
    """Choose mode from the uploaded transport document type, not body wording."""
    if "bill_of_lading" in extracted:
        return "SEA"
    if "air_waybill" in extracted:
        return "AIR"
    for res in extracted.values():
        if str((res or {}).get("document_type") or
               (res or {}).get("_document_type") or "").upper() == "BILL_OF_LADING":
            return "SEA"
    if any(str((res or {}).get("document_type") or
               (res or {}).get("_document_type") or "").upper() == "AIR_WAYBILL"
           for res in extracted.values()):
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
    """(lc_detected, coll_detected, lc_effective) per the LC-count rule."""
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
    skipped = sum(1 for c in checks if c.get("status") == "SKIP")
    overall = "FAILED" if failures > 0 else ("REVIEW" if (warnings > 0 or review_flags) else "PASSED")
    return overall, min(100, failures * 30 + warnings * 10), \
        {"passed": passed, "warnings": warnings, "failures": failures, "skipped": skipped}


def _worker_parse(path: str, expected: str) -> Dict[str, Any]:
    """C9/C10: Worker ONLY parses under semaphore, returns result or error dict.

    This function runs in a worker thread. It MUST NOT mutate any shared state.
    The main thread will process the result in _handle().
    """
    try:
        with _PASS1_SEM:
            return parser.extract_text_any(path, expected_doc_type=expected)
    except Exception as e:
        return {"_worker_error": str(e)}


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
    """Commander: parallel parse -> guard -> extract -> rules -> finalize (60s).

    Never raises. Deadline is ALWAYS cleared and touched queue entries ALWAYS released
    in finally; rejected text never reaches the rules; only basenames are returned;
    rules engines receive a FLAT field map (C8).
    """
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
                  "certificate_of_origin": "certificate_of_origin"}
    document_specs: List[Tuple[str, str, str, bool]] = [
        (slot, path, SLOT_EXPECTED[slot], False) for slot, path in paths.items()]
    used_keys = set(paths)
    for index, document in enumerate(additional_documents or []):
        path = str(document.get("path") or "")
        if not path:
            continue
        tag = str(document.get("tag") or "auto").strip().lower()
        routed_slot = route_tags.get(tag)
        auto_detect = routed_slot is None
        if routed_slot:
            base_key = routed_slot
            expected_type = SLOT_EXPECTED[routed_slot]
        else:
            base_key = str(document.get("document_id") or f"auto_{index + 1}")
            expected_type = ""
        record_key = base_key
        suffix = 2
        while record_key in used_keys:
            record_key = f"{base_key}_{suffix}"
            suffix += 1
        used_keys.add(record_key)
        document_specs.append((record_key, path, expected_type, auto_detect))
    _emit(logging.INFO, "commander", 1.0, "analysis started",
          f"Started: {len(document_specs)} documents, destination={destination_country}, lc_mode={mode}")
    if not document_specs:
        return _empty_response(analysis_id, "No documents provided", lc_mode=mode)
    if parser is None or xpipe is None:
        return _empty_response(analysis_id, "Parser or Extraction pipeline missing", lc_mode=mode)

    touched: List[str] = []
    purge_candidates: Dict[str, str] = {}
    parsed_map: Dict[str, Dict[str, Any]] = {}
    text_by_slot: Dict[str, str] = {}
    checks: List[Dict[str, Any]] = []
    errors: List[Dict[str, Any]] = []
    queued: List[str] = []
    queued_full: Dict[str, str] = {}
    rejected: List[str] = []
    tex_ok: List[str] = []
    tex_rejected: List[str] = []
    purged_full: List[str] = []
    slot_status: Dict[str, str] = {}  # C12: per-slot status tracking
    parse_error_reasons: Dict[str, str] = {}
    expected_by_record: Dict[str, str] = {}
    expected_by_record.update({slot: SLOT_EXPECTED[slot] for slot in paths})
    awb_present = False

    try:
        # C13: Set deadline in main context BEFORE spawning tasks
        try:
            if hasattr(parser, "set_shipment_deadline"):
                parser.set_shipment_deadline(deadline)
        except Exception:
            pass

        def _handle(slot: str, abs_path: str, parsed: Optional[Dict[str, Any]],
                    expected: str, auto_detect: bool = False, err: str = "") -> None:
            """C9: Guard FIRST, aggregate only if not rejected, defer purge to the end.

            This function runs on the MAIN REQUEST THREAD and mutates shared state.
            """
            if err or not isinstance(parsed, dict) or parsed.get("_worker_error"):
                msg = f"[{slot}] parse error: {err or parsed.get('_worker_error', 'no result')}"
                errors.append({"type": "CRITICAL_FAIL", "field": slot, "message": msg})
                checks.append(_guard_check("DOC_INPUT_GUARD", "CRITICAL_FAIL", msg))
                slot_status[slot] = "parse_error_slot"
                parse_error_reasons[slot] = msg
                return
            if "extraction_confidence" not in parsed:
                parsed["extraction_confidence"] = parsed.get("confidence", 0.0)
            raw = parsed.get("text", "") or ""
            if auto_detect and _classify_type is not None:
                classified = _classify_type(raw)
                detected_type = str(classified.get("detected_type") or "UNKNOWN").upper()
                routed_slot = next((name for name, value in SLOT_EXPECTED.items()
                                    if value == detected_type), None)
                if routed_slot:
                    base_key = routed_slot
                    record_key = base_key
                    suffix = 2
                    while record_key in used_keys and record_key != slot:
                        record_key = f"{base_key}_{suffix}"
                        suffix += 1
                    used_keys.add(record_key)
                    slot = record_key
                    expected = detected_type
                    parsed["detection"] = classified
            expected_by_record[slot] = expected
            det = _resolve_detection(parsed, raw, expected)
            verdict, reason = _slot_verdict(parsed, det)
            called = bool(parsed.get("textract_called"))
            if verdict == "reject":
                rejected.append(slot)
                if called:
                    tex_rejected.append(slot)
                code = "DOC_INPUT_GUARD" if parsed.get("hard_reject") else "DOC_SLOT_GUARD"
                msg = f"Slot '{slot}' {reason}"
                checks.append(_guard_check(code, "CRITICAL_FAIL", msg))
                errors.append({"type": "CRITICAL_FAIL", "field": slot, "message": msg})
                _emit(logging.ERROR, "slot-guard", 0.0, msg, abs_path)
                slot_status[slot] = "rejected_slot"
                return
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
            _emit(logging.INFO, "parser", float(parsed.get("extraction_confidence", 0.0) or 0.0),
                  f"engine={parsed.get('engine')} verdict={verdict}",
                  f"{slot}: {len(raw)} chars, scanned={parsed.get('is_scanned')}, "
                  f"type={det.get('detected_type')}")

        # ---- PASS 1: parallel, non-blocking, deadline-bounded (C9/C10) ----
        futures: Dict[Any, Tuple[str, str, str, bool]] = {}
        exec_ = _get_exec()
        for slot, path, expected, auto_detect in document_specs:
            abs_path = str(Path(path).resolve())
            if not os.path.exists(abs_path):
                msg = f"missing file for slot {slot}"
                errors.append({"type": "CRITICAL_FAIL", "field": slot, "message": msg})
                checks.append(_guard_check("DOC_INPUT_GUARD", "CRITICAL_FAIL", msg))
                slot_status[slot] = "parse_error_slot"
                parse_error_reasons[slot] = msg
                continue
            touched.append(abs_path)
            if time.monotonic() >= deadline - 1.0:
                msg = f"[{slot}] skipped: shipment budget before parse"
                errors.append({"type": "WARNING", "field": slot, "message": msg})
                checks.append(_guard_check("DOC_INPUT_GUARD", "WARNING", msg))
                slot_status[slot] = "budget_skipped"
                continue
            # C9: Each task gets its own fresh copy_context()
            fresh_ctx = contextvars.copy_context()
            fut = exec_.submit(fresh_ctx.run, _worker_parse, abs_path, expected)
            futures[fut] = (slot, abs_path, expected, auto_detect)
        done: set = set()
        try:
            for fut in as_completed(futures, timeout=max(0.2, deadline - time.monotonic())):
                done.add(fut)
                slot, abs_path, expected, auto_detect = futures[fut]
                try:
                    result = fut.result(timeout=0.5)
                    _handle(slot, abs_path, result, expected, auto_detect)
                except Exception as e:
                    _handle(slot, abs_path, None, expected, auto_detect, str(e))
        except FutTimeout:
            pass
        for fut, (slot, abs_path, expected, auto_detect) in futures.items():
            if fut in done:
                continue
            if fut.cancel():  # WARNING only when truly cancelled
                msg = f"[{slot}] parse timeout; file preserved for retry"
                errors.append({"type": "WARNING", "field": slot, "message": msg})
                checks.append(_guard_check("DOC_INPUT_GUARD", "WARNING", msg))
                slot_status[slot] = "parse_error_slot"
                parse_error_reasons[slot] = msg
                continue
            try:  # late completion: handle normally, no duplicate WARNING
                result = fut.result(timeout=max(0.2, deadline - time.monotonic()))
                _handle(slot, abs_path, result, expected, auto_detect)
            except Exception as e:
                _handle(slot, abs_path, None, expected, auto_detect, str(e))

        if not parsed_map:
            return _empty_response(analysis_id, "No documents parsed. Check files.",
                                   lc_mode=mode, rejected=rejected, queued=queued)

        pre_text = "".join(text_by_slot.values())
        present_types = [(p.get("detection") or {}).get("detected_type", "UNKNOWN")
                         for p in parsed_map.values()]
        lc_doc_present = any(expected_by_record.get(slot) == "LETTER_OF_CREDIT"
                             for slot in parsed_map) or "LETTER_OF_CREDIT" in present_types
        lc_detected, coll_detected, lc_effective = _compute_lc(mode, pre_text, lc_doc_present)

        # ---- PASS 2: extraction with full shipment context ----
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
                    rejected.append(slot)
                    text_by_slot.pop(slot, None)          # no rejected text downstream
                    purge_candidates.pop(slot, None)      # never purge a rejected file
                    msg = (f"Slot '{slot}' expects {expected or 'a recognized document type'} but document is "
                           f"{(res or {}).get('document_type', 'UNKNOWN')} (pipeline guard).")
                    checks.append(_guard_check("DOC_SLOT_GUARD", "CRITICAL_FAIL", msg))
                    errors.append({"type": "CRITICAL_FAIL", "field": slot, "message": msg})
                    _emit(logging.ERROR, "slot-guard", 0.0, msg, slot)
                    slot_status[slot] = "pipeline_rejected_slot"
                    continue
                extracted[slot] = res
                _emit(logging.INFO, "extractor", res.get("confidence_avg", 0.0),
                      f"review={res.get('_review_required')}",
                      f"{slot}: {len(res.get('fields', {}))} fields, "
                      f"confidence={res.get('confidence_avg', 0.0):.2f}, time={time.monotonic()-st:.1f}s")
            except Exception as e:
                logger.exception("[commander] pass2 slot error")
                errors.append({"type": "CRITICAL_FAIL", "field": slot,
                               "message": f"[{slot}] extraction error: {e}"})
                slot_status[slot] = "pipeline_rejected_slot"
                parse_error_reasons[slot] = str(e)

        if not extracted:
            return _empty_response(analysis_id, "No documents extracted.",
                                   lc_mode=mode, rejected=rejected, queued=queued)

        # Final all_text contains ONLY slots that survived both passes.
        all_text = "".join(text_by_slot.get(s, "") for s in extracted)
        awb_present = any(expected_by_record.get(slot) == "AIR_WAYBILL"
                          for slot in extracted)
        transport = _detect_transport(extracted)
        payment = _detect_payment(all_text, extracted, lc_effective, coll_detected)
        _emit(logging.INFO, "modes", 0.95, f"lc_detected={lc_detected}, coll={coll_detected}",
              f"Mode: {transport} + {payment}" + (" (UCP 600)" if payment == "LC" else ""))

        # C8: rules engines read TOP-LEVEL fields -> pass the FLAT map.
        rules_input = _rules_input(extracted)
        _emit(logging.INFO, "rules-input", 1.0, "flattened per-slot field map for rules engines",
              f"slots={len(rules_input)} fields={sum(len(v) for v in rules_input.values())}")

        # ---- Rules engines (defensive; budget-guarded) ----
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

        if awb_present:
            def _without_awb_bl_warning(entry: Dict[str, Any], is_check: bool) -> Optional[Dict[str, Any]]:
                code = entry.get("code", entry.get("rule_id"))
                message = str(entry.get("message") or "")
                if code != "DOCUMENTS_PRESENT" or not message.startswith("Not uploaded:"):
                    return entry
                missing = [name.strip().rstrip(".") for name in message.split(":", 1)[1].split(",")]
                remaining = [name for name in missing
                             if name.casefold() not in ("bill of lading", "b/l")]
                if remaining:
                    updated = dict(entry)
                    updated["message"] = "Not uploaded: " + ", ".join(remaining) + "."
                    return updated
                if not is_check:
                    return None
                updated = dict(entry)
                updated["status"] = "PASS"
                updated["type"] = "PASS"
                updated["message"] = "Air Waybill supplied for transport-document presence."
                return updated

            cross_res["checks"] = [
                adjusted for entry in cross_res.get("checks", [])
                if (adjusted := _without_awb_bl_warning(entry, True)) is not None]
            cross_res["errors"] = [
                adjusted for entry in cross_res.get("errors", [])
                if (adjusted := _without_awb_bl_warning(entry, False)) is not None]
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
            checks = [c for c in checks if c.get("code") not in lc_only
                      and "To-Order" not in str(c.get("message", ""))]
            errors = [e for e in errors if "To-Order" not in str(e.get("message", ""))
                      and not any(c.get("code") in lc_only and c.get("message") == e.get("message")
                                  for c in cross_res.get("checks", []))]

        seen: set = set()
        dchecks: List[Dict[str, Any]] = []
        for c in checks:
            k = (c.get("rule"), c.get("status"), c.get("message"))
            if k not in seen:
                seen.add(k)
                dchecks.append(c)
        seen = set()
        derrors: List[Dict[str, Any]] = []
        for e in errors:
            k = (e.get("rule", e.get("field")), e.get("type"), e.get("message"))
            if k not in seen:
                seen.add(k)
                derrors.append(e)
        checks, errors = dchecks, derrors

        # ---- Deferred purge: only slots still accepted after BOTH passes ----
        for slot, abs_path in list(purge_candidates.items()):
            if slot in extracted and slot not in queued and slot not in rejected:
                try:
                    os.remove(abs_path)
                    purged_full.append(abs_path)
                    _emit(logging.INFO, "purge", 1.0, "accepted slot auto-purged", abs_path)
                except Exception as e:
                    _emit(logging.WARNING, "purge", 0.0, f"purge failed: {e}", abs_path)
        preserved_full = [p for p in touched if p not in purged_full]

        review_flags = bool(queued) or any(
            (r or {}).get("_review_required") or (r or {}).get("_human_review")
            for r in extracted.values())
        overall, risk, summary = _finalize(checks, errors, review_flags)
        confidence = _weakest_confidence(extracted)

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
                        "rejected_slots": rejected,
                        "textract_called": tex_ok,
                        "textract_called_rejected": tex_rejected,
                        "preserved_files": [_base_name(p) for p in preserved_full],
                        "purged_files": [_base_name(p) for p in purged_full],
                        "failed_slots": [s for s, st in slot_status.items() if st in ("parse_error_slot", "pipeline_rejected_slot")],
                        "errored_slots": [s for s, st in slot_status.items() if st == "parse_error_slot"],
                        "parse_error_reasons": parse_error_reasons},
            "cross_match": {"overall_status": overall, "executive_summary": summary,
                            "checks": checks, "errors": errors},
            "risk_score": risk,
        }
        result["report_sha256"] = _seal({"extracted": extracted, "cross_match": result["cross_match"],
                                         "overall": overall, "risk_score": risk})
        _emit(logging.INFO, "commander", confidence, f"overall={overall}",
              f"Cross-match: {summary['passed']} PASS, {summary['warnings']} WARNING, "
              f"{summary['failures']} FAIL, {summary['skipped']} SKIP")
        _emit(logging.INFO, "commander", confidence, f"risk={risk}",
              f"Final: {overall}, risk_score={risk}, time={time.monotonic()-t0:.1f}s "
              f"preserved={len(preserved_full)} purged={len(purged_full)}")
        return result
    except Exception as e:
        logger.exception("[commander] fatal")
        return _empty_response(analysis_id, f"internal commander error: {e}",
                               lc_mode=mode, rejected=rejected, queued=queued)
    finally:
        # Always free bounded queue entries, including files preserved for retry.
        for p in touched:
            try:
                release_queue(p)
            except Exception as e:
                _emit(logging.WARNING, "queue", 0.0, f"release failed: {e}", _base_name(p))
        try:
            if hasattr(parser, "set_shipment_deadline"):
                parser.set_shipment_deadline(None)
        except Exception:
            pass


def _self_test() -> None:
    """Offline tests: C9 thread safety + all retained v6 gates; no network/files."""
    # C9: 3 concurrent fake parse tasks succeed without ContextVar RuntimeError
    import time as _time
    from concurrent.futures import ThreadPoolExecutor
    import contextvars
    test_var = contextvars.ContextVar("test_var", default=None)
    results = []
    
    def fake_parse(slot_id):
        test_var.set(f"slot_{slot_id}")
        _time.sleep(0.2)
        return {"slot": slot_id, "value": test_var.get()}
    
    exec_ = ThreadPoolExecutor(max_workers=3)
    futures = []
    for i in range(3):
        ctx = contextvars.copy_context()
        futures.append(exec_.submit(ctx.run, fake_parse, i))
    for fut in as_completed(futures):
        results.append(fut.result())
    exec_.shutdown()
    assert len(results) == 3 and all(r["value"] is not None for r in results), "ContextVar must propagate"
    # C8: rules engines must receive TOP-LEVEL fields, not the pipeline wrapper.
    extracted = {
        "invoice": {"document_type": "INVOICE", "confidence_avg": 0.97,
                    "fields": {"invoice_number": {"value": "APEX-1", "confidence": 0.97},
                               "total_amount": {"value": "185700.00", "confidence": 0.97}},
                    "_pipeline": {"path": ["digital:text"]}},
        "packing_list": {"document_type": "PACKING_LIST", "confidence_avg": 0.0, "fields": {}},
    }
    ri = _rules_input(extracted)
    assert ri["invoice"]["invoice_number"]["value"] == "APEX-1", "fields must be top-level"
    assert "_pipeline" not in ri["invoice"] and "fields" not in ri["invoice"]
    assert ri["packing_list"] == {} and _rules_input({}) == {}
    assert extracted["invoice"]["fields"]["invoice_number"]["value"] == "APEX-1", "no mutation"
    # finally-block guarantees + public release hook.
    assert callable(release_queue)
    release_queue("/tmp/does-not-matter.pdf")  # must never raise
    # failure responses carry known slots.
    er = _empty_response("id", "reason", rejected=["invoice"], queued=["packing_list"])
    assert er["profile"]["rejected_slots"] == ["invoice"]
    assert er["profile"]["queued_slots"] == ["packing_list"]
    assert er["cross_match"]["executive_summary"]["skipped"] == 0
    # no absolute paths in responses.
    assert _base_name("/var/tmp/xyz/invoice_a.pdf") == "invoice_a.pdf"
    assert _base_name("") == ""
    # adapter mismatch OR-ed even when a detection dict already exists.
    p = {"text": "", "detection": {"detected_type": "INVOICE", "action": "accept",
                                   "slot_mismatch": False},
         "vision_fields": {"document_type": "INVOICE", "_slot_mismatch": True}}
    d = _resolve_detection(p, "", "INVOICE")
    assert d["slot_mismatch"] is True and d["action"] == "reject"
    p2 = {"text": "", "vision_fields": {"document_type": "BILL_OF_LADING"}}
    d2 = _resolve_detection(p2, "", "INVOICE")
    assert d2["expected"] == "INVOICE" and d2["action"] == "reject"
    assert "INVOICE" in _slot_verdict(p2, d2)[1] and "BILL_OF_LADING" in _slot_verdict(p2, d2)[1]
    # retained: verdicts, purge policy, confidence, gates, seal.
    assert _slot_verdict({"hard_reject": True}, {})[0] == "reject"
    assert _slot_verdict({"queue_for_batch": True}, {"action": "accept"})[0] == "queue"
    assert _slot_verdict({}, {"action": "accept"})[0] == "accept"
    assert _should_purge(True, "accept", False, False) is True
    assert _should_purge(True, "queue", True, False) is False
    assert _should_purge(True, "accept", False, True) is False
    assert _should_purge(True, "reject", False, False) is False
    assert _weakest_confidence(extracted) == 0.0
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
                           for e in duplicates["cross_match"]["errors"])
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
        "air_waybill": {"document_type": "AIR_WAYBILL"}}) == "SEA"
    assert _detect_transport({"air_waybill": {"document_type": "UNKNOWN"}}) == "AIR"
    assert _detect_payment("D/P", {}, False, True) == "COLLECTION"
    ok = [{"rule": "a", "status": "PASS", "message": "m"}]
    assert _finalize(ok, [], False)[0] == "PASSED"
    assert _finalize(ok, [{"type": "WARNING"}], False)[:2] == ("REVIEW", 10)
    assert _finalize(ok, [{"type": "CRITICAL_FAIL"}] * 4, False)[:2] == ("FAILED", 100)
    assert _finalize(ok, [], True)[0] == "REVIEW"
    assert _compliance_subset([{"code": "UCP_07"}, {"code": "X01"}]) == [{"code": "UCP_07"}]
    assert _seal({"b": 1, "a": 2}) == _seal({"a": 2, "b": 1})
    assert _get_exec() is _get_exec()
    print("combined_analysis_service self-test OK")


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    _self_test()