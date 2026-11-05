# File: backend/services/task_queue_service.py
# Purpose: Async task queue abstraction (Celery-compatible, in-memory fallback)
# Version: 1.0.0
# Dependencies: uuid, threading, logging, datetime

import uuid
import time
import threading
import logging
from datetime import datetime, timezone

logger = logging.getLogger(__name__)

ACTION_TASK_ENQUEUED = "task.enqueued"
ACTION_TASK_STARTED = "task.started"
ACTION_TASK_COMPLETED = "task.completed"
ACTION_TASK_FAILED = "task.failed"

MAX_RETRIES = 3
TASK_TIMEOUT_SEC = 300


class _InMemoryQueue:
    """Fallback queue for development when Redis/Celery unavailable."""

    def __init__(self):
        self._lock = threading.Lock()
        self._tasks = {}  # task_id -> {status, payload, result, error, retries}
        self._queue = []

    def enqueue(self, task_type, payload):
        task_id = uuid.uuid4().hex
        with self._lock:
            self._tasks[task_id] = {
                "task_id": task_id,
                "task_type": task_type,
                "payload": payload,
                "status": "queued",
                "created_at": _utc_iso(),
                "started_at": None,
                "completed_at": None,
                "result": None,
                "error": None,
                "retries": 0,
            }
            self._queue.append(task_id)
        return task_id

    def get(self, task_id):
        with self._lock:
            return dict(self._tasks.get(task_id) or {})

    def all_tasks(self):
        with self._lock:
            return [dict(t) for t in self._tasks.values()]

    def update(self, task_id, **fields):
        with self._lock:
            t = self._tasks.get(task_id)
            if not t:
                return False
            t.update(fields)
            return True

    def complete(self, task_id, result=None):
        return self.update(task_id, status="completed",
                            result=result, completed_at=_utc_iso())

    def fail(self, task_id, error, retries=None):
        return self.update(task_id, status="failed", error=str(error),
                            retries=retries if retries is not None else 0,
                            completed_at=_utc_iso())

    def clear(self):
        with self._lock:
            self._tasks.clear()
            self._queue.clear()


_queue = _InMemoryQueue()


def _utc_iso():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def is_celery_available():
    """Check if Celery + Redis are configured (env-driven)."""
    import os
    return bool(os.getenv("CELERY_BROKER_URL") and os.getenv("REDIS_URL"))


def enqueue_task(task_type, payload=None):
    if not task_type or not isinstance(task_type, str):
        raise ValueError("invalid_task_type")
    task_id = _queue.enqueue(task_type, payload or {})
    logger.info("task enqueued: %s type=%s", task_id, task_type)
    return {"ok": True, "task_id": task_id, "task_type": task_type,
            "queued_at": _utc_iso(), "mode": "memory"}


def get_task(task_id):
    t = _queue.get(task_id)
    if not t:
        return {"ok": False, "error": "task_not_found"}
    return {"ok": True, "task": t}


def complete_task(task_id, result=None):
    ok = _queue.complete(task_id, result)
    return {"ok": ok}


def fail_task(task_id, error, retries=0):
    ok = _queue.fail(task_id, error, retries)
    return {"ok": ok}


def list_tasks():
    return _queue.all_tasks()


def clear_tasks():
    _queue.clear()


def run_task_sync(task_type, payload, handler):
    """
    Enqueue + execute synchronously (dev/testing).
    handler(payload) → result or raises.
    """
    enq = enqueue_task(task_type, payload)
    task_id = enq["task_id"]
    _queue.update(task_id, status="started", started_at=_utc_iso())
    try:
        result = handler(payload)
        complete_task(task_id, result=result)
        return {"ok": True, "task_id": task_id, "result": result}
    except Exception as exc:
        fail_task(task_id, str(exc))
        return {"ok": False, "task_id": task_id, "error": str(exc)}


def queue_summary():
    tasks = list_tasks()
    by_status = {}
    for t in tasks:
        s = t.get("status")
        by_status[s] = by_status.get(s, 0) + 1
    return {
        "total": len(tasks),
        "by_status": by_status,
        "celery_configured": is_celery_available(),
        "max_retries": MAX_RETRIES,
        "task_timeout_seconds": TASK_TIMEOUT_SEC,
    }
