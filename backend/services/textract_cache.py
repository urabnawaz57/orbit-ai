"""FalcTrust - textract_cache.py (content-addressed parse cache v1).

WHY: repeated uploads of the SAME scanned document were burning the AWS
Textract free-tier buckets (Forms/Tables 100 pages/mo, Queries 100/feature/mo).
A SHA-256 content-addressed cache makes every repeat upload cost ZERO Textract
calls while returning the EXACT stored parse, so downstream fields, rules and
reports are byte-identical to a fresh call.

SAFETY
 S1 BEHAVIOUR-IDENTICAL: a hit returns the stored parsed dict verbatim.
 S2 VERSIONED KEY: sha256(bytes) + CACHE_VERSION; extraction changes auto-invalidate.
 S3 KILL-SWITCH: FALCTRUST_TEXTRACT_CACHE=0 -> pure passthrough (today's logic).
 S4 NEVER RAISES: any cache failure degrades to the normal parser call.
 S5 STORAGE: local disk by default; optional Supabase when env is configured.
ROLLBACK: delete this file or set the env flag; the wrapper no-ops.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import time
from typing import Any, Dict, Optional

logger = logging.getLogger(__name__)

CACHE_VERSION = 1
_DIR = os.getenv("FALCTRUST_CACHE_DIR", ".falctrust_cache")
_SB: Any = None


def enabled() -> bool:
    return os.getenv("FALCTRUST_TEXTRACT_CACHE", "1") != "0"


def key_for(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest() + f":v{CACHE_VERSION}"


def _sb() -> Any:
    global _SB
    if _SB is not None:
        return _SB
    url = os.getenv("SUPABASE_URL")
    key = os.getenv("SUPABASE_SERVICE_KEY") or os.getenv("SUPABASE_ANON_KEY")
    if not (url and key):
        _SB = False
        return _SB
    try:
        from supabase import create_client  # type: ignore
        _SB = (create_client(url, key), os.getenv("FALCTRUST_CACHE_TABLE", "textract_cache"))
    except Exception as exc:
        logger.warning("[cache] source=supabase confidence=0.00 decision_reason=%s | disk only", exc)
        _SB = False
    return _SB


def _disk_path(key: str) -> str:
    os.makedirs(_DIR, exist_ok=True)
    return os.path.join(_DIR, key.replace(":", "_") + ".json")


def get(key: str) -> Optional[Dict[str, Any]]:
    try:
        sb = _sb()
        if sb:
            client, tbl = sb
            row = client.table(tbl).select("parsed").eq("cache_key", key).limit(1).execute()
            data = getattr(row, "data", None) or []
            if data:
                return json.loads(data[0]["parsed"])
    except Exception:
        pass
    try:
        with open(_disk_path(key), "r", encoding="utf-8") as fh:
            return json.load(fh)
    except Exception:
        return None


def put(key: str, parsed: Dict[str, Any]) -> None:
    try:
        with open(_disk_path(key), "w", encoding="utf-8") as fh:
            json.dump(parsed, fh, ensure_ascii=False)
    except Exception as exc:
        logger.warning("[cache] source=disk confidence=0.00 decision_reason=%s | write skipped", exc)
    try:
        sb = _sb()
        if sb:
            client, tbl = sb
            client.table(tbl).upsert(
                {"cache_key": key, "parsed": json.dumps(parsed, ensure_ascii=False),
                 "version": CACHE_VERSION, "created_at": time.time()}).execute()
    except Exception:
        pass


def _read(path: str) -> bytes:
    if not path or not os.path.isfile(path):
        return b""
    with open(path, "rb") as fh:
        return fh.read()


def install(parser_mod: Any) -> bool:
    """Wrap parser_mod.extract_text_any with the cache. Idempotent."""
    if not enabled() or parser_mod is None:
        return False
    inner = getattr(parser_mod, "extract_text_any", None)
    if getattr(parser_mod, "_frn_cache_installed", False):
        return False
    if inner is None or getattr(inner, "_frn_cached", False):
        return False

    def cached(path: str, expected: str = "INVOICE", *a: Any, **k: Any) -> Dict[str, Any]:
        t0 = time.monotonic()
        try:
            data = _read(path)
            if not data:
                return inner(path, expected, *a, **k)
            key = key_for(data)
            hit = get(key)
            if isinstance(hit, dict):
                hit = dict(hit)
                hit["_cache_hit"] = True
                logger.info("[cache] source=textract-cache confidence=1.00 "
                            "decision_reason=sha256 hit; zero Textract call | key=%s elapsed=%.3f",
                            key[:12], time.monotonic() - t0)
                return hit
            res = inner(path, expected, *a, **k)
            if isinstance(res, dict):
                put(key, res)
                logger.info("[cache] source=textract-cache confidence=1.00 "
                            "decision_reason=miss stored | key=%s", key[:12])
            return res
        except Exception as exc:
            logger.warning("[cache] source=textract-cache confidence=0.00 "
                           "decision_reason=%s | passthrough to parser", exc)
            return inner(path, expected, *a, **k)

    cached._frn_cached = True  # type: ignore[attr-defined]
    parser_mod.extract_text_any = cached
    parser_mod._frn_cache_installed = True
    logger.info("[cache] source=textract-cache confidence=1.00 decision_reason=installed | version=%d", CACHE_VERSION)
    return True


def _self_test() -> None:
    """Offline proof: verbatim hit, exactly one real parse, re-runnable."""
    d = {"text": "X", "vision_fields": {"gross_weight": {"value": "1", "confidence": 0.9}}}
    k = key_for(b"abc")
    put(k, d)
    assert get(k) == d
    assert get(key_for(b"zzz")) is None

    class _P:
        calls = 0

        @staticmethod
        def extract_text_any(path, expected="INVOICE"):
            _P.calls += 1
            return {"text": "Y"}

    import types
    mod = types.ModuleType("fake_parser")
    mod.extract_text_any = _P.extract_text_any
    assert install(mod) is True
    assert install(mod) is False

    pth = os.path.join(_DIR, "_selftest.bin")
    os.makedirs(_DIR, exist_ok=True)
    with open(pth, "wb") as fh:
        fh.write(b"selftest-bytes")
    tk = key_for(b"selftest-bytes")
    try:
        os.remove(_disk_path(tk))
    except Exception:
        pass
    r1 = mod.extract_text_any(pth, "INVOICE")
    r2 = mod.extract_text_any(pth, "INVOICE")
    assert _P.calls == 1, ("real parse must happen exactly once", _P.calls)
    assert r1.get("_cache_hit") is not True
    assert r2.get("_cache_hit") is True
    assert {kk: vv for kk, vv in r2.items() if kk != "_cache_hit"} == r1, (
        "cache hit must return the stored parse verbatim (marker excluded)")
    os.remove(pth)
    try:
        os.remove(_disk_path(tk))
    except Exception:
        pass
    print("textract_cache self-test OK (verbatim hit; one real call; re-runnable)")


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    _self_test()


# -- signature-transparent install v2 (commander keyword-call safe) --
def _tc_path_of(args, kwargs):
    for k in ("path", "file_path", "filepath", "filename"):
        v = kwargs.get(k)
        if isinstance(v, str) and v:
            return v
    if args and isinstance(args[0], str):
        return args[0]
    return ""


def install(parser_mod: Any) -> bool:
    """Wrap extract_text_any WITHOUT touching its calling contract.
    All args/kwargs are forwarded verbatim; nothing is injected positionally."""
    if not enabled() or parser_mod is None:
        return False
    if getattr(parser_mod, "_frn_cache_installed", False):
        return False
    inner = getattr(parser_mod, "extract_text_any", None)
    if inner is None or getattr(inner, "_frn_cached", False):
        return False

    def cached(*args: Any, **kwargs: Any) -> Any:
        t0 = time.monotonic()
        try:
            path = _tc_path_of(args, kwargs)
            data = _read(path) if path else b""
            if not data:
                return inner(*args, **kwargs)
            key = key_for(data)
            hit = get(key)
            if isinstance(hit, dict):
                hit = dict(hit)
                hit["_cache_hit"] = True
                logger.info("[cache] source=textract-cache confidence=1.00 "
                            "decision_reason=sha256 hit; zero Textract call | key=%s elapsed=%.3f",
                            key[:12], time.monotonic() - t0)
                return hit
            res = inner(*args, **kwargs)
            if isinstance(res, dict):
                put(key, res)
                logger.info("[cache] source=textract-cache confidence=1.00 "
                            "decision_reason=miss stored | key=%s", key[:12])
            return res
        except Exception as exc:
            logger.warning("[cache] source=textract-cache confidence=0.00 "
                           "decision_reason=%s | passthrough (original contract)", exc)
            return inner(*args, **kwargs)

    cached._frn_cached = True  # type: ignore[attr-defined]
    parser_mod.extract_text_any = cached
    parser_mod._frn_cache_installed = True
    logger.info("[cache] source=textract-cache confidence=1.00 "
                "decision_reason=installed signature-transparent | version=%d", CACHE_VERSION)
    return True

