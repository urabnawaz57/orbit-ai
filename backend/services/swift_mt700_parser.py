# File: backend/services/swift_mt700_parser.py
# Purpose: SWIFT MT700/MT760/MT799 Letter of Credit parser (ISO 15022)
# Version: 1.0.0
# Dependencies: logging, re, typing

import re
import logging
from typing import Dict, List, Optional, Any

logger = logging.getLogger(__name__)

TAG_RE = re.compile(r"^:(\d{2}[A-Z]?):(.*)$", re.MULTILINE)

TAG_NAMES = {
    "20": "transaction_reference", "21": "related_reference", "23": "purpose",
    "27": "sequence_total", "31C": "date_of_issue", "31D": "expiry_date",
    "32B": "amount_currency", "39A": "amount_tolerance", "39B": "max_credit_amount",
    "39C": "additional_amounts", "40A": "form_of_doc_credit", "40E": "applicable_rules",
    "40F": "applicable_rules_alt", "41A": "available_with", "41D": "available_with_alt",
    "42C": "drafts_at", "42M": "mixed_payment", "42P": "deferred_payment",
    "43P": "partial_shipment", "43T": "transshipment", "44A": "place_of_taking",
    "44B": "final_destination", "44C": "latest_ship_date", "44D": "ship_period",
    "44E": "port_of_loading", "44F": "port_of_discharge", "45A": "goods_description",
    "46A": "documents_required", "47A": "additional_conditions",
    "48": "period_for_presentation", "49": "confirmation_instructions",
    "50": "applicant", "59": "beneficiary", "71B": "charges",
    "71D": "charges_alt", "72": "sender_to_receiver_info", "78": "instructions_to_bank",
}

def _parse_tags(text):
    return {m.group(1): m.group(2).strip() for m in TAG_RE.finditer(text)}

def parse_mt700(message):
    try:
        if not message or not isinstance(message, str):
            return {"valid": False, "reason": "empty_message"}
        tags = _parse_tags(message)
        if not tags:
            return {"valid": False, "reason": "no_swift_tags"}
        result: Dict[str, Any] = {"valid": True, "raw_tags": tags, "fields": {}}
        for tag, val in tags.items():
            key = TAG_NAMES.get(tag, f"tag_{tag}")
            result["fields"][key] = val
        if "32B" in tags:
            m = re.match(r"([A-Z]{3})([\d,]+)", tags["32B"])
            if m:
                result["currency"] = m.group(1)
                result["amount"] = int(m.group(2).replace(",", ""))
        if "45A" in tags:
            result["goods_description"] = tags["45A"]
        if "46A" in tags:
            result["documents_required"] = [d.strip() for d in tags["46A"].split("\n") if d.strip()]
        if "47A" in tags:
            result["additional_conditions"] = [c.strip() for c in tags["47A"].split("\n") if c.strip()]
        return result
    except Exception as e:
        logger.error("MT700 parse failed: %s", e, exc_info=True)
        return {"valid": False, "reason": str(e)}

def parse_any(message):
    try:
        if not message or not isinstance(message, str):
            return {"valid": False, "reason": "empty"}
        head = message[:200]
        if "MT700" in head or ":40A:" in message: return {**parse_mt700(message), "type": "MT700"}
        if "MT760" in head or ":23:" in head: return {**parse_mt700(message), "type": "MT760"}
        if "MT799" in head: return {"valid": True, "type": "MT799", "raw": message[:500]}
        return {**parse_mt700(message), "type": "UNKNOWN"}
    except Exception as e:
        logger.error("parse_any failed: %s", e, exc_info=True)
        return {"valid": False, "reason": str(e)}