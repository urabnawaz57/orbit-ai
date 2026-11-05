# File: backend/services/audit_ai.py
# Purpose: AI Docs audit chain (SHA-256, UNCITRAL MLETR compliant)
# Version: 1.0.0
# Dependencies: hashlib, json, logging, datetime

import hashlib
import json
import logging
from datetime import datetime, timezone

logger = logging.getLogger(__name__)

# SHA-256 = FIPS 180-4. 64 hex chars.
GENESIS_HASH = "0" * 64

ACTION_ANALYSIS_STARTED = "ai_docs.analysis_started"
ACTION_ANALYSIS_COMPLETED = "ai_docs.analysis_completed"
ACTION_VALIDATION_FAILED = "ai_docs.validation_failed"
ACTION_VALIDATION_PASSED = "ai_docs.validation_passed"
ACTION_HS_ENRICHED = "ai_docs.hs_enriched"
ACTION_FORGERY_CHECKED = "ai_docs.forgery_checked"
ACTION_PROMPT_HARDENED = "ai_docs.prompt_hardened"
ACTION_USER_CONFIRMED = "ai_docs.user_confirmed"
ACTION_USER_REJECTED = "ai_docs.user_rejected"


def _canonical_json(obj):
    """Canonical JSON (RFC 8785 JCS simplified: sorted keys, no whitespace)."""
    return json.dumps(obj, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False, default=str)


def compute_hash(entry_without_hash):
    """SHA-256 over canonical JSON. Returns 64-char hex string."""
    payload = _canonical_json(entry_without_hash)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _utc_iso():
    """RFC 3339 / ISO 8601 UTC timestamp with microseconds and Z."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def build_entry(action, actor_id=None, transaction_id=None, payload=None,
                previous_hash=GENESIS_HASH):
    """Create a new audit entry with SHA-256 hash chain link."""
    if not action or not isinstance(action, str):
        raise ValueError("action must be non-empty string")
    if previous_hash is None:
        previous_hash = GENESIS_HASH
    entry = {
        "action": action,
        "actor_id": actor_id,
        "transaction_id": transaction_id,
        "payload": payload or {},
        "previous_hash": previous_hash,
        "timestamp": _utc_iso(),
    }
    entry["hash"] = compute_hash(entry)
    return entry


def verify_entry(entry):
    """Recompute hash and compare. Returns (ok, message)."""
    if not isinstance(entry, dict):
        return False, "entry_not_dict"
    if "hash" not in entry:
        return False, "hash_missing"
    expected = entry["hash"]
    copy = {k: v for k, v in entry.items() if k != "hash"}
    computed = compute_hash(copy)
    if computed != expected:
        return False, "hash_mismatch"
    return True, "ok"


def verify_chain(entries, start_hash=None):
    """Verify chain integrity. Optionally start from a custom hash.
    If start_hash is None, assumes GENESIS_HASH for the first entry.
    """
    if entries is None:
        return False, ["entries_none"]
    if not isinstance(entries, list):
        return False, ["entries_not_list"]
    if len(entries) == 0:
        return True, []
    if start_hash is None:
        start_hash = GENESIS_HASH
    errors = []
    prev = start_hash
    for i, entry in enumerate(entries):
        ok, msg = verify_entry(entry)
        if not ok:
            errors.append("entry[{}]: {}".format(i, msg))
            continue
        if entry.get("previous_hash") != prev:
            errors.append("entry[{}]: previous_hash_break".format(i))
        prev = entry["hash"]
    return len(errors) == 0, errors


def audit_analysis_completed(actor_id, transaction_id, fields, validation,
                             hs_enrichment, risk_band,
                             previous_hash=GENESIS_HASH):
    payload = {
        "fields": fields or {},
        "validation": validation or {},
        "hs_enrichment": hs_enrichment,
        "risk_band": risk_band,
    }
    return build_entry(ACTION_ANALYSIS_COMPLETED, actor_id, transaction_id,
                       payload, previous_hash)


def audit_validation_failed(actor_id, transaction_id, errors,
                            previous_hash=GENESIS_HASH):
    return build_entry(ACTION_VALIDATION_FAILED, actor_id, transaction_id,
                       {"errors": errors or []}, previous_hash)


def audit_validation_passed(actor_id, transaction_id,
                            previous_hash=GENESIS_HASH):
    return build_entry(ACTION_VALIDATION_PASSED, actor_id, transaction_id,
                       {}, previous_hash)


def audit_hs_enriched(actor_id, transaction_id, hs_info, risk_band,
                      previous_hash=GENESIS_HASH):
    return build_entry(ACTION_HS_ENRICHED, actor_id, transaction_id,
                       {"hs_info": hs_info, "risk_band": risk_band},
                       previous_hash)


def audit_user_decision(actor_id, transaction_id, confirmed, reason=None,
                        previous_hash=GENESIS_HASH):
    action = ACTION_USER_CONFIRMED if confirmed else ACTION_USER_REJECTED
    payload = {"reason": reason} if reason else {}
    return build_entry(action, actor_id, transaction_id, payload, previous_hash)

def audit_forgery_checked(actor_id, transaction_id, forgery_result,
                         previous_hash=GENESIS_HASH):
    if not isinstance(forgery_result, dict):
        forgery_result = {"status": "REVIEW", "warnings": []}
    payload = {
        "status": forgery_result.get("status"),
        "score": forgery_result.get("score"),
        "warnings": forgery_result.get("warnings", []),
        "producer": forgery_result.get("producer"),
        "page_count": forgery_result.get("page_count"),
    }
    return build_entry(ACTION_FORGERY_CHECKED, actor_id,
                       transaction_id, payload, previous_hash)

def audit_prompt_hardened(actor_id, transaction_id, payload,
                          previous_hash=GENESIS_HASH):
    if not isinstance(payload, dict):
        payload = {}
    return build_entry(ACTION_PROMPT_HARDENED, actor_id,
                       transaction_id, payload, previous_hash)
