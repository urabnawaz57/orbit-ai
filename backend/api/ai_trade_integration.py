from fastapi import APIRouter, UploadFile, File, Form, BackgroundTasks, HTTPException, Request, Depends
from fastapi.responses import StreamingResponse, Response
from fastapi.concurrency import run_in_threadpool
import shutil, os, tempfile, json, uuid, hashlib, logging
from datetime import datetime
from supabase import create_client
from backend.services import combined_analysis_service, report_generator_v2
from backend.core.limiter import limiter
from backend.services import enterprise_data_guardian
from backend.services import international_data_loader

logger = logging.getLogger(__name__)
try:
    from backend.services import database_service
except ImportError:
    database_service = None

router = APIRouter()
MAX_FILE_SIZE = 10 * 1024 * 1024
PLAN_LIMITS = {"free": 10, "starter": 10, "basic": 100, "pro": 300, "business": 1000, "annual_pro": 3600}

async def get_current_user(request: Request) -> str:
    auth_header = request.headers.get("Authorization")
    if not auth_header or not auth_header.startswith("Bearer "):
        logger.error("Auth Error: Missing or invalid Authorization header format.")
        raise HTTPException(status_code=401, detail="Missing or invalid Authorization header")
        
    token = auth_header.split(" ")[1]
    
    # CRITICAL DEBUGGING: Log the first 10 characters of the token (safe)
    logger.info(f"Auth Token Received (starting with): {token[:10]}...")
    
    supabase_url = os.getenv("SUPABASE_URL")
    supabase_anon_key = os.getenv("SUPABASE_ANON_KEY")
    
    if not supabase_url or not supabase_anon_key:
        logger.error("Auth Error: SUPABASE_URL or SUPABASE_ANON_KEY is missing in Render environment variables.")
        raise HTTPException(status_code=500, detail="Server configuration error: Missing Supabase keys")

    try:
        auth_client = create_client(supabase_url, supabase_anon_key)
        user_response = auth_client.auth.get_user(token)
        
        if not user_response or not user_response.user:
            logger.error("Auth Error: Supabase returned empty user for this token.")
            raise HTTPException(status_code=401, detail="Invalid authentication token")
            
        logger.info(f"Auth Success: User ID {user_response.user.id} verified.")
        return user_response.user.id
        
    except Exception as e:
        # THIS WILL PRINT THE EXACT SUPABASE ERROR IN RENDER LOGS
        logger.error(f"Supabase JWT Verification Failed: {str(e)}")
        raise HTTPException(status_code=401, detail="Invalid authentication token")

