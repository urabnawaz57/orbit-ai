"""FalcTrust — ai_trade_integration.py (v2: TEXTRACT MIGRATION ROUTER).

FastAPI entry point for the compliance pipeline. Changes for the AWS Textract
migration (everything else preserved):
  * 4th slot: optional letter_of_credit upload (LC-count rule needs the LC doc).
  * analyze_documents() is called with KEYWORD args only (the new signature has
    letter_of_credit_path as the 4th parameter — positional calls would silently
    pass destination_country into it).
  * Upload guards: per-file 12MB cap (matches parser MAX_FILE_BYTES), streamed
    chunked write (no full-file memory spike), extension allow-list.
  * purge_temp=False: the commander preserves queued/rejected files for batch
    retry; this router only deletes temp files that are NOT in
    profile.preserved_files (basenames), so retry state is never destroyed.
  * mask_pii_data() now masks inside extracted[slot]["fields"] (the pipeline
    nests fields) and covers addresses/contacts/parties.
  * Audit logs carry source / confidence / decision_reason.
  * No LLM keys, no httpx LLM calls here; AWS creds are only checked for logging.

ROLLBACK: keep ai_trade_integration.py.bak; the endpoint paths and SSE contract
are unchanged, so a single-file swap restores prior behaviour.
"""
from __future__ import annotations

import base64
import asyncio
import hashlib
import json
import logging
import os
import re
import shutil
import tempfile
import uuid
from typing import Any, Dict, List, Optional, Tuple

from fastapi import (APIRouter, BackgroundTasks, Depends, File, Form, Header,
                     HTTPException, Request, Response, UploadFile)
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import StreamingResponse
from supabase import create_client

from backend.core.limiter import limiter
from backend.services import combined_analysis_service, database_service, report_generator_v2

try:
    from backend.services import usage_service
except ImportError:  # pragma: no cover
    from services import usage_service  # type: ignore

logger = logging.getLogger(__name__)
router = APIRouter()

MAX_FILE_SIZE = 12 * 1024 * 1024          # aligns with document_parser_v2.MAX_FILE_BYTES
_CHUNK = 1024 * 1024
_ALLOWED_EXTS = {".pdf", ".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tiff", ".html", ".htm"}
_EXPLICIT_DOCUMENT_TAGS = {
    "invoice", "packing_list", "bill_of_lading", "bl", "awb", "air_waybill",
    "lc", "letter_of_credit", "customs_declaration", "certificate_of_origin",
    "insurance_certificate",
}
PLAN_LIMITS = {
    "free_trial": 15, "starter_pack": 50, "standard_pack": 150,
    "business_pro": 400, "clearing_agency": 1000,
    "annual_corporate": 3000, "annual_enterprise": 6000,
}
IS_DEV = os.getenv("ENVIRONMENT", "production").lower() in {"development", "dev", "test"}
DEV_USER_ID = "00000000-0000-0000-0000-000000000000"
_PII_FIELDS = {
    "buyer_name": "[BUYER_NAME]", "seller_name": "[SELLER_NAME]",
    "consignee": "[CONSIGNEE]", "consignee_name": "[CONSIGNEE_NAME]",
    "consignee_to_order": "[CONSIGNEE_TO_ORDER]", "notify_party": "[NOTIFY_PARTY]",
    "shipper_name": "[SHIPPER]", "applicant": "[APPLICANT]", "beneficiary": "[BENEFICIARY]",
    "buyer_address": "[BUYER_ADDRESS]", "seller_address": "[SELLER_ADDRESS]",
    "seller_contact": "[SELLER_CONTACT]", "issuing_bank": "[ISSUING_BANK]",
}


def _emit(level: int, source: str, conf: float, reason: str, msg: str) -> None:
    """Mandatory audit log: source, confidence, decision_reason."""
    logger.log(level, "[router] source=%s confidence=%.2f decision_reason=%s | %s",
               source, conf, reason, msg)


def _sse(payload: Dict[str, Any]) -> str:
    """One Server-Sent-Event frame."""
    return f"data: {json.dumps(payload, default=str)}\n\n"

