# File: backend/services/enterprise_data_guardian.py
# Purpose: 1-per-day background sync with absolute thread safety and no SQL.
# Version: 2.1.0 (Strict Daily Check + Safe Atomic Writes)
import os
import time
import logging
import threading
from datetime import datetime
from typing import Any, Callable, Dict, Optional
import requests
import json

logger = logging.getLogger(__name__)

try:
    from backend.services import international_data_loader as idl
except Exception as e:
    idl = None
    logger.critical("international_data_loader import failed: %s", e)

INTERVAL = 86400
STALE_THRESHOLD = 86400

_thread_lock = threading.Lock()
_guardian_thread: Optional[threading.Thread] = None
_stop_event = threading.Event()
_FAILURE_COUNT = 0

# یہ ویری ایبل یقینی بناتا ہے کہ ایک دن میں صرف ایک بار ڈاؤن لوڈ ہو
_SYNC_IN_PROGRESS = False
_LAST_SYNC_ATTEMPT = None
EU_SANCTIONS_URL = "https://data.opensanctions.org/datasets/latest/eu_fsf/targets.simple.csv"

def _try_download_eu_sanctions() -> bool:
    if idl is None: return False
    try:
        logger.info("Downloading EU Sanctions...")
        r = requests.get(EU_SANCTIONS_URL, timeout=20)
        if r.status_code != 200: return False
        
        lines = r.text.splitlines()
        if len(lines) < 1000: return False
            
        import csv, io
        reader = csv.DictReader(io.StringIO(r.text))
        out = []
        for row in reader:
            name = row.get("Name") or row.get("name") or row.get("caption")
            if name:
                out.append({"name": str(name).strip(), "aliases": [], "source": "EU"})
                
        if len(out) > 100:
            eu_file = os.path.join(idl.DATA_DIR, "eu_sanctions.json")
            idl._atomic_write(eu_file, json.dumps(out).encode("utf-8"))
            logger.info(f"EU Sanctions updated: {len(out)} records")
            return True
        return False
    except Exception as e:
        logger.warning(f"EU Sanctions download error: {e}")
        return False

def _targets() -> Dict[str, Callable[[], bool]]:
    if idl is None: return {}
    return {
        "sanctions": getattr(idl, "_try_download_sanctions", None),
        "fatf":      getattr(idl, "_try_download_fatf", None),
        "hs_codes":  getattr(idl, "_try_download_hs", None),
        "currency":  getattr(idl, "_try_download_currency", None),
        "eu_sanctions": _try_download_eu_sanctions,
    }

def _do_sync_unlocked(reason: str) -> Dict[str, Any]:
    global _FAILURE_COUNT
    results, targets = {}, _targets()
    success_count, fail_count = 0, 0

    logger.info(f"Background Sync started (reason={reason})")
    for name, fn in targets.items():
        if fn is None: continue
        try:
            if bool(fn()):
                results[name] = "OK"
                success_count += 1
            else:
                results[name] = "SKIP (kept old data)"
        except Exception as e:
            results[name] = f"FAIL: {e}"
            fail_count += 1

    # اگر کوئی بھی ڈیٹا اپڈیٹ ہوا ہے تو میموری کش صاف کریں
    if success_count > 0 and idl is not None and hasattr(idl, "clear_caches"):
        try: idl.clear_caches()
        except Exception: pass

    if success_count == len(targets) and fail_count == 0:
        _FAILURE_COUNT = 0
    else:
        _FAILURE_COUNT += 1

    return {"status": "OK" if success_count > 0 else "FAILED", "results": results}

def _sync_all(reason: str = "scheduled") -> Dict[str, Any]:
    if idl is None: return {"status": "ERROR"}
    try:
        # Multi-worker safety (File Lock)
        lock_path = os.path.join(getattr(idl, "DATA_DIR", "."), "guardian")
        lock_obj = idl._lock_for(lock_path, timeout=180)
        with lock_obj:
            return _do_sync_unlocked(reason)
    except TimeoutError:
        logger.info("Another worker is already downloading data. Skipping.")
        return {"status": "SKIPPED"}
    except Exception as e:
        logger.exception(f"Sync crashed: {e}")
        return {"status": "ERROR"}

def check_and_update_data():
    """یہ فنکشن دن میں صرف پہلی ریکویسٹ پر ٹرگر ہوگا"""
    global _SYNC_IN_PROGRESS, _LAST_SYNC_ATTEMPT
    if idl is None: return

    # اگر پہلے سے ڈاؤن لوڈنگ جاری ہے تو دوبارہ مت کریں
    with _thread_lock:
        if _SYNC_IN_PROGRESS:
            return
        
        # آج کی تاریخ چیک کریں
        today = datetime.now().date()
        if _LAST_SYNC_ATTEMPT == today:
            # آج کوشش کی جا چکی ہے (چاہے کامیاب ہو یا ناکام)، دوبارہ مت کریں
            return

        # فائل کی تاریخ چیک کریں
        ofac_file = os.path.join(idl.DATA_DIR, "sanctions.json")
        needs_update = False
        
        if not os.path.exists(ofac_file):
            needs_update = True
        else:
            file_date = datetime.fromtimestamp(os.path.getmtime(ofac_file)).date()
            if file_date < today:
                needs_update = True # کل کا ڈیٹا ہے، آج کا چاہیے

        if needs_update:
            logger.info("Data is from a previous day. Starting background sync...")
            _SYNC_IN_PROGRESS = True
            _LAST_SYNC_ATTEMPT = today
            
            # بیک گراؤنڈ تھریڈ شروع کریں تاکہ کلائنٹ کو انتظار نہ کرنا پڑے
            def _run_sync():
                global _SYNC_IN_PROGRESS
                try:
                    _sync_all(reason="daily-first-request")
                finally:
                    _SYNC_IN_PROGRESS = False # ڈاؤن لوڈ ختم، اب لاک کھولیں

            threading.Thread(target=_run_sync, daemon=True).start()
        else:
            # فائل آج کی ہے، کچھ نہیں کرنا
            _LAST_SYNC_ATTEMPT = today

def _run():
    try: _sync_all(reason="startup")
    except Exception: pass
    
    while not _stop_event.is_set():
        try:
            if _stop_event.wait(timeout=INTERVAL): break
            _sync_all(reason="daily-loop")
        except Exception: pass

def start_guardian(force: bool = False) -> Optional[threading.Thread]:
    global _guardian_thread
    with _thread_lock:
        if _guardian_thread is not None and _guardian_thread.is_alive():
            return _guardian_thread
        _stop_event.clear()
        _guardian_thread = threading.Thread(target=_run, daemon=True, name="orbit-guardian")
        _guardian_thread.start()
        return _guardian_thread