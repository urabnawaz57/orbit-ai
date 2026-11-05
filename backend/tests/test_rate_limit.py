# File: backend/tests/test_rate_limit.py
# Purpose: Unit tests for in-memory rate limiter
# Version: 1.0.0
# Dependencies: pytest, backend.middleware.rate_limit

import time

import pytest

from backend.middleware import rate_limit as rl


def setup_function(_):
    rl.reset_buckets()


def test_allows_under_limit():
    for _ in range(5):
        ok, _ = rl.check_rate("k1", max_requests=5, window_seconds=60)
        assert ok is True


def test_blocks_over_limit():
    for _ in range(3):
        ok, _ = rl.check_rate("k2", max_requests=3, window_seconds=60)
        assert ok is True
    ok, retry = rl.check_rate("k2", max_requests=3, window_seconds=60)
    assert ok is False
    assert retry >= 1


def test_separate_keys_independent():
    rl.check_rate("a", 1, 60)
    ok, _ = rl.check_rate("b", 1, 60)
    assert ok is True


def test_window_slides():
    ok, _ = rl.check_rate("k3", 1, 1)
    assert ok is True
    ok, _ = rl.check_rate("k3", 1, 1)
    assert ok is False
    time.sleep(1.2)
    ok, _ = rl.check_rate("k3", 1, 1)
    assert ok is True


def test_invalid_params():
    with pytest.raises(ValueError):
        rl.check_rate("k", 0, 60)
    with pytest.raises(ValueError):
        rl.check_rate("k", 10, 0)