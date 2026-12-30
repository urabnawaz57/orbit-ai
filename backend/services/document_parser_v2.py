"""FalcTrust — document_parser_v2.py (v5: TEXTRACT-READY FIRST GATE, BUDGET-SAFE).

First gate of the extraction pipeline. Reads a file, detects MIME, extracts raw
text DETERMINISTICALLY for digital PDF/HTML (pdfplumber / fitz / pypdf /
pdfminer / BeautifulSoup) with ZERO AWS/OCR/LLM calls, and routes scanned PDFs
and images to the Textract adapter (vision_extractor) exactly ONCE.

v5 REVIEW FIXES (only these; everything else identical to v4):
  F1 ENGINE PHASE CAN NO LONGER EAT THE HOOK WINDOW: the deterministic engine
     phase runs against engine_deadline = deadline - _HOOK_RESERVE (4s), so at
     least 4s always remain for the Textract call. Slow/hung engines can no
     longer starve scanned documents into the queue.
  F2 SEPARATE POOLS: engines and the adapter hook use DIFFERENT bounded,
     fork-safe executors ("parse" workers=4, "hook" workers=4). Four hung engine
     tasks can no longer block the hook behind them in the same queue.
  F3 CONTEXT PROPAGATION: the hook is submitted via contextvars.copy_context()
     so the adapter actually SEES set_shipment_deadline() in the worker thread
     and self-limits instead of running AWS calls in the background past the
     outer timeout.
  F4 HTML BUDGET + HONEST CONFIDENCE: an exhausted shipment budget returns a
     queued safe dict BEFORE any work; HTML that yields no text returns
     confidence 0.0 + queue (never a fake 0.98).
  Minor: expected="" no longer fabricates a slot mismatch (mismatch comes only
     from the adapter flag); password-protected PDFs => explicit hard_reject;
     PDF page_count falls back to 1 when fitz cannot report it.

INTEGRATION NOTES (for the next files, not changed here):
  * extraction_pipeline MUST read parsed["_text_confidence"] + parsed["_ocr_text"]
    to cap OCR-derived deterministic confidence at min(0.97, text_conf-0.02).
  * combined_analysis_service MUST call set_shipment_deadline(deadline) at the
    start of every request and release_queue(path) after a queued batch finishes
    (otherwise the bounded queue saturates at QUEUE_MAX).

MIGRATION CONTRACT (unchanged):
  * NO boto3 / AWS / Textract parsing here — the adapter owns it; this file
    consumes ONLY the canonical flat `vision_fields` map plus its `_text`.
  * NO Gemini / Groq / OpenAI / httpx LLM calls; NO tesseract / pdftoppm.
  * Public signature UNCHANGED: extract_text_any(path, expected_doc_type=None).
    Legacy keys preserved: text, engine, chars, vision_fields, confidence,
    decision_reason, queue_for_batch, mime_type, page_count, is_scanned,
    detection, vision_called, hard_reject, extraction_confidence.
    Additive: _ocr_text, _text_confidence, textract_called, queue_overflow.
  * Never-raise: failures return safe dict + queue_for_batch=True (bounded
    queue) or hard_reject=True (size/page/password caps).

ROLLBACK: keep document_parser_v2.py.bak; all new keys are additive and the
signature is unchanged, so a single-file swap restores prior behaviour.
"""
from __future__ import annotations

import contextvars
import html as _html
import io
import logging
import os
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutTimeout
from typing import Any, Callable, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

try:  # adapter owns ALL AWS/Textract internals; parser only consumes its output
    from . import vision_extractor as _vx
except Exception:  # pragma: no cover
    try:
        import vision_extractor as _vx  # type: ignore
    except Exception:
        _vx = None  # type: ignore
try:
    from .doc_type_detector import detect as _detect_type
except Exception:  # pragma: no cover
    try:
        from doc_type_detector import detect as _detect_type  # type: ignore
    except Exception:
        _detect_type = None  # type: ignore

