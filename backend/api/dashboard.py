from fastapi import APIRouter, Depends
from datetime import datetime, timedelta, timezone
from backend.services import database_service
from backend.api.ai_trade_integration import get_current_user
import logging
router = APIRouter()
logger = logging.getLogger(__name__)
PIE_COLORS = {"Passed": "#10b981", "Warnings": "#f59e0b", "Failures": "#ef4444"}

@router.get("")
async def get_dashboard_stats(user_id: str = Depends(get_current_user)):
    try:
        supabase = database_service.get_supabase_client()
        if not supabase:
            return {"error": "Database connection failed"}
        res = supabase.table('global_trade_intelligence').select('*').eq('user_id', user_id).order('created_at', desc=True).execute()
        records = res.data or []
        chart_data = []
        for i in range(6, -1, -1):
            d = datetime.now(timezone.utc).date() - timedelta(days=i)
            day = d.strftime("%Y-%m-%d")
            count = sum(1 for r in records if str(r.get('created_at', r.get('date', '')))[:10] == day)
            chart_data.append({"name": d.strftime("%a"), "date": day, "scans": count})
        passed = sum(1 for r in records if r.get('status') == 'PASSED')
        warnings = sum(1 for r in records if r.get('status') == 'REVIEW')
        failures = sum(1 for r in records if r.get('status') == 'FAILED')
        recent = []
        for r in records[:10]:
            masked = r.get('masked_9_columns') or {}
            issues = [{"type": e.get("type"), "field": e.get("field"), "message": str(e.get("message", ""))[:120]}
                      for e in (masked.get('errors_detail') or []) if e.get('type') in ('CRITICAL_FAIL', 'WARNING')]
            recent.append({
                "id": str(r.get('analysis_id', '')),
                "date": str(r.get('created_at', r.get('date', '')))[:10],
                "invoice_no": masked.get('invoice_number') or str(r.get('analysis_id', 'N/A'))[:8],
                "buyer": "[BUYER_NAME]",
                "status": r.get('status', 'UNKNOWN'),
                "risk_score": float(r.get('risk_score', 0.0)),
                "issues": issues,
            })
        return {
            "stats": {"totalScans": len(records), "blockedRisks": failures,
                      "savedHours": round(len(records) * 0.25, 1), "avgConfidence": 98.5 if records else 0.0},
            "chartData": chart_data,
            "pieData": [{"name": n, "value": v, "color": PIE_COLORS[n]}
                        for n, v in (("Passed", passed), ("Warnings", warnings), ("Failures", failures))],
            "recentActivity": recent,
        }
    except Exception as e:
        logger.error(f"Dashboard Stats Error: {e}")
        return {"error": "Failed to fetch dashboard stats"}