async def verify_subscription_and_limits(user_id: str) -> tuple[bool, str]:
    if not database_service: return False, "Database unavailable"
    supabase = database_service.get_supabase_client()
    if not supabase: return False, "DB connection failed"
    
    try:
        user_res = supabase.table('users').select('plan, subscription_end_date').eq('id', user_id).execute()
        if not user_res.data: return False, "User not found in database. Please register."
        
        plan = str(user_res.data[0].get('plan', 'free')).lower()
        end_date_str = user_res.data[0].get('subscription_end_date')

        if end_date_str:
            end_date = datetime.fromisoformat(end_date_str.replace('Z', '+00:00')).replace(tzinfo=None)
            if datetime.utcnow() > end_date: return False, "Subscription expired."

        now = datetime.utcnow()
        start_of_cycle = now.replace(month=1, day=1, hour=0, minute=0, second=0, microsecond=0) if plan == 'annual_pro' else now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        
        usage_res = supabase.table('global_trade_intelligence').select('id', count='exact').eq('user_id', user_id).gte('created_at', start_of_cycle.isoformat()).execute()
        
        if (usage_res.count or 0) >= PLAN_LIMITS.get(plan, 10):
            return False, f"Scan limit reached for your '{plan}' plan. Please upgrade."
        return True, ""
    except Exception as e:
        logger.error(f"Subscription check error: {e}")
        return False, "Verification error."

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
    destination_country: str = Form("US"), 
    disabled_rules: str = Form("[]")
):
    international_data_loader.load_data_to_memory()
    background_tasks.add_task(enterprise_data_guardian.check_and_sync_data)

    is_allowed, error_msg = await verify_subscription_and_limits(user_id)
    if not is_allowed:
        return StreamingResponse(iter([f"data: {json.dumps({'error': error_msg})}\n\n"]), media_type="text/event-stream")

    try:
        disabled_rule_ids = json.loads(disabled_rules) if isinstance(json.loads(disabled_rules), list) else []
    except:
        disabled_rule_ids = []

    temp_paths = {}
    for name, file in [("invoice", invoice), ("packing_list", packing_list), ("bill_of_lading", bill_of_lading)]:
        if file:
            try:
                await file.seek(0, 2)
                file_size = file.tell()
                await file.seek(0)
                if file_size > MAX_FILE_SIZE:
                    return StreamingResponse(iter([f"data: {json.dumps({'error': f'{name} exceeds 10MB limit.'})}\n\n"]), media_type="text/event-stream")

                header = await file.read(4)
                await file.seek(0)
                if not (header.startswith(b"%PDF") or header.startswith(b"\xFF\xD8") or header.startswith(b"\x89PNG")):
                    return StreamingResponse(iter([f"data: {json.dumps({'error': f'Invalid file type for {name}.'})}\n\n"]), media_type="text/event-stream")

                temp_dir = tempfile.gettempdir()
                ext = os.path.splitext(file.filename)[1] or ".pdf"
                safe_filename = f"{uuid.uuid4().hex}{ext}"
                temp_path = os.path.join(temp_dir, safe_filename)
                
                with open(temp_path, "wb") as buffer:
                    shutil.copyfileobj(file.file, buffer)
                temp_paths[name] = temp_path
            except Exception as e:
                return StreamingResponse(iter([f"data: {json.dumps({'error': str(e)})}\n\n"]), media_type="text/event-stream")

    if len(temp_paths) != 3:
        return StreamingResponse(iter([f"data: {json.dumps({'error': 'Missing documents.'})}\n\n"]), media_type="text/event-stream")

    async def event_generator():
        try:
            yield f"data: {json.dumps({'progress': 10, 'message': 'Files validated & uploaded...'})}\n\n"
            yield f"data: {json.dumps({'progress': 50, 'message': 'Running compliance checks...'})}\n\n"
            
            result = await run_in_threadpool(
                combined_analysis_service.analyze_documents, 
                invoice_path=temp_paths.get("invoice"), 
                packing_list_path=temp_paths.get("packing_list"), 
                bill_of_lading_path=temp_paths.get("bill_of_lading"), 
                destination_country=destination_country, 
                disabled_rule_ids=disabled_rule_ids
            )
            result["destination_country"] = destination_country
            
            analysis_id = str(uuid.uuid4())
            pdf_bytes = await run_in_threadpool(report_generator_v2.generate_report, result)
            sha256_hash = hashlib.sha256(pdf_bytes).hexdigest()

            result = mask_pii_data(result)

            if database_service:
                background_tasks.add_task(
                    database_service.save_full_record, 
                    analysis_id=analysis_id, 
                    user_id=user_id, 
                    result=result, 
                    pdf_bytes=pdf_bytes, 
                    sha256_hash=sha256_hash, 
                    risk_score=result.get("risk_score", 0.0)
                )

            yield f"data: {json.dumps({'progress': 100, 'status': 'done', 'result': result, 'analysis_id': analysis_id, 'sha256_hash': sha256_hash})}\n\n"
            
        except Exception as e:
            logger.error(f"Pipeline Error: {e}")
            yield f"data: {json.dumps({'error': 'Processing failed due to system error.'})}\n\n"
        finally:
            for path in temp_paths.values():
                if os.path.exists(path):
                    try: os.remove(path)
                    except: pass

    headers = {"X-Accel-Buffering": "no", "Cache-Control": "no-cache", "Connection": "keep-alive"}
    return StreamingResponse(event_generator(), media_type="text/event-stream", headers=headers)

@router.post("/report/download")
async def download_report(result: dict, user_id: str = Depends(get_current_user)):
    try:
        pdf_bytes = report_generator_v2.generate_report(result)
        return Response(content=pdf_bytes, media_type="application/pdf", headers={"Content-Disposition": "attachment; filename=ORBIT_Report.pdf"})
    except Exception as e:
        logger.error(f"PDF error: {e}")
        raise HTTPException(status_code=500, detail="PDF generation failed.")