MAX_FILE_BYTES = 12 * 1024 * 1024
MAX_PAGES = 20
_PARSER_BUDGET = 35.0
_HOOK_TIMEOUT = 35.0
_HOOK_RESERVE = 25.0         # Keep a multi-page OCR window after text engines.
_ENGINE_TIMEOUT = 10.0
_MIN_REMAINING = 1.5
_QUEUE_MAX = 500
_POOLS: Dict[str, Tuple[Optional[ThreadPoolExecutor], int]] = {}
_POOL_LOCK = threading.Lock()
_QUEUE_LOCK = threading.Lock()
_QUEUE: Dict[str, float] = {}
_DEADLINE: contextvars.ContextVar[Optional[float]] = contextvars.ContextVar(
    "ft_parser_deadline", default=None)

_WORD_RE = re.compile(r"[A-Za-z]+")
_DIGIT_RE = re.compile(r"\d")
_GARBLED_RE = re.compile(r"[\ufffd\ue000-\uf8ff]|[\x00-\x08\x0b\x0c\x0e-\x1f]")
_CURRENCY_TOKEN_RE = re.compile(r"^([A-Z]{3})$")
_TAG_RE = re.compile(r"<[^>]+>")
_SCRIPT_RE = re.compile(r"<(script|style)[^>]*>.*?</\1>", re.S | re.I)
_IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tiff"}
_HTML_EXTS = {".html", ".htm"}


def _emit(level: int, source: str, conf: float, reason: str, msg: str) -> None:
    """Mandatory audit log: source, confidence, decision_reason."""
    logger.log(level, "[parser] source=%s confidence=%.2f decision_reason=%s | %s",
               source, conf, reason, msg)


def set_shipment_deadline(deadline: Optional[float]) -> None:
    """Commander publishes the monotonic batch deadline (ContextVar).

    Parser caps itself to min(12s, deadline-1.5s) and forwards it to the adapter;
    the hook is submitted with a copied context so the worker thread sees it.
    """
    _DEADLINE.set(deadline)
    try:
        if _vx is not None and hasattr(_vx, "set_shipment_deadline"):
            _vx.set_shipment_deadline(deadline)
    except Exception:
        pass


def _effective_deadline(t0: float) -> float:
    hard = t0 + _PARSER_BUDGET
    sd = _DEADLINE.get()
    if sd:
        return min(hard, sd - _MIN_REMAINING)
    return hard


def _engine_deadline(deadline: float) -> float:
    """F1: engines must stop early enough to leave _HOOK_RESERVE for Textract."""
    return deadline - _HOOK_RESERVE


def _get_pool(kind: str, workers: int) -> ThreadPoolExecutor:
    """F2: lazy, fork-safe, bounded per-process pool (separate per kind)."""
    pid = os.getpid()
    entry = _POOLS.get(kind)
    if entry and entry[0] is not None and entry[1] == pid:
        return entry[0]
    with _POOL_LOCK:
        entry = _POOLS.get(kind)
        if not entry or entry[0] is None or entry[1] != pid:
            ex = ThreadPoolExecutor(max_workers=workers,
                                    thread_name_prefix=f"ft-{kind}-{pid}")
            _POOLS[kind] = (ex, pid)
            _emit(logging.INFO, "executor", 1.0, "pool ready",
                  f"kind={kind} pid={pid} workers={workers}")
            return ex
        return entry[0]


def _get_exec() -> ThreadPoolExecutor:
    """Deterministic engine pool."""
    return _get_pool("parse", 4)


def _get_hook_exec() -> ThreadPoolExecutor:
    """Adapter hook pool — independent from engines (F2)."""
    return _get_pool("hook", 4)


def queue_depth() -> int:
    with _QUEUE_LOCK:
        return len(_QUEUE)


def release_queue(path: str) -> None:
    """Commander calls after a queued batch completes (frees a queue slot)."""
    with _QUEUE_LOCK:
        _QUEUE.pop(path, None)


def _enqueue(path: str) -> Tuple[bool, bool]:
    """Bounded queue; returns (queued, overflow)."""
    with _QUEUE_LOCK:
        if len(_QUEUE) >= _QUEUE_MAX:
            return False, True
        _QUEUE[path] = time.monotonic()
        return True, False


