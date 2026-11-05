import os
from backend.services import combined_analysis_service as analyzer
from backend.services import audit_logger

def process_bulk_files(file_paths, destination_country="US", user_id="unknown"):
    # This function ensures if 1 file fails, the other 99 still succeed.
    results = []
    success_count = 0
    failed_count = 0
    
    batch_id = f"BATCH-{int(time.time())}"
    
    for file_path in file_paths:
        try:
            # Call the EXACT SAME logic we use for single files
            result = analyzer.analyze_documents(
                invoice_path=file_path, 
                destination_country=destination_country
            )
            
            # Check if it succeeded
            status = result.get("overall", "REVIEW")
            if status == "FAILED":
                failed_count += 1
            else:
                success_count += 1
                
            results.append({
                "filename": os.path.basename(file_path),
                "status": status,
                "analysis_id": result.get("analysis_id"),
                "errors": result.get("cross_match", {}).get("errors", [])
            })
            
        except Exception as e:
            # If one file crashes, we catch it and continue to the next!
            failed_count += 1
            results.append({
                "filename": os.path.basename(file_path),
                "status": "CRITICAL_ERROR",
                "error_message": str(e)
            })
            
    # Log this batch for complete transparency
    audit_logger.log_action("BULK_UPLOAD", {
        "user_id": user_id,
        "batch_id": batch_id,
        "total_files": len(file_paths),
        "success": success_count,
        "failed": failed_count,
        "timestamp": str(__import__('datetime').datetime.now())
    })
            
    return {
        "batch_id": batch_id,
        "total_processed": len(file_paths),
        "success_count": success_count,
        "failed_count": failed_count,
        "details": results
    }
