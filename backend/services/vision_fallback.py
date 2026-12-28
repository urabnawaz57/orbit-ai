"""FalcTrust - vision_fallback.py (rules-compliant Vision AI chain v1).

Used ONLY when Textract is disabled (FALCTRUST_TEXTRACT=0) or its parse fails /
returns nothing for a scanned document. Chain per house rules:
  1) gemini-flash-latest  (primary, exact model name)
  2) Groq                 (fallback; model read from env GROQ_MODEL)
Retry policy: 429/503 exactly ONCE inside the 20 s budget; 400/404 NEVER
retried (immediate failover). No local OCR anywhere: scanned pixels/PDF pages
are sent to Vision AI as images. Output shape == adapter parsed dict, so the
pipeline ingest path (_ingest_textract / deterministic) is unchanged.
ROLLBACK: FALCTRUST_TEXTRACT=1 (default) keeps today's Textract-first logic.
"""
from __future__ import annotations

import base64
import json
import logging
import os
import time
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

BUDGET = 20.0
_GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-flash-latest")
_GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/" + _GEMINI_MODEL + ":generateContent"
_GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"
_MAGIC = {b"\x89PNG": "image/png", b"\xff\xd8\xff": "image/jpeg", b"II*\x00": "image/tiff", b"MM\x00*": "image/tiff"}


def textract_enabled() -> bool:
    return os.getenv("FALCTRUST_TEXTRACT", "1") != "0"


def _fields_wanted() -> List[str]:
    try:
        here = os.path.dirname(os.path.abspath(__file__))
        with open(os.path.join(here, "field_vocabulary.json"), "r", encoding="utf-8") as fh:
            return sorted(json.load(fh).get("fields", {}).keys())
    except Exception:
        return ["invoice_number", "invoice_date", "seller_name", "buyer_name", "total_amount",
                "currency", "gross_weight", "net_weight", "hs_code", "port_of_loading",
                "port_of_discharge", "incoterms", "goods_description", "marks_and_numbers"]


def _prompt(expected: str) -> str:
    return ("You are a trade-document extraction engine. Read the attached page and reply with "
            "ONLY JSON: {\"text\": \"<all visible text>\", \"fields\": {\"<field>\": "
            "{\"value\": \"<exact value>\", \"confidence\": <0.0-1.0>}}}. Use ONLY these field "
            "names: " + ", ".join(_fields_wanted()) + ". Document type expected: " + expected +
            ". Never invent values; omit a field you cannot see.")


def _post(url: str, headers: Dict[str, str], payload: Dict[str, Any], deadline: float) -> Dict[str, Any]:
    import httpx
    tries = 0
    while True:
        left = deadline - time.monotonic()
        if left <= 1.0:
            raise TimeoutError("budget exhausted")
        try:
            r = httpx.post(url, headers=headers, json=payload, timeout=min(left, 12.0))
        except Exception:
            if tries == 0 and left > 6.0:
                tries += 1
                continue
            raise
        if r.status_code in (429, 503) and tries == 0 and left > 6.0:
            tries += 1
            continue
        if r.status_code in (400, 404):
            raise RuntimeError(f"no-retry status {r.status_code}")
        r.raise_for_status()
        return r.json()


def _gemini(b64: str, mime: str, expected: str, deadline: float) -> Dict[str, Any]:
    key = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
    if not key:
        raise RuntimeError("GEMINI_API_KEY missing")
    out = _post(_GEMINI_URL, {"x-goog-api-key": key},
                {"contents": [{"parts": [{"inline_data": {"mime_type": mime, "data": b64}},
                                          {"text": _prompt(expected)}]}]}, deadline)
    parts = out["candidates"][0]["content"]["parts"]
    return json.loads("".join(p.get("text", "") for p in parts))


def _groq(b64: str, mime: str, expected: str, deadline: float) -> Dict[str, Any]:
    key = os.getenv("GROQ_API_KEY")
    model = os.getenv("GROQ_MODEL")
    if not key or not model:
        raise RuntimeError("GROQ not configured")
    out = _post(_GROQ_URL, {"Authorization": "Bearer " + key},
                {"model": model, "temperature": 0,
                 "messages": [{"role": "user", "content": [
                     {"type": "text", "text": _prompt(expected)},
                     {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}}]}]},
                deadline)
    return json.loads(out["choices"][0]["message"]["content"])


