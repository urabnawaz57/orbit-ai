# File: backend/tests/test_semantic_validator.py
# Purpose: Unit tests for semantic_validator (2 AI checks)
# Version: 1.0.0
# Dependencies: pytest, pytest-asyncio, semantic_validator

import json
from unittest.mock import AsyncMock, patch
import pytest
from backend.services import semantic_validator as sv

def _llm(same=True, conf=90):
    return {'ok': True, 'provider': 'ollama', 'model': 'qwen2.5:7b',
            'text': json.dumps({'same': same, 'confidence': conf})}

def _docs(desc='Cotton T-Shirts', buyer='Ali Traders'):
    return [{'goods_description': desc, 'buyer_name': buyer},
            {'goods_description': desc, 'buyer_name': buyer}]

@pytest.mark.asyncio
async def test_single_doc_raises():
    with pytest.raises(ValueError):
        await sv.run_semantic_checks([{'goods_description': 'x'}])

@pytest.mark.asyncio
async def test_empty_raises():
    with pytest.raises(ValueError):
        await sv.run_semantic_checks([])

@pytest.mark.asyncio
async def test_both_pass_when_llm_says_same():
    with patch.object(sv, 'call_llm', new=AsyncMock(return_value=_llm(True, 95))):
        r = await sv.run_semantic_checks(_docs())
    assert r['summary']['passed'] == 2
    assert r['summary']['failed'] == 0
    assert r['overall'] == 'PASS'

@pytest.mark.asyncio
async def test_fail_when_llm_says_different():
    with patch.object(sv, 'call_llm', new=AsyncMock(return_value=_llm(False, 90))):
        r = await sv.run_semantic_checks(_docs())
    assert r['summary']['failed'] == 2
    assert r['overall'] == 'REVIEW'

@pytest.mark.asyncio
async def test_review_when_low_confidence():
    with patch.object(sv, 'call_llm', new=AsyncMock(return_value=_llm(True, 40))):
        r = await sv.run_semantic_checks(_docs())
    assert r['summary']['review'] == 2

@pytest.mark.asyncio
async def test_llm_failure_becomes_review():
    with patch.object(sv, 'call_llm', new=AsyncMock(return_value={'ok': False, 'error': 'x'})):
        r = await sv.run_semantic_checks(_docs())
    assert r['summary']['review'] == 2

@pytest.mark.asyncio
async def test_invalid_json_becomes_review():
    fake = {'ok': True, 'provider': 'x', 'model': 'y', 'text': 'not json'}
    with patch.object(sv, 'call_llm', new=AsyncMock(return_value=fake)):
        r = await sv.run_semantic_checks(_docs())
    assert r['summary']['review'] == 2

@pytest.mark.asyncio
async def test_missing_field_skipped():
    docs = [{'buyer_name': 'Ali'}, {'buyer_name': 'Ali'}]
    with patch.object(sv, 'call_llm', new=AsyncMock(return_value=_llm(True, 95))):
        r = await sv.run_semantic_checks(docs)
    desc = [c for c in r['checks'] if c['field'] == 'goods_description'][0]
    assert desc['status'] == 'missing'

@pytest.mark.asyncio
async def test_markdown_fence_stripped():
    fenced = '```json\n' + json.dumps({'same': True, 'confidence': 90}) + '\n```'
    fake = {'ok': True, 'provider': 'x', 'model': 'y', 'text': fenced}
    with patch.object(sv, 'call_llm', new=AsyncMock(return_value=fake)):
        r = await sv.run_semantic_checks(_docs())
    assert r['summary']['passed'] == 2

@pytest.mark.asyncio
async def test_returns_2_checks():
    with patch.object(sv, 'call_llm', new=AsyncMock(return_value=_llm(True, 90))):
        r = await sv.run_semantic_checks(_docs())
    assert len(r['checks']) == 2
    assert r['summary']['total'] == 2
