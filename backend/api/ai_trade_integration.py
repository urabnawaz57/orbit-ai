from fastapi import APIRouter, UploadFile, File, Form, BackgroundTasks, HTTPException, Request, Depends, Header, Response
from fastapi.responses import StreamingResponse
from fastapi.concurrency import run_in_threadpool
import shutil, os, tempfile, json, uuid, hashlib, logging, re, base64
from datetime import datetime
from supabase import create_client
from backend.services import combined_analysis_service, report_generator_v2
from backend.core.limiter import limiter
from backend.services import database_service

try:
    from backend.services import usage_service
except ImportError:
    from services import usage_service

logger = logging.getLogger(__name__)
router = APIRouter()
MAX_FILE_SIZE = 10 * 1024 * 1024
PLAN_LIMITS = {"free": 50, "starter": 50, "basic": 100, "pro": 300, "business": 1000, "annual_pro": 3600}
IS_DEV = os.getenv("ENVIRONMENT", "development").lower() == "development"
DEV_USER_ID = "00000000-0000-0000-0000-000000000000"


async def get_current_user(authorization: str = Header(None)) -> str:
    # [FIX] token present ho to HAMESHA verify karo (dev bypass sirf bina-token local test ke liye)
    if authorization and authorization.startswith("Bearer "):
        token = authorization.replace("Bearer ", "", 1).strip()
        raw_url = os.getenv("SUPABASE_URL") or ""
        raw_key = os.getenv("SUPABASE_ANON_KEY") or ""
        m = re.search(r"https?://([a-z0-9-]+\.supabase\.co)", raw_url)
        supabase_url = f"https://{m.group(1)}" if m else raw_url.strip()
        supabase_anon_key = re.sub(r"[^A-Za-z0-9._-]", "", raw_key)
        try:
            auth_client = create_client(supabase_url, supabase_anon_key)
            user_response = auth_client.auth.get_user(token)
            if not user_response or not user_response.user:
                raise HTTPException(status_code=401)
            return user_response.user.id
        except HTTPException:
            raise
        except Exception as e:
            raise HTTPException(status_code=401, detail=str(e))
    if IS_DEV:
        return DEV_USER_ID
    raise HTTPException(status_code=401, detail="No Authorization header found.")


async def verify_subscription_and_limits(user_id: str) -> tuple[bool, str]:
    # [FIX] khali stub khatam - ab server-side quota pre-check
    try:
        u = await run_in_threadpool(usage_service.get_usage, user_id)
        if u.get("remaining", 1) <= 0:
            return False, f"Scan limit reached ({u.get('scans_used', 0)}/{u.get('scans_limit', 50)}). Please upgrade your plan to continue."
        return True, ""
    except Exception as e:
        logger.error(f"Quota pre-check failed (fail-closed): {e}")
        return False, "Quota check unavailable; please retry shortly."


def mask_pii_data(result: dict) -> dict:
    if not result or "extracted" not in result:
        return result
    extracted = result.get("extracted", {})
    pii_fields = {"buyer_name": "[BUYER_NAME]", "seller_name": "[SELLER_NAME]", "consignee_name": "[CONSIGNEE_NAME]"}
    for _, doc_data in extracted.items():
        if isinstance(doc_data, dict):
            for field, mask_value in pii_fields.items():
                if field in doc_data:
                    if isinstance(doc_data[field], dict):
                        doc_data[field]["value"] = mask_value
                    else:
                        doc_data[field] = mask_value
    return result


