# File: backend/cron/list_refresh.py
# Purpose: Scheduled daily sanctions re-screening (FATF R.10/R.11)
# Version: 1.0.0
# Dependencies: list_refresh_service

import asyncio
import logging

from backend.services.list_refresh_service import refresh_all_users

logger = logging.getLogger(__name__)


async def run_daily_refresh():
    """Called by APScheduler or Render cron."""
    logger.info("list_refresh: starting daily run")
    try:
        result = await refresh_all_users()
        if result.get("ok"):
            logger.info(
                "list_refresh: completed run_id=%s users=%d new_matches=%d errors=%d duration_ms=%s",
                result["run_id"], result["users_checked"],
                result["new_match_count"], result["error_count"],
                result["duration_ms"],
            )
        else:
            logger.error("list_refresh failed: %s", result.get("error"))
        return result
    except Exception as exc:
        logger.exception("list_refresh crashed: %s", exc)
        return {"ok": False, "error": str(exc)[:200]}


def run_daily_refresh_sync():
    return asyncio.run(run_daily_refresh())


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
    r = run_daily_refresh_sync()
    print("Result:", r.get("run_id"), "| users:", r.get("users_checked"),
          "| matches:", r.get("new_match_count"), "| errors:", r.get("error_count"))