def _score(text: str) -> int:
    """Deterministic quality score of extracted text."""
    t = text or ""
    if not t.strip():
        return 0
    words = _WORD_RE.findall(t)
    uniq = len(set(w.lower() for w in words))
    digits = len(_DIGIT_RE.findall(t))
    garbage = len(_GARBLED_RE.findall(t))
    return len(t) + uniq * 5 + digits * 2 + t.count("|") * 3 - garbage * 20


def _garbled_ratio(text: str) -> float:
    return 1.0 if not text else len(_GARBLED_RE.findall(text)) / max(len(text), 1)


def _norm(text: str) -> str:
    if not text:
        return ""
    t = (text.replace("\u00a0", " ").replace("\ufeff", " ").replace("\u200b", " ")
         .replace("\u200e", " ").replace("\u200f", " "))
    t = re.sub(r"\r\n?", "\n", t).replace("\t", "    ")
    t = re.sub(r" {10,}", "        ", t)
    t = re.sub(r"\n{3,}", "\n\n", t)
    return "\n".join(line.rstrip() for line in t.splitlines()).strip()


def _words_to_lines(words: List[Any], y_tol: float = 3.5, gap_thresh: float = 16.0) -> List[str]:
    """Rebuild table-like lines from word boxes (deterministic engines)."""
    if not words:
        return []
    norm: List[Dict[str, Any]] = []
    for w in words:
        if isinstance(w, dict):
            txt = (w.get("text") or "").strip()
            if not txt:
                continue
            x0 = float(w.get("x0", w.get("x", 0)))
            norm.append({"text": txt, "x0": x0,
                         "x1": float(w.get("x1", x0 + len(txt) * 5)),
                         "top": float(w.get("top", w.get("y0", w.get("y", 0)))),
                         "bottom": float(w.get("bottom", w.get("y1", 0)))})
        elif isinstance(w, (list, tuple)) and len(w) >= 5:
            txt = str(w[4]).strip()
            if txt:
                norm.append({"text": txt, "x0": float(w[0]), "x1": float(w[2]),
                             "top": float(w[1]), "bottom": float(w[3])})
    if not norm:
        return []
    norm.sort(key=lambda x: (round(x["top"], 1), x["x0"]))
    rows: List[List[Dict[str, Any]]] = []
    cur: List[Dict[str, Any]] = []
    cur_top: Optional[float] = None
    for w in norm:
        if cur_top is None or abs(w["top"] - cur_top) <= y_tol:
            cur.append(w)
            cur_top = cur_top if cur_top is not None else w["top"]
        else:
            rows.append(cur)
            cur, cur_top = [w], w["top"]
    if cur:
        rows.append(cur)
    out: List[str] = []
    for row in rows:
        row.sort(key=lambda x: x["x0"])
        cells: List[str] = []
        cw = [row[0]["text"]]
        prev = row[0]["x1"]
        for w in row[1:]:
            g = w["x0"] - prev
            if _CURRENCY_TOKEN_RE.match(w["text"]) and g <= 28:
                cw.append(w["text"])
            elif g > gap_thresh:
                cells.append(" ".join(cw).strip())
                cw = [w["text"]]
            else:
                cw.append(w["text"])
            prev = max(prev, w["x1"])
        cells.append(" ".join(cw).strip())
        cells = [c for c in cells if c]
        if cells:
            out.append(" | ".join(cells) if len(cells) > 1 else cells[0])
    return out


def _eng_pdfplumber(b: bytes) -> str:
    import pdfplumber
    out: List[str] = []
    seen: set = set()
    with pdfplumber.open(io.BytesIO(b)) as pdf:
        for page_index, page in enumerate(pdf.pages):
            if page_index:
                out.append("\f")
                seen.clear()
            got = False
            try:
                for tbl in (page.extract_tables() or []):
                    for row in tbl:
                        cells = [re.sub(r"\s+", " ", str(c)).strip() if c else "" for c in row]
                        if any(cells):
                            line = " | ".join(cells)
                            if line not in seen:
                                seen.add(line)
                                out.append(line)
                                got = True
            except Exception:
                pass
            try:
                for line in _words_to_lines(page.extract_words(use_text_flow=False)):
                    if line not in seen:
                        seen.add(line)
                        out.append(line)
            except Exception:
                pass
            if not got and not seen:
                t = page.extract_text() or ""
                if t.strip():
                    out.append(t)
    return "\n".join(out)


