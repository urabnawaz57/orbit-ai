# File: backend/services/forgery_detection_service.py
# Purpose: PDF forgery detection (metadata + structural heuristics)
# Version: 1.0.0
# Dependencies: re, hashlib, datetime, logging, pdfplumber

import re
import hashlib
import logging
from datetime import datetime, timezone

import pdfplumber

logger = logging.getLogger(__name__)

SUSPICIOUS_PRODUCERS = (
    'microsoft print to pdf',
    'soda pdf',
    'pdf24',
    'ilovepdf',
    'smallpdf',
    'foxit phantom',
    'sejda',
)

TRUSTED_PRODUCERS = (
    'adobe acrobat',
    'adobe livecycle',
    'microsoft word',
    'libreoffice',
    'openoffice',
    'latex',
    'pdftex',
)

CREATION_DATE_RE = re.compile(r"D:(\d{14})")
MOD_DATE_RE = re.compile(r"D:(\d{14})")

MIN_YEAR = 2000
MAX_FUTURE_DAYS = 30


def compute_sha256(file_bytes):
    if not file_bytes:
        raise ValueError('empty_file')
    return hashlib.sha256(file_bytes).hexdigest()


def _parse_pdf_date(s):
    if not s:
        return None
    m = CREATION_DATE_RE.search(str(s))
    if not m:
        return None
    raw = m.group(1)
    if len(raw) < 14:
        return None
    try:
        return datetime.strptime(raw[:14], '%Y%m%d%H%M%S').replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _extract_metadata(file_bytes):
    try:
        import io
        with pdfplumber.open(io.BytesIO(file_bytes)) as pdf:
            meta = dict(pdf.metadata or {})
            page_count = len(pdf.pages)
            return {'ok': True, 'metadata': meta, 'page_count': page_count}
    except Exception as exc:
        logger.warning('metadata extraction failed: %s', exc)
        return {'ok': False, 'error': str(exc)}


def _analyze_dates(meta):
    warnings = []
    now = datetime.now(timezone.utc)
    creation = _parse_pdf_date(meta.get('CreationDate'))
    mod = _parse_pdf_date(meta.get('ModDate'))
    if creation and creation.year < MIN_YEAR:
        warnings.append('creation_date_too_old')
    if creation and (now - creation).days < -MAX_FUTURE_DAYS:
        warnings.append('creation_date_in_future')
    if creation and mod:
        if mod < creation:
            warnings.append('mod_before_creation')
        if (mod - creation).days > 365:
            warnings.append('modified_more_than_year_after_creation')
    return warnings


def _analyze_producer(producer):
    warnings = []
    if not producer:
        warnings.append('producer_missing')
        return warnings
    p = producer.strip().lower()
    for s in SUSPICIOUS_PRODUCERS:
        if s in p:
            warnings.append('suspicious_producer: ' + s)
            break
    if not any(t in p for t in TRUSTED_PRODUCERS):
        warnings.append('unrecognized_producer')
    return warnings


def detect_forgery(file_bytes, previous_hashes=None):
    if not file_bytes:
        raise ValueError('empty_file')
    warnings = []
    sha = compute_sha256(file_bytes)

    # Duplicate check (same file uploaded before)
    if previous_hashes and sha in previous_hashes:
        warnings.append('duplicate_sha256')

    meta_result = _extract_metadata(file_bytes)
    if not meta_result.get('ok'):
        warnings.append('metadata_unreadable')
        meta = {}
        page_count = None
    else:
        meta = meta_result.get('metadata', {})
        page_count = meta_result.get('page_count')
        warnings.extend(_analyze_dates(meta))
        warnings.extend(_analyze_producer(meta.get('Producer')))

    # Score: 0.0 = safe, 1.0 = definitely forged
    penalty = 0.0
    for w in warnings:
        if w.startswith('suspicious_producer'):
            penalty += 0.30
        elif w == 'duplicate_sha256':
            penalty += 0.40
        elif w in ('creation_date_too_old', 'mod_before_creation',
                   'creation_date_in_future'):
            penalty += 0.25
        elif w == 'modified_more_than_year_after_creation':
            penalty += 0.10
        elif w == 'unrecognized_producer':
            penalty += 0.10
        elif w == 'producer_missing':
            penalty += 0.15
        elif w == 'metadata_unreadable':
            penalty += 0.20
    score = min(1.0, penalty)

    if score >= 0.60:
        status = 'LIKELY_FORGED'
    elif score >= 0.30:
        status = 'SUSPICIOUS'
    elif score > 0.0:
        status = 'MINOR_WARNINGS'
    else:
        status = 'CLEAN'

    return {
        'status': status,
        'score': round(score, 4),
        'file_sha256': sha,
        'warnings': warnings,
        'page_count': page_count,
        'producer': meta.get('Producer'),
        'creator': meta.get('Creator'),
    }
