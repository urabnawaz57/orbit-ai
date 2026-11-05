# File: backend/services/deep_aml_service.py
# Purpose: Deep AML pattern detection (velocity, IP, night, rapid, corridor)
# Version: 1.0.0
# Dependencies: datetime, logging

import logging
from datetime import datetime, timezone, timedelta

logger = logging.getLogger(__name__)

WINDOW_30D = timedelta(days=30)
WINDOW_7D = timedelta(days=7)
WINDOW_24H = timedelta(hours=24)

VELOCITY_30D_THRESHOLD = 10
VELOCITY_7D_THRESHOLD = 5
VELOCITY_24H_THRESHOLD = 3

MULTI_ACCOUNT_IP_THRESHOLD = 5
NIGHT_START_HOUR_UTC = 2
NIGHT_END_HOUR_UTC = 4
NIGHT_CLUSTER_THRESHOLD = 3
ROUND_AMOUNT_THRESHOLD = 0.8
RAPID_IN_OUT_HOURS = 1
RAPID_IN_OUT_THRESHOLD = 3

HIGH_RISK_COUNTRIES = {"KP", "IR", "SY", "CU", "RU", "BY", "MM", "VE", "LY", "SO"}


def _parse_iso(value):
    if not value:
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    try:
        s = str(value).replace("Z", "+00:00")
        d = datetime.fromisoformat(s)
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    except (ValueError, TypeError):
        return None


def _to_cents(v):
    if v is None:
        return None
    try:
        if isinstance(v, str):
            v = v.replace(",", "").strip()
        return int(round(float(v)))
    except (ValueError, TypeError):
        return None


def detect_velocity(transactions, now=None):
    if not isinstance(transactions, list):
        return {"triggered": False, "reason": "no_history"}
    now = now or datetime.now(timezone.utc)
    counts = {"30d": 0, "7d": 0, "24h": 0}
    for tx in transactions:
        if not isinstance(tx, dict):
            continue
        ts = _parse_iso(tx.get("created_at"))
        if not ts:
            continue
        delta = now - ts
        if delta <= WINDOW_30D:
            counts["30d"] += 1
        if delta <= WINDOW_7D:
            counts["7d"] += 1
        if delta <= WINDOW_24H:
            counts["24h"] += 1

    triggers = []
    if counts["30d"] >= VELOCITY_30D_THRESHOLD:
        triggers.append({"window": "30d", "count": counts["30d"],
                         "threshold": VELOCITY_30D_THRESHOLD})
    if counts["7d"] >= VELOCITY_7D_THRESHOLD:
        triggers.append({"window": "7d", "count": counts["7d"],
                         "threshold": VELOCITY_7D_THRESHOLD})
    if counts["24h"] >= VELOCITY_24H_THRESHOLD:
        triggers.append({"window": "24h", "count": counts["24h"],
                         "threshold": VELOCITY_24H_THRESHOLD})

    return {"triggered": len(triggers) > 0, "pattern": "velocity",
            "triggers": triggers, "counts": counts}


def detect_multi_account_same_ip(users_same_ip):
    if not users_same_ip or not isinstance(users_same_ip, list):
        return {"triggered": False, "reason": "no_ip_data"}
    unique = set(str(u) for u in users_same_ip if u)
    if len(unique) >= MULTI_ACCOUNT_IP_THRESHOLD:
        return {"triggered": True, "pattern": "multi_account_same_ip",
                "count": len(unique), "threshold": MULTI_ACCOUNT_IP_THRESHOLD}
    return {"triggered": False, "count": len(unique)}


