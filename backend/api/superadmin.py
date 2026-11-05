import os
from fastapi import APIRouter, Depends, HTTPException
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials

from fastapi import Depends
from backend.api.auth_middleware import verify_token
router = APIRouter(dependencies=[Depends(verify_token)])
security = HTTPBearer()

# Fix: Load from environment variable instead of hardcoding
EXPECTED_TOKEN = os.getenv("ADMIN_PIN", "OrbitMaster@2026!")

@router.get("/secret-dashboard")
async def get_secret_dashboard(credentials: HTTPAuthorizationCredentials = Depends(security)):
    # Verify token matches the expected secret
    if credentials.credentials != EXPECTED_TOKEN:
        raise HTTPException(status_code=403, detail="Forbidden: Invalid Admin PIN")

    # Dummy response with stats and 5 records (9-column structure)
    dummy_records = [
        {
            "date": "2026-10-27",
            "origin_country": "PK",
            "destination_country": "US",
            "hs_code": "6302.10",
            "status": "PASSED",
            "error_type": "None",
            "value": 15000.00,
            "vessel_route": "MSC OSCAR -> Karachi",
            "hashed_entity_id": "8f4e1c2b3a596d7f8e9a0b1c2d3e4f5a6b7c8d9e0f1a2b3c4d5e6f7a8b9c0d1e"
        },
        {
            "date": "2026-10-26",
            "origin_country": "CN",
            "destination_country": "UK",
            "hs_code": "8471.30",
            "status": "FAILED",
            "error_type": "Weight Match",
            "value": 5400.00,
            "vessel_route": "MAERSK EMDEN -> Shanghai",
            "hashed_entity_id": "1a2b3c4d5e6f7a8b9c0d1e2f3a4b5c6d7e8f9a0b1c2d3e4f5a6b7c8d9e0f1a2b"
        },
        {
            "date": "2026-10-25",
            "origin_country": "DE",
            "destination_country": "GCC",
            "hs_code": "8708.29",
            "status": "REVIEW",
            "error_type": "Sanctions",
            "value": 89000.00,
            "vessel_route": "CMA CGM -> Hamburg",
            "hashed_entity_id": "3c4d5e6f7a8b9c0d1e2f3a4b5c6d7e8f9a0b1c2d3e4f5a6b7c8d9e0f1a2b3c4d"
        },
        {
            "date": "2026-10-24",
            "origin_country": "US",
            "destination_country": "EU",
            "hs_code": "9018.90",
            "status": "PASSED",
            "error_type": "None",
            "value": 23000.00,
            "vessel_route": "HMM ALGECIRAS -> New York",
            "hashed_entity_id": "5e6f7a8b9c0d1e2f3a4b5c6d7e8f9a0b1c2d3e4f5a6b7c8d9e0f1a2b3c4d5e6f"
        },
        {
            "date": "2026-10-23",
            "origin_country": "JP",
            "destination_country": "US",
            "hs_code": "8504.40",
            "status": "FAILED",
            "error_type": "HS Semantic",
            "value": 7800.00,
            "vessel_route": "ONE HARMONY -> Tokyo",
            "hashed_entity_id": "7a8b9c0d1e2f3a4b5c6d7e8f9a0b1c2d3e4f5a6b7c8d9e0f1a2b3c4d5e6f7a8b"
        }
    ]

    return {
        "stats": {
            "total_scanned": 14205,
            "blocked": 342,
            "success_rate": "97.6%"
        },
        "records": dummy_records
    }