# File: backend/services/combined_validator.py
# Purpose: Combine 14 deterministic + 2 semantic checks + confidence
# Version: 1.1.0
# Dependencies: cross_validator, semantic_validator

import logging
from backend.services.cross_validator import cross_validate
from backend.services import semantic_validator as sv

logger = logging.getLogger(__name__)

DETERMINISTIC_WEIGHT = 0.7
SEMANTIC_WEIGHT = 0.3


def _confidence_from_summary(summary):
    total = summary.get("total", 0)
    if total <= 0:
        return 0.0
    return (summary.get("passed", 0) / total) * 100.0


def _decide_status(det_summary, sem_summary):
    if det_summary.get("critical_failures", 0) > 0:
        return "FAIL"
    if det_summary.get("failed", 0) > 0:
        return "REVIEW"
    if sem_summary.get("failed", 0) > 0:
        return "REVIEW"
    if sem_summary.get("review", 0) > 0:
        return "REVIEW"
    return "PASS"


async def combined_validate(documents):
    if not isinstance(documents, list) or len(documents) < 2:
        raise ValueError("At least 2 documents required")

    try:
        det = cross_validate(documents)
    except Exception as exc:
        logger.exception("deterministic validator failed")
        raise ValueError("deterministic_validation_failed: " + str(exc))

    det_conf = _confidence_from_summary(det.get("summary", {}))

    try:
        sem = await sv.run_semantic_checks(documents)
        sem_summary = sem.get("summary", {})
        sem_conf = _confidence_from_summary(sem_summary)
        sem_total = sem_summary.get("total", 0)
    except Exception as exc:
        logger.warning("semantic validator failed: %s", exc)
        sem = {"overall": "REVIEW", "checks": [],
               "summary": {"total": 0, "passed": 0, "failed": 0, "review": 0}}
        sem_conf = 0.0
        sem_total = 0

    if sem_total > 0:
        overall_conf = (det_conf * DETERMINISTIC_WEIGHT) + (sem_conf * SEMANTIC_WEIGHT)
    else:
        overall_conf = det_conf

    status = _decide_status(det.get("summary", {}), sem.get("summary", {}))

    return {
        "status": status,
        "confidence": round(overall_conf, 2),
        "deterministic": det,
        "semantic": sem,
        "total_checks": det.get("summary", {}).get("total", 0) + sem.get("summary", {}).get("total", 0),
        "summary": {
            "deterministic_passed": det.get("summary", {}).get("passed", 0),
            "deterministic_failed": det.get("summary", {}).get("failed", 0),
            "deterministic_critical": det.get("summary", {}).get("critical_failures", 0),
            "semantic_passed": sem.get("summary", {}).get("passed", 0),
            "semantic_failed": sem.get("summary", {}).get("failed", 0),
            "semantic_review": sem.get("summary", {}).get("review", 0),
        },
    }
