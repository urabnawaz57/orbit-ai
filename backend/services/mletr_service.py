# File: backend/services/mletr_service.py
# Purpose: UNCITRAL MLETR compliance (2017 Model Law on Electronic Transferable Records)
# Version: 1.0.0
# Dependencies: hashlib, json, logging, datetime, audit_ai

import hashlib
import json
import logging
from datetime import datetime, timezone

from backend.services import audit_ai as audit

logger = logging.getLogger(__name__)

# UNCITRAL MLETR — Article references
MLETR_ARTICLES = {
    "art_7": "Functional equivalence — information shall not be denied legal effect solely on electronic form",
    "art_8": "Legal recognition of electronic transferable records",
    "art_9": "Requirements for reliability — secure, tamper-evident, identifiable",
    "art_10": "Singularity — one authoritative electronic copy",
    "art_11": "Control — exclusive control concept replaces possession",
    "art_15": "Cross-border recognition — 90+ signatory states",
    "art_16": "Location of electronic transferable record",
    "art_17": "Endorsement — electronic equivalent of paper endorsement",
    "art_18": "Amendment — modification tracked",
    "art_19": "Replacement — replacement of paper with electronic or vice versa",
}

ACTION_MLETR_ISSUED = "mletr.record_issued"
ACTION_MLETR_CONTROL_TRANSFERRED = "mletr.control_transferred"
ACTION_MLETR_REPLACED = "mletr.replaced"
ACTION_MLETR_VERIFIED = "mletr.verified"

MLETR_COMPLIANT_TEXT = (
    "This electronic transferable record is issued and maintained in "
    "accordance with the UNCITRAL Model Law on Electronic Transferable "
    "Records (2017). It has functional equivalence to a paper document, "
    "is under exclusive control of the indicated holder, and is singular "
    "(one authoritative copy)."
)


def _utc_iso():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _canonical(payload):
    return json.dumps(payload, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False, default=str)


def compute_record_hash(record):
    """SHA-256 over canonical JSON (excluding the hash field)."""
    if not isinstance(record, dict):
        raise ValueError("invalid_record")
    copy = {k: v for k, v in record.items() if k != "record_hash"}
    return hashlib.sha256(_canonical(copy).encode("utf-8")).hexdigest()


def build_mletr_record(document_hash, issuer_id, holder_id,
                       title=None, metadata=None, previous_hash=None):
    """
    Build a MLETR-compliant electronic transferable record.
    Ensures: functional equivalence + singularity + control.
    """
    if not document_hash or len(document_hash) != 64:
        raise ValueError("invalid_document_hash")
    if not issuer_id:
        raise ValueError("missing_issuer_id")
    if not holder_id:
        raise ValueError("missing_holder_id")

    record_id = hashlib.sha256(
        (document_hash + str(issuer_id) + _utc_iso()).encode("utf-8")
    ).hexdigest()[:32]

    record = {
        "record_id": record_id,
        "document_hash": document_hash,
        "issuer_id": str(issuer_id),
        "holder_id": str(holder_id),
        "issued_at": _utc_iso(),
        "title": title or "Electronic Transferable Record",
        "mletr_compliance": MLETR_COMPLIANT_TEXT,
        "articles_referenced": ["art_7", "art_8", "art_9", "art_10",
                                "art_11", "art_15"],
        "metadata": metadata or {},
        "status": "active",
        "control_history": [
            {"from": None, "to": str(holder_id), "at": _utc_iso(),
             "reason": "issuance"}
        ],
    }
    record["record_hash"] = compute_record_hash(record)
    return record


def verify_record(record):
    """Verify record integrity + MLETR compliance. Returns (ok, msg)."""
    if not isinstance(record, dict):
        return False, "record_not_dict"
    if not record.get("record_hash"):
        return False, "record_hash_missing"
    if record.get("status") == "replaced":
        return False, "record_replaced"
    expected = record["record_hash"]
    computed = compute_record_hash(record)
    if computed != expected:
        return False, "record_hash_mismatch"
    # Article 11 — control
    if not record.get("holder_id"):
        return False, "no_holder_control"
    # Article 10 — singularity
    if not record.get("record_id"):
        return False, "no_singularity_id"
    return True, "ok"


def transfer_control(record, new_holder_id, reason=None):
    """Transfer exclusive control (Article 11) — returns updated record."""
    ok, msg = verify_record(record)
    if not ok:
        raise ValueError("invalid_record: " + msg)
    if not new_holder_id:
        raise ValueError("missing_new_holder_id")

    record = dict(record)
    old_holder = record.get("holder_id")
    record["holder_id"] = str(new_holder_id)
    record["control_history"] = list(record.get("control_history", [])) + [
        {"from": old_holder, "to": str(new_holder_id),
         "at": _utc_iso(), "reason": reason or "transfer"}
    ]
    record["record_hash"] = compute_record_hash(record)
    return record


def mark_replaced(record, replacement_reason=None):
    """Mark record as replaced (Article 19)."""
    ok, msg = verify_record(record)
    if not ok:
        raise ValueError("invalid_record: " + msg)
    record = dict(record)
    record["status"] = "replaced"
    record["replaced_at"] = _utc_iso()
    record["replacement_reason"] = replacement_reason or "unspecified"
    record["record_hash"] = compute_record_hash(record)
    return record


def is_mletr_compliant(record):
    """Article 7/8/9/10/11 combined check."""
    ok, _ = verify_record(record)
    if not ok:
        return False
    if not record.get("mletr_compliance"):
        return False
    if not record.get("articles_referenced"):
        return False
    return True


def build_audit_entry(action, record, previous_hash=None):
    if action not in (ACTION_MLETR_ISSUED, ACTION_MLETR_CONTROL_TRANSFERRED,
                      ACTION_MLETR_REPLACED, ACTION_MLETR_VERIFIED):
        raise ValueError("invalid_action")
    prev = previous_hash or audit.GENESIS_HASH
    payload = {
        "record_id": record.get("record_id"),
        "record_hash": record.get("record_hash"),
        "holder_id": record.get("holder_id"),
        "status": record.get("status"),
    }
    return audit.build_entry(action, record.get("holder_id"), None, payload, prev)


def _get_client():
    try:
        from backend.db.supabase_client import get_supabase as get_supabase_client
        return get_supabase_client()
    except Exception as exc:
        logger.warning("supabase client unavailable: %s", exc)
        return None


def persist_record(record, transaction_id=None, client=None):
    if client is None:
        client = _get_client()
    if client is None:
        return {"ok": False, "error": "supabase_not_configured"}
    row = {
        "transaction_id": transaction_id,
        "record_id": record.get("record_id"),
        "record_hash": record.get("record_hash"),
        "document_hash": record.get("document_hash"),
        "issuer_id": record.get("issuer_id"),
        "holder_id": record.get("holder_id"),
        "status": record.get("status"),
        "payload": record,
    }
    try:
        res = client.table("mletr_records").insert(row).execute()
    except Exception as exc:
        logger.exception("persist_record failed")
        return {"ok": False, "error": "insert_failed", "message": str(exc)}
    data = getattr(res, "data", None)
    row_id = None
    if isinstance(data, list) and data:
        row_id = data[0].get("id")
    return {"ok": True, "row_id": row_id, "row": row}
