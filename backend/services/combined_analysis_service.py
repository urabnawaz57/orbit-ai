import os
import re
import time
import logging
from pathlib import Path
from typing import Dict, Any
logger = logging.getLogger(__name__)
try:
    from backend.services import extraction_pipeline as xpipe
    from backend.services import document_parser_v2 as parser
except ImportError:
    from services import extraction_pipeline as xpipe
    from services import document_parser_v2 as parser
def _safe_import(name: str):
    try:
        from importlib import import_module
        for prefix in ("backend.services", "services"):
            try:
                return import_module(f"{prefix}.{name}")
            except ImportError:
                continue
    except Exception:
        pass
    return None
def _empty_response(analysis_id: str, reason: str, status: str = "FAILED") -> dict:
    return {
        "analysis_id": analysis_id, "overall": status, "confidence": 0.0,
        "ai_review": f"Analysis failed: {reason}", "detected_language": "en",
        "documents_count": 0, "extracted": {}, "compliance": [],
        "cross_match": {"overall_status": status, "executive_summary": {"passed": 0, "warnings": 0, "failures": 0},
                        "checks": [], "errors": [{"type": "CRITICAL_FAIL", "field": "System", "message": reason}]},
        "risk_score": 100, "reason": reason,
    }
_LC_DETECT = re.compile(r"(UCP\s600|subject\s+to\s+ucp|letter\s+of\s+credit|L/C\s(No|Number)|MT\s*700)", re.I)
_COLL_DETECT = re.compile(r"(URC\s522|COLLECTION\s+INSTRUCTION|DOCUMENTS\s+AGAINST\s+(PAYMENT|ACCEPTANCE)|\bD/P\b|\bD/A\b)", re.I)
SLOT_EXPECTED = {
    "invoice": "INVOICE",
    "packing_list": "PACKING_LIST",
    "bill_of_lading": "BILL_OF_LADING",
}
def analyze_documents(invoice_path=None, packing_list_path=None, bill_of_lading_path=None,
                      destination_country="US", disabled_rules=None, lc_mode="auto") -> dict:
    t0 = time.time()
    analysis_id = f"anl-{int(t0 * 1000)}"
    print(f"\n[DEBUG] Analyze Started. Destination: {destination_country} | lc_mode={lc_mode}")
    cm = _safe_import("cross_matcher")
    cites = _safe_import("rule_citations")
    if not parser or not xpipe:
        return _empty_response(analysis_id, "Parser or Extraction pipeline missing")
    paths = {"invoice": invoice_path, "packing_list": packing_list_path, "bill_of_lading": bill_of_lading_path}
    extracted_data: Dict[str, Any] = {}
    all_text = ""
    parsed_count = 0
    slot_errors = []
    for slot, path in paths.items():
        if not path:
            continue
        abs_path = ""
        try:
            abs_path = str(Path(path).resolve())
            if not os.path.exists(abs_path):
                continue
            raw_text = ""
            parsed = parser.extract_text_any(abs_path, expected_doc_type=SLOT_EXPECTED[slot])
            vision_fields = None
            if isinstance(parsed, dict):
                raw_text = parsed.get("text", "") or ""
                vision_fields = parsed.get("vision_fields")
            logger.info(f"[{slot}] Extracted Text Length: {len(raw_text)} chars | engine={parsed.get('engine') if isinstance(parsed, dict) else ''}")
            fields = xpipe.extract_document(
                path=abs_path,
                local_text=raw_text,
                expected_doc_type=SLOT_EXPECTED[slot],
                slot=slot,
                vision_fields=vision_fields,
            )
            if isinstance(fields, dict) and fields:
                extracted_data[slot] = fields
                parsed_count += 1
                # Hard doc-type guard
                mism = fields.get("_slot_mismatch")
                if isinstance(mism, dict) and mism.get("value") is True:
                    detected_val = mism.get("detected")
                    if isinstance(detected_val, dict):
                        detected_val = detected_val.get("value", "UNKNOWN")
                    msg = mism.get("message") or f"Slot '{slot}' expects {SLOT_EXPECTED[slot]} but document is {detected_val}."
                    slot_errors.append(msg)
                    logger.error(f"[{slot}] SLOT MISMATCH: {msg}")
                all_text += f"\n\n===== {slot.upper()} =====\n{raw_text}"
            else:
                slot_errors.append(f"No extractable data in slot '{slot}'.")
        except Exception as e:
            logger.error(f"[{slot}] Error: {e}")
            slot_errors.append(f"[{slot}] extraction error: {e}")
        finally:
            try:
                if abs_path and os.path.exists(abs_path):
                    os.remove(abs_path)
                    logger.info(f"[{slot}] Auto-purged.")
            except Exception:
                pass
    if parsed_count == 0:
        return _empty_response(analysis_id, "No documents parsed. Check files.")
    # LC gate: auto-detect from text / extracted lc_number
    lc_detected = bool(_LC_DETECT.search(all_text)) or any(
        (d.get("lc_number") or {}).get("value") not in (None, "", "MISSING")
        for d in extracted_data.values() if isinstance(d, dict)
    )
    coll_detected = bool(_COLL_DETECT.search(all_text))
    mode = (lc_mode or "auto").lower()
    lc_on = True if mode == "on" else (False if mode == "off" else lc_detected)
    if coll_detected and mode == "auto":
        lc_on = False
    cross_res = {"status": "PASS", "risk_score": 0,
                 "executive_summary": {"passed": 0, "warnings": 0, "failures": 0},
                 "checks": [], "errors": []}
    if cm and hasattr(cm, "run_cross_match"):
        try:
            cr = cm.run_cross_match(extracted_data, all_text, destination_country, disabled_rules)
            if isinstance(cr, dict):
                cross_res = cr
        except Exception as e:
            logger.error(f"Cross-match error: {e}")
    checks = list(cross_res.get("checks", []))
    errors = list(cross_res.get("errors", []))
    try:
        from backend.services.rules_catalog import run_catalog_checks
    except ImportError:
        from services.rules_catalog import run_catalog_checks
    try:
        _catres = run_catalog_checks(extracted_data, all_text, lc_on, disabled_rules)
        checks.extend(_catres["checks"])
        errors.extend(_catres["errors"])
    except Exception as e:
        logger.error(f"Catalog checks error: {e}")
    # Add slot mismatch errors as CRITICAL_FAIL
    for msg in slot_errors:
        title = "Document Slot / Type Validation"
        checks.append({"rule": title, "rule_id": "DOC_SLOT_GUARD", "field": title, "name": title,
                       "code": "DOC_SLOT_GUARD", "status": "CRITICAL_FAIL", "message": msg, "confidence": 1.0})
        errors.append({"rule": title, "field": title, "type": "CRITICAL_FAIL", "message": msg, "confidence": 1.0})
    # Attach citations
    if cites:
        for c in checks:
            c.setdefault("cite", cites.cite_for(c.get("code", "")))
        for e in errors:
            m = next((c for c in checks if c.get("rule") == e.get("rule")
                      and c.get("message") == e.get("message")
                      and c.get("status") == e.get("type")), None)
            e["cite"] = (m or {}).get("cite") or cites.cite_for("")
        lc_only = getattr(cites, "LC_ONLY_CODES", set())
    else:
        lc_only = {"X05_PRESENTATION_PERIOD"}
    if not lc_on:
        checks = [c for c in checks if c.get("code") not in lc_only and "To-Order" not in str(c.get("message", ""))]
        errors = [e for e in errors if "To-Order" not in str(e.get("message", ""))
                  and not any(c.get("code") in lc_only and c.get("message") == e.get("message")
                              for c in cross_res.get("checks", []))]
    # Dedup
    seen = set()
    dchecks = []
    for c in checks:
        k = (c.get("rule"), c.get("status"), c.get("message"))
        if k in seen:
            continue
        seen.add(k)
        dchecks.append(c)
    seen = set()
    derrors = []
    for e in errors:
        k = (e.get("rule"), e.get("type"), e.get("message"))
        if k in seen:
            continue
        seen.add(k)
        derrors.append(e)
    checks, errors = dchecks, derrors
    final_failures = len([e for e in errors if e.get("type") == "CRITICAL_FAIL"])
    final_warnings = len([e for e in errors if e.get("type") in ("WARNING", "INFO")])
    final_passed = sum(1 for c in checks if c.get("status") == "PASS")
    overall = "FAILED" if final_failures > 0 else ("REVIEW" if final_warnings > 0 else "PASSED")
    risk_score = min(100, final_failures * 30 + final_warnings * 10)
    return {
        "analysis_id": analysis_id, "overall": overall,
        "confidence": 0.95 if overall == "PASSED" else 0.0,
        "ai_review": f"Analysis {overall}.", "detected_language": "en",
        "documents_count": parsed_count, "extracted": extracted_data, "compliance": [],
        "profile": {"lc_mode": mode, "lc_effective": lc_on, "lc_detected": lc_detected,
                    "collection_detected": coll_detected},
        "cross_match": {"overall_status": overall,
                        "executive_summary": {"passed": final_passed, "warnings": final_warnings, "failures": final_failures},
                        "checks": checks, "errors": errors},
        "risk_score": risk_score,
    }