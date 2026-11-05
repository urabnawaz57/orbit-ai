# File: backend/services/document_service.py
# Purpose: Orchestrate PDF -> parser -> extractor -> validators -> audit chain
# Version: 1.0.0
# Dependencies: document_parser, document_extractor, combined_validator, audit_ai

import hashlib
import logging

from backend.services.document_parser import extract_text_from_pdf
from backend.services.document_metadata import extract_metadata
from backend.services.forgery_detection_service import detect_forgery
from backend.services.document_extractor import extract_fields
from backend.services.combined_validator import combined_validate
from backend.services import audit_ai as audit

logger = logging.getLogger(__name__)

ALLOWED_DOC_TYPES = {"commercial_invoice", "packing_list", "bill_of_lading"}
MAX_DOCS = 5
MIN_DOCS = 2


def compute_sha256(file_bytes):
    if not file_bytes:
        raise ValueError("empty_file")
    return hashlib.sha256(file_bytes).hexdigest()


async def analyze_document(file_bytes, user_id=None, transaction_id=None,
                           doc_type=None, previous_hash=None):
    """Full single-document pipeline with audit chain."""
    if not file_bytes:
        return {"ok": False, "error": "empty_file"}

    if doc_type is not None and doc_type not in ALLOWED_DOC_TYPES:
        return {"ok": False, "error": "invalid_doc_type",
                "allowed": sorted(ALLOWED_DOC_TYPES)}

    if previous_hash is None:
        previous_hash = audit.GENESIS_HASH

    try:
        file_sha256 = compute_sha256(file_bytes)
    except Exception as exc:
        return {"ok": False, "error": "sha256_failed", "message": str(exc)}

    # PDF METADATA + SCAN DETECTION
    try:
        pdf_meta = extract_metadata(file_bytes)
    except Exception as exc:
        logger.warning('metadata extraction failed: %s', exc)
        pdf_meta = {'ok': False, 'error': str(exc)[:200]}

    try:
        raw_text = extract_text_from_pdf(file_bytes)
    except Exception as exc:
        logger.warning("parse failed: %s", exc)
        return {"ok": False, "error": "parse_failed",
                "message": str(exc), "file_sha256": file_sha256}

    try:
        extraction = await extract_fields(raw_text)
    except Exception as exc:
        logger.exception("extraction crashed")
        return {"ok": False, "error": "extraction_exception",
                "message": str(exc), "file_sha256": file_sha256}

    if not extraction.get("ok"):
        return {"ok": False, "error": "extraction_failed",
                "message": extraction.get("error"),
                "file_sha256": file_sha256}

    fields = extraction.get("fields", {})
    validation = extraction.get("validation", {"ok": False, "errors": []})
    hs_enrichment = extraction.get("hs_enrichment")
    risk_band = extraction.get("risk_band")

    chain = []
    if validation.get("ok"):
        entry = audit.audit_validation_passed(user_id, transaction_id, previous_hash)
    else:
        entry = audit.audit_validation_failed(user_id, transaction_id,
                                              validation.get("errors", []),
                                              previous_hash)
    chain.append(entry)

    entry2 = audit.audit_analysis_completed(user_id, transaction_id, fields,
                                            validation, hs_enrichment, risk_band,
                                            entry["hash"])
    chain.append(entry2)

    if hs_enrichment:
        entry3 = audit.audit_hs_enriched(user_id, transaction_id, hs_enrichment,
                                         risk_band, entry2["hash"])
        chain.append(entry3)

    # ── Prompt hardening audit (from extractor) ──
    injection_payload = extraction.get("prompt_injection") if isinstance(extraction, dict) else None
    if injection_payload:
        last_hash = chain[-1]["hash"]
        hard_entry = audit.audit_prompt_hardened(user_id, transaction_id,
                                                 injection_payload, last_hash)
        chain.append(hard_entry)

    # ── Forgery detection (metadata + SHA-256 dup) ──
    try:
        forgery = detect_forgery(file_bytes)
    except Exception as exc:
        logger.warning("forgery detection failed: %s", exc)
        forgery = {"status": "REVIEW", "score": 0.0,
                   "warnings": ["forgery_check_error"],
                   "reason": str(exc)}

    last_entry_hash = chain[-1]["hash"]
    forgery_entry = audit.audit_forgery_checked(
        user_id, transaction_id, forgery, last_entry_hash
    )
    chain.append(forgery_entry)

    chain_ok, chain_errors = audit.verify_chain(chain)

    return {
        "ok": True,
        "file_sha256": file_sha256,
        "doc_type": doc_type,
        "raw_text_length": len(raw_text),
        "fields": fields,
        "validation": validation,
        "hs_enrichment": hs_enrichment,
        "risk_band": risk_band,
        "audit_chain": chain,
        "audit_chain_valid": chain_ok,
        "audit_chain_errors": chain_errors,
        "forgery": forgery,
        "pdf_metadata": pdf_meta,
        "latest_hash": chain[-1]["hash"],
    }


async def analyze_multiple(files, user_id=None, transaction_id=None):
    """Analyze multiple documents + run combined validation."""
    if not files or not isinstance(files, list):
        return {"ok": False, "error": "no_files"}
    if len(files) < MIN_DOCS:
        return {"ok": False, "error": "at_least_2_files"}
    if len(files) > MAX_DOCS:
        return {"ok": False, "error": "too_many_files", "max": MAX_DOCS}

    results = []
    all_fields = []
    prev = audit.GENESIS_HASH

    for item in files:
        if not isinstance(item, dict):
            results.append({"ok": False, "error": "bad_item"})
            continue
        file_bytes = item.get("bytes")
        doc_type = item.get("doc_type")
        r = await analyze_document(file_bytes, user_id, transaction_id,
                                   doc_type, prev)
        results.append(r)
        if r.get("ok"):
            all_fields.append(r["fields"])
            prev = r["latest_hash"]

    if len(all_fields) < MIN_DOCS:
        return {"ok": False, "error": "not_enough_parsed",
                "parsed": len(all_fields), "results": results}

    try:
        validation = await combined_validate(all_fields)
    except Exception as exc:
        logger.exception("combined validation crashed")
        return {"ok": False, "error": "combined_validation_failed",
                "message": str(exc), "results": results}

    return {
        "ok": True,
        "documents": results,
        "combined_validation": validation,
        "latest_hash": prev,
    }