def detect_night_cluster(transactions):
    if not isinstance(transactions, list):
        return {"triggered": False, "reason": "no_history"}
    night_count = 0
    for tx in transactions:
        if not isinstance(tx, dict):
            continue
        ts = _parse_iso(tx.get("created_at"))
        if not ts:
            continue
        if NIGHT_START_HOUR_UTC <= ts.hour < NIGHT_END_HOUR_UTC:
            night_count += 1
    if night_count >= NIGHT_CLUSTER_THRESHOLD:
        return {"triggered": True, "pattern": "night_cluster",
                "count": night_count, "threshold": NIGHT_CLUSTER_THRESHOLD,
                "window_utc": [NIGHT_START_HOUR_UTC, NIGHT_END_HOUR_UTC]}
    return {"triggered": False, "count": night_count}


def detect_round_amounts(amounts):
    if not isinstance(amounts, list) or not amounts:
        return {"triggered": False, "reason": "no_amounts"}
    cents = [_to_cents(a) for a in amounts]
    cents = [c for c in cents if c and c > 0]
    if not cents:
        return {"triggered": False, "reason": "no_valid_amounts"}
    round_count = sum(1 for c in cents if c % 100000 == 0 or c % 50000 == 0)
    ratio = round_count / len(cents)
    if ratio >= ROUND_AMOUNT_THRESHOLD and len(cents) >= 3:
        return {"triggered": True, "pattern": "round_amount_pattern",
                "round_count": round_count, "total": len(cents),
                "ratio": round(ratio, 3)}
    return {"triggered": False, "ratio": round(ratio, 3)}


def detect_high_risk_corridor(countries):
    if not isinstance(countries, list) or not countries:
        return {"triggered": False, "reason": "no_countries"}
    hits = [c for c in countries if str(c).upper() in HIGH_RISK_COUNTRIES]
    if hits:
        return {"triggered": True, "pattern": "high_risk_corridor",
                "matched": sorted(set(hits)),
                "list": sorted(HIGH_RISK_COUNTRIES)}
    return {"triggered": False}


def detect_rapid_in_out(transactions):
    if not isinstance(transactions, list) or len(transactions) < 2:
        return {"triggered": False, "reason": "insufficient"}
    parsed = []
    for tx in transactions:
        if not isinstance(tx, dict):
            continue
        ts = _parse_iso(tx.get("created_at"))
        if ts:
            parsed.append(ts)
    parsed.sort()
    rapid_pairs = 0
    for i in range(1, len(parsed)):
        if parsed[i] - parsed[i-1] <= timedelta(hours=RAPID_IN_OUT_HOURS):
            rapid_pairs += 1
    if rapid_pairs >= RAPID_IN_OUT_THRESHOLD:
        return {"triggered": True, "pattern": "rapid_in_out",
                "pairs": rapid_pairs, "threshold": RAPID_IN_OUT_THRESHOLD}
    return {"triggered": False, "pairs": rapid_pairs}


def run_deep_aml(user_id, transactions=None, amounts=None,
                 countries=None, users_same_ip=None):
    if not user_id:
        raise ValueError("missing_user_id")

    signals = []
    checks = [
        (detect_velocity, (transactions or [],)),
        (detect_night_cluster, (transactions or [],)),
        (detect_round_amounts, (amounts or [],)),
        (detect_high_risk_corridor, (countries or [],)),
        (detect_rapid_in_out, (transactions or [],)),
        (detect_multi_account_same_ip, (users_same_ip or [],)),
    ]
    for fn, args in checks:
        try:
            r = fn(*args)
            if r.get("triggered"):
                signals.append(r)
        except Exception as exc:
            logger.warning("deep_aml check failed: %s", exc)

    if not signals:
        return {"overall": "CLEAR", "signals": [], "risk_level": "low",
                "signal_count": 0}

    patterns = [s.get("pattern") for s in signals]
    high_risk = {"velocity", "multi_account_same_ip", "rapid_in_out",
                 "night_cluster", "high_risk_corridor"}
    risk = "high" if any(p in high_risk for p in patterns) else "medium"

    return {"overall": "FLAGGED", "risk_level": risk,
            "signals": signals, "signal_count": len(signals)}