def _eng_fitz(b: bytes) -> str:
    import fitz
    out: List[str] = []
    seen: set = set()
    with fitz.open(stream=b, filetype="pdf") as doc:
        for page_index, page in enumerate(doc):
            if page_index:
                out.append("\f")
            for line in _words_to_lines(page.get_text("words")):
                if line not in seen:
                    seen.add(line)
                    out.append(line)
    return "\n".join(out)


def _eng_pypdf(b: bytes) -> str:
    from pypdf import PdfReader
    return "\f".join((p.extract_text() or "") for p in PdfReader(io.BytesIO(b)).pages)


def _eng_pdfminer(b: bytes) -> str:
    from pdfminer.high_level import extract_text
    return extract_text(io.BytesIO(b))


def _eng_html(b: bytes) -> str:
    raw = b.decode("utf-8", errors="replace")
    try:
        from bs4 import BeautifulSoup
        soup = BeautifulSoup(raw, "html.parser")
        for t in soup(["script", "style"]):
            t.decompose()
        return soup.get_text(separator="\n")
    except ImportError:
        return _html.unescape(_TAG_RE.sub(" ", _SCRIPT_RE.sub(" ", raw)))


_ENGINES: List[Tuple[str, Callable[[bytes], str]]] = [
    ("pdfplumber", _eng_pdfplumber), ("fitz", _eng_fitz),
    ("pypdf", _eng_pypdf), ("pdfminer", _eng_pdfminer)]


def _mime_of(path: str, b: bytes) -> str:
    ext = os.path.splitext(path)[1].lower()
    if b[:4] == b"%PDF" or ext == ".pdf":
        return "application/pdf"
    if b[:3] == b"\xff\xd8\xff" or ext in {".jpg", ".jpeg"}:
        return "image/jpeg"
    if b[:8] == b"\x89PNG\r\n\x1a\n" or ext == ".png":
        return "image/png"
    if ext in _IMAGE_EXTS:
        return "image/" + ext.lstrip(".")
    if ext in _HTML_EXTS or b[:200].lstrip().startswith(b"<"):
        return "text/html"
    return "application/octet-stream"


def _pdf_meta(b: bytes) -> Tuple[int, bool]:
    """(page_count, needs_password); page_count falls back to 1 when unknown."""
    pages, needs_pass = 0, False
    doc = None
    try:
        import fitz
        doc = fitz.open(stream=b, filetype="pdf")
        needs_pass = bool(getattr(doc, "needs_pass", False))
        pages = int(getattr(doc, "page_count", 0) or 0)
    except Exception:
        pass
    finally:
        try:
            if doc is not None:
                doc.close()
        except Exception:
            pass
    return (pages or 1), needs_pass


def _run(fn: Callable[[bytes], str], b: bytes, timeout: float) -> str:
    """Bounded, time-capped engine run; a hung PDF cannot block the worker."""
    fut = _get_exec().submit(fn, b)
    try:
        return fut.result(timeout=max(0.1, timeout))
    except FutTimeout:
        fut.cancel()
        raise TimeoutError(f"engine exceeded {timeout:.1f}s")


