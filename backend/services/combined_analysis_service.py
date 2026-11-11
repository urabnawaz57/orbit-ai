# File: backend/services/combined_analysis_service.py
# Purpose: Master Orchestrator for Orbit AI
# Version: 1.0.0 (Enterprise Grade)
# Golden Laws: Zero-Crash | Auto-Purge | Data Validation | No AI Math

import os
import re
import time
import logging
from pathlib import Path
from typing import Optional, Dict, Any, List

logger = logging.getLogger(__name__)


# ============================================================
# ZERO-CRASH LAZY IMPORT (handles missing modules gracefully)
# ============================================================
def _safe_import(name: str):
    """Try backend.services.X, then services.X. Never raises."""
    try:
        from importlib import import_module
        for prefix in ("backend.services", "services"):
            try:
                return import_module(f"{prefix}.{name}")
            except ImportError:
                continue
    except Exception as e:
        logger.warning(f"Could not import {name}: {e}")
    return None


# ============================================================
# FAILURE RESPONSE BUILDER (exact JSON contract)
# ============================================================
def _empty_response(analysis_id: str, reason: str, status: str = "FAILED") -> dict:
    return {
        "analysis_id": analysis_id,
        "overall": status,
        "confidence": 0.0,
        "ai_review": f"Analysis could not complete: {reason}",
        "detected_language": "en",
        "documents_count": 0,
        "extracted": {},
        "compliance": [],
        "cross_match": {
            "overall_status": status,
            "executive_summary": {"passed": 0, "warnings": 0, "failures": 0},
            "checks": [],
            "errors": [{"type": "CRITICAL_FAIL", "field": "System", "message": reason}],
        },
        "risk_score": 100,
        "reason": reason,
    }


def _detect_language(text: str) -> str:
    """ISO-based language detection from Unicode script blocks."""
    if not text:
        return "en"
    if re.search(r"[\u0600-\u06FF]", text):
        return "ar"
    if re.search(r"[\u0400-\u04FF]", text):
        return "ru"
    if re.search(r"[\u4E00-\u9FFF]", text):
        return "zh"
    return "en"


# ============================================================
# MAIN ORCHESTRATOR
# ============================================================

def _normalize_country_code(country_input: str) -> str:
    """Maps frontend full names to ISO codes for rules_db.json"""
    if not country_input:
        return "US"
    mapping = {
        "UNITED STATES": "US", "USA": "US", "US": "US",
        "CHINA": "CN", "CN": "CN",
        "EUROPEAN UNION": "EU", "EU": "EU",
        "UNITED KINGDOM": "UK", "UK": "UK", "GB": "UK",
        "SAUDI ARABIA": "GCC", "UAE": "GCC", "GCC": "GCC", "QA": "GCC", "KW": "GCC",
        "PAKISTAN": "PK", "PK": "PK"
    }
    return mapping.get(str(country_input).strip().upper(), "DEFAULT")



