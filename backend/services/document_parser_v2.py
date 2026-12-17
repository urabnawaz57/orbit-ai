import os, re, glob, logging, subprocess, tempfile, shutil, io

logger = logging.getLogger(__name__)

_WORD_RE = re.compile(r"[A-Za-z]+")
_DIGIT_RE = re.compile(r"\d")
_GARBLED_RE = re.compile(r"[\ufffd\ue000-\uf8ff]|[\x00-\x08\x0b\x0c\x0e-\x1f]")
_CURRENCY_TOKEN_RE = re.compile(r"^\([A-Z]{3}\)$")

def _score(text):
    t = text or ""
    if not t.strip():
        return 0
    words = _WORD_RE.findall(t)
    uniq = len(set(w.lower() for w in words))
    digits = len(_DIGIT_RE.findall(t))
    garbage = len(_GARBLED_RE.findall(t))
    pipes = t.count("|")
    return len(t) + uniq * 5 + digits * 2 + pipes * 3 - garbage * 20

def _garbled_ratio(text):
    if not text:
        return 1.0
    return len(_GARBLED_RE.findall(text)) / max(len(text), 1)

def _norm(text):
    if not text:
        return ""
    t = (text.replace("\u00a0", " ").replace("\ufeff", "")
             .replace("\u200b", "").replace("\u200e", "").replace("\u200f", ""))
    t = re.sub(r"\r\n?", "\n", t)
    t = t.replace("\t", "    ")
    t = re.sub(r" {10,}", "        ", t)
    t = re.sub(r"\n{3,}", "\n\n", t)
    return "\n".join(line.rstrip() for line in t.splitlines()).strip()

def _words_to_lines(words, y_tol=3.5, gap_thresh=16.0):
    if not words:
        return []
    norm = []
    for w in words:
        if isinstance(w, dict):
            txt = (w.get("text") or "").strip()
            if not txt:
                continue
            x0 = float(w.get("x0", w.get("x", 0)))
            x1 = float(w.get("x1", x0 + len(txt) * 5))
            top = float(w.get("top", w.get("y0", w.get("y", 0))))
            bot = float(w.get("bottom", w.get("y1", top + 10)))
            norm.append({"text": txt, "x0": x0, "x1": x1, "top": top, "bottom": bot})
        elif isinstance(w, (list, tuple)) and len(w) >= 5:
            txt = str(w[4]).strip()
            if not txt:
                continue
            norm.append({"text": txt, "x0": float(w[0]), "x1": float(w[2]),
                         "top": float(w[1]), "bottom": float(w[3])})
    if not norm:
        return []
    norm.sort(key=lambda x: (round(x["top"], 1), x["x0"]))
    rows, cur, cur_top = [], [], None
    for w in norm:
        if cur_top is None or abs(w["top"] - cur_top) <= y_tol:
            cur.append(w)
            if cur_top is None:
                cur_top = w["top"]
        else:
            rows.append(cur)
            cur = [w]
            cur_top = w["top"]
    if cur:
        rows.append(cur)
    out = []
    for row in rows:
        row.sort(key=lambda x: x["x0"])
        cells, cell_words = [], [row[0]["text"]]
        prev_x1 = row[0]["x1"]
        for w in row[1:]:
            gap = w["x0"] - prev_x1
            if _CURRENCY_TOKEN_RE.match(w["text"]) and gap <= 28:
                cell_words.append(w["text"])
            elif gap > gap_thresh:
                cells.append(" ".join(cell_words).strip())
                cell_words = [w["text"]]
            else:
                cell_words.append(w["text"])
            prev_x1 = max(prev_x1, w["x1"])
        cells.append(" ".join(cell_words).strip())
        cells = [c for c in cells if c]
        if not cells:
            continue
        out.append(" | ".join(cells) if len(cells) > 1 else cells[0])
    return out

def _eng_pdfplumber_bytes(file_bytes: bytes):
    import pdfplumber
    out, seen = [], set()
    with pdfplumber.open(io.BytesIO(file_bytes)) as pdf:
        for page in pdf.pages:
            got_table = False
            try:
                for tbl in (page.extract_tables() or []):
                    for row in tbl:
                        cells = [re.sub(r"\s+", " ", str(c)).strip() if c else "" for c in row]
                        if any(cells):
                            line = " | ".join(cells)
                            if line not in seen:
                                seen.add(line)
                                out.append(line)
                                got_table = True
            except Exception:
                pass
            try:
                words = page.extract_words(keep_blank_chars=False, use_text_flow=False,
                                           extra_attrs=["fontname", "size"])
                for line in _words_to_lines(words):
                    if line not in seen:
                        seen.add(line)
                        out.append(line)
            except Exception:
                pass
            if not got_table and not any(seen):
                try:
                    t = page.extract_text() or ""
                    if t.strip():
                        out.append(t)
                except Exception:
                    pass
    return "\n".join(out)

def _eng_fitz_bytes(file_bytes: bytes):
    import fitz
    out, seen = [], set()
    with fitz.open(stream=file_bytes, filetype="pdf") as doc:
        for page in doc:
            try:
                words = page.get_text("words")
                for line in _words_to_lines(words):
                    if line not in seen:
                        seen.add(line)
                        out.append(line)
            except Exception:
                pass
    return "\n".join(out)

