# File: backend/tests/test_deep_aml.py
# Purpose: Tests for deep_aml_service (FATF-aligned patterns)
# Version: 1.0.0

from datetime import datetime, timezone, timedelta

import pytest

from backend.services import deep_aml_service as aml


def _tx(days_ago=0, hours_ago=0, hour_utc=None):
    now = datetime.now(timezone.utc)
    if hour_utc is not None:
        today = now.replace(hour=hour_utc, minute=0, second=0, microsecond=0)
        return {"created_at": today.isoformat()}
    ts = now - timedelta(days=days_ago, hours=hours_ago)
    return {"created_at": ts.isoformat()}


# ═══ velocity ═══
def test_velocity_no_history():
    r = aml.detect_velocity(None)
    assert r["triggered"] is False


def test_velocity_empty():
    r = aml.detect_velocity([])
    assert r["triggered"] is False


def test_velocity_low_count():
    txs = [_tx(days_ago=2) for _ in range(3)]
    r = aml.detect_velocity(txs)
    assert r["triggered"] is False
    assert r["counts"]["30d"] == 3


def test_velocity_30d_triggers():
    txs = [_tx(days_ago=5) for _ in range(12)]
    r = aml.detect_velocity(txs)
    assert r["triggered"] is True
    assert any(t["window"] == "30d" for t in r["triggers"])


def test_velocity_24h_triggers():
    txs = [_tx(hours_ago=1) for _ in range(4)]
    r = aml.detect_velocity(txs)
    assert r["triggered"] is True
    assert any(t["window"] == "24h" for t in r["triggers"])


# ═══ multi account same IP ═══
def test_multi_account_empty():
    r = aml.detect_multi_account_same_ip(None)
    assert r["triggered"] is False


def test_multi_account_below_threshold():
    r = aml.detect_multi_account_same_ip(["u1", "u2", "u3"])
    assert r["triggered"] is False


def test_multi_account_triggers():
    r = aml.detect_multi_account_same_ip(["u1", "u2", "u3", "u4", "u5"])
    assert r["triggered"] is True
    assert r["count"] == 5


def test_multi_account_dedups():
    r = aml.detect_multi_account_same_ip(["u1"] * 10)
    assert r["triggered"] is False


# ═══ night cluster ═══
def test_night_empty():
    r = aml.detect_night_cluster([])
    assert r["triggered"] is False


def test_night_below_threshold():
    txs = [_tx(hour_utc=3) for _ in range(2)]
    r = aml.detect_night_cluster(txs)
    assert r["triggered"] is False


def test_night_triggers():
    txs = [_tx(hour_utc=2), _tx(hour_utc=3), _tx(hour_utc=3)]
    r = aml.detect_night_cluster(txs)
    assert r["triggered"] is True
    assert r["count"] >= 3


# ═══ round amounts ═══
def test_round_amounts_empty():
    r = aml.detect_round_amounts([])
    assert r["triggered"] is False


def test_round_amounts_non_round():
    r = aml.detect_round_amounts([1234, 5678, 9012])
    assert r["triggered"] is False


def test_round_amounts_trigger():
    r = aml.detect_round_amounts([500000, 500000, 500000, 500000])
    assert r["triggered"] is True
    assert r["ratio"] >= 0.8


def test_round_amounts_mixed():
    # 4 round + 1 non-round = 80% ratio (>= threshold)
    r = aml.detect_round_amounts([100000, 200000, 300000, 400000, 12345])
    assert r["triggered"] is True
    assert r["ratio"] >= 0.8


def test_round_amounts_below_threshold():
    # 3 round + 2 non-round = 60% ratio (< threshold)
    r = aml.detect_round_amounts([100000, 200000, 300000, 12345, 67890])
    assert r["triggered"] is False


# ═══ high risk corridor ═══
def test_corridor_clean():
    r = aml.detect_high_risk_corridor(["AE", "PK", "US"])
    assert r["triggered"] is False


def test_corridor_triggers():
    r = aml.detect_high_risk_corridor(["AE", "KP"])
    assert r["triggered"] is True
    assert "KP" in r["matched"]


def test_corridor_empty():
    r = aml.detect_high_risk_corridor([])
    assert r["triggered"] is False


# ═══ rapid in-out ═══
def test_rapid_insufficient():
    r = aml.detect_rapid_in_out([_tx(hours_ago=1)])
    assert r["triggered"] is False


def test_rapid_triggers():
    now = datetime.now(timezone.utc)
    txs = [{"created_at": (now - timedelta(minutes=i*30)).isoformat()}
           for i in range(5)]
    r = aml.detect_rapid_in_out(txs)
    assert r["triggered"] is True
    assert r["pairs"] >= 3


def test_rapid_spread_out():
    now = datetime.now(timezone.utc)
    txs = [{"created_at": (now - timedelta(days=i)).isoformat()}
           for i in range(5)]
    r = aml.detect_rapid_in_out(txs)
    assert r["triggered"] is False


# ═══ run_deep_aml ═══
def test_run_missing_user():
    with pytest.raises(ValueError, match="missing_user_id"):
        aml.run_deep_aml(None)


def test_run_clean():
    r = aml.run_deep_aml("u1", transactions=[_tx(days_ago=5)],
                         amounts=[12345], countries=["AE"])
    assert r["overall"] == "CLEAR"
    assert r["risk_level"] == "low"


def test_run_velocity_high_risk():
    txs = [_tx(days_ago=1) for _ in range(12)]
    r = aml.run_deep_aml("u1", transactions=txs)
    assert r["overall"] == "FLAGGED"
    assert r["risk_level"] == "high"


def test_run_corridor_flagged():
    r = aml.run_deep_aml("u1", countries=["KP"])
    assert r["overall"] == "FLAGGED"


def test_run_multiple_signals():
    txs = [_tx(days_ago=1) for _ in range(12)]
    r = aml.run_deep_aml("u1", transactions=txs,
                         countries=["IR", "KP"],
                         amounts=[500000]*5,
                         users_same_ip=["a","b","c","d","e"])
    assert r["overall"] == "FLAGGED"
    assert r["signal_count"] >= 3


def test_run_with_none_inputs():
    r = aml.run_deep_aml("u1")
    assert r["overall"] == "CLEAR"
