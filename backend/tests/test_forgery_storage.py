# File: backend/tests/test_forgery_storage.py
# Purpose: Tests for forgery_detection_service + storage_service
# Version: 1.0.0
# Dependencies: pytest, fpdf2

import io
import hashlib
from unittest.mock import MagicMock
import pytest
from fpdf import FPDF

from backend.services import forgery_detection_service as fd
from backend.services import storage_service as st


def _make_pdf(text='ORBIT TEST', producer=None, creator=None, creation=None):
    pdf = FPDF()
    pdf.add_page()
    pdf.set_font('Helvetica', size=12)
    pdf.cell(0, 10, text, new_x='LMARGIN', new_y='NEXT')
    if producer or creator or creation:
        pdf.set_producer(producer or 'TestProducer')
        pdf.set_creator(creator or 'TestCreator')
        if creation:
            pdf.set_creation_date(creation)
    return bytes(pdf.output())


# ═══ FORGERY ═══
def test_sha256_known():
    assert fd.compute_sha256(b'ORBIT') == hashlib.sha256(b'ORBIT').hexdigest()

def test_sha256_empty_raises():
    with pytest.raises(ValueError):
        fd.compute_sha256(b'')

def test_forgery_empty_file_raises():
    with pytest.raises(ValueError):
        fd.detect_forgery(b'')

def test_forgery_clean_pdf():
    pdf = _make_pdf('Clean invoice')
    r = fd.detect_forgery(pdf)
    assert r['status'] in ('CLEAN', 'MINOR_WARNINGS')
    assert len(r['file_sha256']) == 64
    assert 'duplicate_sha256' not in r['warnings']

def test_forgery_duplicate_detected():
    pdf = _make_pdf('Duplicate test')
    sha = fd.compute_sha256(pdf)
    r = fd.detect_forgery(pdf, previous_hashes=[sha])
    assert 'duplicate_sha256' in r['warnings']
    assert r['status'] in ('SUSPICIOUS', 'LIKELY_FORGED')
    assert r['score'] >= 0.40

def test_forgery_invalid_pdf():
    r = fd.detect_forgery(b'this is not a pdf')
    assert 'metadata_unreadable' in r['warnings']
    assert r['status'] in ('SUSPICIOUS', 'MINOR_WARNINGS')

def test_forgery_suspicious_producer():
    pdf = _make_pdf('Suspicious', producer='Microsoft Print to PDF')
    r = fd.detect_forgery(pdf)
    assert any('suspicious_producer' in w for w in r['warnings'])
    assert r['score'] >= 0.25

def test_forgery_trusted_producer():
    pdf = _make_pdf('Trusted', producer='Adobe Acrobat Pro')
    r = fd.detect_forgery(pdf)
    assert not any('suspicious_producer' in w for w in r['warnings'])

def test_forgery_returns_expected_keys():
    r = fd.detect_forgery(_make_pdf('Keys test'))
    for k in ['status', 'score', 'file_sha256', 'warnings', 'page_count']:
        assert k in r

def test_forgery_parse_pdf_date():
    d = fd._parse_pdf_date('D:20260115120000Z')
    assert d is not None
    assert d.year == 2026
    assert d.month == 1
    assert d.day == 15

def test_forgery_parse_pdf_date_bad():
    assert fd._parse_pdf_date('not a date') is None
    assert fd._parse_pdf_date(None) is None

def test_forgery_analyze_producer_missing():
    w = fd._analyze_producer(None)
    assert 'producer_missing' in w

def test_forgery_analyze_producer_unrecognized():
    w = fd._analyze_producer('Some Unknown Tool 1.0')
    assert 'unrecognized_producer' in w

def test_forgery_analyze_producer_trusted():
    w = fd._analyze_producer('LibreOffice 7.5')
    assert 'unrecognized_producer' not in w

# ═══ STORAGE ═══
VALID_UUID = '550e8400-e29b-41d4-a716-446655440000'
VALID_TX = '550e8400-e29b-41d4-a716-446655440001'
VALID_SHA = 'a' * 64

def test_storage_path_valid():
    p = st.build_path(VALID_UUID, VALID_TX, 'commercial_invoice', VALID_SHA)
    assert p.startswith(VALID_UUID + '/')
    assert VALID_TX in p
    assert 'commercial_invoice' in p
    assert p.endswith('.pdf')

def test_storage_path_invalid_user():
    with pytest.raises(ValueError, match='invalid_user_id'):
        st.build_path('not-a-uuid', VALID_TX, 'commercial_invoice', VALID_SHA)

def test_storage_path_invalid_tx():
    with pytest.raises(ValueError, match='invalid_transaction_id'):
        st.build_path(VALID_UUID, 'bad', 'commercial_invoice', VALID_SHA)

def test_storage_path_invalid_doc_type():
    with pytest.raises(ValueError, match='invalid_doc_type'):
        st.build_path(VALID_UUID, VALID_TX, '../etc/passwd', VALID_SHA)

def test_storage_path_invalid_sha():
    with pytest.raises(ValueError, match='invalid_file_sha256'):
        st.build_path(VALID_UUID, VALID_TX, 'commercial_invoice', 'zzz')

def test_storage_path_invalid_ext():
    with pytest.raises(ValueError, match='invalid_extension'):
        st.build_path(VALID_UUID, VALID_TX, 'commercial_invoice', VALID_SHA, 'exe')

def test_storage_validate_bucket_ok():
    assert st.validate_bucket(st.BUCKET_AI_DOCS) == st.BUCKET_AI_DOCS

def test_storage_validate_bucket_invalid():
    with pytest.raises(ValueError, match='invalid_bucket'):
        st.validate_bucket('evil_bucket')

def test_storage_service_init():
    s = st.StorageService(supabase_client=None)
    assert s._bucket == st.BUCKET_AI_DOCS

def test_storage_service_init_invalid_bucket():
    with pytest.raises(ValueError):
        st.StorageService(supabase_client=None, bucket='evil')

def test_storage_upload_requires_client():
    s = st.StorageService(supabase_client=None)
    with pytest.raises(RuntimeError, match='not_configured'):
        s.upload('some/path.pdf', b'data')

def test_storage_upload_empty_path():
    mock = MagicMock()
    s = st.StorageService(supabase_client=mock)
    with pytest.raises(ValueError, match='empty_path'):
        s.upload('', b'data')

def test_storage_upload_empty_file():
    mock = MagicMock()
    s = st.StorageService(supabase_client=mock)
    with pytest.raises(ValueError, match='empty_file'):
        s.upload('path.pdf', b'')

def test_storage_upload_invalid_content_type():
    mock = MagicMock()
    s = st.StorageService(supabase_client=mock)
    with pytest.raises(ValueError, match='invalid_content_type'):
        s.upload('path.pdf', b'data', content_type='image/png')

def test_storage_upload_calls_client():
    mock = MagicMock()
    mock.storage.from_.return_value.upload.return_value = None
    s = st.StorageService(supabase_client=mock)
    p = s.upload('u/t/file.pdf', b'data')
    assert p == 'u/t/file.pdf'
    mock.storage.from_.assert_called_with(st.BUCKET_AI_DOCS)

def test_storage_signed_url_empty_path():
    mock = MagicMock()
    s = st.StorageService(supabase_client=mock)
    with pytest.raises(ValueError, match='empty_path'):
        s.signed_url('')

def test_storage_delete_empty_path():
    mock = MagicMock()
    s = st.StorageService(supabase_client=mock)
    with pytest.raises(ValueError, match='empty_path'):
        s.delete('')
