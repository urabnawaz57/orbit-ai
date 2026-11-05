# File: backend/services/schema_constrained_extractor.py
# Purpose: JSON-schema-constrained LLM extraction (eliminates key mismatch)
# Version: 1.0.0
# Dependencies: json, jsonschema, logging

import json
import logging
import re
from typing import Any, Dict, List, Tuple

try:
    import jsonschema
    JSONSCHEMA_AVAILABLE = True
except ImportError:
    JSONSCHEMA_AVAILABLE = False

logger = logging.getLogger(__name__)

# Canonical 24 fields — LLM MUST return exactly these keys
REQUIRED_FIELDS = [
    "document_identifier", "document_issue_date", "document_type_code",
    "document_currency_code", "seller_name", "seller_address", "buyer_name",
    "buyer_address", "consignee_name", "notify_party_name", "goods_description",
    "hs_code", "quantity", "unit_of_measure", "gross_weight", "net_weight",
    "number_of_packages", "package_type_code", "invoice_line_amount",
    "total_invoice_amount", "incoterms", "port_of_loading",
    "port_of_discharge", "transport_mode_code",
]

# JSON Schema for the 24-field response
FIELD_SCHEMA = {
    "type": "object",
    "properties": {
        "document_identifier":       {"type": ["string", "null"]},
        "document_issue_date":       {"type": ["string", "null"]},
        "document_type_code":        {"type": ["string", "null"]},
        "document_currency_code":    {"type": ["string", "null"]},
        "seller_name":               {"type": ["string", "null"]},
        "seller_address":            {"type": ["string", "null"]},
        "buyer_name":                {"type": ["string", "null"]},
        "buyer_address":             {"type": ["string", "null"]},
        "consignee_name":            {"type": ["string", "null"]},
        "notify_party_name":         {"type": ["string", "null"]},
        "goods_description":         {"type": ["string", "null"]},
        "hs_code":                   {"type": ["string", "null"]},
        "quantity":                  {"type": ["number", "integer", "string", "null"]},
        "unit_of_measure":           {"type": ["string", "null"]},
        "gross_weight":              {"type": ["number", "integer", "string", "null"]},
        "net_weight":                {"type": ["number", "integer", "string", "null"]},
        "number_of_packages":        {"type": ["number", "integer", "string", "null"]},
        "package_type_code":         {"type": ["string", "null"]},
        "invoice_line_amount":       {"type": ["number", "integer", "string", "null"]},
        "total_invoice_amount":      {"type": ["number", "integer", "string", "null"]},
        "incoterms":                 {"type": ["string", "null"]},
        "port_of_loading":           {"type": ["string", "null"]},
        "port_of_discharge":         {"type": ["string", "null"]},
        "transport_mode_code":       {"type": ["string", "null"]},
        "line_items":                {"type": ["array", "null"]},
    },
    "required": REQUIRED_FIELDS,
    "additionalProperties": False,
}

# Aliases LLM might return — mapped to canonical
FIELD_ALIASES = {
    "invoice_number": "document_identifier",
    "invoice_no": "document_identifier",
    "invoice_id": "document_identifier",
    "reference": "document_identifier",
    "reference_code": "document_identifier",
    "date": "document_issue_date",
    "issue_date": "document_issue_date",
    "invoice_date": "document_issue_date",
    "currency": "document_currency_code",
    "currency_code": "document_currency_code",
    "seller": "seller_name",
    "exporter": "seller_name",
    "exporter_name": "seller_name",
    "vendor_name": "seller_name",
    "buyer": "buyer_name",
    "importer": "buyer_name",
    "importer_name": "buyer_name",
    "customer_name": "buyer_name",
    "consignee": "consignee_name",
    "notify_party": "notify_party_name",
    "description": "goods_description",
    "goods": "goods_description",
    "product_description": "goods_description",
    "hs": "hs_code",
    "hscode": "hs_code",
    "commodity_code": "hs_code",
    "qty": "quantity",
    "uom": "unit_of_measure",
    "unit": "unit_of_measure",
    "gross_wt": "gross_weight",
    "net_wt": "net_weight",
    "packages": "number_of_packages",
    "package_count": "number_of_packages",
    "package_type": "package_type_code",
    "amount": "total_invoice_amount",
    "total_amount": "total_invoice_amount",
    "invoice_amount": "total_invoice_amount",
    "total": "total_invoice_amount",
    "trade_terms": "incoterms",
    "loading_port": "port_of_loading",
    "pol": "port_of_loading",
    "discharge_port": "port_of_discharge",
    "pod": "port_of_discharge",
    "transport_mode": "transport_mode_code",
}

# System prompt enforcing strict schema
STRICT_SYSTEM_PROMPT = (
    "You are a JSON-only extraction API for international trade documents. "
    "Return ONLY a JSON object with EXACTLY these 24 keys (nothing else): "
    + ", ".join(REQUIRED_FIELDS) +
    ". Do NOT use synonyms. Do NOT add extra keys. "
    "If a field is not present in the document, set its value to null. "
    "No markdown, no explanation, no code fences."
)


def _alias_to_canonical(raw: Dict[str, Any]) -> Dict[str, Any]:
    """Map aliased keys to canonical names."""
    if not isinstance(raw, dict):
        return {}
    out = {}
    for k, v in raw.items():
        kl = str(k).lower().strip().replace(" ", "_").replace("-", "_")
        canonical = FIELD_ALIASES.get(kl, kl)
        if canonical in REQUIRED_FIELDS or canonical == "line_items":
            out[canonical] = v
        elif kl in REQUIRED_FIELDS:
            out[kl] = v
    return out


def _validate_against_schema(payload: Dict[str, Any]) -> Tuple[bool, List[str]]:
    if not JSONSCHEMA_AVAILABLE:
        # Basic validation fallback
        missing = [k for k in REQUIRED_FIELDS if k not in payload]
        return (len(missing) == 0), missing
    try:
        jsonschema.validate(instance=payload, schema=FIELD_SCHEMA)
        return True, []
    except jsonschema.ValidationError as exc:
        return False, [str(exc)[:200]]
    except Exception as exc:
        return False, ["schema_error: " + str(exc)[:200]]


def enforce_schema(raw_parsed: Dict[str, Any]) -> Dict[str, Any]:
    """
    Public entry: takes LLM JSON, returns canonical 24-field dict.
    Every key present, unknown keys dropped, aliases resolved.
    """
    aliased = _alias_to_canonical(raw_parsed)
    out = {}
    for k in REQUIRED_FIELDS:
        v = aliased.get(k)
        if isinstance(v, str) and v.strip().lower() in ("", "null", "none", "n/a", "-", "na"):
            v = None
        out[k] = v
    if "line_items" in aliased and isinstance(aliased["line_items"], list):
        out["line_items"] = aliased["line_items"]
    return out


def get_strict_system_prompt() -> str:
    return STRICT_SYSTEM_PROMPT


def field_alias_count() -> int:
    return len(FIELD_ALIASES)


def schema_available() -> bool:
    return JSONSCHEMA_AVAILABLE