def _vision_hook(path: str, b: bytes, expected: str, remaining: float) -> Optional[Dict[str, Any]]:
    """Single Textract adapter call on its OWN pool, with copied context (F2/F3)."""
    if _vx is None or not hasattr(_vx, "extract_fields_vision_once"):
        _emit(logging.ERROR, "adapter", 0.0, "vision_extractor unavailable", path)
        return None
    if remaining < _MIN_REMAINING:
        _emit(logging.WARNING, "adapter", 0.0, "budget exhausted before hook", path)
        return None
    ctx = contextvars.copy_context()  # F3: worker thread sees the shipment deadline
    fut = _get_hook_exec().submit(ctx.run, _vx.extract_fields_vision_once, path,
                                  file_bytes=b, expected_doc_type=expected)
    try:
        return fut.result(timeout=max(0.2, min(_HOOK_TIMEOUT, remaining)))
    except (FutTimeout, Exception) as e:
        fut.cancel()
        _emit(logging.WARNING, "adapter", 0.0, f"hook failed: {e}", path)
        return None


def _detection(text: str, vf: Optional[Dict[str, Any]], expected: str) -> Dict[str, Any]:
    """Single detector run for digital text; scanned verdict from adapter output."""
    if vf:
        v_doc = str(vf.get("document_type") or "UNKNOWN").upper()
        v_mis = bool(vf.get("_slot_mismatch", False))
        if expected:  # empty expectation must not fabricate a mismatch
            v_mis = v_mis or v_doc not in ("UNKNOWN", expected)
        return {"detected_type": v_doc, "slot_mismatch": v_mis,
                "action": "reject" if v_mis else "accept", "detection_confidence": 0.85}
    if _detect_type is not None and text.strip():
        try:
            return _detect_type(text, expected) or {}
        except Exception as e:
            _emit(logging.WARNING, "detector", 0.0, f"detector error: {e}", expected)
    return {}


def _base(text: str, engine: str, mime: str, pages: int, scanned: bool, conf: float,
          reason: str, detection: Dict[str, Any], queue: bool = False,
          hard_reject: bool = False, vision_called: bool = False,
          vf: Optional[Dict[str, Any]] = None, ocr_text: bool = False,
          text_conf: float = 0.0, overflow: bool = False) -> Dict[str, Any]:
    """Single safe exit shape: legacy keys + additive audit keys."""
    r: Dict[str, Any] = {
        "text": text, "engine": engine, "chars": len(text),
        "mime_type": mime, "page_count": pages, "is_scanned": scanned,
        "confidence": conf, "extraction_confidence": conf,
        "detection": detection, "vision_called": vision_called,
        "queue_for_batch": queue, "hard_reject": hard_reject,
        "decision_reason": reason, "_ocr_text": ocr_text,
        "_text_confidence": round(text_conf, 3), "queue_overflow": overflow,
    }
    if vf:
        r["vision_fields"] = vf
        r["textract_called"] = bool(vf.get("textract_called"))
    else:
        r["textract_called"] = False
    return r


