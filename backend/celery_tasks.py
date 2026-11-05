# File: backend/celery_tasks.py
# Purpose: Celery tasks
# Version: 1.0.0

import asyncio
import logging

from backend.celery_app import celery_app, is_celery_available

logger = logging.getLogger(__name__)


def _run_async(coro):
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    try:
        return loop.run_until_complete(coro)
    finally:
        try:
            loop.close()
        except Exception:
            pass


if is_celery_available():

    @celery_app.task(name="backend.celery_tasks.analyze_document", bind=True, max_retries=3)
    def analyze_document_task(self, file_b64, user_id=None, transaction_id=None, doc_type=None):
        import base64
        from backend.services.document_service import analyze_document
        try:
            file_bytes = base64.b64decode(file_b64)
            result = _run_async(analyze_document(file_bytes, user_id=user_id,
                                                  transaction_id=transaction_id,
                                                  doc_type=doc_type))
            return {"ok": True, "user_id": user_id, "result": result}
        except Exception as exc:
            logger.exception("analyze_document_task failed")
            try:
                raise self.retry(exc=exc, countdown=60)
            except Exception:
                return {"ok": False, "error": str(exc)[:200]}

    @celery_app.task(name="backend.celery_tasks.run_compliance", bind=True, max_retries=3)
    def run_compliance_task(self, fields, user_id=None, transaction_id=None):
        from backend.services.compliance_engine import run_compliance_checks
        try:
            result = _run_async(run_compliance_checks(fields,
                                                       transaction_id=transaction_id,
                                                       user_id=user_id))
            return {"ok": True, "user_id": user_id, "result": result}
        except Exception as exc:
            logger.exception("run_compliance_task failed")
            try:
                raise self.retry(exc=exc, countdown=60)
            except Exception:
                return {"ok": False, "error": str(exc)[:200]}

    @celery_app.task(name="backend.celery_tasks.daily_list_refresh", bind=True, max_retries=2)
    def daily_list_refresh(self):
        from backend.services.list_refresh_service import refresh_all_users
        try:
            result = _run_async(refresh_all_users())
            return {"ok": True, "summary": {
                "run_id": result.get("run_id"),
                "users_checked": result.get("users_checked"),
                "new_matches": result.get("new_match_count"),
            }}
        except Exception as exc:
            logger.exception("daily_list_refresh failed")
            try:
                raise self.retry(exc=exc, countdown=300)
            except Exception:
                return {"ok": False, "error": str(exc)[:200]}

    @celery_app.task(name="backend.celery_tasks.create_backup", bind=True)
    def create_backup_task(self):
        from backend.services.backup_service import create_backup
        try:
            r = create_backup()
            if not r.get("ok"):
                return {"ok": False, "error": r.get("error")}
            return {"ok": True, "sha256": r["archive_sha256"],
                    "size_bytes": r["size_bytes"],
                    "total_rows": r["meta"]["total_rows"]}
        except Exception as exc:
            logger.exception("create_backup_task failed")
            return {"ok": False, "error": str(exc)[:200]}


def task_names():
    if not is_celery_available():
        return []
    return [
        "backend.celery_tasks.analyze_document",
        "backend.celery_tasks.run_compliance",
        "backend.celery_tasks.daily_list_refresh",
        "backend.celery_tasks.create_backup",
    ]