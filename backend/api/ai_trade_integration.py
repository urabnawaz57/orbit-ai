from fastapi import APIRouter, UploadFile, File, Form, BackgroundTasks
from fastapi.responses import StreamingResponse
from fastapi.concurrency import run_in_threadpool
import shutil
import os
import tempfile
import json
import uuid
import logging

from backend.services import combined_analysis_service

logger = logging.getLogger(__name__)

# Safe import for database_service
try:
    from backend.services import database_service
except ImportError:
    database_service = None
    logger.warning("database_service could not be imported. Database saving will be skipped.")

router = APIRouter()

@router.post("/pipeline/stream")
async def analyze_documents_stream(
    background_tasks: BackgroundTasks,
    invoice: UploadFile = File(None),
    packing_list: UploadFile = File(None),
    bill_of_lading: UploadFile = File(None),
    destination_country: str = Form("US")
):
    temp_paths = {}
    
    # Save the 3 files to tempdir exactly once
    for name, file in [("invoice", invoice), ("packing_list", packing_list), ("bill_of_lading", bill_of_lading)]:
        if file:
            try:
                temp_dir = tempfile.gettempdir()
                
                # Prevent Filename Collision & Path Traversal
                ext = os.path.splitext(file.filename)[1]
                if not ext:
                    ext = ".pdf"
                safe_filename = f"{uuid.uuid4().hex}{ext}"
                temp_path = os.path.join(temp_dir, safe_filename)
                
                with open(temp_path, "wb") as buffer:
                    shutil.copyfileobj(file.file, buffer)
                temp_paths[name] = temp_path
            except Exception as e:
                logger.error(f"Error saving {name}: {e}")

    # Validate All 3 Files are Present
    if len(temp_paths) != 3:
        return StreamingResponse(
            iter([f"data: {json.dumps({'error': 'Missing documents. Please upload Invoice, Packing List, and B/L.'})}\n\n"]),
            media_type="text/event-stream"
        )

    async def event_generator():
        try:
            yield f"data: {json.dumps({'progress': 10, 'message': 'Files uploaded...'})}\n\n"
            
            yield f"data: {json.dumps({'progress': 50, 'message': 'Running compliance checks...'})}\n\n"
            
            # CRITICAL: Use run_in_threadpool to prevent freezing the FastAPI event loop.
            result = await run_in_threadpool(
                combined_analysis_service.analyze_documents,
                invoice_path=temp_paths.get("invoice"),
                packing_list_path=temp_paths.get("packing_list"),
                bill_of_lading_path=temp_paths.get("bill_of_lading"),
                destination_country=destination_country
            )

            # Bug Fix 2: Inject destination_country into the result dict before DB save
            result["destination_country"] = destination_country

            # Only call if database_service imported successfully
            if database_service:
                # Bug Fix 1: Use valid dummy UUID to prevent Supabase rejection
                background_tasks.add_task(database_service.save_trade_data, "00000000-0000-0000-0000-000000000000", result)
            else:
                logger.warning("Skipping database save because database_service is unavailable.")

            # End SSE stream
            # --- ENTERPRISE FIX: GENERATE PDF AND SEND VIA SSE ---
            from backend.services import report_generator_v2
            import base64
            
            report_path = os.path.join(tempfile.gettempdir(), f"report_{result.get('analysis_id', 'unknown')}.pdf")
            pdf_success = report_generator_v2.generate_report_pdf(result, report_path)
            
            if pdf_success and os.path.exists(report_path):
                with open(report_path, "rb") as pdf_file:
                    b64_pdf = base64.b64encode(pdf_file.read()).decode('utf-8')
                yield f"data: {json.dumps({'progress': 100, 'status': 'done', 'result': result, 'FINAL_PDF_BASE64': b64_pdf})}\n\n"
                os.remove(report_path)
            else:
                yield f"data: {json.dumps({'progress': 100, 'status': 'done', 'result': result, 'error': 'PDF Generation Failed'})}\n\n"
            
        except Exception as e:
            # Catch any exception and yield error to frontend instead of crashing
            yield f"data: {json.dumps({'error': str(e)})}\n\n"
        finally:
            # Zero-Leak Cleanup: Raw PDFs MUST be deleted
            for path in temp_paths.values():
                if os.path.exists(path):
                    try:
                        os.remove(path)
                    except Exception as cleanup_err:
                        logger.error(f"Failed to remove temp file {path}: {cleanup_err}")

    return StreamingResponse(event_generator(), media_type="text/event-stream")