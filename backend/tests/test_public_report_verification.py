import asyncio
from unittest.mock import patch

import pytest
from fastapi import HTTPException

from backend.api import verify


def test_public_verification_returns_saved_integrity_and_rule_summary():
    record = {
        "analysis_id": "report-1",
        "verification_hash": "a" * 64,
        "created_at": "2026-12-30T12:00:00+00:00",
        "risk_score": 20,
        "status": "REVIEW",
        "masked_9_columns": {
            "documents_count": 3,
            "doc_types_checked": ["COMMERCIAL_INVOICE", "PACKING_LIST", "BILL_OF_LADING"],
            "summary_counts": {"passed": 12, "warnings": 2, "failures": 0},
            "rule_findings": [{"rule_id": "X01", "title": "Field consistency", "status": "PASS"}],
        },
    }

    with patch.object(verify.database_service, "get_verification_record", return_value=record):
        result = asyncio.run(verify.verify_report("report-1"))

    assert result["status"] == "AUTHENTIC"
    assert result["analysis_id"] == "report-1"
    assert result["hash"] == "a" * 64
    assert result["document_count"] == 3
    assert result["verdict"] == "REVIEW"
    assert result["summary_counts"]["warnings"] == 2
    assert result["rule_findings"][0]["rule_id"] == "X01"


def test_public_verification_returns_not_found_for_unknown_report():
    with patch.object(verify.database_service, "get_verification_record", return_value=None):
        with pytest.raises(HTTPException) as err:
            asyncio.run(verify.verify_report("missing"))

    assert err.value.status_code == 404
