# File: backend/api/compliance.py
# Purpose: FastAPI endpoints for Compliance (with persistence)
# Version: 1.2.0
# Dependencies: fastapi, pydantic, compliance_engine, report_generator,
#               compliance_persistence_service, audit_ai

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Header, HTTPException, Response
from pydantic import BaseModel, Field

from backend.services.compliance_engine import (
    run_compliance_checks, build_override_entry, CHECK_NAMES,
)
from backend.services import audit_ai as audit
from backend.services.report_generator import generate_compliance_report
from backend.services import compliance_persistence_service as cps

router = APIRouter(prefix="/api/compliance", tags=["Compliance"])


class CheckRequest(BaseModel):
    fields: Dict[str, Any] = Field(default_factory=dict)
    amount: Optional[int] = None
    history: Optional[List[Any]] = None
    previous_hash: Optional[str] = None
    save: bool = True
    ai_docs_analysis_id: Optional[str] = None


class OverrideRequest(BaseModel):
    reason: str
    previous_hash: Optional[str] = None


class ReportRequest(BaseModel):
    result: Dict[str, Any] = Field(default_factory=dict)


@router.get("/health")
async def health():
    return {"ok": True, "service": "compliance", "version": "1.2.0"}


@router.get("/constants")
async def constants():
    return {
        "checks": CHECK_NAMES,
        "total_checks": len(CHECK_NAMES),
        "statuses": ["CLEAR", "REVIEW", "FLAGGED", "BLOCKED"],
        "audit_actions": [
            "compliance.check_started",
            "compliance.check_completed",
            "compliance.override",
        ],
    }


async def _run_and_optionally_save(req, transaction_id, user_id):
    try:
        result = await run_compliance_checks(
            req.fields,
            transaction_id=transaction_id,
            user_id=user_id,
            amount=req.amount,
            history=req.history,
            previous_hash=req.previous_hash,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    if req.save and transaction_id:
        save_res = cps.save_compliance_result(
            transaction_id, result,
            ai_docs_analysis_id=req.ai_docs_analysis_id,
            checked_by=user_id,
        )
        result["saved"] = bool(save_res.get("ok"))
        if not save_res.get("ok"):
            result["save_error"] = save_res.get("error")
    else:
        result["saved"] = False
    return result


@router.post("/check")
async def check_plain(req: CheckRequest,
                      x_user_id: Optional[str] = Header(None),
                      x_transaction_id: Optional[str] = Header(None)):
    if not req.fields:
        raise HTTPException(status_code=400, detail="empty_fields")
    return await _run_and_optionally_save(req, x_transaction_id, x_user_id)


@router.post("/check/{transaction_id}")
async def check_with_tx(transaction_id: str, req: CheckRequest,
                        x_user_id: Optional[str] = Header(None)):
    if not req.fields:
        raise HTTPException(status_code=400, detail="empty_fields")
    return await _run_and_optionally_save(req, transaction_id, x_user_id)


@router.post("/{transaction_id}/override")
async def override(transaction_id: str, req: OverrideRequest,
                   x_user_id: Optional[str] = Header(None)):
    try:
        entry = build_override_entry(transaction_id, x_user_id, req.reason,
                                     req.previous_hash)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    ok, errs = audit.verify_entry(entry)
    return {"ok": ok, "entry": entry,
            "verification_errors": ([] if ok else [errs])}


@router.post("/report")
async def report(req: ReportRequest):
    try:
        pdf_bytes = generate_compliance_report(req.result)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception:
        raise HTTPException(status_code=500, detail="report_generation_failed")
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition":
                "attachment; filename=orbit-compliance-report.pdf",
        },
    )


@router.get("/{transaction_id}/results")
async def get_results(transaction_id: str):
    try:
        row = cps.get_latest_compliance_result(transaction_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if row is None:
        return {"ok": True, "result": None,
                "message": "no_compliance_result_yet"}
    return {"ok": True, "result": row}
