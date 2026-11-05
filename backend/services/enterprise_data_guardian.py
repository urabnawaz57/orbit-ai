# File: backend/services/enterprise_data_guardian.py
# Purpose: Immediate-startup + 24h background sync with strict alerting.
# Version: 1.2.0 (Hardened for production)
import os
import time
import logging
import threading
from datetime import datetime, timezone
from typing import Any, Callable, Dict, Optional

logger = logging.getLogger(__name__)

try:
    from backend.services import international_data_loader as idl
except Exception as e:
    idl = None
    logger.critical("international_data_loader import failed: %s", e)

INTERVAL = 86400
GUARDIAN_LOCK_TIMEOUT = 180

_thread_lock = threading.Lock()
_guardian_thread: Optional[threading.Thread] = None
_stop_event = threading.Event()

_FAILURE_COUNT = 0
_LAST_SUCCESS_TIME: Optional[float] = None


def _targets() -> Dict[str, Callable[[], bool]]:
    if idl is None:
        return {}
    return {
        "sanctions": getattr(idl, "_try_download_sanctions", None),
        "fatf":      getattr(idl, "_try_download_fatf", None),
        "hs_codes":  getattr(idl, "_try_download_hs", None),
        "currency":  getattr(idl, "_try_download_currency", None),
    }


def _do_sync_unlocked(reason: str) -> Dict[str, Any]:
    global _FAILURE_COUNT, _LAST_SUCCESS_TIME

    results: Dict[str, Any] = {}
    targets = _targets()
    success_count = 0
    fail_count = 0

    logger.info("Guardian sync starting (reason=%s)", reason)
    for name, fn in targets.items():
        if fn is None:
            results[name] = "SKIP (unavailable)"
            continue
        try:
            ok = bool(fn())
            if ok:
                results[name] = "OK"
                success_count += 1
            else:
                results[name] = "SKIP (kept old data)"
        except Exception as e:
            results[name] = f"FAIL: {e}"
            fail_count += 1
            logger.error("Guardian %-10s -> FAIL: %s", name, e, exc_info=True)

    # Invalidate caches if any source updated
    if success_count > 0 and idl is not None and hasattr(idl, "clear_caches"):
        try:
            idl.clear_caches()
            logger.info("Guardian: in-memory caches cleared (%d updated)", success_count)
        except Exception as e:
            logger.warning("Guardian: clear_caches failed: %s", e)

    # Strict failure tracking: only reset if ALL succeeded
    if success_count == len(targets) and fail_count == 0:
        _FAILURE_COUNT = 0
        _LAST_SUCCESS_TIME = time.time()
    else:
        _FAILURE_COUNT += 1
        if _FAILURE_COUNT >= 3:
            logger.critical(
                "Guardian ALERT: %d consecutive partial/failed syncs! Data may be stale.",
                _FAILURE_COUNT,
            )

    logger.info("Guardian sync complete (reason=%s): ok=%d fail=%d %s",
                reason, success_count, fail_count, results)
    return {
        "status": "OK" if success_count > 0 else "FAILED",
        "results": results,
    }
def _sync_all(reason: str = "scheduled") -> Dict[str, Any]:
    if idl is None:
        logger.critical("Guardian: idl unavailable")
        return {"status": "ERROR", "reason": "idl_unavailable"}

    if not _targets():
        logger.critical("Guardian: no targets available")
        return {"status": "ERROR", "reason": "no_targets"}

    # Global filelock prevents multi-worker race conditions
    try:
        lock_path = os.path.join(getattr(idl, "DATA_DIR", "."), "guardian")
        lock_obj = idl._lock_for(lock_path, timeout=GUARDIAN_LOCK_TIMEOUT)
        with lock_obj:
            return _do_sync_unlocked(reason)
    except TimeoutError:
        logger.info("Guardian: another worker is syncing — skipping cycle")
        return {"status": "SKIPPED", "reason": "another_worker_syncing"}
    except Exception as e:
        logger.exception("Guardian: sync crashed: %s", e)
        global _FAILURE_COUNT
        _FAILURE_COUNT += 1
        return {"status": "ERROR", "reason": str(e)}


def _run():
    logger.info("Data Guardian thread started (interval=%ss)", INTERVAL)

    # 1. IMMEDIATE startup sync (no grace period, no wait)
    try:
        _sync_all(reason="startup-immediate")
    except Exception as e:
        logger.exception("Guardian startup sync failed: %s", e)

    # 2. Daily loop
    while not _stop_event.is_set():
        try:
            if _stop_event.wait(timeout=INTERVAL):
                logger.info("Guardian stop requested")
                break
            _sync_all(reason="daily")
        except Exception as e:
            logger.exception("Guardian loop iteration crashed: %s", e)
            try:
                _stop_event.wait(timeout=60)
            except Exception:
                pass

    logger.info("Data Guardian exiting")


def start_guardian(force: bool = False) -> Optional[threading.Thread]:
    global _guardian_thread
    if not force and os.getenv("ENABLE_DATA_GUARDIAN", "true").lower() == "false":
        logger.info("Guardian disabled via ENABLE_DATA_GUARDIAN=false")
        return None

    with _thread_lock:
        if _guardian_thread is not None and _guardian_thread.is_alive():
            logger.info("Guardian already running")
            return _guardian_thread

        _stop_event.clear()
        _guardian_thread = threading.Thread(
            target=_run,
            daemon=True,
            name="orbit-data-guardian",
        )
        _guardian_thread.start()
        logger.info("Guardian thread started: %s", _guardian_thread.name)
        return _guardian_thread


def stop_guardian(timeout: float = 5.0) -> bool:
    _stop_event.set()
    if _guardian_thread is None:
        return True
    _guardian_thread.join(timeout=timeout)
    alive = _guardian_thread.is_alive()
    if not alive:
        logger.info("Guardian stopped cleanly")
    else:
        logger.warning("Guardian did not stop within %.1fs", timeout)
    return not alive


def guardian_status() -> Dict[str, Any]:
    alive = _guardian_thread is not None and _guardian_thread.is_alive()
    meta: Dict[str, Any] = {}
    if idl is not None and hasattr(idl, "_load_meta"):
        try:
            meta = idl._load_meta() or {}
        except Exception as e:
            logger.warning("guardian_status meta read failed: %s", e)
    return {
        "running": alive,
        "thread_name": (_guardian_thread.name if _guardian_thread else None),
        "interval_seconds": INTERVAL,
        "failure_count": _FAILURE_COUNT,
        "last_success_time": (
            datetime.fromtimestamp(_LAST_SUCCESS_TIME, timezone.utc).isoformat()
            if _LAST_SUCCESS_TIME else None
        ),
        "healthy": _FAILURE_COUNT < 3,
        "meta": meta,
    }


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    print("Self-test: running one sync synchronously...")
    if idl is None:
        print("FAIL: idl unavailable")
    else:
        result = _sync_all(reason="self-test")
        print("Sync:", result)
        print("Status:", guardian_status())
