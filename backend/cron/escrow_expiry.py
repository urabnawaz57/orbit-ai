# File: backend/cron/escrow_expiry.py
# Purpose: Auto-refund (no ship) + auto-release (inspection) + warning emails
# Version: 1.2.0
# Dependencies: apscheduler, backend.db, backend.services

import logging
from datetime import datetime, timezone, timedelta
from typing import Any

from apscheduler.schedulers.asyncio import AsyncIOScheduler

from backend.db.supabase_client import get_supabase
from backend.services import escrow_service, trust_score_service
from backend.services.escrow_notifications import (
    notify_escrow_refunded, notify_escrow_released,
)
from backend.services.security_utils import log_security_event

logger = logging.getLogger(__name__)

SYSTEM_ACTOR = "00000000-0000-0000-0000-000000000000"


def _log(level: str, action: str, message: str,
         transaction_id: str | None = None) -> None:
    entry = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "user_id": "system", "transaction_id": transaction_id or "-",
        "action": action, "message": message,
    }
    getattr(logger, level, logger.info)(entry)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


async def _notify(supabase, escrow_row, tx, kind: str) -> None:
    try:
        if kind == "refunded":
            await notify_escrow_refunded(supabase, escrow_row, tx)
        elif kind == "released":
            await notify_escrow_released(supabase, escrow_row, tx)
    except Exception as exc:
        _log("warning", f"notify_{kind}", f"failed: {exc}", tx.get("id"))


async def check_expired_escrows() -> dict[str, int]:
    """Auto-refund: seller did not ship within 7 days."""
    stats = {"checked": 0, "refunded": 0, "errors": 0}
    try:
        supabase = get_supabase()
        now_iso = _now_iso()
        resp = (supabase.table("escrows").select("id,transaction_id,status,expires_at")
                .eq("status", "held").execute())
        rows = getattr(resp, "data", None) or []

        for esc in rows:
            expires_at = esc.get("expires_at") or ""
            if expires_at >= now_iso:
                continue
            stats["checked"] += 1
            tx_id = esc.get("transaction_id")
            try:
                txr = supabase.table("transactions").select("*").eq("id", tx_id).limit(1).execute()
                tx_rows = getattr(txr, "data", None) or []
                if not tx_rows:
                    continue
                tx = tx_rows[0]
                if tx.get("status") != "funded":
                    continue

                result = await escrow_service.refund_escrow(
                    supabase=supabase, escrow_id=esc["id"],
                    actor_id=SYSTEM_ACTOR,
                    reason="auto_refund: seller did not ship within deadline",
                )
                if result.get("ok"):
                    stats["refunded"] += 1
                    _log("info", "auto_refund", "refunded", tx_id)
                    await _notify(supabase, esc, tx, "refunded")
                    await trust_score_service.apply_trust_delta(
                        supabase, tx["seller_id"], "refund",
                        transaction_id=tx_id,
                    )
                else:
                    stats["errors"] += 1
                    _log("warning", "auto_refund", f"failed: {result.get('error')}", tx_id)
            except Exception as exc:
                stats["errors"] += 1
                _log("error", "auto_refund", f"tx {tx_id}: {exc}", tx_id)

        if stats["checked"] > 0:
            _log("info", "check_expired_escrows",
                 f"done: checked={stats['checked']} refunded={stats['refunded']}")
        return stats
    except Exception as exc:
        _log("error", "check_expired_escrows", f"unexpected: {exc}")
        return stats


async def check_inspection_expired() -> dict[str, int]:
    """Auto-release: buyer did not confirm within 14 days."""
    stats = {"checked": 0, "released": 0, "errors": 0}
    try:
        supabase = get_supabase()
        cutoff = (datetime.now(timezone.utc) - timedelta(days=14)).isoformat()
        resp = (supabase.table("escrows").select("id,transaction_id,status")
                .eq("status", "held").execute())
        rows = getattr(resp, "data", None) or []

        for esc in rows:
            tx_id = esc.get("transaction_id")
            try:
                txr = supabase.table("transactions").select("*").eq("id", tx_id).limit(1).execute()
                tx_rows = getattr(txr, "data", None) or []
                if not tx_rows:
                    continue
                tx = tx_rows[0]
                if tx.get("status") != "delivered":
                    continue
                delivered_at = tx.get("delivered_at") or ""
                if delivered_at >= cutoff:
                    continue

                stats["checked"] += 1
                result = await escrow_service.release_escrow(
                    supabase=supabase, escrow_id=esc["id"],
                    actor_id=SYSTEM_ACTOR,
                )
                if result.get("ok"):
                    stats["released"] += 1
                    _log("info", "auto_release", "released", tx_id)
                    await _notify(supabase, esc, tx, "released")
                    await trust_score_service.apply_trust_delta(
                        supabase, tx["buyer_id"], "success_tx",
                        transaction_id=tx_id,
                    )
                    await trust_score_service.apply_trust_delta(
                        supabase, tx["seller_id"], "success_tx",
                        transaction_id=tx_id,
                    )
                else:
                    stats["errors"] += 1
                    _log("warning", "auto_release", f"failed: {result.get('error')}", tx_id)
            except Exception as exc:
                stats["errors"] += 1
                _log("error", "auto_release", f"tx {tx_id}: {exc}", tx_id)

        if stats["checked"] > 0:
            _log("info", "check_inspection_expired",
                 f"done: checked={stats['checked']} released={stats['released']}")
        return stats
    except Exception as exc:
        _log("error", "check_inspection_expired", f"unexpected: {exc}")
        return stats


async def check_auto_release_warning() -> dict[str, int]:
    """Send warning at day 10 for pending deliveries."""
    stats = {"checked": 0, "warned": 0, "errors": 0}
    try:
        supabase = get_supabase()
        start = (datetime.now(timezone.utc) - timedelta(days=11)).isoformat()
        end = (datetime.now(timezone.utc) - timedelta(days=10)).isoformat()
        resp = (supabase.table("escrows").select("id,transaction_id,status")
                .eq("status", "held").execute())
        rows = getattr(resp, "data", None) or []

        for esc in rows:
            tx_id = esc.get("transaction_id")
            try:
                txr = supabase.table("transactions").select("*").eq("id", tx_id).limit(1).execute()
                tx_rows = getattr(txr, "data", None) or []
                if not tx_rows:
                    continue
                tx = tx_rows[0]
                if tx.get("status") != "delivered":
                    continue
                delivered_at = tx.get("delivered_at") or ""
                if not (start <= delivered_at < end):
                    continue
                stats["checked"] += 1
                await log_security_event(
                    supabase, "auto_release_warning", severity="info",
                    user_id=tx["buyer_id"], detail={"transaction_id": tx_id},
                )
                stats["warned"] += 1
            except Exception as exc:
                stats["errors"] += 1
                _log("error", "check_auto_release_warning", f"tx {tx_id}: {exc}", tx_id)

        return stats
    except Exception as exc:
        _log("error", "check_auto_release_warning", f"unexpected: {exc}")
        return stats


def build_scheduler() -> AsyncIOScheduler:
    scheduler = AsyncIOScheduler(timezone="UTC")
    scheduler.add_job(check_expired_escrows, "interval", hours=1,
                      id="escrow_expiry_check", replace_existing=True, max_instances=1)
    scheduler.add_job(check_inspection_expired, "interval", hours=1,
                      id="inspection_expiry_check", replace_existing=True, max_instances=1)
    scheduler.add_job(check_auto_release_warning, "interval", hours=6,
                      id="auto_release_warning", replace_existing=True, max_instances=1)
    return scheduler