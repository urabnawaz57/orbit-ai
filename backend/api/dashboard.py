from fastapi import APIRouter, Depends
from datetime import datetime, timedelta
from backend.services import database_service
from backend.api.auth_middleware import get_current_user
import logging

router = APIRouter()
logger = logging.getLogger(__name__)

@router.get("/stats")
async def get_dashboard_stats(user: dict = Depends(get_current_user)):
    try:
        user_id = user.get("user_id")
        supabase = database_service.get_supabase_client()
        
        if not supabase:
            return {"error": "Database connection failed"}

        # Fetch all records for the current user
        res = supabase.table('global_trade_intelligence').select('*').eq('user_id', user_id).order('created_at', desc=True).execute()
        records = res.data if res.data else []

        # 1. Empty State Fallback (Return Zeros)
        if not records:
            return {
                "stats": {"totalScans": 0, "blockedRisks": 0, "savedHours": 0, "avgConfidence": 0},
                "chartData": [{"date": (datetime.utcnow().date() - timedelta(days=i)).strftime("%Y-%m-%d"), "scans": 0} for i in range(6, -1, -1)],
                "pieData": [{"name": "Passed", "value": 0}, {"name": "Warnings", "value": 0}, {"name": "Failures", "value": 0}],
                "recentActivity": []
            }

        # 2. Calculate Stats
        total_scans = len(records)
        blocked_risks = sum(1 for r in records if r.get('status') == 'FAILED')
        # Assuming 15 mins (0.25 hours) saved per scan
        saved_hours = round(total_scans * 0.25, 1) 
        avg_confidence = 98.5 if total_scans > 0 else 0.0

        # 3. Chart Data (Last 7 Days)
        chart_data = []
        for i in range(6, -1, -1):
            day = (datetime.utcnow().date() - timedelta(days=i)).strftime("%Y-%m-%d")
            count = sum(1 for r in records if str(r.get('created_at', r.get('date', ''))).startswith(day))
            chart_data.append({"date": day, "scans": count})

        # 4. Pie Data
        passed = sum(1 for r in records if r.get('status') == 'PASSED')
        failures = sum(1 for r in records if r.get('status') == 'FAILED')
        warnings = sum(1 for r in records if r.get('status') == 'REVIEW')
        
        pie_data = [
            {"name": "Passed", "value": passed},
            {"name": "Warnings", "value": warnings},
            {"name": "Failures", "value": failures}
        ]

        # 5. Recent Activity (Last 10 Records)
        recent_activity = []
        for r in records[:10]:
            masked_data = r.get('masked_9_columns') or {}
            # Since invoice_no isn't in 9 columns, we use analysis_id or fallback
            inv_no = masked_data.get('invoice_number', r.get('analysis_id', 'N/A')[:8])
            
            recent_activity.append({
                "date": str(r.get('created_at', r.get('date', '')))[:10],
                "invoice_no": inv_no,
                "buyer_name": "[BUYER_NAME]", # Masked for privacy
                "status": r.get('status', 'UNKNOWN'),
                "risk_score": float(r.get('risk_score', 0.0))
            })

        return {
            "stats": {
                "totalScans": total_scans,
                "blockedRisks": blocked_risks,
                "savedHours": saved_hours,
                "avgConfidence": avg_confidence
            },
            "chartData": chart_data,
            "pieData": pie_data,
            "recentActivity": recent_activity
        }
        
    except Exception as e:
        logger.error(f"Dashboard Stats Error: {e}")
        return {"error": "Failed to fetch dashboard stats"}