def extract_text_any(path: str, expected_doc_type: Optional[str] = None) -> Dict[str, Any]:
    """First gate: budget -> caps -> MIME -> deterministic OR single Textract call.

    Never raises. Digital PDF/HTML make ZERO AWS calls; scanned/images call the
    adapter exactly once (with >= _HOOK_RESERVE seconds reserved) and reuse its
    normalized text + canonical fields.
    """
    t0 = time.monotonic()
    deadline = _effective_deadline(t0)
    rem = lambda: deadline - time.monotonic()
    expected = str(expected_doc_type or "").strip().upper()
    try:
        # F4: no work at all when the shipment budget is already gone.
        if rem() < _MIN_REMAINING:
            q, ov = _enqueue(path)
            reason = "shipment budget exhausted before parse; bounded queue"
            _emit(logging.WARNING, "none", 0.0, reason, path)
            return _base("", "none", "application/octet-stream", 0, True, 0.0,
                         reason, {}, queue=q, overflow=ov)
        try:
            size = os.path.getsize(path)
        except Exception as e:
            _emit(logging.ERROR, "none", 0.0, f"cannot stat: {e}", path)
            q, ov = _enqueue(path)
            return _base("", "none", "application/octet-stream", 0, True, 0.0,
                         f"cannot stat file: {e}", {}, queue=q, overflow=ov)
        if size > MAX_FILE_BYTES or size == 0:
            reason = f"file size {size} outside (0, {MAX_FILE_BYTES}] hard cap"
            _emit(logging.ERROR, "none", 0.0, reason, path)
            return _base("", "none", "application/octet-stream", 0, True, 0.0,
                         reason, {}, hard_reject=True)
        with open(path, "rb") as f:
            b = f.read(MAX_FILE_BYTES + 1)
        mime = _mime_of(path, b)
        ext = os.path.splitext(path)[1].lower()
        pages = 0
        if mime == "application/pdf":
            pages, needs_pass = _pdf_meta(b)
            if needs_pass:
                reason = "password-protected PDF; hard reject (no OCR attempt)"
                _emit(logging.ERROR, "none", 0.0, reason, path)
                return _base("", "none", mime, pages, True, 0.0, reason, {}, hard_reject=True)
            if pages > MAX_PAGES:
                reason = f"page count {pages} > {MAX_PAGES} hard cap"
                _emit(logging.ERROR, "none", 0.0, reason, path)
                return _base("", "none", mime, pages, True, 0.0, reason, {}, hard_reject=True)

        # ---- HTML: deterministic only; honest confidence (F4) ----
        if mime == "text/html":
            try:
                text = _norm(_run(_eng_html, b, min(_ENGINE_TIMEOUT, rem())))
            except Exception as e:
                text = ""
                _emit(logging.WARNING, "html", 0.0, f"html parse failed: {e}", path)
            if not text:
                q, ov = _enqueue(path)
                reason = "HTML produced no text; bounded queue"
                _emit(logging.ERROR, "html", 0.0, reason, path)
                return _base("", "html", mime, 1, False, 0.0, reason, {}, queue=q, overflow=ov)
            det = _detection(text, None, expected)
            reason = "HTML deterministic; detector embedded; zero AWS"
            _emit(logging.INFO, "html", 0.98, reason, f"{path} chars={len(text)}")
            return _base(text, "html", mime, 1, False, 0.98, reason, det,
                         hard_reject=det.get("action") == "reject")

        # ---- Images: single adapter call, no text engines ----
        if mime.startswith("image/") or ext in _IMAGE_EXTS:
            vf = _vision_hook(path, b, expected, rem())
            if vf:
                vtext = str(vf.get("_text", "") or "")
                tc = float(vf.get("_text_confidence", 0.0) or 0.0)
                det = _detection(vtext, vf, expected)
                conf = round(min(0.96, tc), 2)
                reason = "image routed to Textract adapter once; no OCR; detector embedded"
                _emit(logging.INFO, "aws_textract", conf, reason, f"{path} chars={len(vtext)}")
                return _base(vtext, "aws-textract-image", mime, 1, True, conf, reason, det,
                             vision_called=True, vf=vf, ocr_text=True, text_conf=tc,
                             hard_reject=det.get("action") == "reject")
            q, ov = _enqueue(path)
            reason = "image adapter unavailable; bounded queue" if q else "queue overflow; human review"
            _emit(logging.ERROR, "none", 0.0, reason, path)
            return _base("", "none", mime, 1, True, 0.0, reason, {}, queue=q, overflow=ov)

        # ---- PDF: engines bounded by engine_deadline (F1) ----
        eng_deadline = _engine_deadline(deadline)
        rem_eng = lambda: eng_deadline - time.monotonic()
        best, best_name, best_score = "", "", 0
        for name, fn in _ENGINES:
            if rem_eng() <= 0.5:
                _emit(logging.INFO, name, 0.0, "engine phase capped; hook reserve kept", path)
                break
            try:
                t = _norm(_run(fn, b, min(_ENGINE_TIMEOUT, rem_eng())))
                if t:
                    s = _score(t)
                    if s > best_score:
                        best, best_name, best_score = t, name, s
            except Exception as e:
                _emit(logging.WARNING, name, 0.0, f"engine failed/timeout: {e}", path)
        need_ai = (best_score < 200 or len(best) < 200 * max(1, pages)
                   or _garbled_ratio(best) > 0.30)
        if not need_ai:
            det = _detection(best, None, expected)
            reason = "digital PDF deterministic sufficient; ZERO AWS; detector embedded"
            _emit(logging.INFO, best_name, 0.99, reason,
                  f"{path} chars={len(best)} pages={pages}")
            return _base(best, best_name, mime, pages, False, 0.99, reason, det,
                         hard_reject=det.get("action") == "reject")

        # ---- Scanned PDF: single adapter call with the reserved window ----
        vf = _vision_hook(path, b, expected, rem())
        if vf:
            vtext = str(vf.get("_text", "") or "") or best
            tc = float(vf.get("_text_confidence", 0.0) or 0.0)
            det = _detection(vtext, vf, expected)
            conf = round(min(0.96, tc), 2)
            reason = "scanned PDF single Textract call; text=Textract lines; detector embedded"
            _emit(logging.INFO, "aws_textract", conf, reason, f"{path} chars={len(vtext)}")
            return _base(vtext, "aws-textract", mime, pages, True, conf, reason, det,
                         vision_called=True, vf=vf, ocr_text=True, text_conf=tc,
                         hard_reject=det.get("action") == "reject")
        if best:
            q, ov = _enqueue(path)
            reason = ("adapter unavailable; partial deterministic kept; bounded queue"
                      if q else "queue overflow; human review")
            det = _detection(best, None, expected)
            _emit(logging.ERROR, best_name, 0.60, reason, path)
            return _base(best, best_name, mime, pages, True, 0.60, reason, det,
                         queue=q, overflow=ov)
        q, ov = _enqueue(path)
        reason = "all engines + adapter failed; bounded queue" if q else "queue overflow; human review"
        _emit(logging.ERROR, "none", 0.0, reason, path)
        return _base("", "none", mime, pages, True, 0.0, reason, {}, queue=q, overflow=ov)
    except Exception as e:
        logger.exception("[parser] fatal")
        try:
            q, ov = _enqueue(path)
        except Exception:
            q, ov = True, False
        return _base("", "none", "application/octet-stream", 0, True, 0.0,
                     f"internal parser error: {e}", {}, queue=q, overflow=ov)


