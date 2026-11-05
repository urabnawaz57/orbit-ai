# File: backend/services/sanctions_api.py
# Purpose: OpenSanctions API Integration (Fallback to Local DB)
# Version: 1.0.0

import os, logging, httpx
from backend.services import international_data_loader as idl

logger = logging.getLogger(__name__)
OPENSANCTIONS_KEY = os.getenv("OPENSANCTIONS_API_KEY")

def check_sanctions(name: str) -> dict:
    if not name or len(name) < 3:
        return {"status": "SKIP", "reason": "Name too short"}

    # 1. Try OpenSanctions API (if key exists)
    if OPENSANCTIONS_KEY:
        try:
            url = f"https://api.opensanctions.org/search/default?q={name}"
            headers = {"Authorization": f"ApiKey {OPENSANCTIONS_KEY}"}
            with httpx.Client(timeout=10.0) as client:
                r = client.get(url, headers=headers)
                if r.status_code == 200:
                    data = r.json()
                    results = data.get("results", [])
                    if results:
                        top_score = results[0].get("score", 0)
                        if top_score > 0.85:
                            return {
                                "status": "CRITICAL_FAIL",
                                "reason": f"Entity found on international sanctions list (Score: {top_score})",
                                "match": results[0].get("caption", "")
                            }
                    return {"status": "PASS", "reason": "Cleared by OpenSanctions API"}
        except Exception as e:
            logger.warning(f"OpenSanctions API failed: {e}. Falling back to local DB.")

    # 2. Fallback to Local DB (50k entities)
    try:
        all_sanctions = idl.load_sanctions()
        from backend.services import sanctions_fuzzy_matcher as fm
        matches = fm.find_matches(name, all_sanctions, threshold=0.88, name_key="name")
        if matches:
            return {
                "status": "CRITICAL_FAIL",
                "reason": f"Entity found in local sanctions DB (Match: {matches[0]['candidate']['name']})",
                "match": matches[0]['candidate']['name']
            }
        return {"status": "PASS", "reason": "Cleared by local DB"}
    except Exception as e:
        return {"status": "WARNING", "reason": f"Sanctions check failed: {e}"}
