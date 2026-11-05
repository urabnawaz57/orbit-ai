import os
import re
import gc
import shutil
import logging
import concurrent.futures
from typing import Dict, Any

import fitz  # PyMuPDF
import pytesseract
from PIL import Image

logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

# Force pytesseract cmd with fallback
if os.path.exists('/usr/bin/tesseract'):
    pytesseract.pytesseract.tesseract_cmd = '/usr/bin/tesseract'
elif shutil.which('tesseract'):
    pytesseract.pytesseract.tesseract_cmd = shutil.which('tesseract')

def clean_text(text: str) -> str:
    if not text:
        return ""
    text = re.sub(r'\n+', '\n', text)
    text = re.sub(r'[ \t]+', ' ', text)
    text = re.sub(r'[^\x20-\x7E\u0600-\u06FF\u4e00-\u9fff\n]', '', text)
    return text.strip()

def _run_tesseract(file_path: str, ext: str, lang_map: str):
    text = ""
    pages_count = 0
    
    if ext == '.pdf':
        with fitz.open(file_path) as doc:  # Context Manager
            pages_count = len(doc)
            for page in doc:
                pix = page.get_pixmap(dpi=200)  # Reduced DPI
                img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
                try:
                    text += pytesseract.image_to_string(img, lang=lang_map) + "\n"
                except pytesseract.TesseractError as e:
                    logger.warning(f"Tesseract lang error ({lang_map}): {e}. Fallback to 'eng'.")
                    text += pytesseract.image_to_string(img, lang='eng') + "\n"
                
                del img
                del pix
                gc.collect()
    else:
        with Image.open(file_path) as img:
            pages_count = 1
            try:
                text += pytesseract.image_to_string(img, lang=lang_map)
            except pytesseract.TesseractError as e:
                logger.warning(f"Tesseract lang error ({lang_map}): {e}. Fallback to 'eng'.")
                text += pytesseract.image_to_string(img, lang='eng')
                
    return text, pages_count

def extract_text_any(file_path: str, lang: str = "en") -> Dict[str, Any]:
    # BUG FIX: REMOVED Tesseract availability check from here so PyMuPDF can work independently.

    if not os.path.exists(file_path):
        return {"text": "", "pages": 0, "method": None, "confidence": 0.0, "error": "File not found"}

    ext = os.path.splitext(file_path)[1].lower()
    
    # Step 1: Digital PDF (PyMuPDF)
    if ext == '.pdf':
        try:
            with fitz.open(file_path) as doc:
                if doc.needs_pass:
                    return {"text": "", "pages": 0, "method": None, "confidence": 0.0, "error": "Password protected"}
                
                pages_count = len(doc)
                text = ""
                for page in doc:
                    text += page.get_text() + "\n"
            
            if len(text.strip()) > 50:
                gc.collect()
                return {"text": clean_text(text), "pages": pages_count, "method": "digital", "confidence": 0.99, "error": None}
        except Exception as e:
            logger.warning(f"Digital extraction failed: {e}")
            if "password" in str(e).lower() or "encrypted" in str(e).lower():
                return {"text": "", "pages": 0, "method": None, "confidence": 0.0, "error": "Password protected"}
            gc.collect()

    # Language Safety Mapping
    lang_map = "eng"
    if lang == "ar":
        lang_map = "ara"
    elif lang == "zh":
        lang_map = "chi_sim"
    elif lang in ["en+ar", "ar+en"]:
        lang_map = "eng+ara"

    # Step 2: Tesseract OCR with Timeout
    logger.info(f"Falling back to Tesseract OCR for {file_path} (Lang: {lang_map})")
    
    # BUG FIX: Tesseract check moved HERE (right before calling it)
    if not shutil.which('tesseract') and not os.path.exists('/usr/bin/tesseract'):
        logger.error("Tesseract binary missing on server")
        return {"text": "", "pages": 0, "method": None, "confidence": 0.0, "error": "Tesseract binary missing on server"}

    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as executor:
            future = executor.submit(_run_tesseract, file_path, ext, lang_map)
            text, pages_count = future.result(timeout=45)
            
        if len(text.strip()) > 10:
            gc.collect()
            return {"text": clean_text(text), "pages": pages_count, "method": "tesseract", "confidence": 0.85, "error": None}
            
    except concurrent.futures.TimeoutError:
        logger.error("OCR process timed out.")
        gc.collect()
        return {"text": "", "pages": 0, "method": None, "confidence": 0.0, "error": "OCR Timeout - File too large"}
    except Exception as e:
        logger.error(f"Tesseract extraction failed: {e}")
        gc.collect()

    return {"text": "", "pages": 0, "method": "failed", "confidence": 0.0, "error": "All extraction methods failed"}

if __name__ == "__main__":
    print("Test:", extract_text_any("dummy_test_missing.pdf"))