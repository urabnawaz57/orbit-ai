# File: backend/services/integration_service.py
# Purpose: Integrate AI Docs -> Compliance -> SafePay gate (no SafePay code change)
# Version: 1.0.0
# Dependencies: document_service, compliance_engine, audit_ai

import logging

from backend.services import audit_ai as audit
from backend.services.compliance_engine import (
    run_compliance_checks, ACTION_OVERRIDE,
)

logger = logging.getLogger(__name__)

ACTION_GATE_OPENED = "integration.safepay_gate_opened"
ACTION_GATE_BLOCKED = "integration.safepay_gate_blocked"
ACTION_GATE_REVIEW = "integration.safepay_gate_review"
ACTION_PIPELINE_STARTED = "integration.pipeline_started"


GATE_DECISION = {
    "CLEAR": "OPEN",
    "REVIEW": "REVIEW",
    "FLAGGED": "REVIEW",
    "BLOCKED": "BLOCKED",
}

ACTION_BY_DECISION = {
    "OPEN": ACTION_GATE_OPENED,
    "REVIEW": ACTION_GATE_REVIEW,
    "BLOCKED": ACTION_GATE_BLOCKED,
}


def decide_gate(compliance_overall):
    """Map compliance overall -> SafePay gate decision."""
    return GATE_DECISION.get(str(compliance_overall).upper(), "REVIEW")


def is_gate_open(compliance_result):
    if not isinstance(compliance_result, dict):
        return False
    return decide_gate(compliance_result.get("overall")) == "OPEN"


async def run_pipeline(ai_docs_result, transaction_id=None, user_id=None,
                       previous_hash=None, amount=None):
    """
    Full pipeline:
      AI Docs result (must be ok=true) -> Compliance (7 checks) ->
      SafePay gate decision (OPEN / REVIEW / BLOCKED).
    Returns dict with compliance + gate + audit chain.
    """
    if not isinstance(ai_docs_result, dict) or not ai_docs_result.get("ok"):
        raise ValueError("ai_docs_result_invalid")

    fields = ai_docs_result.get("fields") or {}
    if not fields:
        raise ValueError("ai_docs_fields_empty")

    if previous_hash is None:
        previous_hash = ai_docs_result.get("latest_hash") or audit.GENESIS_HASH

    started = audit.build_entry(
        ACTION_PIPELINE_STARTED, user_id, transaction_id,
        {"file_sha256": ai_docs_result.get("file_sha256")},
        previous_hash,
    )

    try:
        compliance = await run_compliance_checks(
            fields,
            transaction_id=transaction_id,
            user_id=user_id,
            amount=amount,
            previous_hash=started["hash"],
        )
    except Exception as exc:
        logger.exception("compliance check failed")
        raise ValueError("compliance_check_failed: " + str(exc))

    decision = decide_gate(compliance.get("overall"))
    action = ACTION_BY_DECISION[decision]

    gate_entry = audit.build_entry(
        action, user_id, transaction_id,
        {
            "decision": decision,
            "compliance_overall": compliance.get("overall"),
            "compliance_confidence": compliance.get("confidence"),
        },
        compliance.get("latest_hash", started["hash"]),
    )

    chain = [started] + compliance.get("audit_chain", []) + [gate_entry]
    chain_ok, chain_errors = audit.verify_chain(chain, start_hash=previous_hash)

    return {
        "ok": True,
        "gate": {
            "decision": decision,
            "reason": compliance.get("overall"),
            "is_open": decision == "OPEN",
        },
        "compliance": compliance,
        "audit_chain": chain,
        "audit_chain_valid": chain_ok,
        "audit_chain_errors": chain_errors,
        "latest_hash": gate_entry["hash"],
    }


def build_admin_gate_override(transaction_id, admin_user_id, reason,
                              previous_hash=None):
    if not reason or len(str(reason).strip()) < 5:
        raise ValueError("override_reason_too_short")
    prev = previous_hash or audit.GENESIS_HASH
    return audit.build_entry(
        ACTION_OVERRIDE, admin_user_id, transaction_id,
        {"reason": str(reason).strip(), "scope": "safepay_gate"},
        prev,
    )
