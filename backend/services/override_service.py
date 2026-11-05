# File: backend/services/override_service.py
# Purpose: Human-in-the-Loop field overrides with audit trail
# Version: 1.0.0

import hashlib, json, logging, time
from datetime import datetime, timezone
from typing import Dict, Any, List, Optional

logger = logging.getLogger(__name__)

# In-memory store (Phase 5: migrate to Supabase table)
_overrides: Dict[str, List[Dict[str, Any]]] = {}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _hash(value: str) -> str:
    return hashlib.sha256(str(value).encode("utf-8")).hexdigest()[:16]


def save_override(
    analysis_id: str,
    document: str,
    field: str,
    old_value: Any,
    new_value: Any,
    user_id: str = "system",
    reason: Optional[str] = None,
) -> Dict[str, Any]:
    try:
        record = {
            "id": _hash(f"{analysis_id}-{document}-{field}-{time.time()}"),
            "analysis_id": analysis_id,
            "document": document,
            "field": field,
            "old_value": str(old_value) if old_value is not None else None,
            "new_value": str(new_value),
            "user_id": user_id,
            "reason": reason,
            "timestamp": _now(),
        }
        _overrides.setdefault(analysis_id, []).append(record)
        logger.info("override saved: %s.%s", document, field)
        return {"ok": True, "record": record}
    except Exception as e:
        logger.error("save_override failed: %s", e, exc_info=True)
        return {"ok": False, "error": str(e)}


def get_overrides(analysis_id: str) -> List[Dict[str, Any]]:
    return _overrides.get(analysis_id, [])


def clear_overrides(analysis_id: str) -> Dict[str, Any]:
    n = len(_overrides.pop(analysis_id, []))
    return {"ok": True, "cleared": n}


def apply_overrides(extracted: Dict[str, Any], analysis_id: str) -> Dict[str, Any]:
    """Apply saved overrides on top of extracted fields."""
    try:
        overrides = get_overrides(analysis_id)
        if not overrides:
            return extracted
        result = json.loads(json.dumps(extracted))  # deep copy
        for ov in overrides:
            doc = ov.get("document")
            field = ov.get("field")
            new_val = ov.get("new_value")
            if doc and field and doc in result:
                if field in result[doc]:
                    result[doc][field] = {"value": new_val, "confidence": 1.0, "overridden": True}
                else:
                    result[doc][field] = {"value": new_val, "confidence": 1.0, "overridden": True}
        return result
    except Exception as e:
        logger.error("apply_overrides failed: %s", e, exc_info=True)
        return extracted


def stats() -> Dict[str, Any]:
    total = sum(len(v) for v in _overrides.values())
    return {"analysis_count": len(_overrides), "total_overrides": total}