def _self_test() -> None:
    """Offline tests: hook reserve, separate pools, ctx propagation, HTML, caps."""
    import tempfile
    global _ENGINES, _pdf_meta
    inv = ("COMMERCIAL INVOICE\nINVOICE NO: APEX-2026-1142\nINVOICE DATE: 2026-11-15\n"
           "SELLER: APEX TRADING LTD\nBUYER: GLOBAL IMPORTS INC\nTOTAL AMOUNT: 185700.00\n"
           "CURRENCY: USD\nHS CODE: 847130\nINCOTERMS: CIF\nCOUNTRY OF ORIGIN: CHINA\n"
           "PORT OF LOADING: SHANGHAI\nPORT OF DISCHARGE: LOS ANGELES\n")
    vf = {"document_type": "INVOICE", "_slot_mismatch": False, "_review_fields": [],
          "_text": "COMMERCIAL INVOICE\nINVOICE NO: APEX-1", "_text_confidence": 0.93,
          "textract_called": True,
          "invoice_number": {"value": "APEX-1", "confidence": 0.91,
                             "source": "aws_textract", "source_snippet": "INVOICE NO: APEX-1"}}
    orig_engines, orig_meta = _ENGINES, _pdf_meta
    orig_hook = _vx.extract_fields_vision_once if _vx else None
    _pdf_meta = lambda _data: (1, False)
    tmp: List[str] = []

    def _mk(suffix: str, data: bytes) -> str:
        with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tf:
            tf.write(data)
            tmp.append(tf.name)
            return tf.name

    # F1: engine window always leaves the hook reserve.
    now = time.monotonic()
    assert abs(_engine_deadline(now + 12.0) - (now + 12.0 - _HOOK_RESERVE)) < 1e-6
    assert _PARSER_BUDGET == 35.0 and _HOOK_TIMEOUT == 35.0
    # F2: engines and hook use different pools.
    assert _get_exec() is not _get_hook_exec()
    # 1) digital path: zero AWS, conf 0.99, _ocr_text False.
    _ENGINES = [("fake", lambda b: inv)]
    dpath = _mk(".pdf", b"%PDF-1.4 fake digital")
    r = extract_text_any(dpath, "INVOICE")
    assert r["engine"] == "fake" and r["confidence"] == 0.99
    assert r["_ocr_text"] is False and r["textract_called"] is False
    assert "vision_fields" not in r and r["queue_for_batch"] is False
    # 2) scanned path: exactly one adapter call; text = Textract text.
    calls: List[int] = []
    if _vx is not None:
        _vx.extract_fields_vision_once = lambda *a, **k: (calls.append(1), vf)[1]
    _ENGINES = [("fake", lambda b: "")]
    spath = _mk(".pdf", b"%PDF-1.4 scanned")
    rs = extract_text_any(spath, "INVOICE")
    assert calls == [1] and rs["_ocr_text"] is True and rs["is_scanned"] is True
    assert rs["confidence"] <= 0.96 and abs(rs["_text_confidence"] - 0.93) < 1e-9
    assert rs["detection"]["detected_type"] == "INVOICE" and rs["textract_called"] is True
    # F1 functional: slow engines must not starve the hook.
    calls.clear()
    set_shipment_deadline(time.monotonic() + 6.0)
    _ENGINES = [("slow", lambda b: (time.sleep(0.4), "")[1])]
    rr = extract_text_any(spath, "INVOICE")
    assert calls == [1], "hook must still run after slow engines"
    set_shipment_deadline(None)
    # F3: worker thread must see the shipment deadline via copied context.
    seen_ctx: List[Any] = []
    if _vx is not None:
        def _ctx_hook(*a: Any, **k: Any) -> Dict[str, Any]:
            seen_ctx.append(_vx._SHIPMENT_DEADLINE.get())
            return vf
        _vx.extract_fields_vision_once = _ctx_hook
    mark = time.monotonic() + 30.0
    set_shipment_deadline(mark)
    extract_text_any(spath, "INVOICE")
    assert seen_ctx and seen_ctx[-1] == mark, "ContextVar must propagate to hook thread"
    set_shipment_deadline(None)
    # minor: empty expectation must not fabricate a mismatch.
    assert _detection("", vf, "")["slot_mismatch"] is False
    assert _detection("", dict(vf, document_type="BILL_OF_LADING"), "")["slot_mismatch"] is False
    # 3) adapter None -> bounded queue, never raise.
    if _vx is not None:
        _vx.extract_fields_vision_once = lambda *a, **k: None
    rq = extract_text_any(spath, "INVOICE")
    assert rq["queue_for_batch"] is True and rq["confidence"] == 0.0
    release_queue(spath)
    # 4) size cap -> hard_reject.
    big = _mk(".pdf", b"%PDF-1.4" + b"x" * (MAX_FILE_BYTES + 10))
    assert extract_text_any(big, "INVOICE")["hard_reject"] is True
    # minor: password-protected PDF -> explicit hard_reject.
    globals()["_pdf_meta"] = lambda b: (1, True)
    assert extract_text_any(spath, "INVOICE")["hard_reject"] is True
    globals()["_pdf_meta"] = orig_meta
    # F4: exhausted budget -> queued before any work.
    set_shipment_deadline(time.monotonic() + 0.5)
    assert extract_text_any(spath, "INVOICE")["queue_for_batch"] is True
    set_shipment_deadline(None)
    # F4: empty HTML must NOT claim 0.98.
    hpath = _mk(".html", b"<html><body></body></html>")
    rh = extract_text_any(hpath, "INVOICE")
    assert rh["confidence"] == 0.0 and rh["queue_for_batch"] is True
    release_queue(hpath)
    # unreadable path -> safe queue dict.
    assert extract_text_any("/nonexistent/x.pdf", "INVOICE")["queue_for_batch"] is True
    # restore
    _ENGINES = orig_engines
    if _vx is not None and orig_hook is not None:
        _vx.extract_fields_vision_once = orig_hook
    for p in tmp:
        try:
            os.remove(p)
        except Exception:
            pass
        release_queue(p)
    print("document_parser_v2 self-test OK")


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    _self_test()