def _apply_json_rules(extracted_data, dest_country):
    import json
    from pathlib import Path
    try:
        db_path = Path(__file__).parent / "rules_db.json"
        if not db_path.exists(): return []
        db = json.loads(db_path.read_text(encoding="utf-8"))
        
        # DYNAMIC COUNTRY MAPPING (No Hardcoding)
        dest = str(dest_country).strip().upper()
        
        # Agar frontend ne exact ISO code bheja hai (e.g. "CN", "US", "PK")
        if dest in db:
            pass
        else:
            # Agar frontend ne naam bheja hai, to JSON keys ke andar dhoondo
            matched = False
            for key in db.keys():
                if key != "export_origin_rules" and (key in dest or dest in key):
                    dest = key
                    matched = True
                    break
            if not matched:
                # Common aliases mapping (Pure logic, not hardcoded rules)
                aliases = {"UNITED STATES": "US", "USA": "US", "CHINA": "CN", "EUROPE": "EU", "UNITED KINGDOM": "UK", "SAUDI": "GCC", "UAE": "GCC", "PAKISTAN": "PK"}
                for alias, code in aliases.items():
                    if alias in dest:
                        dest = code
                        matched = True
                        break
            if not matched:
                dest = "DEFAULT" # Fallback
                
        print(f"[DEBUG] Mapped Country '{dest_country}' to JSON Key '{dest}'")
        
        rules = db.get(dest, {})
        mandatory = rules.get("mandatory_fields", [])
        
        checks = []
        flat = {}
        for doc_type, fields in extracted_data.items():
            if isinstance(fields, dict):
                for k, v in fields.items():
                    if isinstance(v, dict):
                        flat[k] = str(v.get("value", "")).strip()
                    else:
                        flat[k] = str(v).strip()
        
        for field in mandatory:
            if flat.get(field):
                checks.append({"name": f"JSON_{field.upper()}", "status": "PASS", "message": f"Field '{field}' present for {dest}."})
            else:
                checks.append({"name": f"JSON_{field.upper()}", "status": "CRITICAL_FAIL", "message": f"Missing mandatory field '{field}' for {dest}."})
                
        return checks
    except Exception as e:
        return [{"name": "JSON_Rules_Error", "status": "WARNING", "message": str(e)}]

