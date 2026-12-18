"""FalcTrust — document_parser_v2.py (HARDENED v3, OCR-FREE, SCALE-SAFE).

Fixes applied vs v2 (the 4 scale risks):
    #1 Double-Vision: parser runs the regex detector ITSELF and embeds the verdict
       under parsed["detection"]; sets parsed["vision_called"]. Pipeline MUST use
       these and NEVER call detect()/Vision again for the same file.
    #2 Rate-limit storm: global BoundedSemaphore(5) vision gate + bounded queue
       (QUEUE_MAX) with overflow alert + release_queue(). Single-retry policy
       (429/503 once, 400/404 immediate) stays inside vision_extractor; parser
       never retries and never exceeds the 20s deadline.
    #3 OOM / hang: hard caps MAX_FILE_BYTES=50MB, MAX_PAGES=200; size checked via
       getsize BEFORE read; every engine + vision call runs in a bounded
       ThreadPoolExecutor with per-call timeout and a monotonic deadline.
    #4 Confidence collision: top-level `confidence`/`extraction_confidence` =
       extraction quality; detection lives NESTED with `detection_confidence`.
       Flat-merge can no longer overwrite extraction quality.

Contract: extract_text_any(path, expected_doc_type=None) -> dict, never raises.
Legacy keys kept: text, engine, chars, vision_fields.
Additive: mime_type, page_count, is_scanned, confidence, extraction_confidence,
          detection, vision_called, queue_for_batch, hard_reject, decision_reason.
ROLLBACK: restore .bak; additive-only keys; no DB/schema changes; on any failure
          returns safe dict (queue or hard_reject) so pipeline degrades, not crashes.
"""
from __future__ import annotations

import html as _html
import io
import logging
import os
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutTimeout
from typing import Any, Callable, Dict, List, Optional, Tuple

try:
    from .doc_type_detector import detect as _detect, from_type as _det_from_type
except ImportError:  # standalone execution
    from doc_type_detector import detect as _detect, from_type as _det_from_type

logger = logging.getLogger(__name__)

MAX_FILE_BYTES = 50 * 1024 * 1024
MAX_PAGES = 200
ENGINE_TIMEOUT = 6.0
VISION_TIMEOUT = 8.0
GATE_WAIT = 2.0
TOTAL_BUDGET = 20.0
VISION_CONCURRENCY = 5
QUEUE_MAX = 500

_EXECUTOR = ThreadPoolExecutor(max_workers=3, thread_name_prefix="falctrust-parser")
_VISION_SEM = threading.BoundedSemaphore(VISION_CONCURRENCY)
_QUEUE_LOCK = threading.Lock()
_QUEUE: Dict[str, float] = {}

_WORD_RE = re.compile(r"[A-Za-z]+")
_DIGIT_RE = re.compile(r"\d")
_GARBLED_RE = re.compile(r"[\ufffd\ue000-\uf8ff]|[\x00-\x08\x0b\x0c\x0e-\x1f]")
_CURRENCY_TOKEN_RE = re.compile(r"^([A-Z]{3})$")
_TAG_RE = re.compile(r"<[^>]+>")
_SCRIPT_RE = re.compile(r"<(script|style)[^>]*>.*?</\1>", re.S | re.I)
_IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tiff"}
_HTML_EXTS = {".html", ".htm"}


def _emit(level: int, source: str, conf: float, reason: str, msg: str) -> None:
    logger.log(level, "[parser] source=%s confidence=%.2f decision_reason=%s | %s", source, conf, reason, msg)


def release_queue(path: str) -> None:
    """Commander calls this after a queued batch completes (frees queue slot)."""
    with _QUEUE_LOCK:
        _QUEUE.pop(path, None)


def queue_depth() -> int:
    with _QUEUE_LOCK:
        return len(_QUEUE)


def _enqueue(path: str) -> bool:
    """Bounded queue; overflow => alert + human review instead of unbounded growth."""
    with _QUEUE_LOCK:
        if len(_QUEUE) >= QUEUE_MAX:
            logger.critical("[parser] QUEUE OVERFLOW depth=%d max=%d path=%s -> human review", len(_QUEUE), QUEUE_MAX, path)
            return False
        _QUEUE[path] = time.monotonic()
        return True


def _score(t: str) -> int:
    t = t or ""
    if not t.strip():
        return 0
    words = _WORD_RE.findall(t)
    return (len(t) + len(set(w.lower() for w in words)) * 5 + len(_DIGIT_RE.findall(t)) * 2
            + t.count("|") * 3 - len(_GARBLED_RE.findall(t)) * 20)


def _garbled_ratio(t: str) -> float:
    return 1.0 if not t else len(_GARBLED_RE.findall(t)) / max(len(t), 1)


