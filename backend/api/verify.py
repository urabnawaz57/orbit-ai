import logging

from fastapi import APIRouter, HTTPException

from backend.services import database_service

logger = logging.getLogger(__name__)
router = APIRouter()


@router.get("/{analysis_id}")
async def verify_report(analysis_id: str):
    try:
        record = database_service.get_verification_record(analysis_id)
        if not record:
            raise HTTPException(status_code=404, detail="Report not found")

        report = record.get("masked_9_columns") or {}
        overall = str(record.get("status") or report.get("status") or "REVIEW").upper()
        verdict = {
            "PASSED": "PASSED",
            "PASS": "PASSED",
            "WARNING": "REVIEW",
            "REVIEW": "REVIEW",
            "FAILED": "FAILED",
            "FAIL": "FAILED",
        }.get(overall, "REVIEW")
        hash_value = record.get("verification_hash")
        if not hash_value:
            raise HTTPException(status_code=503, detail="Report integrity hash unavailable")

        return {
            "status": "AUTHENTIC",
            "analysis_id": record.get("analysis_id") or analysis_id,
            "hash": hash_value,
            "timestamp": record.get("created_at"),
            "document_count": int(report.get("documents_count") or len(report.get("doc_types_checked") or [])),
            "document_types": report.get("doc_types_checked") or [],
            "verdict": verdict,
            "risk_score": str(record.get("risk_score", 0)),
            "summary_counts": report.get("summary_counts") or {
                "passed": 0, "warnings": 0, "failures": 0,
            },
            "rule_findings": report.get("rule_findings") or [],
        }
    except HTTPException:
        raise
    except Exception:
        logger.exception("Public report verification failed")
        raise HTTPException(status_code=503, detail="Verification service unavailable")
