import os
import re
import time
import logging
from pathlib import Path
from typing import Optional, Dict, Any, List

logger = logging.getLogger(__name__)

def _safe_import(name: str):
    try:
        from importlib import import_module
        for prefix in ("backend.services", "services"):
            try: return import_module(f"{prefix}.{name}")
            except ImportError: continue
    except Exception: pass
    return None

def _empty_response(analysis_id: str, reason: str, status: str = "FAILED") -> dict:
    return {
        "analysis_id": analysis_id, "overall": status, "confidence": 0.0,
        "ai_review": f"Analysis failed: {reason}", "detected_language": "en",
        "documents_count": 0, "extracted": {}, "compliance": [],
        "cross_match": {"overall_status": status, "executive_summary": {"passed": 0, "warnings": 0, "failures": 0}, "checks": [], "errors": [{"type": "CRITICAL_FAIL", "field": "System", "message": reason}]},
        "risk_score": 100, "reason": reason,
    }

def analyze_documents(invoice_path: Optional[str] = None, packing_list_path: Optional[str] = None, bill_of_lading_path: Optional[str] = None, destination_country: str = "US", disabled_rules=None) -> dict:
    t0 = time.time()
    analysis_id = f"anl-{int(t0 * 1000)}"
    print(f"\n[DEBUG] Analyze Started. Destination: {destination_country}")

    parser = _safe_import("document_parser_v2")
    extractor = _safe_import("field_extractor_v2")
    cm = _safe_import("cross_matcher")

    if not parser or not extractor:
        return _empty_response(analysis_id, "Parser or Extractor missing")

    paths = {"invoice": invoice_path, "packing_list": packing_list_path, "bill_of_lading": bill_of_lading_path}
    extracted_data: Dict[str, Any] = {}
    all_text = ""
    parsed_count = 0

    for slot, path in paths.items():
        if not path: continue
        try:
            abs_path = str(Path(path).resolve())
            if not os.path.exists(abs_path): continue

            raw_text = ""
            parsed = parser.extract_text_any(abs_path)
            if isinstance(parsed, dict): raw_text = parsed.get("text", "") or ""
            
            logger.info(f"[{slot}] Extracted Text Length: {len(raw_text)} chars")

            if raw_text:
                fields = extractor.extract_fields(raw_text)
                if isinstance(fields, dict) and fields:
                    extracted_data[slot] = fields
                    parsed_count += 1
            
            all_text += f"\n\n===== {slot.upper()} =====\n{raw_text}"
        except Exception as e:
            logger.error(f"[{slot}] Error: {e}")
        finally:
            try:
                if os.path.exists(abs_path): os.remove(abs_path)
                logger.info(f"[{slot}] Auto-purged.")
            except: pass

    if parsed_count == 0:
        return _empty_response(analysis_id, "No documents parsed. Check files.")

    # Cross Match Engine
    cross_res = {"status": "PASS", "risk_score": 0, "executive_summary": {"passed": 0, "warnings": 0, "failures": 0}, "checks": [], "errors": []}
    if cm and hasattr(cm, "run_cross_match"):
        try:
            cr = cm.run_cross_match(extracted_data, all_text, destination_country, disabled_rules)
            if isinstance(cr, dict): cross_res = cr
        except Exception as e:
            logger.error(f"Cross-match error: {e}")

    # Build Summary
    merged_errors = cross_res.get("errors", [])
    final_failures = len([e for e in merged_errors if e.get("type") == "CRITICAL_FAIL"])
    final_warnings = len([e for e in merged_errors if e.get("type") in ("WARNING", "INFO")])
    final_passed = cross_res.get("executive_summary", {}).get("passed", 0)

    overall = "FAILED" if final_failures > 0 else ("REVIEW" if final_warnings > 0 else "PASSED")
    risk_score = min(100, final_failures * 30 + final_warnings * 5)

    return {
        "analysis_id": analysis_id, "overall": overall, "confidence": 0.95 if overall == "PASSED" else 0.0,
        "ai_review": f"Analysis {overall}.", "detected_language": "en",
        "documents_count": parsed_count, "extracted": extracted_data, "compliance": [],
        "cross_match": {"overall_status": overall, "executive_summary": {"passed": final_passed, "warnings": final_warnings, "failures": final_failures}, "checks": cross_res.get("checks", []), "errors": merged_errors},
        "risk_score": risk_score,
    }