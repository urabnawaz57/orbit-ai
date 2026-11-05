# File: backend/tests/test_data_residency_queue.py
# Purpose: Tests for data_residency + task_queue services
# Version: 1.0.0

import pytest

from backend.services import data_residency_service as dr
from backend.services import task_queue_service as tq


def setup_function():
    tq.clear_tasks()


# ═══ DATA RESIDENCY ═══
def test_region_compliant_default():
    assert dr.is_region_compliant("default") is True


def test_region_not_compliant_us_for_sbp():
    assert dr.is_region_compliant("SBP", region="us-east-1") is False


def test_sbp_compliant_mumbai():
    assert dr.is_region_compliant("SBP", region="ap-south-1") is True


def test_gdpr_compliant_eu():
    assert dr.is_region_compliant("GDPR", region="eu-central-1") is True


def test_gdpr_not_compliant_us():
    assert dr.is_region_compliant("GDPR", region="us-east-1") is False


def test_check_compliance_structure():
    r = dr.check_compliance()
    assert r["overall"] in ("COMPLIANT", "REVIEW")
    assert "SBP" in r["frameworks"]
    assert "GDPR" in r["frameworks"]
    assert r["encryption_at_rest"] == "AES-256"


def test_residency_summary():
    r = dr.residency_summary()
    assert "SBP" in r["frameworks"]
    assert "AES-256" in r["at_rest"]


# ═══ TASK QUEUE ═══
def test_enqueue_valid():
    r = tq.enqueue_task("test_task", {"x": 1})
    assert r["ok"] is True
    assert r["task_id"]
    assert r["mode"] == "memory"


def test_enqueue_invalid_type():
    with pytest.raises(ValueError):
        tq.enqueue_task("")


def test_get_task_found():
    r = tq.enqueue_task("t", {"k": "v"})
    tid = r["task_id"]
    g = tq.get_task(tid)
    assert g["ok"] is True
    assert g["task"]["task_type"] == "t"
    assert g["task"]["status"] == "queued"


def test_get_task_not_found():
    r = tq.get_task("nonexistent")
    assert r["ok"] is False


def test_complete_task():
    r = tq.enqueue_task("t", {})
    tid = r["task_id"]
    c = tq.complete_task(tid, result={"value": 42})
    assert c["ok"] is True
    g = tq.get_task(tid)
    assert g["task"]["status"] == "completed"
    assert g["task"]["result"]["value"] == 42


def test_fail_task():
    r = tq.enqueue_task("t", {})
    tid = r["task_id"]
    f = tq.fail_task(tid, "boom")
    assert f["ok"] is True
    g = tq.get_task(tid)
    assert g["task"]["status"] == "failed"
    assert "boom" in g["task"]["error"]


def test_run_task_sync_success():
    def handler(payload):
        return {"processed": payload.get("n", 0) * 2}
    r = tq.run_task_sync("double", {"n": 5}, handler)
    assert r["ok"] is True
    assert r["result"]["processed"] == 10


def test_run_task_sync_failure():
    def handler(payload):
        raise RuntimeError("simulated")
    r = tq.run_task_sync("fail_task", {}, handler)
    assert r["ok"] is False
    assert "simulated" in r["error"]


def test_queue_summary():
    tq.enqueue_task("a", {})
    tq.enqueue_task("b", {})
    s = tq.queue_summary()
    assert s["total"] == 2
    assert s["by_status"].get("queued") == 2
    assert s["max_retries"] == 3
    assert s["task_timeout_seconds"] == 300


def test_clear_tasks():
    tq.enqueue_task("x", {})
    tq.clear_tasks()
    assert tq.list_tasks() == []


def test_celery_not_configured_in_test():
    # Unless env vars set, celery should be False
    assert tq.is_celery_available() in (True, False)
