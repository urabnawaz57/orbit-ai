import os, re, glob, logging, subprocess, tempfile
logger = logging.getLogger(__name__)

def _score(text):
    t = text or ""
    if not t.strip(): return 0
    words = re.findall(r"[A-Za-z0-9]+", t)
    uniq = len(set(w.lower() for w in words))
    digits = len(re.findall(r"\d", t))
    return len(t) + uniq * 5 + digits * 2

def _norm(text):
    t = (text or "").replace("\u00a0", " ").replace("\ufeff", "")
    t = re.sub(r"[ \t]+", " ", t)
    return re.sub(r"\n{3,}", "\n\n", t).strip()

def _eng_pdfplumber(path):
    import pdfplumber
    out = []
    with pdfplumber.open(path) as pdf:
        for page in pdf.pages:
            try:
                for tbl in (page.extract_tables() or []):
                    for row in tbl:
                        cells = [(c or "").replace("\n", " ").strip() for c in row]
                        if any(cells): out.append(" | ".join(cells))
            except Exception:
                pass
            out.append(page.extract_text() or "")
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

def _eng_ocr(path):
    tmp = tempfile.mkdtemp()
    subprocess.run(["pdftoppm", "-png", "-r", "300", path, os.path.join(tmp, "pg")],
                   check=True, capture_output=True, timeout=600)
    texts = []
    for f in sorted(glob.glob(os.path.join(tmp, "pg-*.png"))):
        r = subprocess.run(["tesseract", f, "stdout", "-l", "eng+ara"],
                           capture_output=True, text=True, timeout=600)
        texts.append(r.stdout)
    return "\n".join(texts)

_ENGINES = [("pdfplumber", _eng_pdfplumber), ("fitz", _eng_fitz),
            ("pypdf", _eng_pypdf), ("pdfminer", _eng_pdfminer)]

def extract_text_any(path):
    best, best_name, best_score = "", "", 0
    for name, fn in _ENGINES:
        try:
            t = _norm(fn(path)); s = _score(t)
            if s > best_score: best, best_name, best_score = t, name, s
        except Exception as e:
            logger.warning(f"parser engine {name} failed: {e}")
    if best_score < 300:
        try:
            t = _norm(_eng_ocr(path)); s = _score(t)
            if s > best_score: best, best_name, best_score = t, "ocr", s
        except Exception as e:
            logger.warning(f"OCR fallback failed: {e}")
    if not best:
        logger.error(f"ALL parser engines failed for {path}")
    return {"text": best, "engine": best_name or "none", "chars": len(best)}