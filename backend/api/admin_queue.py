# File: backend/api/admin_queue.py
# Purpose: Task queue admin endpoints
# Version: 1.0.0

import base64
from typing import Any, Dict, Optional

from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel, Field

from backend.celery_app import is_celery_available, broker_summary
from backend.celery_tasks import task_names

router = APIRouter(prefix="/api/admin/queue", tags=["Admin-Queue"])


class DocumentTaskRequest(BaseModel):
    file_b64: str
    doc_type: str = "commercial_invoice"
    transaction_id: Optional[str] = None


class ComplianceTaskRequest(BaseModel):
    fields: Dict[str, Any] = Field(default_factory=dict)
    transaction_id: Optional[str] = None


@router.get("/health")
async def health():
    return {"ok": True, "service": "queue", "version": "1.0.0",
            "celery_available": is_celery_available()}


@router.get("/summary")
async def summary():
    return {"ok": True, "celery": broker_summary(),
            "tasks": task_names() if is_celery_available() else []}


@router.post("/enqueue/document")
async def enqueue_document(req: DocumentTaskRequest,
                            x_user_id: Optional[str] = Header(None)):
    if not is_celery_available():
        raise HTTPException(status_code=503, detail="celery_not_configured")
    try:
        base64.b64decode(req.file_b64)
    except Exception:
        raise HTTPException(status_code=400, detail="invalid_b64")
    from backend.celery_tasks import analyze_document_task
    task = analyze_document_task.delay(req.file_b64, x_user_id,
                                       req.transaction_id, req.doc_type)
    return {"ok": True, "task_id": task.id, "task_name": "analyze_document"}


@router.post("/enqueue/compliance")
async def enqueue_compliance(req: ComplianceTaskRequest,
                              x_user_id: Optional[str] = Header(None)):
    if not is_celery_available():
        raise HTTPException(status_code=503, detail="celery_not_configured")
    if not req.fields:
        raise HTTPException(status_code=400, detail="empty_fields")
    from backend.celery_tasks import run_compliance_task
    task = run_compliance_task.delay(req.fields, x_user_id, req.transaction_id)
    return {"ok": True, "task_id": task.id, "task_name": "run_compliance"}


@router.post("/enqueue/daily-refresh")
async def enqueue_daily_refresh(x_user_id: Optional[str] = Header(None)):
    if not is_celery_available():
        raise HTTPException(status_code=503, detail="celery_not_configured")
    from backend.celery_tasks import daily_list_refresh
    task = daily_list_refresh.delay()
    return {"ok": True, "task_id": task.id, "task_name": "daily_list_refresh"}


@router.post("/enqueue/backup")
async def enqueue_backup(x_user_id: Optional[str] = Header(None)):
    if not is_celery_available():
        raise HTTPException(status_code=503, detail="celery_not_configured")
    from backend.celery_tasks import create_backup_task
    task = create_backup_task.delay()
    return {"ok": True, "task_id": task.id, "task_name": "create_backup"}


@router.get("/status/{task_id}")
async def task_status(task_id: str):
    if not is_celery_available():
        raise HTTPException(status_code=503, detail="celery_not_configured")
    from backend.celery_app import celery_app
    try:
        ar = celery_app.AsyncResult(task_id)
        return {"ok": True, "task_id": task_id, "state": ar.state,
                "result": ar.result if ar.successful() else None}
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)[:200])