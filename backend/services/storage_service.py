# File: backend/services/storage_service.py
# Purpose: Supabase Storage wrapper (private buckets, path building)
# Version: 1.0.0
# Dependencies: re, logging, supabase

import re
import logging

logger = logging.getLogger(__name__)

BUCKET_AI_DOCS = 'orbit-ai-docs'
BUCKET_KYC = 'orbit-kyc'
BUCKET_EVIDENCE = 'orbit-evidence'

ALLOWED_BUCKETS = {BUCKET_AI_DOCS, BUCKET_KYC, BUCKET_EVIDENCE}

_UUID_RE = re.compile(
    r'^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$',
    re.IGNORECASE,
)
_DOC_TYPE_SAFE = re.compile(r'^[a-z][a-z0-9_]{0,40}$')
_SHA_PREFIX = re.compile(r'^[0-9a-f]{8,64}$')


def build_path(user_id, transaction_id, doc_type, file_sha256, filename_ext='pdf'):
    if not user_id or not _UUID_RE.match(str(user_id)):
        raise ValueError('invalid_user_id')
    if not transaction_id or not _UUID_RE.match(str(transaction_id)):
        raise ValueError('invalid_transaction_id')
    if not doc_type or not _DOC_TYPE_SAFE.match(str(doc_type)):
        raise ValueError('invalid_doc_type')
    if not file_sha256 or not _SHA_PREFIX.match(str(file_sha256)):
        raise ValueError('invalid_file_sha256')
    ext = str(filename_ext).lower().lstrip('.')
    if ext not in ('pdf',):
        raise ValueError('invalid_extension')
    return '{}/{}/{}_{}.{}'.format(
        user_id, transaction_id, doc_type, file_sha256[:16], ext
    )


def validate_bucket(bucket):
    if bucket not in ALLOWED_BUCKETS:
        raise ValueError('invalid_bucket: ' + str(bucket))
    return bucket


class StorageService:
    def __init__(self, supabase_client=None, bucket=BUCKET_AI_DOCS):
        self._client = supabase_client
        self._bucket = validate_bucket(bucket)

    def _ensure_client(self):
        if self._client is None:
            raise RuntimeError('supabase_client_not_configured')
        return self._client

    def upload(self, path, file_bytes, content_type='application/pdf', upsert=False):
        if not path:
            raise ValueError('empty_path')
        if not file_bytes:
            raise ValueError('empty_file')
        if content_type != 'application/pdf':
            raise ValueError('invalid_content_type: ' + str(content_type))
        client = self._ensure_client()
        try:
            client.storage.from_(self._bucket).upload(
                path, file_bytes,
                {'content-type': content_type, 'upsert': 'true' if upsert else 'false'}
            )
        except Exception as exc:
            logger.warning('storage upload failed: %s', exc)
            raise
        return path

    def signed_url(self, path, expires_in=3600):
        if not path:
            raise ValueError('empty_path')
        client = self._ensure_client()
        try:
            res = client.storage.from_(self._bucket).create_signed_url(
                path, int(expires_in)
            )
            if isinstance(res, dict):
                return res.get('signedURL') or res.get('signed_url')
            return None
        except Exception as exc:
            logger.warning('signed_url failed: %s', exc)
            raise

    def delete(self, path):
        if not path:
            raise ValueError('empty_path')
        client = self._ensure_client()
        try:
            client.storage.from_(self._bucket).remove([path])
        except Exception as exc:
            logger.warning('delete failed: %s', exc)
            raise
        return True