def analyze_documents(
    invoice_path: Optional[str] = None,
    packing_list_path: Optional[str] = None,
    bill_of_lading_path: Optional[str] = None,
    destination_country: str = "US",
) -> dict:
    """
    Orbit AI Master Pipeline.
    Zero-Crash Policy: Any failure returns a valid JSON response.
    """
    t0 = time.time()
    analysis_id = f"anl-{int(t0 * 1000)}"
    print(f"\n[DEBUG] Frontend requested country: {destination_country}")

    
    # FIX: Normalize the country code (e.g., "China" -> "CN")
    destination_country = _normalize_country_code(destination_country)

    # ---- LAZY MODULE LOADING (Zero-Crash) ----
    parser = _safe_import("document_parser_v2")
    extractor = _safe_import("field_extractor_v2")
    cm = _safe_import("cross_matcher")
    compliance_engine = _safe_import("compliance_engine_v2")
    hs_semantic = _safe_import("hs_semantic_engine")
    ai_reviewer = _safe_import("ai_reviewer")

    if not parser or not extractor:
        return _empty_response(analysis_id, "Parser or Extractor module is unavailable")

    if not hasattr(parser, "extract_text_any"):
        return _empty_response(analysis_id, "document_parser_v2.extract_text_any missing")
    if not hasattr(extractor, "extract_fields"):
        return _empty_response(analysis_id, "field_extractor_v2.extract_fields missing")

    # ---- STEP 1 + 2: PARSER -> EXTRACTOR (with Auto-Purge) ----
    paths = {
        "invoice": invoice_path,
        "packing_list": packing_list_path,
        "bill_of_lading": bill_of_lading_path,
    }

    extracted_data: Dict[str, Any] = {}
    all_text = ""
    parsed_count = 0

    for slot, path in paths.items():
        if not path:
            continue
        try:
            abs_path = str(Path(path).resolve())
        except Exception:
            abs_path = str(path)

        if not abs_path or not Path(abs_path).exists():
            logger.warning(f"[{slot}] File not found: {abs_path}")
            continue

        try:
            # ---- PARSER (OCR) ----
            raw_text = ""
            try:
                parsed = parser.extract_text_any(abs_path)
                if isinstance(parsed, dict):
                    raw_text = parsed.get("text", "") or ""
                elif isinstance(parsed, str):
                    raw_text = parsed
                if not isinstance(raw_text, str):
                    raw_text = ""
            except Exception as e:
                logger.error(f"[{slot}] Parser failed: {e}")
                raw_text = ""

            # ---- EXTRACTOR (55 fields) ----
            if raw_text:
                try:
                    fields = extractor.extract_fields(raw_text)
                    if isinstance(fields, dict) and fields:
                        extracted_data[slot] = fields
                        parsed_count += 1
                    else:
                        logger.warning(f"[{slot}] Extractor returned empty/invalid")
                except Exception as e:
                    logger.error(f"[{slot}] Extractor failed: {e}")

            all_text += f"\n\n===== {slot.upper()} =====\n{raw_text}"

        except Exception as e:
            logger.error(f"[{slot}] Unexpected error: {e}")
        finally:
            # ---- GOLDEN LAW 2: AUTO-PURGE (100% Privacy) ----
            try:
                if os.path.exists(abs_path):
                    os.remove(abs_path)
                    logger.info(f"[{slot}] Auto-purged: {abs_path}")
            except Exception as e:
                logger.warning(f"[{slot}] Auto-purge failed: {e}")

    # ---- ZERO-CRASH GATE ----
    if parsed_count == 0:
        return _empty_response(
            analysis_id,
            "No documents parsed successfully. Check OCR quality or file integrity.",
        )

    # ---- GOLDEN LAW 3: DATA VALIDATION BEFORE CROSS-MATCH ----
    if not isinstance(extracted_data, dict) or not extracted_data:
        return _empty_response(analysis_id, "Extracted data is invalid or empty")

    # ---- STEP 3: CROSS-MATCH ----
    cross_res: Dict[str, Any] = {
        "status": "PASS",
        "risk_score": 0,
        "executive_summary": {"passed": 0, "warnings": 0, "failures": 0},
        "checks": [],
        "errors": [],
    }
    if cm and hasattr(cm, "run_cross_match"):
        try:
            cr = cm.run_cross_match(extracted_data, all_text, destination_country, disabled_rule_ids=disabled_rule_ids)
            if isinstance(cr, dict):
                cross_res = cr
        except Exception as e:
            logger.error(f"Cross-match failed: {e}")
            cross_res["errors"].append({
                "type": "WARNING",
                "field": "CrossMatch",
                "message": f"Cross-match engine error: {e}",
            })

    # ---- STEP 4: COMPLIANCE ----
    compliance_checks: List[Dict[str, Any]] = []
    # ---- DIRECT JSON RULES ROUTING ----
    try:
        _json_checks = _apply_json_rules(extracted_data, destination_country)
        compliance_checks.extend(_json_checks)
        logger.info(f"[JSON_Rules] Applied {len(_json_checks)} checks for {destination_country}")
    except Exception as e:
        logger.error(f"JSON_Rules failed: {e}")

    if compliance_engine and hasattr(compliance_engine, "run_full_screening"):
        try:
            comp_res = compliance_engine.run_full_screening(
                extracted_data, destination_country, all_text
            )
            if isinstance(comp_res, dict):
                compliance_checks = comp_res.get("checks", []) or []
            elif isinstance(comp_res, list):
                compliance_checks = comp_res
        except Exception as e:
            logger.error(f"Compliance engine failed: {e}")
            compliance_checks = [{
                "name": "Compliance Engine",
                "status": "WARNING",
                "message": f"Compliance screening unavailable: {e}",
            }]

        # ---- STEP 4.5: ORIGIN RULES (Export-side, e.g. PK E-Form + NTN) ----
    if compliance_engine and hasattr(compliance_engine, "check_origin_rules"):
        try:
            _inv = extracted_data.get("invoice", {})
            _coo = _inv.get("country_of_origin", {}) if isinstance(_inv, dict) else {}
            _origin = str(_coo.get("value", "") if isinstance(_coo, dict) else _coo or "").strip().upper()
            if _origin:
                _origin_checks = compliance_engine.check_origin_rules(extracted_data, _origin) or []
                compliance_checks.extend(_origin_checks)
                logger.info(f"[OriginRules] {len(_origin_checks)} checks for origin={_origin}")
            else:
                logger.info("[OriginRules] country_of_origin not found in invoice, skipping")
        except Exception as e:
            _step_fail("OriginRules", e)

