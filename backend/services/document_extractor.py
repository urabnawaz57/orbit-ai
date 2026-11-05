# File: backend/services/document_extractor.py
# Purpose: Extract 24 trade fields, validate (ISO/WCO/UN), enrich HS code
# Version: 1.1.0
# Dependencies: json, logging, llm_client, validators, hs_code_service

import json
import logging

from backend.services.llm_client import call_llm
from backend.services.schema_constrained_extractor import (
    enforce_schema, get_strict_system_prompt,
)
from backend.services.line_items_validator import validate_line_items
from backend.services.language_detection_service import detect_language
from backend.services.universal_parsers import parse_all
from backend.services.prompt_injection_defense import harden, build_audit_payload
from backend.services.validators import validate_fields
from backend.services.hs_code_service import lookup_hs_code, classify_risk_band

logger = logging.getLogger(__name__)

MAX_CONTEXT_CHARS = 6000

REQUIRED_FIELDS = [
    "document_identifier", "document_issue_date", "document_type_code",
    "document_currency_code", "seller_name", "seller_address", "buyer_name",
    "buyer_address", "consignee_name", "notify_party_name", "goods_description",
    "hs_code", "quantity", "unit_of_measure", "gross_weight", "net_weight",
    "number_of_packages", "package_type_code", "invoice_line_amount",
    "total_invoice_amount", "incoterms", "port_of_loading",
    "port_of_discharge", "transport_mode_code",
]

NUMERIC_FIELDS = {
    "quantity", "gross_weight", "net_weight",
    "number_of_packages", "invoice_line_amount", "total_invoice_amount",
}

SYSTEM_PROMPT = (
    "You are a strict JSON extraction API for international trade documents. "
    "Return ONLY valid JSON with no markdown, no explanation, no code fences. "
    "If a field is not present in the document, set its value to null."
)


def _build_prompt(raw_text, lang_info=None):
    fields_list = "\n".join('- ' + f for f in REQUIRED_FIELDS)
    parts = ["Extract the following 24 fields from the document below."]
    parts.append("Return ONLY a JSON object with these exact keys:")
    parts.append(fields_list)
    if isinstance(lang_info, dict):
        lang = lang_info.get("lang")
        if lang and lang != "en":
            parts.append("Document language: " + str(lang))
            parts.append("Translate field values to English but preserve proper nouns.")
    parts.append("Document text:")
    parts.append(raw_text[:MAX_CONTEXT_CHARS])
    return "\n".join(parts)


def _strip_code_fence(text):
    t = text.strip()
    if t.startswith("```json"):
        t = t[7:]
    elif t.startswith("```"):
        t = t[3:]
    if t.endswith("```"):
        t = t[:-3]
    return t.strip()


def _coerce_numeric(fields):
    for k in NUMERIC_FIELDS:
        v = fields.get(k)
        if v is None or v == "":
            fields[k] = None
            continue
        try:
            if isinstance(v, str):
                v = v.replace(",", "").strip()
            fields[k] = float(v) if "." in str(v) else int(v)
        except (ValueError, TypeError):
            logger.warning("Could not coerce numeric field %s=%r", k, v)
            fields[k] = None
    return fields


def _normalize_fields(raw):
    if not isinstance(raw, dict):
        raise ValueError("LLM response is not a JSON object")
    normalized = {}
    for key in REQUIRED_FIELDS:
        v = raw.get(key)
        if isinstance(v, str):
            v = v.strip()
            if v == "" or v.lower() in ("null", "none", "n/a", "-"):
                v = None
        normalized[key] = v
    # NOTE: numeric coercion removed — parse_all() handles all international formats
    return normalized


def _enrich_hs(fields):
    """Add HS code chapter/section/risk info if hs_code is present."""
    hs = fields.get("hs_code")
    if not hs:
        return None
    try:
        return lookup_hs_code(hs)
    except Exception as exc:
        logger.warning("HS lookup failed: %s", exc)
        return None


async def extract_fields(raw_text):
    """Extract, validate, enrich 24 fields from raw text."""
    if not raw_text or not raw_text.strip():
        return {"ok": False, "error": "empty_text"}

    # ── Prompt injection defense (ZTAgent-style) ──
    hardened = harden(raw_text, MAX_CONTEXT_CHARS)
    safe_text = hardened["sanitized"]
    injection_payload = build_audit_payload(hardened)

    # LANGUAGE DETECTION — pass hint to LLM
    try:
        lang_info = detect_language(safe_text)
    except Exception as exc:
        logger.warning("language detection failed: %s", exc)
        lang_info = {"lang": "en", "script": "latin", "confidence": 0.0,
                     "fallback": True}

    prompt = _build_prompt(safe_text, lang_info=lang_info)

    try:
        llm_result = await call_llm(prompt, system_prompt=get_strict_system_prompt())
    except Exception as exc:
        logger.exception("LLM call failed")
        return {"ok": False, "error": "llm_exception", "message": str(exc)}

    if not llm_result.get("ok"):
        return {"ok": False, "error": "llm_failed", "message": llm_result.get("error")}

    text = _strip_code_fence(llm_result.get("text", ""))

    try:
        parsed = json.loads(text)
        # SCHEMA ENFORCEMENT: alias -> canonical (24 fields)
        parsed = enforce_schema(parsed)
    except json.JSONDecodeError as exc:
        logger.warning("Invalid JSON from LLM: %s | raw=%r", exc, text[:200])
        return {"ok": False, "error": "invalid_json", "message": str(exc)}

    try:
        fields = _normalize_fields(parsed)
    except Exception as exc:
        logger.exception("Field normalization failed")
        return {"ok": False, "error": "normalize_failed", "message": str(exc)}

    # ═══ VALIDATION (ISO 4217, ISO 8601, WCO HS, UN/LOCODE, Incoterms 2020, etc.) ═══
    # UNIVERSAL PARSING (360-degree)
    parsed = parse_all(fields)
    fields = parsed['normalized']
    universal_errors = parsed['errors']

    validation_ok, validation_errors, cleaned = validate_fields(fields)

    # ═══ HS CODE ENRICHMENT (WCO chapters + risk band) ═══
    hs_info = _enrich_hs(cleaned)
    risk_band = classify_risk_band(cleaned.get("hs_code")) if cleaned.get("hs_code") else None

    # LINE ITEMS VALIDATION (sum == total, qty*price == amount)
    line_items_check = None
    try:
        if isinstance(cleaned, dict) and isinstance(cleaned.get("line_items"), list):
            line_items_check = validate_line_items(
                cleaned["line_items"],
                cleaned.get("total_invoice_amount"),
                cleaned.get("quantity"),
            )
    except Exception as exc:
        logger.warning("line_items_check failed: %s", exc)

    return {
        "ok": True,
        "provider": llm_result.get("provider"),
        "model": llm_result.get("model"),
        "fields": cleaned,
        "validation": {
            "ok": validation_ok,
            "errors": validation_errors,
        },
        "hs_enrichment": hs_info,
        "risk_band": risk_band,
        "universal_parse_errors": universal_errors,
        "prompt_injection": injection_payload,
        "line_items_check": line_items_check,
        "language": lang_info,
    }
