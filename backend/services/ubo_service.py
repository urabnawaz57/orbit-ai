# File: backend/services/ubo_service.py
# Purpose: UBO (Ultimate Beneficial Ownership) — FATF Recommendation 24
# Version: 1.0.0
# Dependencies: sanctions_service, pep_service, high_risk_jurisdictions, audit_ai

import logging
from datetime import datetime, timezone

from backend.services import sanctions_service as ss
from backend.services import pep_service as pep
from backend.services.high_risk_jurisdictions import check_jurisdiction
from backend.services import audit_ai as audit

logger = logging.getLogger(__name__)

UBO_THRESHOLD_PCT = 25.0   # FATF definition: >25% ownership
ACTION_UBO_CREATED = "ubo.record_created"
ACTION_UBO_SCREENED = "ubo.screened"
ACTION_UBO_VERIFIED = "ubo.verified"


def _utc_iso():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _get_client():
    try:
        from backend.db.supabase_client import get_supabase
        return get_supabase()
    except Exception as exc:
        logger.warning("supabase unavailable: %s", exc)
        return None


async def screen_ubo(shareholder_name, country_code=None):
    """
    Screen a single UBO: sanctions + PEP + jurisdiction.
    Returns { status, sanctions, pep, jurisdiction, risk_score }
    """
    if not shareholder_name or not isinstance(shareholder_name, str):
        return {"status": "REVIEW", "reason": "missing_name"}

    sanctions = await ss.screen_name_async(shareholder_name)
    pep_r = pep.screen_pep(shareholder_name)
    juris = check_jurisdiction(country_code) if country_code else {}

    scores = []
    # Sanctions
    s_status = sanctions.get("status")
    if s_status == "MATCH":
        scores.append(100)
    elif s_status == "REVIEW":
        scores.append(50)
    else:
        scores.append(0)
    # PEP
    if pep_r.get("status") == "MATCH":
        scores.append(80)
    elif pep_r.get("status") == "REVIEW":
        scores.append(40)
    else:
        scores.append(0)
    # Jurisdiction
    scores.append(juris.get("risk_score", 0))

    overall_score = max(scores) if scores else 0

    if overall_score >= 80:
        overall = "BLOCKED"
    elif overall_score >= 50:
        overall = "REVIEW"
    elif overall_score >= 25:
        overall = "WATCHLIST"
    else:
        overall = "CLEAR"

    return {
        "status": overall,
        "risk_score": overall_score,
        "sanctions": sanctions,
        "pep": pep_r,
        "jurisdiction": juris,
        "screened_at": _utc_iso(),
    }


async def create_ubo_record(user_id, company_name, shareholder_name,
                             ownership_pct, country_code=None,
                             source_of_funds=None):
    """
    Create a UBO record + auto-screen (sanctions + PEP + jurisdiction).
    Returns { ok, record, screening }
    """
    if not user_id:
        raise ValueError("missing_user_id")
    if not company_name or not shareholder_name:
        raise ValueError("missing_company_or_shareholder")
    try:
        pct = float(ownership_pct)
    except (ValueError, TypeError):
        raise ValueError("invalid_ownership_pct")
    if pct <= 0 or pct > 100:
        raise ValueError("ownership_pct_out_of_range")

    screening = await screen_ubo(shareholder_name, country_code)

    record = {
        "user_id": user_id,
        "company_name": company_name.strip(),
        "shareholder_name": shareholder_name.strip(),
        "shareholder_country": country_code.upper() if country_code else None,
        "ownership_pct": pct,
        "is_pep": screening["pep"].get("status") == "MATCH",
        "sanctions_check_status": {
            "CLEAR": "clear", "WATCHLIST": "clear", "REVIEW": "review",
            "BLOCKED": "match",
        }.get(screening["status"], "pending"),
        "sanctions_match_score": screening["sanctions"].get("score"),
        "sanctions_matched_name": screening["sanctions"].get("matched"),
        "source_of_funds": source_of_funds,
        "audit_hash": None,
    }

    entry = audit.build_entry(
        ACTION_UBO_CREATED, user_id, None,
        {"company": company_name, "shareholder": shareholder_name,
         "pct": pct, "screening_status": screening["status"]},
    )
    record["audit_hash"] = entry["hash"]

    return {"ok": True, "record": record, "screening": screening}


def is_ubo(ownership_pct):
    """FATF R.24: >= 25% = UBO."""
    try:
        return float(ownership_pct) >= UBO_THRESHOLD_PCT
    except (ValueError, TypeError):
        return False


def summarize_ownership(shareholders):
    """
    Given list of {name, pct}, identify UBOs, check total ownership.
    Returns {
        ubos (list), non_ubos (list), total_pct, missing_pct,
        warning (if total != 100)
    }
    """
    if not isinstance(shareholders, list):
        raise ValueError("shareholders_must_be_list")
    ubos, non_ubos = [], []
    total = 0.0
    for s in shareholders:
        if not isinstance(s, dict):
            continue
        pct = s.get("ownership_pct") or s.get("pct") or 0
        try:
            pct = float(pct)
        except (ValueError, TypeError):
            continue
        total += pct
        entry = {"name": s.get("shareholder_name") or s.get("name"),
                 "ownership_pct": pct}
        if is_ubo(pct):
            ubos.append(entry)
        else:
            non_ubos.append(entry)

    warning = None
    if total > 100.5:
        warning = "over_100_percent"
    elif total < 99.5:
        warning = "missing_" + str(round(100.0 - total, 2)) + "_percent"

    return {
        "ubos": ubos,
        "non_ubos": non_ubos,
        "total_pct": round(total, 2),
        "missing_pct": round(max(0.0, 100.0 - total), 2),
        "warning": warning,
        "ubo_threshold_pct": UBO_THRESHOLD_PCT,
    }