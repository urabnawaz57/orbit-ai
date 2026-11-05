# File: backend/services/compliance_engine.py
# Purpose: Orchestrate 7 compliance checks (async sanctions + adverse media)
# Version: 3.0.0
# Dependencies: all compliance services + audit_ai

import logging
from backend.services import sanctions_service as ss
from backend.services import country_check as cc
from backend.services import dual_use_service as du
from backend.services import aml_service as aml
from backend.services import pep_service as pep
from backend.services import adverse_media as adv
from backend.services import adverse_media_live as adv_live
from backend.services import export_control as ec
from backend.services import audit_ai as audit

logger = logging.getLogger(__name__)

CHECK_NAMES = [
    "sanctions", "country", "dual_use", "aml",
    "pep", "adverse_media", "export_control",
]

ACTION_CHECK_STARTED = "compliance.check_started"
ACTION_CHECK_COMPLETED = "compliance.check_completed"
ACTION_OVERRIDE = "compliance.override"

_STATUS_WEIGHTS = {
    "CLEAR": 1.0, "REVIEW": 0.7, "FLAGGED": 0.4,
    "MATCH": 0.0, "BLOCKED": 0.0,
}


def _safe(fn, default, label):
    try:
        return fn()
    except Exception as exc:
        logger.warning("%s failed: %s", label, exc)
        d = dict(default)
        d["error"] = str(exc)
        return d


async def _safe_async(coro_fn, arg, default, label):
    try:
        return await coro_fn(arg)
    except Exception as exc:
        logger.warning("%s async failed: %s", label, exc)
        d = dict(default)
        d["error"] = str(exc)
        return d


def _aggregate(results):
    s = (results.get("sanctions") or {}).get("overall", "REVIEW")
    c = (results.get("country") or {}).get("overall", "REVIEW")
    d = (results.get("dual_use") or {}).get("overall", "REVIEW")
    a = (results.get("aml") or {}).get("overall", "REVIEW")
    p = (results.get("pep") or {}).get("overall", "REVIEW")
    m = (results.get("adverse_media") or {}).get("overall", "REVIEW")
    e = (results.get("export_control") or {}).get("status", "REVIEW")

    if s == "MATCH" or c == "BLOCKED" or e == "BLOCKED":
        overall = "BLOCKED"
    elif d == "FLAGGED" or a == "FLAGGED" or m == "FLAGGED":
        overall = "FLAGGED"
    elif "REVIEW" in (s, c, d, a, p, m, e):
        overall = "REVIEW"
    else:
        overall = "CLEAR"

    scores = [_STATUS_WEIGHTS.get(x, 0.5) for x in (s, c, d, a, p, m, e)]
    confidence = round(sum(scores) / len(scores) * 100.0, 2)
    return overall, confidence


async def run_compliance_checks(fields, transaction_id=None, user_id=None,
                                amount=None, history=None, previous_hash=None):
    if not isinstance(fields, dict):
        raise ValueError("fields must be dict")
    if previous_hash is None:
        previous_hash = audit.GENESIS_HASH

    amt = amount if amount is not None else fields.get("total_invoice_amount")
    buyer_cc = _safe(lambda: cc.extract_country(fields.get("buyer_address")),
                     None, "extract_buyer_country")
    seller_cc = _safe(lambda: cc.extract_country(fields.get("seller_address")),
                      None, "extract_seller_country")

    # ── Sync checks (deterministic Python) ──
    results = {
        "sanctions": None,
        "country": _safe(lambda: cc.check_parties(fields),
                         {"overall": "REVIEW", "parties": {}}, "country"),
        "dual_use": _safe(lambda: du.check_document(fields),
                          {"overall": "REVIEW", "results": []}, "dual_use"),
        "aml": _safe(lambda: aml.analyze(amt, transaction_history=history),
                     {"overall": "CLEAR", "signals": []}, "aml"),
        "pep": _safe(lambda: pep.screen_parties(fields),
                     {"overall": "CLEAR", "parties": {}}, "pep"),
        "adverse_media": None,
        "export_control": _safe(lambda: ec.export_control_check(
            fields.get("hs_code"), buyer_cc, seller_cc),
            {"status": "REVIEW"}, "export_control"),
    }

    # ── Async: sanctions (live + fallback) ──
    try:
        if hasattr(ss, "screen_parties_async"):
            results["sanctions"] = await ss.screen_parties_async(fields)
        else:
            results["sanctions"] = ss.screen_parties(fields)
    except Exception as exc:
        logger.warning("sanctions async failed: %s", exc)
        try:
            results["sanctions"] = ss.screen_parties(fields)
        except Exception:
            results["sanctions"] = {"overall": "REVIEW", "parties": {}}

    # ── Async: adverse media (live + fallback) ──
    try:
        results["adverse_media"] = await adv_live.screen_parties(fields)
    except Exception as exc:
        logger.warning("adverse_media_live failed: %s", exc)
        try:
            results["adverse_media"] = adv.screen_parties(fields)
        except Exception:
            results["adverse_media"] = {"overall": "CLEAR", "parties": {}}

    overall, confidence = _aggregate(results)

    started = audit.build_entry(ACTION_CHECK_STARTED, user_id, transaction_id,
                                 {"field_count": len(fields)}, previous_hash)
    completed = audit.build_entry(ACTION_CHECK_COMPLETED, user_id, transaction_id,
                                   {"overall": overall, "confidence": confidence,
                                    "checks": results}, started["hash"])
    chain_ok, chain_errors = audit.verify_chain([started, completed])

    return {
        "overall": overall,
        "confidence": confidence,
        "checks": results,
        "total_checks": len(CHECK_NAMES),
        "audit_chain": [started, completed],
        "audit_chain_valid": chain_ok,
        "audit_chain_errors": chain_errors,
        "latest_hash": completed["hash"],
    }


def build_override_entry(transaction_id, user_id, reason, previous_hash=None):
    if not reason or not isinstance(reason, str) or len(reason.strip()) < 5:
        raise ValueError("override_reason_too_short")
    prev = previous_hash or audit.GENESIS_HASH
    return audit.build_entry(ACTION_OVERRIDE, user_id, transaction_id,
                             {"reason": reason.strip()}, prev)
