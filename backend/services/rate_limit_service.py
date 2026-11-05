# File: backend/services/rate_limit_service.py
# Purpose: Per-user per-day rate limiting (in-memory, thread-safe)
# Version: 1.0.0
# Dependencies: threading, datetime

import threading
import logging
from datetime import datetime, timezone

logger = logging.getLogger(__name__)

MAX_FILES_PER_USER_DAY = 50
MAX_BYTES_PER_USER_DAY = 200 * 1024 * 1024  # 200 MB


class _Store:
    def __init__(self):
        self._lock = threading.Lock()
        self._counts = {}    # user_id -> (date_str, count, bytes)
        self._window_seconds = 24 * 60 * 60

    def _today(self):
        return datetime.now(timezone.utc).strftime("%Y-%m-%d")

    def check_and_increment(self, user_id, size_bytes):
        if not user_id:
            return {"ok": False, "error": "missing_user_id"}
        if size_bytes is None or size_bytes < 0:
            return {"ok": False, "error": "invalid_size"}

        today = self._today()
        with self._lock:
            entry = self._counts.get(user_id)
            if not entry or entry[0] != today:
                self._counts[user_id] = [today, 0, 0]
                entry = self._counts[user_id]

            cur_count = entry[1]
            cur_bytes = entry[2]

            if cur_count + 1 > MAX_FILES_PER_USER_DAY:
                return {"ok": False, "error": "daily_file_limit_reached",
                        "limit": MAX_FILES_PER_USER_DAY, "used": cur_count}

            if cur_bytes + size_bytes > MAX_BYTES_PER_USER_DAY:
                return {"ok": False, "error": "daily_bytes_limit_reached",
                        "limit_bytes": MAX_BYTES_PER_USER_DAY, "used_bytes": cur_bytes}

            entry[1] = cur_count + 1
            entry[2] = cur_bytes + size_bytes
            return {"ok": True, "used": entry[1], "limit": MAX_FILES_PER_USER_DAY,
                    "used_bytes": entry[2], "limit_bytes": MAX_BYTES_PER_USER_DAY}

    def get_usage(self, user_id):
        today = self._today()
        with self._lock:
            entry = self._counts.get(user_id)
            if not entry or entry[0] != today:
                return {"used": 0, "limit": MAX_FILES_PER_USER_DAY,
                        "used_bytes": 0, "limit_bytes": MAX_BYTES_PER_USER_DAY}
            return {"used": entry[1], "limit": MAX_FILES_PER_USER_DAY,
                    "used_bytes": entry[2], "limit_bytes": MAX_BYTES_PER_USER_DAY}

    def reset(self):
        with self._lock:
            self._counts.clear()


_store = _Store()


def check_and_increment(user_id, size_bytes):
    return _store.check_and_increment(user_id, size_bytes)


def get_usage(user_id):
    return _store.get_usage(user_id)


def reset_all():
    """For testing only."""
    _store.reset()
