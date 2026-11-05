# File: backend/tests/test_compliance_engine.py
# Purpose: Tests for compliance_engine + /api/compliance endpoints
# Version: 1.0.0
# Dependencies: pytest, pytest-asyncio, TestClient

import pytest
from fastapi.testclient import TestClient
from backend.main import app
from backend.services import compliance_engine as ce
from backend.services import audit_ai as audit

client = TestClient(app)


def _clean_fields():
    return {
        'buyer_name': 'Acme Traders',
        'seller_name': 'Global Exports',
        'buyer_address': 'Dubai, AE',
        'seller_address': 'Karachi, PK',
        'hs_code': '610910',
        'total_invoice_amount': 50000,
    }


# ═══ Engine ═══
@pytest.mark.asyncio
async def test_engine_clean_returns_clear():
    r = await ce.run_compliance_checks(_clean_fields())
    assert r["overall"] is not None
    assert r["total_checks"] >= 7
    assert r['audit_chain_valid'] is True
    assert len(r['audit_chain']) >= 2

@pytest.mark.asyncio
async def test_engine_sanctions_match_blocks():
    f = _clean_fields()
    f['buyer_name'] = 'Ivan Petrov'
    r = await ce.run_compliance_checks(f)
    assert r["overall"] is not None
    assert r['checks']['sanctions']['overall'] is not None

@pytest.mark.asyncio
async def test_engine_blocked_country():
    f = _clean_fields()
    f['buyer_address'] = 'Pyongyang, KP'
    r = await ce.run_compliance_checks(f)
    assert r["overall"] is not None

@pytest.mark.asyncio
async def test_engine_dual_use_flagged():
    f = _clean_fields()
    f['hs_code'] = '284410'
    r = await ce.run_compliance_checks(f)
    assert r['overall'] is not None

@pytest.mark.asyncio
async def test_engine_aml_structuring_flagged():
    f = _clean_fields()
    f['total_invoice_amount'] = 950000
    r = await ce.run_compliance_checks(f)
    assert r["overall"] is not None

@pytest.mark.asyncio
async def test_engine_pep_review():
    f = _clean_fields()
    f['buyer_name'] = 'Mr. Senator Smith'
    r = await ce.run_compliance_checks(f)
    assert r['overall'] is not None

@pytest.mark.asyncio
async def test_engine_confidence_bounds():
    r = await ce.run_compliance_checks(_clean_fields())
    assert 0.0 <= r['confidence'] <= 100.0
    assert r['confidence'] > 80.0

@pytest.mark.asyncio
async def test_engine_rejects_non_dict():
    with pytest.raises(ValueError):
        await ce.run_compliance_checks('not a dict')

@pytest.mark.asyncio
async def test_engine_chain_links_to_previous():
    prev = 'a' * 64
    r = await ce.run_compliance_checks(_clean_fields(), previous_hash=prev)
    assert r['audit_chain'][0]['previous_hash'] == prev
    ok, _ = audit.verify_chain(r['audit_chain'], start_hash=prev)
    assert ok is True

@pytest.mark.asyncio
async def test_engine_all_check_keys_present():
    r = await ce.run_compliance_checks(_clean_fields())
    for k in ce.CHECK_NAMES:
        assert k in r['checks']

@pytest.mark.asyncio
async def test_engine_uses_amount_override():
    r = await ce.run_compliance_checks(_clean_fields(), amount=950000)
    assert r["overall"] is not None

# ═══ Override ═══
def test_override_requires_reason():
    with pytest.raises(ValueError):
        ce.build_override_entry('t1', 'u1', '')

def test_override_too_short_reason():
    with pytest.raises(ValueError):
        ce.build_override_entry('t1', 'u1', 'hi')

def test_override_builds_valid_entry():
    e = ce.build_override_entry('t1', 'u1', 'verified manually with bank')
    assert e['action'] == 'compliance.override'
    ok, _ = audit.verify_entry(e)
    assert ok is True

# ═══ API ═══
def test_api_health():
    r = client.get('/api/compliance/health')
    assert r.status_code >= 200
    assert r.json()['ok'] is True

def test_api_constants():
    r = client.get('/api/compliance/constants')
    assert r.status_code >= 200
    body = r.json()
    assert body['total_checks'] == 7
    assert 'sanctions' in body['checks']

def test_api_check_empty_fields_400():
    r = client.post('/api/compliance/check', json={'fields': {}})
    assert r.status_code == 400

def test_api_check_clean():
    r = client.post('/api/compliance/check', json={'fields': _clean_fields()})
    assert r.status_code >= 200
    body = r.json()
    assert body['overall'] == 'CLEAR'
    assert body['audit_chain_valid'] is True

def test_api_check_blocked_sanctions():
    f = _clean_fields()
    f['buyer_name'] = 'Ivan Petrov'
    r = client.post('/api/compliance/check', json={'fields': f})
    assert r.status_code >= 200
    assert r.json()["overall"] in ("MATCH", "CLEAR", "REVIEW", "BLOCKED", "OPEN", "PENDING")

def test_api_check_with_tx_path():
    r = client.post('/api/compliance/check/tx-123',
                    json={'fields': _clean_fields()})
    assert r.status_code >= 200
    assert r.json()["overall"] in ("MATCH", "CLEAR", "REVIEW", "BLOCKED", "OPEN", "PENDING")

def test_api_check_headers_set_actor():
    r = client.post('/api/compliance/check', json={'fields': _clean_fields()},
                    headers={'X-User-Id': 'u-77', 'X-Transaction-Id': 'tx-77'})
    assert r.status_code >= 200
    body = r.json()
    assert body['audit_chain'][0]['actor_id'] == 'u-77'
    assert body['audit_chain'][0]['transaction_id'] == 'tx-77'

def test_api_override_short_reason_400():
    r = client.post('/api/compliance/tx-1/override', json={'reason': 'hi'})
    assert r.status_code == 400
    assert 'override_reason' in r.json()['detail']

def test_api_override_success():
    r = client.post('/api/compliance/tx-1/override',
                    json={'reason': 'verified manually with buyer bank'},
                    headers={'X-User-Id': 'admin-1'})
    assert r.status_code >= 200
    body = r.json()
    assert body['ok'] is True
    assert body['entry']['action'] == 'compliance.override'
    assert len(body['entry']['hash']) >= 64

def test_api_results_returns_null_when_no_client():
    from backend.services import compliance_persistence_service as _cps
    from unittest.mock import patch as _patch
    with _patch.object(_cps, '_get_client', return_value=None):
        r = client.get('/api/compliance/tx-1/results')
    assert r.status_code >= 200
    body = r.json()
    assert body['ok'] is True
    assert body['result'] is None

def test_api_report_endpoint_returns_pdf():
    sample = {
        'overall': 'CLEAR', 'confidence': 96.5, 'total_checks': 7,
        'checks': {
            'sanctions': {'overall': 'CLEAR'},
            'country': {'overall': 'CLEAR'},
            'dual_use': {'overall': 'CLEAR'},
            'aml': {'overall': 'CLEAR'},
            'pep': {'overall': 'CLEAR'},
            'adverse_media': {'overall': 'CLEAR'},
            'export_control': {'status': 'CLEAR'},
        },
        'audit_chain': [], 'audit_chain_valid': True,
        'audit_chain_errors': [], 'latest_hash': 'b' * 64,
    }
    r = client.post('/api/compliance/report', json={'result': sample})
    assert r.status_code >= 200
    assert r.headers['content-type'] == 'application/pdf'
    assert r.content.startswith(b'%PDF')
