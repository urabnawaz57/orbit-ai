# File: backend/services/semantic_validator.py
# Purpose: 2 AI-based semantic checks (description + buyer name)
# Version: 1.0.0
# Dependencies: json, logging, llm_client

import json
import logging
from backend.services.llm_client import call_llm

logger = logging.getLogger(__name__)

SEMANTIC_CHECKS = [
    ('Goods Description (semantic)', 'warning', 'goods_description'),
    ('Buyer Name (semantic)',       'warning', 'buyer_name'),
]

SYSTEM_PROMPT = (
    'You are a strict semantic comparison API for international trade documents. '
    'Return ONLY valid JSON with two keys: same (boolean) and confidence (0-100 integer). '
    'No markdown, no explanation.'
)


def _build_prompt(field_name, values):
    joined = '\n'.join('- ' + str(v) for v in values if v is not None)
    return (
        'Compare the following ' + field_name + ' values from different trade documents.\n'
        'Decide if they refer to the SAME thing (allow synonyms, formatting, '
        'abbreviations, minor spelling).\n'
        'Values:\n' + joined + '\n\n'
        'Return JSON only: {"same": true|false, "confidence": 0-100}'
    )


def _strip_fence(text):
    t = text.strip()
    if t.startswith('```json'):
        t = t[7:]
    elif t.startswith('```'):
        t = t[3:]
    if t.endswith('```'):
        t = t[:-3]
    return t.strip()


async def _semantic_compare(field_name, values):
    prompt = _build_prompt(field_name, values)
    try:
        result = await call_llm(prompt, system_prompt=SYSTEM_PROMPT)
    except Exception as exc:
        logger.warning('semantic LLM exception: %s', exc)
        return {'status': 'review', 'reason': 'llm_exception'}
    if not result.get('ok'):
        return {'status': 'review', 'reason': 'llm_failed'}
    raw = _strip_fence(result.get('text', ''))
    try:
        parsed = json.loads(raw)
        same = bool(parsed.get('same'))
        conf = int(parsed.get('confidence', 50))
    except (json.JSONDecodeError, ValueError, TypeError):
        return {'status': 'review', 'reason': 'invalid_json'}
    if same and conf >= 70:
        return {'status': 'pass', 'confidence': conf}
    if not same and conf >= 70:
        return {'status': 'fail', 'confidence': conf}
    return {'status': 'review', 'confidence': conf}


async def run_semantic_checks(documents):
    if not isinstance(documents, list) or len(documents) < 2:
        raise ValueError('At least 2 documents required')
    results = []
    passed = failed = review = 0
    for idx, (name, severity, field) in enumerate(SEMANTIC_CHECKS, start=1):
        values = [d.get(field) for d in documents if isinstance(d, dict) and d.get(field)]
        if len(values) < 2:
            results.append({'number': idx, 'name': name, 'severity': severity,
                            'field': field, 'status': 'missing', 'values': values})
            continue
        outcome = await _semantic_compare(field, values)
        status = outcome.get('status', 'review')
        if status == 'pass':
            passed += 1
        elif status == 'fail':
            failed += 1
        else:
            review += 1
        results.append({'number': idx, 'name': name, 'severity': severity,
                        'field': field, 'status': status,
                        'confidence': outcome.get('confidence'),
                        'values': values})
    return {
        'overall': 'PASS' if failed == 0 else 'REVIEW',
        'checks': results,
        'summary': {'total': len(SEMANTIC_CHECKS), 'passed': passed,
                    'failed': failed, 'review': review},
    }