def _eng_pypdf_bytes(file_bytes: bytes):
    from pypdf import PdfReader
    return "\n".join((pg.extract_text() or "") for pg in PdfReader(io.BytesIO(file_bytes)).pages)

def _eng_pdfminer_bytes(file_bytes: bytes):
    from pdfminer.high_level import extract_text
    return extract_text(io.BytesIO(file_bytes))

def _ocr_available():
    return bool(shutil.which("pdftoppm")) and bool(shutil.which("tesseract"))

def _eng_ocr_bytes(file_bytes: bytes, is_image: bool = False, suffix: str = ".pdf"):
    if not _ocr_available():
        return ""
    tmp = tempfile.mkdtemp(prefix="ocr_")
    try:
        src = os.path.join(tmp, "src" + suffix)
        with open(src, "wb") as f:
            f.write(file_bytes)
        if is_image:
            for lang in ("eng", "eng+ara"):
                try:
                    r = subprocess.run(["tesseract", src, "stdout", "-l", lang],
                                       capture_output=True, text=True, timeout=180)
                    if r.returncode == 0 and r.stdout.strip():
                        return r.stdout
                except Exception:
                    continue
            return ""
        subprocess.run(["pdftoppm", "-png", "-r", "200", src, os.path.join(tmp, "pg")],
                       check=True, capture_output=True, timeout=300)
        texts = []
        for f in sorted(glob.glob(os.path.join(tmp, "pg-*.png"))):
            got = ""
            for lang in ("eng", "eng+ara"):
                try:
                    r = subprocess.run(["tesseract", f, "stdout", "-l", lang],
                                       capture_output=True, text=True, timeout=180)
                    if r.returncode == 0 and r.stdout.strip():
                        got = r.stdout
                        break
                except Exception:
                    continue
            texts.append(got)
        return "\n".join(texts)
    except Exception as e:
        logger.warning(f"OCR failed: {e}")
        return ""
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

_ENGINES = [
    ("pdfplumber", _eng_pdfplumber_bytes),
    ("fitz", _eng_fitz_bytes),
    ("pypdf", _eng_pypdf_bytes),
    ("pdfminer", _eng_pdfminer_bytes),
]

def extract_text_any(path, expected_doc_type: str = None):
    try:
        with open(path, "rb") as f:
            file_bytes = f.read()
    except Exception as e:
        logger.error(f"Cannot read file {path}: {e}")
        return {"text": "", "engine": "none", "chars": 0}

    ext = os.path.splitext(path)[1].lower()
    is_image = (ext in (".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tiff")
                or file_bytes[:3] == b"\xff\xd8\xff"
                or file_bytes[:8] == b"\x89PNG\r\n\x1a\n")

    if is_image:
        try:
            from .vision_extractor import extract_fields_vision_once
            vf = extract_fields_vision_once(path, file_bytes=file_bytes, expected_doc_type=expected_doc_type)
            if vf:
                return {"text": "", "engine": "vision-ai-image", "chars": 0, "vision_fields": vf}
        except Exception as e:
            logger.warning(f"vision AI image failed: {e}")
        if _ocr_available():
            try:
                t = _eng_ocr_bytes(file_bytes, is_image=True, suffix=ext or ".png")
                if t.strip():
                    return {"text": _norm(t), "engine": "tesseract-image", "chars": len(t)}
            except Exception as e:
                logger.warning(f"tesseract image failed: {e}")
        return {"text": "", "engine": "none", "chars": 0}

    best, best_name, best_score, page_count = "", "", 0, 0
    try:
        import fitz
        with fitz.open(stream=file_bytes, filetype="pdf") as d:
            page_count = d.page_count
    except Exception:
        pass

    for name, fn in _ENGINES:
        try:
            t = _norm(fn(file_bytes))
            if not t:
                continue
            s = _score(t)
            if s > best_score:
                best, best_name, best_score = t, name, s
        except Exception as e:
            logger.warning(f"parser engine {name} failed for {path}: {e}")

    need_ai = (
        best_score < 200
        or len(best) < 200 * max(1, page_count)
        or _garbled_ratio(best) > 0.30
    )

    if need_ai:
        try:
            from .vision_extractor import extract_fields_vision_once
            vf = extract_fields_vision_once(path, file_bytes=file_bytes, expected_doc_type=expected_doc_type)
            if vf:
                return {"text": best, "engine": "vision-ai", "chars": len(best), "vision_fields": vf}
        except Exception as e:
            logger.warning(f"vision AI hook failed: {e}")

        if _ocr_available():
            try:
                t = _norm(_eng_ocr_bytes(file_bytes, is_image=False))
                s = _score(t)
                if s > best_score:
                    best, best_name, best_score = t, "ocr", s
            except Exception as e:
                logger.warning(f"OCR fallback failed: {e}")

    if not best:
        logger.error(f"ALL parser engines failed for {path}")
    return {"text": best, "engine": best_name or "none", "chars": len(best)}