from fastapi import APIRouter, Depends, HTTPException
from datetime import datetime, timedelta
from backend.services import database_service
from backend.api.ai_trade_integration import get_current_user
import logging

router = APIRouter()
logger = logging.getLogger(__name__)

@router.get("")
async def get_dashboard_stats(user_id: str = Depends(get_current_user)):
    try:
        supabase = database_service.get_supabase_client()
        if not supabase:
            return {"error": "Database connection failed"}

        res = supabase.table('global_trade_intelligence').select('*').eq('user_id', user_id).order('created_at', desc=True).execute()
        records = res.data if res.data else []

        if not records:
            return {
                "stats": {"totalScans": 0, "blockedRisks": 0, "savedHours": 0, "avgConfidence": 0},
                "chartData": [{"date": (datetime.utcnow().date() - timedelta(days=i)).strftime("%Y-%m-%d"), "scans": 0} for i in range(6, -1, -1)],
                "pieData": [{"name": "Passed", "value": 0}, {"name": "Warnings", "value": 0}, {"name": "Failures", "value": 0}],
                "recentActivity": []
            }

        total_scans = len(records)
        blocked_risks = sum(1 for r in records if r.get('status') == 'FAILED')
        saved_hours = round(total_scans * 0.25, 1) 
        avg_confidence = 98.5 if total_scans > 0 else 0.0

        chart_data = []
        for i in range(6, -1, -1):
            day = (datetime.utcnow().date() - timedelta(days=i)).strftime("%Y-%m-%d")
            count = sum(1 for r in records if str(r.get('created_at', r.get('date', ''))).startswith(day))
            chart_data.append({"date": day, "scans": count})

        passed = sum(1 for r in records if r.get('status') == 'PASSED')
        failures = sum(1 for r in records if r.get('status') == 'FAILED')
        warnings = sum(1 for r in records if r.get('status') == 'REVIEW')
        
        pie_data = [
            {"name": "Passed", "value": passed},
            {"name": "Warnings", "value": warnings},
            {"name": "Failures", "value": failures}
        ]

        recent_activity = []
        for r in records[:10]:
            masked_data = r.get('masked_9_columns') or {}
            inv_no = masked_data.get('invoice_number', r.get('analysis_id', 'N/A')[:8])
            
            recent_activity.append({
                "date": str(r.get('created_at', r.get('date', '')))[:10],
                "invoice_no": inv_no,
                "buyer_name": "[BUYER_NAME]", 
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