@router.post("/pipeline/stream")
@limiter.limit("5/minute")
async def analyze_documents_stream(
    request: Request, background_tasks: BackgroundTasks, user_id: str = Depends(get_current_user),
    invoice: UploadFile = File(...), packing_list: UploadFile = File(...), bill_of_lading: UploadFile = File(...),
    destination_country: str = Form("US"), lc_mode: str = Form("auto")
):
    is_allowed, error_msg = await verify_subscription_and_limits(user_id)
    try:
        from backend.services import rules_registry as _rr
    except ImportError:
        from services import rules_registry as _rr
    disabled_rules = _rr.disabled_for(user_id)
    if not is_allowed:
        return StreamingResponse(iter([f"data: {json.dumps({'error': error_msg})}\n\n"]), media_type="text/event-stream")
    temp_paths = {}
    for name, file in [("invoice", invoice), ("packing_list", packing_list), ("bill_of_lading", bill_of_lading)]:
        if file:
            try:
                ext = os.path.splitext(file.filename)[1] or ".pdf"
                temp_path = os.path.join(tempfile.gettempdir(), f"{uuid.uuid4().hex}{ext}")
                with open(temp_path, "wb") as buffer:
                    shutil.copyfileobj(file.file, buffer)
                temp_paths[name] = temp_path
            except Exception as e:
                return StreamingResponse(iter([f"data: {json.dumps({'error': str(e)})}\n\n"]), media_type="text/event-stream")

    async def event_generator():
        try:
            yield f"data: {json.dumps({'progress': 10, 'message': 'Files uploaded. Processing...'})}\n\n"
            result = await run_in_threadpool(
                combined_analysis_service.analyze_documents,
                temp_paths.get("invoice"), temp_paths.get("packing_list"), temp_paths.get("bill_of_lading"), destination_country, disabled_rules=disabled_rules, lc_mode=lc_mode
            )
            logger.info(f"\n===== 🔍 EXTRACTED DATA =====\n{json.dumps(result.get('extracted', {}), indent=2, default=str)}")
            analysis_id = str(uuid.uuid4())
            try:
                pdf_bytes = await run_in_threadpool(report_generator_v2.generate_report, result)
                if not pdf_bytes:
                    raise ValueError("PDF generator returned None.")
                sha256_hash = hashlib.sha256(pdf_bytes).hexdigest()
                pdf_base64 = base64.b64encode(pdf_bytes).decode()
            except Exception as pdf_err:
                logger.error(f"PDF ERROR: {pdf_err}")
                yield f"data: {json.dumps({'error': 'PDF Generation Failed.'})}\n\n"
                return

            # [FIX] QUOTA: sirf KAMYAB result par atomic consume (refresh/back se na ghatay na dobara ginay)
            usage_after = None
            try:
                usage_after = await run_in_threadpool(usage_service.consume_scan, user_id, analysis_id)
            except Exception as quota_err:
                logger.error(f"Quota consume failed (fail-open): {quota_err}")
            if usage_after and usage_after.get("blocked"):
                yield f"data: {json.dumps({'error': 'Scan limit reached. Please upgrade your plan to continue.'})}\n\n"
                return

            result = mask_pii_data(result)
            result["analysis_id"] = analysis_id  # Frontend needs this for download
            if database_service:
                background_tasks.add_task(database_service.save_full_record, analysis_id=analysis_id, user_id=user_id, result=result, pdf_bytes=pdf_bytes, sha256_hash=sha256_hash, risk_score=result.get("risk_score", 0.0))
            yield f"data: {json.dumps({'progress': 100, 'status': 'done', 'result': result, 'analysis_id': analysis_id, 'FINAL_PDF_BASE64': pdf_base64, 'usage': usage_after})}\n\n"
        except Exception as e:
            logger.error(f"Pipeline Error: {e}")
            yield f"data: {json.dumps({'error': str(e)})}\n\n"
        finally:
            for path in temp_paths.values():
                if os.path.exists(path):
                    try: os.remove(path)
                    except: pass

    return StreamingResponse(event_generator(), media_type="text/event-stream", headers={"X-Accel-Buffering": "no"})


@router.post("/report/download")
async def download_pdf_report(request: Request):
    try:
        result_data = await request.json()
        pdf_bytes = await run_in_threadpool(report_generator_v2.generate_report, result_data)
        if not pdf_bytes:
            raise HTTPException(status_code=500, detail="PDF generation failed in backend.")
        return Response(
            content=pdf_bytes,
            media_type="application/pdf",
            headers={"Content-Disposition": "attachment; filename=FalcTrust_Report.pdf"}
        )
    except Exception as e:
        logger.error(f"Download Endpoint Error: {e}")
        raise HTTPException(status_code=500, detail=str(e))