# ---- STEP 5: HS SEMANTIC ENGINE ----
    hs_error: Optional[Dict[str, Any]] = None
    if hs_semantic and hasattr(hs_semantic, "verify_hs_semantics"):
        try:
            inv = extracted_data.get("invoice", {})
            gd = inv.get("goods_description", {}) if isinstance(inv, dict) else {}
            hc = inv.get("hs_code", {}) if isinstance(inv, dict) else {}
            goods_desc = gd.get("value", "") if isinstance(gd, dict) else ""
            hs_code = hc.get("value", "") if isinstance(hc, dict) else ""
            hs_error = hs_semantic.verify_hs_semantics(
                goods_desc or "", hs_code or "", destination_country
            )
        except Exception as e:
            logger.error(f"HS semantic engine failed: {e}")

    # ---- CRITICAL: MERGE ERRORS (CrossMatch + Compliance + HS Semantic) ----
    merged_errors: List[Dict[str, Any]] = []
    merged_errors.extend(cross_res.get("errors", []))

    for c in compliance_checks:
        status = c.get("status", "")
        if status in ("CRITICAL_FAIL", "WARNING", "INFO", "UNKNOWN"):
            merged_errors.append({
                "type": "WARNING" if status == "UNKNOWN" else status,
                "field": c.get("name", "Compliance"),
                "message": c.get("message", ""),
            })

    if isinstance(hs_error, dict) and hs_error:
        merged_errors.append(hs_error)

    # ---- EXECUTIVE SUMMARY (EXACT FORMULA FROM SPEC) ----
    final_failures = len([e for e in merged_errors if e.get("type") == "CRITICAL_FAIL"])
    final_warnings = len([e for e in merged_errors if e.get("type") in ("WARNING", "INFO")])
    final_passed = (
        cross_res.get("executive_summary", {}).get("passed", 0)
        + len([c for c in compliance_checks if c.get("status") == "PASS"])
    )

    # ---- DETERMINE OVERALL STATUS ----
    if final_failures > 0:
        overall = "FAILED"
    elif final_warnings > 0:
        overall = "REVIEW"
    else:
        overall = "PASSED"

    # ---- DETERMINISTIC RISK SCORE (No AI Math) ----
    risk_score = min(100, final_failures * 30 + final_warnings * 5)

    # ---- DETERMINISTIC CONFIDENCE ----
    if overall == "FAILED":
        confidence = 0.0
    elif overall == "REVIEW":
        confidence = 0.6
    else:
        confidence = 0.95

    # ---- STEP 6: AI REVIEWER (last, may fail gracefully) ----
    detected_language = _detect_language(all_text)
    ai_review_text = ""
    if ai_reviewer and hasattr(ai_reviewer, "generate_review"):
        try:
            ai_review_text = ai_reviewer.generate_review(
                extracted_data,
                {"checks": compliance_checks, "overall": overall},
                cross_res,
                detected_language,
                parsed_count,
                destination_country,
            )
            if not isinstance(ai_review_text, str) or not ai_review_text.strip():
                ai_review_text = ""
        except Exception as e:
            logger.error(f"AI reviewer failed: {e}")
            ai_review_text = ""

    if not ai_review_text:
        ai_review_text = (
            f"Analysis {overall}. Passed: {final_passed}, "
            f"Warnings: {final_warnings}, Failures: {final_failures}. "
            f"Risk Score: {risk_score}/100."
        )

    # ---- EXACT JSON OUTPUT CONTRACT ----
    return {
        "analysis_id": analysis_id,
        "overall": overall,
        "confidence": confidence,
        "ai_review": ai_review_text,
        "detected_language": detected_language,
        "documents_count": parsed_count,
        "extracted": extracted_data,
        "compliance": compliance_checks,
        "cross_match": {
            "overall_status": overall,
            "executive_summary": {
                "passed": final_passed,
                "warnings": final_warnings,
                "failures": final_failures,
            },
            "checks": cross_res.get("checks", []),
            "errors": merged_errors,
        },
        "risk_score": risk_score,
    }
