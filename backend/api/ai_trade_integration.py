from fastapi import APIRouter, UploadFile, File, Form, BackgroundTasks, HTTPException, Request, Depends
from fastapi.responses import StreamingResponse
from fastapi.concurrency import run_in_threadpool
import shutil, os, tempfile, json, uuid, hashlib, logging, re
from datetime import datetime
from supabase import create_client
from backend.services import combined_analysis_service, report_generator_v2
from backend.core.limiter import limiter
from backend.services import enterprise_data_guardian, international_data_loader

logger = logging.getLogger(__name__)
try:
    from backend.services import database_service
except ImportError:
    database_service = None

router = APIRouter()
MAX_FILE_SIZE = 10 * 1024 * 1024
PLAN_LIMITS = {"free": 10, "starter": 10, "basic": 100, "pro": 300, "business": 1000, "annual_pro": 3600}

# --- AUTHENTICATION (BULLETPROOF) ---
async def get_current_user(request: Request) -> str:
    auth_header = request.headers.get("Authorization")

    if not auth_header:
        logger.error("AUTH ERROR: No Authorization header found.")
        raise HTTPException(status_code=401, detail="Authorization header missing")

    if not auth_header.startswith("Bearer"):
        logger.error("AUTH ERROR: Header format is wrong.")
        raise HTTPException(status_code=401, detail="Invalid token format")

    token = auth_header.replace("Bearer", "", 1).strip()
    logger.info(f"Token received: {token[:15]}...")

    raw_url = os.getenv("SUPABASE_URL") or ""
    raw_key = os.getenv("SUPABASE_ANON_KEY") or ""
    m = re.search(r"https?://([a-z0-9-]+\.supabase\.co)", raw_url)
    supabase_url = f"https://{m.group(1)}" if m else raw_url.strip()
    supabase_anon_key = re.sub(r"[^A-Za-z0-9._\-]", "", raw_key)
    logger.info(f"SUPABASE_URL sanitized: {supabase_url}")

    if not supabase_url or not supabase_anon_key:
        raise HTTPException(status_code=500, detail="Server config error")

    try:
        auth_client = create_client(supabase_url, supabase_anon_key)
        user_response = auth_client.auth.get_user(token)

        if not user_response or not user_response.user:
            raise HTTPException(status_code=401, detail="Invalid token")

        logger.info("AUTH SUCCESS: User verified.")
        return user_response.user.id

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"AUTH EXCEPTION: {str(e)}")
        raise HTTPException(status_code=401, detail=f"Auth failed: {str(e)}")

async def verify_subscription_and_limits(user_id: str) -> tuple[bool, str]:
    if not database_service: return True, ""
    supabase = database_service.get_supabase_client()
    if not supabase: return True, ""
    try:
        user_res = supabase.table('users').select('plan, subscription_end_date').eq('id', user_id).execute()
        if not user_res.data: return False, "User not found in database."

        plan = str(user_res.data[0].get('plan', 'free')).lower()
        now = datetime.utcnow()
        start_of_cycle = now.replace(month=1, day=1, hour=0, minute=0, second=0, microsecond=0) if plan == 'annual_pro' else now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)

        usage_res = supabase.table('global_trade_intelligence').select('id', count='exact').eq('user_id', user_id).gte('created_at', start_of_cycle.isoformat()).execute()

        if (usage_res.count or 0) >= PLAN_LIMITS.get(plan, 10):
            return False, f"Scan limit reached. Please upgrade."
        return True, ""
    except Exception as e:
        logger.error(f"Limit check error: {e}")
        return True, ""

def mask_pii_data(result: dict) -> dict:
    if not result or "extracted" not in result: return result
    extracted = result.get("extracted", {})
    pii_fields = {"buyer_name": "[BUYER_NAME]", "seller_name": "[SELLER_NAME]", "consignee_name": "[CONSIGNEE_NAME]"}
    for _, doc_data in extracted.items():
        if isinstance(doc_data, dict):
            for field, mask_value in pii_fields.items():
                if field in doc_data:
                    if isinstance(doc_data[field], dict): doc_data[field]["value"] = mask_value
                    else: doc_data[field] = mask_value
    return result

@router.post("/pipeline/stream")
@limiter.limit("5/minute")
async def analyze_documents_stream(
    request: Request,
    background_tasks: BackgroundTasks,
    user_id: str = Depends(get_current_user),
    invoice: UploadFile = File(...),
    packing_list: UploadFile = File(...),
    bill_of_lading: UploadFile = File(...),
    destination_country: str = Form("US")
):
    if hasattr(international_data_loader, "load_data_to_memory"):
        international_data_loader.load_data_to_memory()
    _sync_fn = getattr(enterprise_data_guardian, "check_and_sync_data", None) or getattr(enterprise_data_guardian, "check_and_update_data", None)
    if _sync_fn:
        background_tasks.add_task(_sync_fn)

    is_allowed, error_msg = await verify_subscription_and_limits(user_id)
    if not is_allowed:
        return StreamingResponse(iter([f"data: {json.dumps({'error': error_msg})}\n\n"]), media_type="text/event-stream")

    temp_paths = {}
    for name, file in [("invoice", invoice), ("packing_list", packing_list), ("bill_of_lading", bill_of_lading)]:
        if file:
            try:
                temp_dir = tempfile.gettempdir()
                ext = os.path.splitext(file.filename)[1] or ".pdf"
                safe_filename = f"{uuid.uuid4().hex}{ext}"
                temp_path = os.path.join(temp_dir, safe_filename)
                with open(temp_path, "wb") as buffer:
                    shutil.copyfileobj(file.file, buffer)
                temp_paths[name] = temp_path
            except Exception as e:
                return StreamingResponse(iter([f"data: {json.dumps({'error': str(e)})}\n\n"]), media_type="text/event-stream")

    async def event_generator():
        logger.info("GENERATOR STARTED")
        try:
            yield f"data: {json.dumps({'progress': 10, 'message': 'Files uploaded. Processing...'})}\n\n"

            result = await run_in_threadpool(
                combined_analysis_service.analyze_documents,
                invoice_path=temp_paths.get("invoice"),
                packing_list_path=temp_paths.get("packing_list"),
                bill_of_lading_path=temp_paths.get("bill_of_lading"),
                destination_country=destination_country
            )
            logger.info("ANALYZE DONE")
            result["destination_country"] = destination_country

            analysis_id = str(uuid.uuid4())
            pdf_bytes = await run_in_threadpool(report_generator_v2.generate_report, result)
            sha256_hash = hashlib.sha256(pdf_bytes).hexdigest()
            result = mask_pii_data(result)

            if database_service:
                background_tasks.add_task(
                    database_service.save_full_record,
                    analysis_id=analysis_id, user_id=user_id, result=result,
                    pdf_bytes=pdf_bytes, sha256_hash=sha256_hash, risk_score=result.get("risk_score", 0.0)
                )

            yield f"data: {json.dumps({'progress': 100, 'status': 'done', 'result': result, 'analysis_id': analysis_id})}\n\n"
        except Exception as e:
            logger.error(f"Pipeline Error: {e}")
            yield f"data: {json.dumps({'error': str(e)})}\n\n"
        finally:
            for path in temp_paths.values():
                if os.path.exists(path):
                    try: os.remove(path)
                    except: pass

    headers = {"X-Accel-Buffering": "no", "Cache-Control": "no-cache"}
    return StreamingResponse(event_generator(), media_type="text/event-stream", headers=headers)