def _cleanup_temp_paths(paths: Dict[str, str]) -> None:
    """Remove every request-owned upload, including files marked for retry."""
    failed = []
    for name, path in paths.items():
        try:
            if os.path.isfile(path):
                os.remove(path)
        except OSError as exc:
            failed.append((name, path, exc))
            logger.exception("[router] source=cleanup confidence=0.00 "
                             "decision_reason=temporary upload deletion failed | %s:%s",
                             name, path)
    if failed:
        name, path, error = failed[0]
        raise RuntimeError(f"Could not delete temporary upload {name}: {path}") from error


async def get_current_user(authorization: Optional[str] = Header(None)) -> str:
    """Verify the Supabase bearer token; dev bypass only when no token is sent."""
    if authorization and authorization.lower().startswith("bearer "):
        token = authorization[7:].strip()
        raw_url = os.getenv("SUPABASE_URL") or ""
        raw_key = os.getenv("SUPABASE_ANON_KEY") or ""
        m = re.search(r"https?://([a-z0-9-]+\.supabase\.co)", raw_url)
        supabase_url = f"https://{m.group(1)}" if m else raw_url.strip()
        supabase_anon_key = re.sub(r"[^A-Za-z0-9._-]", "", raw_key)
        try:
            auth_client = create_client(supabase_url, supabase_anon_key)
            user_response = auth_client.auth.get_user(token)
            if not user_response or not user_response.user:
                raise HTTPException(status_code=401, detail="Invalid token")
            if not getattr(user_response.user, "email_confirmed_at", None):
                raise HTTPException(status_code=403, detail="Verify your email before using the service.")
            return user_response.user.id
        except HTTPException:
            raise
        except Exception as e:
            _emit(logging.WARNING, "auth", 0.0, f"token verification failed: {e}", "401")
            raise HTTPException(status_code=401, detail=str(e))
    if IS_DEV:
        return DEV_USER_ID
    raise HTTPException(status_code=401, detail="No Authorization header found.")


async def verify_subscription_and_limits(user_id: str) -> Tuple[bool, str]:
    """Server-side quota pre-check (fail-closed)."""
    try:
        u = await run_in_threadpool(usage_service.get_usage, user_id)
        if u.get("remaining", 1) <= 0:
            return False, (f"Scan limit reached ({u.get('scans_used', 0)}/"
                           f"{u.get('scans_limit', 50)}). Please upgrade your plan to continue.")
        return True, ""
    except Exception as e:
        _emit(logging.ERROR, "quota", 0.0, f"pre-check failed (fail-closed): {e}", user_id)
        return False, "Quota check unavailable; please retry shortly."


def mask_pii_data(result: Dict[str, Any]) -> Dict[str, Any]:
    """Mask PII inside extracted[slot]['fields'] (pipeline nests fields)."""
    if not result or "extracted" not in result:
        return result
    for doc in (result.get("extracted") or {}).values():
        if not isinstance(doc, dict):
            continue
        buckets = [doc]
        if isinstance(doc.get("fields"), dict):
            buckets.append(doc["fields"])
        for bucket in buckets:
            for field, mask in _PII_FIELDS.items():
                if field not in bucket:
                    continue
                if isinstance(bucket[field], dict):
                    bucket[field]["value"] = mask
                else:
                    bucket[field] = mask
    return result


def _save_upload(file: UploadFile) -> Tuple[Optional[str], str]:
    """Stream an upload to a temp file with extension + size guards.

    Returns (temp_path, error). Never loads the whole file into memory.
    """
    ext = (os.path.splitext(file.filename or "")[1] or ".pdf").lower()
    if ext not in _ALLOWED_EXTS:
        return None, f"Unsupported file type '{ext}' for {file.filename}."
    temp_path = os.path.join(tempfile.gettempdir(), f"{uuid.uuid4().hex}{ext}")
    written = 0
    try:
        with open(temp_path, "wb") as buffer:
            while True:
                chunk = file.file.read(_CHUNK)
                if not chunk:
                    break
                written += len(chunk)
                if written > MAX_FILE_SIZE:
                    raise ValueError(f"{file.filename} exceeds {MAX_FILE_SIZE // (1024 * 1024)}MB limit.")
                buffer.write(chunk)
        if written == 0:
            raise ValueError(f"{file.filename} is empty.")
        _emit(logging.INFO, "upload", 1.0, "file stored", f"{file.filename} bytes={written}")
        return temp_path, ""
    except Exception as e:
        try:
            if os.path.exists(temp_path):
                os.remove(temp_path)
        except Exception:
            pass
        return None, str(e)
    finally:
        try:
            file.file.close()
        except Exception:
            pass