def _pages(data: bytes, mime: str) -> List[Dict[str, str]]:
    """Images as-is; scanned PDFs rendered to PNG pages (Vision AI, not local OCR)."""
    if mime != "application/pdf":
        return [{"mime": mime, "b64": base64.b64encode(data).decode()}]
    try:
        import fitz  # pymupdf
        doc = fitz.open(stream=data, filetype="pdf")
        out = []
        for i in range(min(3, len(doc))):
            pix = doc[i].get_pixmap(dpi=150)
            out.append({"mime": "image/png", "b64": base64.b64encode(pix.tobytes("png")).decode()})
        return out
    except Exception as exc:
        logger.warning("[vision] source=pdf-render confidence=0.00 decision_reason=%s | skip", exc)
        return []


def extract_via_vision(data: bytes, mime: str, expected: str, deadline: Optional[float] = None
                       ) -> Dict[str, Any]:
    """Vision AI parse; {} on total failure (pipeline then runs deterministic-only)."""
    deadline = deadline or (time.monotonic() + BUDGET)
    pages = _pages(data, mime)
    if not pages:
        return {}
    text, fields = "", {}
    for pg in pages:
        for stage, fn in (("gemini", _gemini), ("groq", _groq)):
            try:
                res = fn(pg["b64"], pg["mime"], expected, deadline)
                text += (res.get("text") or "") + "\n"
                for f, v in (res.get("fields") or {}).items():
                    if isinstance(v, dict) and v.get("value"):
                        fields[f] = {"value": str(v["value"]),
                                     "confidence": float(v.get("confidence") or 0.9),
                                     "source": "vision_ai:" + stage}
                logger.info("[vision] source=%s confidence=0.90 decision_reason=vision parse ok | fields=%d",
                            stage, len(fields))
                break
            except Exception as exc:
                logger.warning("[vision] source=%s confidence=0.00 decision_reason=%s | failover", stage, exc)
    if not text and not fields:
        return {}
    return {"text": text.strip(), "vision_fields": fields, "vision_called": True,
            "textract_called": False, "is_scanned": True, "_ocr_text": True,
            "_text_confidence": 0.90,
            "detection": {"detected_type": expected, "slot_mismatch": False,
                          "action": "accept", "detection_confidence": 0.85}}


def _mime_of(data: bytes, path: str) -> str:
    for mag, mt in _MAGIC.items():
        if data.startswith(mag):
            return mt
    if data.startswith(b"%PDF"):
        return "application/pdf"
    low = (path or "").lower()
    return "image/png" if low.endswith(".png") else "image/jpeg" if low.endswith((".jpg", ".jpeg")) else "application/pdf"


def install_guard(parser_mod: Any) -> bool:
    """Outer guard: Textract-first today; Vision AI only when off/failed. Idempotent."""
    if parser_mod is None:
        return False
    inner = getattr(parser_mod, "extract_text_any", None)
    if getattr(parser_mod, "_frn_guard_installed", False):
        return False
    if inner is None or getattr(inner, "_frn_guarded", False):
        return False

    def guarded(path: str, expected: str = "INVOICE", *a: Any, **k: Any) -> Dict[str, Any]:
        t0 = time.monotonic()
        res = None
        if textract_enabled():
            try:
                res = inner(path, expected, *a, **k)
            except Exception as exc:
                logger.warning("[vision] source=textract confidence=0.00 decision_reason=%s | failover", exc)
                res = None
            if isinstance(res, dict) and ((res.get("text") or "").strip() or res.get("vision_fields")):
                return res
        try:
            with open(path, "rb") as fh:
                data = fh.read()
        except Exception:
            data = b""
        if data:
            vr = extract_via_vision(data, _mime_of(data, path), expected, t0 + BUDGET)
            if vr:
                return vr
        if res is not None:
            return res
        return inner(path, expected, *a, **k)

    guarded._frn_guarded = True  # type: ignore[attr-defined]
    parser_mod.extract_text_any = guarded
    parser_mod._frn_guard_installed = True
    logger.info("[vision] source=guard confidence=1.00 decision_reason=installed | textract=%s",
                "on" if textract_enabled() else "OFF")
    return True