def _norm(t: str) -> str:
    if not t:
        return ""
    t = (t.replace("\u00a0", " ").replace("\ufeff", " ").replace("\u200b", " ")
         .replace("\u200e", " ").replace("\u200f", " "))
    t = re.sub(r"\r\n?", "\n", t).replace("\t", "    ")
    t = re.sub(r" {10,}", "        ", t)
    t = re.sub(r"\n{3,}", "\n\n", t)
    return "\n".join(l.rstrip() for l in t.splitlines()).strip()


def _words_to_lines(words: List[Any], y_tol: float = 3.5, gap: float = 16.0) -> List[str]:
    if not words:
        return []
    norm: List[Dict[str, Any]] = []
    for w in words:
        if isinstance(w, dict):
            txt = (w.get("text") or "").strip()
            if not txt:
                continue
            x0 = float(w.get("x0", w.get("x", 0)))
            norm.append({"text": txt, "x0": x0, "x1": float(w.get("x1", x0 + len(txt) * 5)),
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
            elif g > gap:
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
        for page in pdf.pages:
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
        for page in doc:
            for line in _words_to_lines(page.get_text("words")):
                if line not in seen:
                    seen.add(line)
                    out.append(line)
    return "\n".join(out)


def _eng_pypdf(b: bytes) -> str:
    from pypdf import PdfReader
    return "\n".join((p.extract_text() or "") for p in PdfReader(io.BytesIO(b)).pages)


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


def _mime(path: str, b: bytes) -> str:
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


def _base(text: str, engine: str, mime: str, pages: int, scanned: bool, conf: float,
          reason: str, detection: Dict[str, Any], queue: bool = False,
          hard_reject: bool = False, vision_called: bool = False,
          vf: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    r: Dict[str, Any] = {"text": text, "engine": engine, "chars": len(text),
                         "mime_type": mime, "page_count": pages, "is_scanned": scanned,
                         "confidence": conf, "extraction_confidence": conf,
                         "detection": detection, "vision_called": vision_called,
                         "queue_for_batch": queue, "hard_reject": hard_reject,
                         "decision_reason": reason}
    if vf:
        r["vision_fields"] = vf
    return r


def _run(fn: Callable[[bytes], str], b: bytes, timeout: float) -> str:
    """Bounded, time-capped engine execution; a hung PDF cannot block the worker."""
    fut = _EXECUTOR.submit(fn, b)
    try:
        return fut.result(timeout=timeout)
    except FutTimeout:
        fut.cancel()
        raise TimeoutError(f"engine exceeded {timeout}s")


def _vision_gate(path: str, b: bytes, expected: Optional[str],
                 remaining: float) -> Optional[Dict[str, Any]]:
    """Global concurrency gate + single bounded vision call. No retry here."""
    if not _VISION_SEM.acquire(timeout=min(GATE_WAIT, max(0.1, remaining))):
        _emit(logging.WARNING, "vision-gate", 0.0, "concurrency gate busy; queue", path)
        return None
    try:
        from .vision_extractor import extract_fields_vision_once
        return _run(lambda bb: extract_fields_vision_once(path, file_bytes=bb,
                                                          expected_doc_type=expected),
                    b, min(VISION_TIMEOUT, max(0.5, remaining)))
    except Exception as e:
        _emit(logging.WARNING, "vision-ai", 0.0, f"vision hook failed: {e}", path)
        return None
    finally:
        _VISION_SEM.release()


def extract_text_any(path: str, expected_doc_type: Optional[str] = None) -> Dict[str, Any]:
    """First gate: caps -> MIME -> deterministic OR single Vision call -> embedded
    slot-guard verdict. Never raises; never calls Vision twice for one file."""
    t0 = time.monotonic()
    rem = lambda: TOTAL_BUDGET - (time.monotonic() - t0)
    expected = str(expected_doc_type or "").strip().upper()

    try:
        size = os.path.getsize(path)
    except Exception as e:
        d = _det_from_type("UNKNOWN", expected, 0.0, [], f"cannot stat file: {e}")
        return _base("", "none", "application/octet-stream", 0, True, 0.0,
                     f"cannot stat file: {e}", d, queue=True)
    if size > MAX_FILE_BYTES or size == 0:
        reason = f"file size {size} outside (0, {MAX_FILE_BYTES}] hard cap"
        d = _det_from_type("UNKNOWN", expected, 0.0, [], reason)
        _emit(logging.ERROR, "none", 0.0, reason, path)
        return _base("", "none", "application/octet-stream", 0, True, 0.0, reason, d, hard_reject=True)
    try:
        with open(path, "rb") as f:
            b = f.read(MAX_FILE_BYTES + 1)
    except Exception as e:
        d = _det_from_type("UNKNOWN", expected, 0.0, [], f"cannot read: {e}")
        return _base("", "none", "application/octet-stream", 0, True, 0.0, f"cannot read: {e}", d, queue=True)

    mime = _mime(path, b)
    ext = os.path.splitext(path)[1].lower()

    # Images: single vision call, detector verdict derived from vision type.
    if mime.startswith("image/") or ext in _IMAGE_EXTS:
        vf = _vision_gate(path, b, expected, rem())
        if vf:
            vt = str(vf.get("document_type") or "UNKNOWN")
            d = _det_from_type(vt, expected, 0.85, [], "image vision result; slot guard applied")
            reason = "image routed to Vision AI once; no OCR; detector embedded"
            _emit(logging.INFO, "vision-ai-image", 0.85, reason, path)
            return _base("", "vision-ai-image", mime, 1, True, 0.85, reason, d,
                         vision_called=True, vf=vf, hard_reject=d["action"] == "reject")
        ok = _enqueue(path)
        reason = "image vision unavailable; bounded queue" if ok else "queue overflow; human review"
        d = _det_from_type("UNKNOWN", expected, 0.0, [], reason)
        return _base("", "none", mime, 1, True, 0.0, reason, d, queue=ok, vision_called=True)

    # HTML: deterministic, detector on real text, no AI.
    if mime == "text/html":
        try:
            text = _norm(_run(_eng_html, b, min(ENGINE_TIMEOUT, rem())))
        except Exception as e:
            text = ""
            _emit(logging.WARNING, "html", 0.0, f"html parse failed: {e}", path)
        d = _detect(text, expected)
        reason = "HTML deterministic; detector embedded; AI skipped"
        _emit(logging.INFO, "html", 0.98, reason, f"{path} chars={len(text)}")
        return _base(text, "html", mime, 1, False, 0.98, reason, d,
                     hard_reject=d["action"] == "reject")

    # PDF: page cap, then bounded engines.
    pages = 0
    try:
        import fitz
        with fitz.open(stream=b, filetype="pdf") as doc:
            pages = doc.page_count
    except Exception:
        pass
    if pages > MAX_PAGES:
        reason = f"page count {pages} > {MAX_PAGES} hard cap"
        d = _det_from_type("UNKNOWN", expected, 0.0, [], reason)
        _emit(logging.ERROR, "none", 0.0, reason, path)
        return _base("", "none", mime, pages, True, 0.0, reason, d, hard_reject=True)

    best, best_name, best_score = "", "", 0
    for name, fn in _ENGINES:
        if rem() <= 0.5:
            break
        try:
            t = _norm(_run(fn, b, min(ENGINE_TIMEOUT, rem())))
            if t:
                s = _score(t)
                if s > best_score:
                    best, best_name, best_score = t, name, s
        except Exception as e:
            _emit(logging.WARNING, name, 0.0, f"engine failed/timeout: {e}", path)

    need_ai = (best_score < 200 or len(best) < 200 * max(1, pages) or _garbled_ratio(best) > 0.30)
    if need_ai:
        vf = _vision_gate(path, b, expected, rem())
        if vf:
            vt = str(vf.get("document_type") or "UNKNOWN")
            d = _det_from_type(vt, expected, 0.85, [], "scanned vision result; slot guard applied")
            reason = "scanned PDF single Vision call; no OCR; detector embedded"
            _emit(logging.INFO, "vision-ai", 0.85, reason, path)
            return _base(best, "vision-ai", mime, pages, True, 0.85, reason, d,
                         vision_called=True, vf=vf, hard_reject=d["action"] == "reject")
        if best:
            ok = _enqueue(path)
            reason = "vision exhausted; partial text kept; bounded queue" if ok else "queue overflow; human review"
            d = _detect(best, expected)
            return _base(best, best_name, mime, pages, True, 0.60, reason, d, queue=ok, vision_called=True)
        ok = _enqueue(path)
        reason = "all engines+vision failed; bounded queue" if ok else "queue overflow; human review"
        d = _det_from_type("UNKNOWN", expected, 0.0, [], reason)
        return _base("", "none", mime, pages, True, 0.0, reason, d, queue=ok, vision_called=True)

    d = _detect(best, expected)
    reason = "digital PDF deterministic sufficient; AI skipped; detector embedded"
    _emit(logging.INFO, best_name, 0.99, reason, f"{path} chars={len(best)} pages={pages}")
    return _base(best, best_name, mime, pages, False, 0.99, reason, d,
                 hard_reject=d["action"] == "reject")