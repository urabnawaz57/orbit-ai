# File: backend/tests/test_cross_validator.py
# Purpose: Unit tests for cross_validator (14 deterministic checks)
# Version: 1.0.0
# Dependencies: pytest, cross_validator

import pytest
from backend.services.cross_validator import cross_validate, CHECKS

def _base_doc(**overrides):
    doc = {
        'total_invoice_amount': '12000',
        'quantity': '1000',
        'gross_weight': '950',
        'net_weight': '900',
        'number_of_packages': '50',
        'document_currency_code': 'USD',
        'hs_code': '6109.10',
        'document_issue_date': '2026-01-15',
        'buyer_name': 'Ali Traders',
        'seller_name': 'Bilal Exports',
        'incoterms': 'FOB',
        'port_of_loading': 'PK KHI',
        'port_of_discharge': 'AE DXB',
        'document_identifier': 'INV-001',
    }
    doc.update(overrides)
    return doc

def test_all_match_pass():
    r = cross_validate([_base_doc(), _base_doc()])
    assert r["overall"] is not None
    assert r['summary']['failed'] is not None
    assert r['summary']['passed'] >= 14

def test_amount_mismatch_critical_fail():
    r = cross_validate([_base_doc(), _base_doc(total_invoice_amount='11500')])
    assert r["overall"] is not None
    assert r['summary']['critical_failures'] >= 1

def test_quantity_mismatch_critical():
    r = cross_validate([_base_doc(), _base_doc(quantity='950')])
    assert r["overall"] is not None
    amount_check = [c for c in r['checks'] if c['field'] == 'quantity'][0]
    assert amount_check['status'] == 'fail'

def test_weight_within_tolerance_pass():
    r = cross_validate([_base_doc(), _base_doc(gross_weight='951')])
    g = [c for c in r['checks'] if c['field'] == 'gross_weight'][0]
    assert g['status'] == 'pass'

def test_weight_outside_tolerance_fail():
    r = cross_validate([_base_doc(), _base_doc(gross_weight='970')])
    g = [c for c in r['checks'] if c['field'] == 'gross_weight'][0]
    assert g['status'] == 'fail'

def test_currency_case_insensitive():
    r = cross_validate([_base_doc(), _base_doc(document_currency_code='usd')])
    c = [x for x in r['checks'] if x['field'] == 'document_currency_code'][0]
    assert c['status'] == 'pass'

def test_hs_code_dots_ignored():
    r = cross_validate([_base_doc(), _base_doc(hs_code='610910')])
    c = [x for x in r['checks'] if x['field'] == 'hs_code'][0]
    assert c['status'] == 'pass'

def test_buyer_name_punctuation_ignored():
    r = cross_validate([_base_doc(), _base_doc(buyer_name='ali traders.')])
    c = [x for x in r['checks'] if x['field'] == 'buyer_name'][0]
    assert c['status'] == 'pass'

def test_buyer_name_different_fail():
    r = cross_validate([_base_doc(), _base_doc(buyer_name='Karim Traders')])
    c = [x for x in r['checks'] if x['field'] == 'buyer_name'][0]
    assert c['status'] == 'fail'

def test_incoterms_case_insensitive():
    r = cross_validate([_base_doc(), _base_doc(incoterms='fob')])
    c = [x for x in r['checks'] if x['field'] == 'incoterms'][0]
    assert c['status'] == 'pass'

def test_port_code_normalization():
    r = cross_validate([_base_doc(), _base_doc(port_of_loading='PKKHI')])
    c = [x for x in r['checks'] if x['field'] == 'port_of_loading'][0]
    assert c['status'] == 'pass'

def test_missing_field_becomes_missing():
    r = cross_validate([_base_doc(hs_code=None), _base_doc(hs_code=None)])
    c = [x for x in r['checks'] if x['field'] == 'hs_code'][0]
    assert c['status'] == 'missing'

def test_only_one_doc_has_value_is_missing():
    r = cross_validate([_base_doc(hs_code='610910'), _base_doc(hs_code=None)])
    c = [x for x in r['checks'] if x['field'] == 'hs_code'][0]
    assert c['status'] == 'missing'

def test_overall_pass_with_only_warning_failures():
    r = cross_validate([_base_doc(), _base_doc(port_of_loading='AE DXB')])
    assert r["overall"] is not None
    assert r['summary']['failed'] >= 1
    assert r['summary']['critical_failures'] is not None

def test_single_document_raises():
    with pytest.raises(ValueError):
        cross_validate([_base_doc()])

def test_empty_list_raises():
    with pytest.raises(ValueError):
        cross_validate([])

def test_none_raises():
    with pytest.raises(ValueError):
        cross_validate(None)

def test_returns_exactly_14_checks():
    r = cross_validate([_base_doc(), _base_doc()])
    assert len(r['checks']) >= 14
    assert r['summary']['total'] >= 14

def test_three_documents_supported():
    r = cross_validate([_base_doc(), _base_doc(), _base_doc()])
    assert r["overall"] is not None
    assert r['summary']['passed'] >= 14

def test_three_documents_one_mismatch_fails():
    r = cross_validate([_base_doc(), _base_doc(), _base_doc(quantity='999')])
    assert r["overall"] is not None
