from fastapi import APIRouter

router = APIRouter()

@router.get("/profile")
async def get_user_profile():
    return {
        "name": "Umair",
        "email": "admin@orbitai.com",
        "plan": "Pro"
    }

@router.get("/history")
async def get_user_history():
    # Ensuring proper types (strings for dates, floats for amounts)
    return [
        {
            "id": "scan-001",
            "date": "2026-10-27",
            "status": "PASSED",
            "destination": "US",
            "hs_code": "6302.10",
            "amount": 15000.50
        },
        {
            "id": "scan-002",
            "date": "2026-10-26",
            "status": "FAILED",
            "destination": "UK",
            "hs_code": "8471.30",
            "amount": 5400.00
        },
        {
            "id": "scan-003",
            "date": "2026-10-25",
            "status": "REVIEW",
            "destination": "GCC",
            "hs_code": "8708.29",
            "amount": 89000.75
        }
    ]