import os
import re
import gc
import shutil
import logging
import concurrent.futures
from typing import Dict, Any, Tuple, List

import pymupdf as fitz  # Fix: Replaced fitz with pymupdf
import pytesseract
from PIL import Image
import numpy as np

try:
    import cv2
except ImportError:
    cv2 = None
    logging.warning("OpenCV (cv2) not found. Blur detection will be skipped.")

logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

if os.path.exists('/usr/bin/tesseract'):
    pytesseract.pytesseract.tesseract_cmd = '/usr/bin/tesseract'
elif shutil.which('tesseract'):
    pytesseract.pytesseract.tesseract_cmd = shutil.which('tesseract')

def clean_text(text: str) -> str:
    if not text: return ""
    text = re.sub(r'\n+', '\n', text)
    text = re.sub(r'[ \t]+', ' ', text)
    text = re.sub(r'[^\x20-\x7E\u0600-\u06FF\u4e00-\u9fff\n]', '', text)
    return text.strip()

def _check_metadata(doc) -> Tuple[bool, List[str]]:
    is_suspicious = False
    warnings = []
    try:
        meta = doc.metadata or {}
        software = f"{str(meta.get('creator', '')).lower()} {str(meta.get('producer', '')).lower()}"
        if any(kw in software for kw in ["photoshop", "illustrator", "gimp"]):
            is_suspicious = True
            warnings.append("[CRITICAL] Document appears to be generated via image editing software. High risk of tampering.")
        elif any(kw in software for kw in ["microsoft word", "canva"]):
            warnings.append("[WARNING] Document generated via standard software. Please verify physical signatures.")
    except Exception as e:
        logger.warning(f"Metadata check failed: {e}")
    return is_suspicious, warnings

def _check_image_quality(img) -> Tuple[bool, List[str]]:
    is_low_quality = False
    warnings = []
    try:
        dpi = img.info.get('dpi', (72, 72))[0]
        if dpi < 150 or (img.width < 800 and img.height < 800):
            is_low_quality = True
            warnings.append("[WARNING] Low image quality detected (Resolution/DPI). OCR results may be inaccurate.")
    except Exception: pass

    if cv2 is not None:
        try:
            img_gray = np.array(img.convert('L'))
            variance = cv2.Laplacian(img_gray, cv2.CV_64F).var()
            if variance < 100.0:
                is_low_quality = True
                if not any("Blurriness" in w for w in warnings):
                    warnings.append("[WARNING] Low image quality detected (Blurriness). OCR results may be inaccurate.")
        except Exception as e:
            logger.warning(f"Blur detection failed: {e}")
    return is_low_quality, warnings

def _run_tesseract(file_path: str, ext: str, lang_map: str) -> Tuple[str, int, bool, List[str]]:
    text = ""
    pages_count = 0
    is_low_quality = False
    warnings = []
    
    if ext == '.pdf':
        with fitz.open(file_path) as doc:
            pages_count = len(doc)
            for page in doc:
                pix = page.get_pixmap(dpi=200)
                img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
                
                lq, w = _check_image_quality(img)
                is_low_quality = is_low_quality or lq
                for warn in w:
                    if warn not in warnings: warnings.append(warn)
                        
                try:
                    text += pytesseract.image_to_string(img, lang=lang_map) + "\n"
                except pytesseract.TesseractError as e:
                    text += pytesseract.image_to_string(img, lang='eng') + "\n"
                del img, pix
                gc.collect()
    else:
        with Image.open(file_path) as img:
            pages_count = 1
            lq, w = _check_image_quality(img)
            is_low_quality = lq
            warnings.extend(w)
            try:
                text += pytesseract.image_to_string(img, lang=lang_map)
            except pytesseract.TesseractError:
                text += pytesseract.image_to_string(img, lang='eng')
    return text, pages_count, is_low_quality, warnings

def extract_text_any(file_path: str, lang: str = "en") -> Dict[str, Any]:
    if not os.path.exists(file_path):
        return {"text": "", "pages": 0, "method": None, "confidence": 0.0, "error": "File not found", "is_suspicious": False, "is_low_quality": False, "warnings": []}

    ext = os.path.splitext(file_path)[1].lower()
    is_suspicious = False
    warnings = []
    
    if ext == '.pdf':
        try:
            with fitz.open(file_path) as doc:
                if doc.needs_pass:
                    return {"text": "", "pages": 0, "method": None, "confidence": 0.0, "error": "Password protected", "is_suspicious": False, "is_low_quality": False, "warnings": []}
                is_suspicious, meta_warnings = _check_metadata(doc)
                warnings.extend(meta_warnings)
                pages_count = len(doc)
                text = "".join([page.get_text() + "\n" for page in doc])
            if len(text.strip()) > 50:
                gc.collect()
                return {"text": clean_text(text), "pages": pages_count, "method": "digital", "confidence": 0.99, "error": None, "is_suspicious": is_suspicious, "is_low_quality": False, "warnings": warnings}
        except Exception as e:
            if "password" in str(e).lower() or "encrypted" in str(e).lower():
                return {"text": "", "pages": 0, "method": None, "confidence": 0.0, "error": "Password protected", "is_suspicious": is_suspicious, "is_low_quality": False, "warnings": warnings}

    lang_map = "eng"
    if lang == "ar": lang_map = "ara"
    elif lang == "zh": lang_map = "chi_sim"

    if not shutil.which('tesseract') and not os.path.exists('/usr/bin/tesseract'):
        return {"text": "", "pages": 0, "method": None, "confidence": 0.0, "error": "Tesseract binary missing on server", "is_suspicious": is_suspicious, "is_low_quality": False, "warnings": warnings}

    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as executor:
            future = executor.submit(_run_tesseract, file_path, ext, lang_map)
            text, pages_count, is_low_quality, ocr_warnings = future.result(timeout=45)
            for w in ocr_warnings:
                if w not in warnings: warnings.append(w)
            
        if len(text.strip()) > 10:
            gc.collect()
            return {"text": clean_text(text), "pages": pages_count, "method": "tesseract", "confidence": 0.85, "error": None, "is_suspicious": is_suspicious, "is_low_quality": is_low_quality, "warnings": warnings}
    except concurrent.futures.TimeoutError:
        return {"text": "", "pages": 0, "method": None, "confidence": 0.0, "error": "OCR Timeout", "is_suspicious": is_suspicious, "is_low_quality": False, "warnings": warnings}
    except Exception as e:
        logger.error(f"Tesseract failed: {e}")

    return {"text": "", "pages": 0, "method": "failed", "confidence": 0.0, "error": "All extraction methods failed", "is_suspicious": is_suspicious, "is_low_quality": is_low_quality, "warnings": warnings}