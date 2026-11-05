# File: backend/celery_app.py
# Purpose: Celery app + Redis broker
# Version: 1.0.0

import os
import logging

logger = logging.getLogger(__name__)

BROKER_URL = os.getenv("CELERY_BROKER_URL", "redis://localhost:6379/0")
RESULT_BACKEND = os.getenv("CELERY_RESULT_BACKEND", "redis://localhost:6379/1")
TASK_TIME_LIMIT = int(os.getenv("CELERY_TASK_TIME_LIMIT", "600"))
TASK_SOFT_TIME_LIMIT = int(os.getenv("CELERY_TASK_SOFT_TIME_LIMIT", "540"))

try:
    from celery import Celery
    CELERY_AVAILABLE = True
except ImportError:
    CELERY_AVAILABLE = False
    Celery = None

if CELERY_AVAILABLE:
    celery_app = Celery("orbit", broker=BROKER_URL, backend=RESULT_BACKEND)
    celery_app.conf.update(
        task_serializer="json",
        accept_content=["json"],
        result_serializer="json",
        timezone="UTC",
        enable_utc=True,
        task_acks_late=True,
        worker_prefetch_multiplier=1,
        task_reject_on_worker_lost=True,
        task_time_limit=TASK_TIME_LIMIT,
        task_soft_time_limit=TASK_SOFT_TIME_LIMIT,
        broker_connection_retry_on_startup=True,
        result_expires=86400,
        imports=("backend.celery_tasks",),
        beat_schedule={
            "daily-list-refresh": {
                "task": "backend.celery_tasks.daily_list_refresh",
                "schedule": 86400.0,
            },
        },
    )
else:
    celery_app = None
    logger.warning("celery not installed")


def is_celery_available():
    return CELERY_AVAILABLE


def broker_summary():
    return {
        "available": CELERY_AVAILABLE,
        "broker": BROKER_URL.split("@")[-1] if "@" in BROKER_URL else BROKER_URL,
        "backend": RESULT_BACKEND.split("@")[-1] if "@" in RESULT_BACKEND else RESULT_BACKEND,
        "time_limit_seconds": TASK_TIME_LIMIT,
    }