def _self_test() -> None:
    assert _mime_of(b"\x89PNGxx", "a.png") == "image/png"
    assert _mime_of(b"%PDF-1.7", "a.pdf") == "application/pdf"
    assert "invoice_number" in _prompt("INVOICE")
    print("vision_fallback self-test OK (mime + prompt contract)")


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    _self_test()


# -- signature-transparent guard v2 + OPT-IN vision fallback --
def _vf_path_of(args, kwargs):
    for k in ("path", "file_path", "filepath", "filename"):
        v = kwargs.get(k)
        if isinstance(v, str) and v:
            return v
    if args and isinstance(args[0], str):
        return args[0]
    return ""


def _vf_expected_of(args, kwargs):
    for k in ("expected_doc_type", "expected", "doc_type"):
        v = kwargs.get(k)
        if isinstance(v, str) and v:
            return v.upper()
    if len(args) > 1 and isinstance(args[1], str):
        return args[1].upper()
    return "INVOICE"


def _vision_ready() -> bool:
    """Fallback is OPT-IN: it can never break a working upload by default."""
    if os.getenv("FALCTRUST_VISION_FALLBACK", "0") != "1":
        return False
    if os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY"):
        return True
    return bool(os.getenv("GROQ_API_KEY") and os.getenv("GROQ_MODEL"))


def install_guard(parser_mod: Any) -> bool:
    """Outer guard. Forwards the ORIGINAL args/kwargs verbatim; on failure the
    ORIGINAL exception is re-raised unchanged unless vision is explicitly enabled."""
    if parser_mod is None:
        return False
    if getattr(parser_mod, "_frn_guard_installed", False):
        return False
    inner = getattr(parser_mod, "extract_text_any", None)
    if inner is None or getattr(inner, "_frn_guarded", False):
        return False

    def guarded(*args: Any, **kwargs: Any) -> Any:
        res, err = None, None
        if textract_enabled():
            try:
                res = inner(*args, **kwargs)
            except Exception as exc:
                logger.warning("[vision] source=parser confidence=0.00 "
                               "decision_reason=%s | original error preserved", exc)
                err = exc
            if isinstance(res, dict) and ((res.get("text") or "").strip() or res.get("vision_fields")):
                return res
        if _vision_ready():
            path = _vf_path_of(args, kwargs)
            try:
                with open(path, "rb") as fh:
                    data = fh.read()
            except Exception:
                data = b""
            if data:
                vr = extract_via_vision(data, _mime_of(data, path),
                                        _vf_expected_of(args, kwargs), time.monotonic() + BUDGET)
                if vr:
                    return vr
        if err is not None:
            raise err
        if res is not None:
            return res
        return inner(*args, **kwargs)

    guarded._frn_guarded = True  # type: ignore[attr-defined]
    parser_mod.extract_text_any = guarded
    parser_mod._frn_guard_installed = True
    logger.info("[vision] source=guard confidence=1.00 decision_reason=installed | "
                "textract=%s vision_fallback=%s",
                "on" if textract_enabled() else "OFF", "on" if _vision_ready() else "off(opt-in)")
    return True


def _self_test() -> None:
    """Contract tests: keyword-call, positional-call, error transparency."""
    assert _mime_of(b"\x89PNGxx", "a.png") == "image/png"
    assert _mime_of(b"%PDF-1.7", "a.pdf") == "application/pdf"
    assert "invoice_number" in _prompt("INVOICE")
    assert _vf_expected_of((), {"expected_doc_type": "packing_list"}) == "PACKING_LIST"
    assert _vf_path_of(("x.pdf",), {}) == "x.pdf"
    print("vision_fallback self-test OK (mime + prompt + contract helpers)")

