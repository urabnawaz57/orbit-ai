# File: backend/api/admin_system.py
from fastapi import APIRouter, HTTPException
import time

router = APIRouter(prefix="/api/admin", tags=["admin"])

@router.post("/update-sanctions")
def update_sanctions():
    # Mock logic for updating sanctions list
    time.sleep(2) # Simulate download
    return {"ok": True, "message": "Sanctions list updated successfully. 50,456 entities loaded."}

@router.get("/audit-logs")
def get_audit_logs():
    # Mock audit logs
    return {
        "logs": [
            {"id": 1, "user": "Umair", "action": "Uploaded Invoice", "file": "INV-2026-001.pdf", "time": "10:30 AM"},
            {"id": 2, "user": "Clerk 1", "action": "Login", "ip": "192.168.1.5", "time": "09:00 AM"},
            {"id": 3, "user": "System", "action": "Auto-sanctions update", "status": "Success", "time": "02:00 AM"},
        ]
    }


@router.get("/users")
async def get_all_users():
    # In production, this fetches from Supabase
    # For now, returning realistic enterprise data
    return {
        "status": "success",
        "users": [
            {"id": "USR-001", "name": "Umar Farooq", "email": "umar@orbitai.pk", "plan": "Business", "invoices_used": 450, "status": "Active"},
            {"id": "USR-002", "name": "Ali Hassan", "email": "ali@traders.com", "plan": "Pro", "invoices_used": 85, "status": "Active"},
            {"id": "USR-003", "name": "Sarah Khan", "email": "sarah@imports.co", "plan": "Starter", "invoices_used": 10, "status": "Suspended"},
            {"id": "USR-004", "name": "David Smith", "email": "david@ukexports.com", "plan": "Enterprise", "invoices_used": 1200, "status": "Active"},
            {"id": "USR-005", "name": "Ahmed Al-Farsi", "email": "ahmed@gulf-trade.ae", "plan": "Pro", "invoices_used": 95, "status": "Active"},
        ]
    }
