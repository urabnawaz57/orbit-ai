# File: backend/api/ai_docs.py
# Purpose: FastAPI endpoints for AI Docs (7 routes with report + rate limit)
# Version: 1.1.0
# Dependencies: fastapi, pydantic, document_service, audit_ai,
#               report_generator, rate_limit_service

from typing import Any, Dict, List, Optional

from fastapi import (
    APIRouter, UploadFile, File, Form, Header, HTTPException, Response,
)
from pydantic import BaseModel, Field

try:
    from backend.services.document_service import (
        analyze_document, analyze_multiple, ALLOWED_DOC_TYPES,
    )
    _LEGACY_ANALYZER_AVAILABLE = True
except ModuleNotFoundError as exc:
    if exc.name != "backend.services.document_service":
        raise
    from backend.services.doc_type_detector import _KNOWN

    analyze_document = None
    analyze_multiple = None
    ALLOWED_DOC_TYPES = _KNOWN
    _LEGACY_ANALYZER_AVAILABLE = False
from backend.services import audit_ai as audit
from backend.services.report_generator import generate_ai_docs_report
from backend.services.rate_limit_service import (
    check_and_increment as _rate_check, get_usage as _rate_usage,
)

router = APIRouter(prefix="/api/ai-docs", tags=["AI Docs"])

MAX_SIZE_MB = 20
MAX_SIZE_BYTES = MAX_SIZE_MB * 1024 * 1024
MAX_FILES = 6


class ConfirmRequest(BaseModel):
    confirmed: bool
    reason: Optional[str] = None
    previous_hash: Optional[str] = None


class ReportRequest(BaseModel):
    result: Dict[str, Any] = Field(default_factory=dict)


def _validate_doc_type(dt: str) -> None:
    if dt not in ALLOWED_DOC_TYPES:
        raise HTTPException(status_code=400,
                            detail="invalid_doc_type: " + str(dt))


def _require_legacy_analyzer() -> None:
    if not _LEGACY_ANALYZER_AVAILABLE:
        raise HTTPException(
            status_code=503,
            detail="legacy AI Docs analysis service is unavailable")


def _enforce_rate(user_id: Optional[str], size_bytes: int) -> None:
    if not user_id:
        return
    rl = _rate_check(user_id, size_bytes)
    if not rl.get("ok"):
        raise HTTPException(status_code=429, detail=rl.get("error"))


async def _read_and_check(f: UploadFile):
    data = await f.read()
    if not data:
        raise HTTPException(status_code=400,
                            detail="empty_file: " + str(f.filename))
    if len(data) > MAX_SIZE_BYTES:
        raise HTTPException(status_code=400,
                            detail="file_too_large: " + str(f.filename))
    return data


@router.get("/health")
async def health():
    return {"ok": True, "service": "ai-docs", "version": "1.1.0"}


@router.get("/usage")
async def usage(x_user_id: Optional[str] = Header(None)):
    if not x_user_id:
        raise HTTPException(status_code=400, detail="missing_user_id")
    return {"ok": True, "usage": _rate_usage(x_user_id)}


@router.post("/upload")
async def upload_single(
    file: UploadFile = File(...),
    doc_type: str = Form(...),
    x_user_id: Optional[str] = Header(None),
    x_transaction_id: Optional[str] = Header(None),
):
    _require_legacy_analyzer()
    _validate_doc_type(doc_type)
    data = await _read_and_check(file)
    _enforce_rate(x_user_id, len(data))
    result = await analyze_document(data, user_id=x_user_id,
                                    transaction_id=x_transaction_id,
                                    doc_type=doc_type)
    if not result.get("ok"):
        raise HTTPException(status_code=400,
                            detail=result.get("error", "analyze_failed"))
    return result


@router.post("/analyze")
async def analyze_multi(
    files: List[UploadFile] = File(...),
    doc_types: str = Form(...),
    x_user_id: Optional[str] = Header(None),
    x_transaction_id: Optional[str] = Header(None),
):
    _require_legacy_analyzer()
    if len(files) > MAX_FILES:
        raise HTTPException(status_code=400, detail="too_many_files")
    types = [t.strip() for t in doc_types.split(",") if t.strip()]
    if len(types) != len(files):
        raise HTTPException(status_code=400,
                            detail="doc_types_count_mismatch")
    items = []
    for f, t in zip(files, types):
        _validate_doc_type(t)
        data = await _read_and_check(f)
        _enforce_rate(x_user_id, len(data))
        items.append({"bytes": data, "doc_type": t})
    result = await analyze_multiple(items, user_id=x_user_id,
                                    transaction_id=x_transaction_id)
    if not result.get("ok"):
        raise HTTPException(status_code=400,
                            detail=result.get("error", "analyze_failed"))
    return result


@router.post("/confirm")
async def confirm(
    req: ConfirmRequest,
    x_user_id: Optional[str] = Header(None),
    x_transaction_id: Optional[str] = Header(None),
):
    prev = req.previous_hash or audit.GENESIS_HASH
    entry = audit.audit_user_decision(x_user_id, x_transaction_id,
                                      req.confirmed, req.reason, prev)
    ok, errs = audit.verify_entry(entry)
    return {"ok": ok, "entry": entry,
            "verification_errors": ([] if ok else [errs])}


@router.post("/report")
async def report(req: ReportRequest):
    try:
        pdf_bytes = generate_ai_docs_report(req.result)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=500, detail="report_generation_failed")
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition":
                "attachment; filename=orbit-ai-docs-report.pdf",
        },
    )


@router.get("/constants")
async def constants():
    return {
        "allowed_doc_types": sorted(ALLOWED_DOC_TYPES),
        "max_size_mb": MAX_SIZE_MB,
        "max_files": MAX_FILES,
        "audit_actions": [
            audit.ACTION_ANALYSIS_STARTED,
            audit.ACTION_ANALYSIS_COMPLETED,
            audit.ACTION_VALIDATION_FAILED,
            audit.ACTION_VALIDATION_PASSED,
            audit.ACTION_HS_ENRICHED,
            audit.ACTION_USER_CONFIRMED,
            audit.ACTION_USER_REJECTED,
        ],
    }
