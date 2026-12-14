import os, re, glob, logging, subprocess, tempfile, shutil

logger = logging.getLogger(__name__)

# ---------- scoring / normalisation ----------
_WORD_RE    = re.compile(r"[A-Za-z]+")
_DIGIT_RE   = re.compile(r"\d")
_GARBLED_RE = re.compile(r"[\ufffd\ue000-\uf8ff]|[\x00-\x08\x0b\x0c\x0e-\x1f]")

def _score(text):
    t = text or ""
    if not t.strip():
        return 0
    words   = _WORD_RE.findall(t)
    uniq    = len(set(w.lower() for w in words))
    digits  = len(_DIGIT_RE.findall(t))
    garbage = len(_GARBLED_RE.findall(t))
    return len(t) + uniq * 5 + digits * 2 - garbage * 20

def _garbled_ratio(text):
    if not text:
        return 1.0
    return len(_GARBLED_RE.findall(text)) / max(len(text), 1)

def _norm(text):
    """Preserve column spacing (2+ spaces) for layout parsing."""
    if not text:
        return ""
    t = (text.replace("\u00a0", " ").replace("\ufeff", "")
             .replace("\u200b", "").replace("\u200e", "").replace("\u200f", ""))
    t = re.sub(r"\r\n?", "\n", t)
    t = t.replace("\t", "    ")
    # only collapse very long runs, keep 2+ as column separators
    t = re.sub(r" {10,}", "        ", t)
    t = re.sub(r"\n{3,}", "\n\n", t)
    return "\n".join(line.rstrip() for line in t.splitlines()).strip()

# ---------- engines ----------
def _eng_pdfplumber(path):
    import pdfplumber
    out = []
    with pdfplumber.open(path) as pdf:
        for page in pdf.pages:
            try:
                for tbl in (page.extract_tables() or []):
                    for row in tbl:
                        cells = [re.sub(r"\s+", " ", str(c)).strip() if c else "" for c in row]
                        if any(cells):
                            out.append(" | ".join(cells))
            except Exception:
                pass
            try:
                out.append(page.extract_text() or "")
            except Exception:
                pass
    return "\n".join(out)

def _eng_fitz(path):
    import fitz
    with fitz.open(path) as doc:
        return "\n".join((p.get_text("text") or "") for p in doc)

def _eng_pypdf(path):
    from pypdf import PdfReader
    return "\n".join((pg.extract_text() or "") for pg in PdfReader(path).pages)

def _eng_pdfminer(path):
    from pdfminer.high_level import extract_text
    return extract_text(path)

def _ocr_available():
    return bool(shutil.which("pdftoppm")) and bool(shutil.which("tesseract"))

def _eng_ocr(path, dpi=300):
    if not _ocr_available():
        return ""
    tmp = tempfile.mkdtemp(prefix="ocr_")
    try:
        subprocess.run(
            ["pdftoppm", "-png", "-r", str(dpi), path, os.path.join(tmp, "pg")],
            check=True, capture_output=True, timeout=900,
        )
        texts = []
        for f in sorted(glob.glob(os.path.join(tmp, "pg-*.png"))):
            got = ""
            for lang in ("eng+ara", "eng"):
                try:
                    r = subprocess.run(["tesseract", f, "stdout", "-l", lang],
                                       capture_output=True, text=True, timeout=600)
                    if r.returncode == 0 and r.stdout.strip():
                        got = r.stdout
                        break
                except Exception:
                    continue
            texts.append(got)
        return "\n".join(texts)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

_ENGINES = [("pdfplumber", _eng_pdfplumber), ("fitz", _eng_fitz),
            ("pypdf", _eng_pypdf), ("pdfminer", _eng_pdfminer)]

def extract_text_any(path):
    best, best_name, best_score, page_count = "", "", 0, 0
    try:
        import fitz
        with fitz.open(path) as d:
            page_count = d.page_count
    except Exception:
        pass

    for name, fn in _ENGINES:
        try:
            t = _norm(fn(path))
            if not t:
                continue
            s = _score(t)
            if s > best_score:
                best, best_name, best_score = t, name, s
        except Exception as e:
            logger.warning(f"parser engine {name} failed for {path}: {e}")

    need_ocr = (best_score < 300
                or (page_count and len(best) < 200 * page_count)
                or _garbled_ratio(best) > 0.30)
    if need_ocr:
        if not _ocr_available():
            logger.warning(f"OCR needed for {path} but pdftoppm/tesseract missing")
        else:
            try:
                t = _norm(_eng_ocr(path))
                s = _score(t)
                if s > best_score:
                    best, best_name, best_score = t, "ocr", s
            except Exception as e:
                logger.warning(f"OCR fallback failed for {path}: {e}")

    if not best:
        logger.error(f"ALL parser engines failed for {path}")
    return {"text": best, "engine": best_name or "none", "chars": len(best)}