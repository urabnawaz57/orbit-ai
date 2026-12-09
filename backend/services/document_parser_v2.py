import os
import re
import gc
import shutil
import logging
import concurrent.futures
from typing import Dict, Any, Tuple, List

try:
    import pymupdf as fitz
except ImportError:
    try:
        import fitz
    except ImportError:
        fitz = None

try:
    import pdfplumber
except ImportError:
    pdfplumber = None

import pytesseract
from PIL import Image
import numpy as np

try:
    import cv2
except ImportError:
    cv2 = None

logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

# ==========================================
# FIX: WINDOWS TESSERACT PATH
# ==========================================
if os.path.exists(r'C:\Program Files\Tesseract-OCR\tesseract.exe'):
    pytesseract.pytesseract.tesseract_cmd = r'C:\Program Files\Tesseract-OCR\tesseract.exe'
elif os.path.exists('/usr/bin/tesseract'):
    pytesseract.pytesseract.tesseract_cmd = '/usr/bin/tesseract'
elif shutil.which('tesseract'):
    pytesseract.pytesseract.tesseract_cmd = shutil.which('tesseract')

def clean_text(text: str) -> str:
    if not text: return ""
    text = re.sub(r'\n+', '\n', text)
    text = re.sub(r'[ \t]+', ' ', text)
    return text.strip()

def extract_text_any(file_path: str, lang: str = "en") -> Dict[str, Any]:
    if not file_path or not os.path.exists(file_path):
        return {"text": "", "pages": 0, "method": None, "confidence": 0.0, "error": "File not found", "is_suspicious": False, "is_low_quality": False, "warnings": []}

    ext = os.path.splitext(file_path)[1].lower()
    
    # Step 1: Digital PDF Extraction (PyMuPDF -> pdfplumber)
    if ext == '.pdf':
        text = ""
        pages = 0
        if fitz:
            try:
                with fitz.open(file_path) as doc:
                    pages = len(doc)
                    text = "".join([page.get_text() + "\n" for page in doc])
            except Exception: pass
        
        if not text and pdfplumber:
            try:
                with pdfplumber.open(file_path) as pdf:
                    pages = len(pdf.pages)
                    text = "\n".join([page.extract_text() for page in pdf.pages if page.extract_text()])
            except Exception: pass

        if len(text.strip()) > 50:
            gc.collect()
            return {"text": clean_text(text), "pages": pages, "method": "digital", "confidence": 0.99, "error": None, "is_suspicious": False, "is_low_quality": False, "warnings": []}

    # Step 2: Fallback to OCR
    if not shutil.which('tesseract') and not os.path.exists(r'C:\Program Files\Tesseract-OCR\tesseract.exe'):
        return {"text": "", "pages": 0, "method": None, "confidence": 0.0, "error": "Tesseract missing", "is_suspicious": False, "is_low_quality": False, "warnings": []}

    try:
        text = ""
        pages = 0
        if ext == '.pdf':
            with fitz.open(file_path) as doc:
                pages = len(doc)
                for page in doc:
                    pix = page.get_pixmap(dpi=200)
                    img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
                    text += pytesseract.image_to_string(img, lang='eng') + "\n"
        else:
            img = Image.open(file_path)
            pages = 1
            text += pytesseract.image_to_string(img, lang='eng')
            
        return {"text": clean_text(text), "pages": pages, "method": "tesseract", "confidence": 0.85, "error": None, "is_suspicious": False, "is_low_quality": False, "warnings": []}
    except Exception as e:
        return {"text": "", "pages": 0, "method": "failed", "confidence": 0.0, "error": f"OCR Error: {e}", "is_suspicious": False, "is_low_quality": False, "warnings": []}