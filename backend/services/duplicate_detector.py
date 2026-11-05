# File: backend/services/duplicate_detector.py
# Purpose: SHA-256 based document duplicate detection
# Version: 1.0.0

import hashlib
import logging

logger = logging.getLogger(__name__)


def compute_sha256(file_bytes):
    if not file_bytes:
        raise ValueError("empty_file")
    return hashlib.sha256(file_bytes).hexdigest()


def check_duplicate(file_bytes, seen_hashes):
    """
    seen_hashes: list of already-seen SHA-256 (from DB or session).
    Returns { is_duplicate, sha256, matched_hash }
    """
    sha = compute_sha256(file_bytes)
    if not seen_hashes:
        return {"is_duplicate": False, "sha256": sha, "matched_hash": None}
    return {
        "is_duplicate": sha in seen_hashes,
        "sha256": sha,
        "matched_hash": sha if sha in seen_hashes else None,
    }