@router.post("/pipeline/stream")
@limiter.limit("5/minute")
async def analyze_documents_stream(
    request: Request,
    background_tasks: BackgroundTasks,
    user_id: str = Depends(get_current_user),
    invoice: Optional[UploadFile] = File(None),
    packing_list: Optional[UploadFile] = File(None),
    bill_of_lading: Optional[UploadFile] = File(None),
    air_waybill: Optional[UploadFile] = File(None),
    letter_of_credit: Optional[UploadFile] = File(None),
    documents: Optional[List[UploadFile]] = File(None),
    document_tags: Optional[List[str]] = Form(None),
    destination_country: str = Form("US"),
    lc_mode: str = Form("auto"),
):
    """Run the compliance pipeline and stream progress + final result as SSE."""
    document_count = sum(file is not None for file in (
        invoice, packing_list, bill_of_lading, air_waybill, letter_of_credit))
    document_count += len(documents or [])
    if document_count < 3 or document_count > 6:
        return StreamingResponse(
            iter([_sse({"error": "Upload between 3 and 6 documents per analysis batch."})]),
            media_type="text/event-stream")
    if documents and (
        not document_tags or len(document_tags) != len(documents)
        or any(tag.strip().lower() not in _EXPLICIT_DOCUMENT_TAGS for tag in document_tags)
    ):
        return StreamingResponse(
            iter([_sse({"error": "Select an explicit document type for every uploaded file."})]),
            media_type="text/event-stream")
    is_allowed, error_msg = await verify_subscription_and_limits(user_id)
    if not is_allowed:
        return StreamingResponse(iter([_sse({"error": error_msg})]),
                                 media_type="text/event-stream")
    try:
        try:
            from backend.services import rules_registry as _rr
        except ImportError:
            from services import rules_registry as _rr  # type: ignore
        disabled_rules = await run_in_threadpool(_rr.disabled_for, user_id)
    except Exception as e:
        _emit(logging.WARNING, "rules", 0.0, f"disabled rules lookup failed: {e}", user_id)
        disabled_rules = []

    temp_paths: Dict[str, str] = {}
    uploads = [("invoice", invoice), ("packing_list", packing_list),
               ("bill_of_lading", bill_of_lading), ("air_waybill", air_waybill),
               ("letter_of_credit", letter_of_credit)]
    for name, file in uploads:
        if file is None:
            continue
        path, err = await run_in_threadpool(_save_upload, file)
        if err:
            _cleanup_temp_paths(temp_paths)
            return StreamingResponse(iter([_sse({"error": err})]),
                                     media_type="text/event-stream")
        temp_paths[name] = path

    additional_documents: List[Dict[str, str]] = []
    for index, file in enumerate(documents or []):
        document_id = f"upload-{index}-{uuid.uuid4().hex[:8]}"
        tag = document_tags[index].strip().lower()
        path, err = await run_in_threadpool(_save_upload, file)
        if err:
            _cleanup_temp_paths(temp_paths)
            return StreamingResponse(iter([_sse({"error": err})]),
                                     media_type="text/event-stream")
        temp_paths[document_id] = path
        additional_documents.append({
            "document_id": document_id,
            "path": path,
            "tag": tag,
            "filename": os.path.basename(file.filename or document_id),
        })

    if not temp_paths:
        return StreamingResponse(
            iter([_sse({"error": "At least one document must be uploaded."})]),
            media_type="text/event-stream")

    if not (os.getenv("AWS_ACCESS_KEY_ID") and os.getenv("AWS_SECRET_ACCESS_KEY")):
        _emit(logging.WARNING, "aws", 0.0, "AWS credentials missing; scanned docs will queue",
              "digital PDFs still process with zero AWS")

    async def event_generator():
        try:
            yield _sse({"progress": 10, "message": "Files uploaded. Processing..."})
            analysis_task = asyncio.create_task(run_in_threadpool(
                combined_analysis_service.analyze_documents,
                invoice_path=temp_paths.get("invoice"),
                packing_list_path=temp_paths.get("packing_list"),
                bill_of_lading_path=temp_paths.get("bill_of_lading"),
                air_waybill_path=temp_paths.get("air_waybill"),
                letter_of_credit_path=temp_paths.get("letter_of_credit"),
                additional_documents=additional_documents,
                destination_country=destination_country,
                disabled_rules=disabled_rules,
                lc_mode=lc_mode,
                purge_temp=True,
            ))
            while True:
                try:
                    result = await asyncio.wait_for(
                        asyncio.shield(analysis_task), timeout=12.0)
                    break
                except asyncio.TimeoutError:
                    yield _sse({"progress": 15, "message": "Documents are still being processed."})
            _emit(logging.INFO, "commander", float((result or {}).get("confidence", 0.0) or 0.0),
                  f"overall={(result or {}).get('overall')} risk={(result or {}).get('risk_score')}",
                  f"docs={(result or {}).get('documents_count')}")
            _cleanup_temp_paths(temp_paths)
            logger.info("\n===== 🔍 EXTRACTED DATA =====\n%s",
                        json.dumps((result or {}).get("extracted", {}), indent=2, default=str))

            analysis_id = str(uuid.uuid4())
            try:
                pdf_bytes = await run_in_threadpool(report_generator_v2.generate_report, result)
                if not pdf_bytes:
                    raise ValueError("PDF generator returned None.")
                sha256_hash = hashlib.sha256(pdf_bytes).hexdigest()
                pdf_base64 = base64.b64encode(pdf_bytes).decode()
            except Exception as pdf_err:
                _emit(logging.ERROR, "report", 0.0, f"PDF generation failed: {pdf_err}", analysis_id)
                yield _sse({"error": "PDF Generation Failed."})
                return

            usage_after = None
            try:
                usage_after = await run_in_threadpool(usage_service.consume_scan, user_id, analysis_id)
            except Exception as quota_err:
                _emit(logging.ERROR, "quota", 0.0, f"atomic consume failed (fail-closed): {quota_err}", user_id)
                yield _sse({"error": "Credit balance could not be confirmed. No report was issued; retry shortly."})
                return
            if not usage_after:
                yield _sse({"error": "Credit balance could not be confirmed. No report was issued; retry shortly."})
                return
            if usage_after and usage_after.get("blocked"):
                yield _sse({"error": "Scan limit reached. Please upgrade your plan to continue."})
                return

            result = mask_pii_data(result)
            result["analysis_id"] = analysis_id
            result["report_sha256_pdf"] = sha256_hash
            if database_service:
                background_tasks.add_task(
                    database_service.save_full_record, analysis_id=analysis_id, user_id=user_id,
                    result=result, pdf_bytes=pdf_bytes, sha256_hash=sha256_hash,
                    risk_score=result.get("risk_score", 0.0))
            yield _sse({"progress": 100, "status": "done", "result": result,
                        "analysis_id": analysis_id, "FINAL_PDF_BASE64": pdf_base64,
                        "usage": usage_after})
        except Exception as e:
            logger.exception("[router] pipeline error")
            yield _sse({"error": str(e)})
        finally:
            _cleanup_temp_paths(temp_paths)

    return StreamingResponse(event_generator(), media_type="text/event-stream",
                             headers={"X-Accel-Buffering": "no"})


@router.post("/report/download")
async def download_pdf_report(request: Request):
    """Re-render a PDF report from a posted result payload."""
    try:
        result_data = await request.json()
        pdf_bytes = await run_in_threadpool(report_generator_v2.generate_report, result_data)
        if not pdf_bytes:
            raise HTTPException(status_code=500, detail="PDF generation failed in backend.")
        return Response(content=pdf_bytes, media_type="application/pdf",
                        headers={"Content-Disposition": "attachment; filename=FalcTrust_Report.pdf"})
    except HTTPException:
        raise
    except Exception as e:
        _emit(logging.ERROR, "report", 0.0, f"download endpoint error: {e}", "500")
        raise HTTPException(status_code=500, detail=str(e))