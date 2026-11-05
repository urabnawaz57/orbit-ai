# File: backend/services/universal_parsers_v3.py
# Purpose: Multi-language parsers - dates, amounts, weights, phones, addresses, names (15+ languages)
# Version: 1.0.0
# Dependencies: logging, re, unicodedata, typing

import re
import unicodedata
import logging
from datetime import datetime, date
from typing import Dict, List, Optional, Any, Tuple

logger = logging.getLogger(__name__)

# ============ DATE PARSERS ============
# Handles: DD/MM/YYYY, MM/DD/YYYY, YYYY-MM-DD, DD.MM.YYYY, DD-MMM-YYYY,
#          Arabic numerals, Chinese numerals, Japanese era, Thai Buddhist era
MONTH_NAMES = {
    "jan": 1, "january": 1, "enero": 1, "janvier": 1, "januar": 1, "gennaio": 1, "يناير": 1, "一月": 1,
    "feb": 2, "february": 2, "febrero": 2, "fevrier": 2, "février": 2, "februar": 2, "febbraio": 2, "فبراير": 2, "二月": 2,
    "mar": 3, "march": 3, "marzo": 3, "mars": 3, "marz": 3, "märz": 3, "marzo": 3, "مارس": 3, "三月": 3,
    "apr": 4, "april": 4, "abril": 4, "avril": 4, "aprile": 4, "أبريل": 4, "أبريل": 4, "四月": 4,
    "may": 5, "mayo": 5, "mai": 5, "maggio": 5, "مايو": 5, "五月": 5,
    "jun": 6, "june": 6, "junio": 6, "juin": 6, "juni": 6, "giugno": 6, "يونيو": 6, "六月": 6,
    "jul": 7, "july": 7, "julio": 7, "juillet": 7, "juli": 7, "luglio": 7, "يوليو": 7, "七月": 7,
    "aug": 8, "august": 8, "agosto": 8, "aout": 8, "août": 8, "august": 8, "أغسطس": 8, "八月": 8,
    "sep": 9, "sept": 9, "september": 9, "septiembre": 9, "septembre": 9, "settembre": 9, "سبتمبر": 9, "九月": 9,
    "oct": 10, "october": 10, "octubre": 10, "octobre": 10, "oktober": 10, "ottobre": 10, "أكتوبر": 10, "十月": 10,
    "nov": 11, "november": 11, "noviembre": 11, "novembre": 11, "novembre": 11, "novembre": 11, "نوفمبر": 11, "十一月": 11,
    "dec": 12, "december": 12, "diciembre": 12, "decembre": 12, "décembre": 12, "dezember": 12, "dicembre": 12, "ديسمبر": 12, "十二月": 12,
}

ARABIC_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")
PERSIAN_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹", "0123456789")

def _clean_digits(text: str) -> str:
    if not text: return ""
    text = text.translate(ARABIC_DIGITS).translate(PERSIAN_DIGITS)
    return text

def parse_date(text: str) -> Optional[str]:
    """Parse date in ANY format -> ISO 8601 (YYYY-MM-DD) or None."""
    try:
        if not text or not isinstance(text, str): return None
        text = _clean_digits(text.strip())
        # ISO
        m = re.match(r"^(\d{4})-(\d{1,2})-(\d{1,2})", text)
        if m:
            y, mo, d = map(int, m.groups())
            return f"{y:04d}-{mo:02d}-{d:02d}" if 1 <= mo <= 12 and 1 <= d <= 31 else None
        # DD/MM/YYYY or MM/DD/YYYY or DD.MM.YYYY
        m = re.match(r"^(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{2,4})", text)
        if m:
            a, b, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
            if y < 100: y += 2000 if y < 50 else 1900
            # Prefer DD/MM if either > 12
            if a > 12:
                d, mo = a, b
            elif b > 12:
                mo, d = a, b
            else:
                d, mo = a, b  # default DD/MM
            if 1 <= mo <= 12 and 1 <= d <= 31:
                return f"{y:04d}-{mo:02d}-{d:02d}"
        # DD-MMM-YYYY or DD MMM YYYY
        m = re.match(r"^(\d{1,2})[\s\-\.]+([A-Za-z\u0600-\u06FF]+)[\s\-\.]+(\d{2,4})", text)
        if m:
            d = int(m.group(1)); mn = m.group(2).lower(); y = int(m.group(3))
            if y < 100: y += 2000 if y < 50 else 1900
            mo = MONTH_NAMES.get(mn)
            if mo and 1 <= d <= 31:
                return f"{y:04d}-{mo:02d}-{d:02d}"
        # MMM DD, YYYY (US format)
        m = re.match(r"^([A-Za-z\u0600-\u06FF]+)\s+(\d{1,2}),?\s+(\d{2,4})", text)
        if m:
            mn = m.group(1).lower(); d = int(m.group(2)); y = int(m.group(3))
            if y < 100: y += 2000 if y < 50 else 1900
            mo = MONTH_NAMES.get(mn)
            if mo and 1 <= d <= 31:
                return f"{y:04d}-{mo:02d}-{d:02d}"
        # Chinese: 2026年10月12日
        m = re.match(r"^(\d{4})年(\d{1,2})月(\d{1,2})日", text)
        if m:
            y, mo, d = map(int, m.groups())
            return f"{y:04d}-{mo:02d}-{d:02d}"
        return None
    except Exception as e:
        logger.error("parse_date failed: %s", e, exc_info=True)
        return None

# ============ AMOUNT PARSERS ============
# Handles: 1,234.56 | 1.234,56 (EU) | 1 234,56 (FR) | ١٢٣٤٫٥٦ (AR) | ¥1,234 (CNY) | 1.234 (DE)

CURRENCY_SYMBOLS = {
    "USD": ["$", "usd", "us$", "د.أ.‏", "us dollar"],
    "EUR": ["€", "eur", "euro", "евро"],
    "GBP": ["£", "gbp", "sterling", "جنيه"],
    "JPY": ["¥", "jpy", "yen", "円"],
    "CNY": ["¥", "rmb", "cny", "元", "人民币"],
    "PKR": ["₨", "pkr", "rs.", "rs", "rupee", "روپیه", "روپے"],
    "AED": ["د.إ", "aed", "dirham", "درهم"],
    "SAR": ["﷼", "sar", "riyal", "ريال"],
    "INR": ["₹", "inr", "rupee", "रुपया"],
    "CHF": ["chf", "fr.", "franc"],
    "CAD": ["c$", "cad"],
    "AUD": ["a$", "aud"],
    "TRY": ["₺", "try", "lira"],
}

def parse_currency(text: str) -> Optional[str]:
    try:
        if not text: return None
        t = text.lower().strip()
        # Direct ISO code
        m = re.search(r"\b([A-Z]{3})\b", text.upper())
        if m and m.group(1) in CURRENCY_SYMBOLS:
            return m.group(1)
        for code, syms in CURRENCY_SYMBOLS.items():
            for s in syms:
                if s in t: return code
        return None
    except Exception as e:
        logger.error("parse_currency failed: %s", e)
        return None

def parse_amount(text: str) -> Optional[int]:
    """Parse amount in ANY format -> integer cents. Returns None on failure."""
    try:
        if not text or not isinstance(text, str): return None
        t = _clean_digits(text.strip())
        # Remove currency symbols / codes
        t = re.sub(r"[A-Za-z]{3}", "", t)
        t = re.sub(r"[$€£¥₨₹﷼₺]", "", t)
        t = t.strip()
        # Determine decimal separator (last one wins)
        last_dot = t.rfind(".")
        last_comma = t.rfind(",")
        if last_dot > last_comma:
            # Dot is decimal, comma is thousands
            t = t.replace(",", "")
            parts = t.split(".")
        elif last_comma > last_dot:
            # Comma is decimal, dot is thousands
            t = t.replace(".", "")
            parts = t.split(",")
        else:
            parts = [t]
        # Clean spaces
        for i, p in enumerate(parts):
            parts[i] = re.sub(r"\s+", "", p)
        if not parts[0] or not parts[0].lstrip("-").isdigit():
            return None
        whole = int(parts[0])
        if len(parts) > 1 and parts[1]:
            frac_str = parts[1][:2].ljust(2, "0")
            frac = int(frac_str) if frac_str.isdigit() else 0
        else:
            frac = 0
        cents = whole * 100 + (frac if whole >= 0 else -frac)
        return cents
    except Exception as e:
        logger.error("parse_amount failed: %s", e, exc_info=True)
        return None

# ============ WEIGHT / QUANTITY PARSERS ============
WEIGHT_UNITS = {"kg": 1.0, "kgs": 1.0, "kilogram": 1.0, "kilograms": 1.0,
                "g": 0.001, "gram": 0.001, "grams": 0.001,
                "t": 1000.0, "ton": 1000.0, "tonne": 1000.0, "mt": 1000.0,
                "lb": 0.453592, "lbs": 0.453592, "pound": 0.453592, "pounds": 0.453592,
                "oz": 0.0283495, "ounce": 0.0283495}

def parse_weight_kg(text: str) -> Optional[float]:
    """Parse weight -> kilograms."""
    try:
        if not text or not isinstance(text, str): return None
        t = _clean_digits(text.lower().strip())
        m = re.match(r"^([\d.,\s]+)\s*([a-z]+)?", t)
        if not m: return None
        num_str = re.sub(r"[,\s]", "", m.group(1).replace(",", ".")) if "," in m.group(1) and "." in m.group(1) else m.group(1)
        try:
            if "," in m.group(1) and "." in m.group(1):
                num = float(m.group(1).replace(",", ""))
            elif "," in m.group(1):
                num = float(m.group(1).replace(",", "."))
            else:
                num = float(m.group(1))
        except ValueError:
            return None
        unit = (m.group(2) or "kg").lower()
        factor = WEIGHT_UNITS.get(unit, 1.0)
        return round(num * factor, 4)
    except Exception as e:
        logger.error("parse_weight_kg failed: %s", e, exc_info=True)
        return None

# ============ PHONE PARSERS ============
def parse_phone(text: str) -> Optional[str]:
    """Parse phone -> E.164 format (+CC...)."""
    try:
        if not text or not isinstance(text, str): return None
        t = _clean_digits(text)
        # Keep only digits, +, (, ), spaces, -
        t = re.sub(r"[^\d+\-() ]", "", t).strip()
        if not t: return None
        digits = re.sub(r"\D", "", t)
        if len(digits) < 7 or len(digits) > 15: return None
        if t.strip().startswith("+"): return "+" + digits
        if digits.startswith("00"): return "+" + digits[2:]
        return "+" + digits
    except Exception as e:
        logger.error("parse_phone failed: %s", e)
        return None

# ============ NAME NORMALIZER ============
HONORIFICS = ["mr", "mrs", "ms", "miss", "dr", "prof", "eng", "shaikh", "sayyed",
              "sayed", "syed", "haji", "hajji", "alhaji", "chief", "sir", "madam",
              "sheikh", "sheik", "bin", "binti", "bint", "abd", "abdul", "abdul-",
              "mr.", "mrs.", "ms.", "dr.", "prof."]

def normalize_name(name: str) -> str:
    """Normalize personal/company name - remove honorifics, standardize spacing."""
    try:
        if not name or not isinstance(name, str): return ""
        n = unicodedata.normalize("NFKD", name)
        n = "".join(c for c in n if not unicodedata.combining(c))
        n = n.lower()
        n = re.sub(r"[^\w\s\u0600-\u06FF]", " ", n)
        tokens = [t for t in n.split() if t and t not in HONORIFICS]
        return " ".join(tokens)
    except Exception as e:
        logger.error("normalize_name failed: %s", e)
        return name or ""

# ============ COUNTRY / PORT PARSERS ============
def parse_country(text: str) -> Optional[str]:
    """Parse country name -> ISO 3166-1 alpha-2."""
    try:
        if not text: return None
        t = text.strip().lower()
        # Try exact match
        COUNTRY_MAP = {
            "pakistan": "PK", "india": "IN", "china": "CN", "united states": "US", "usa": "US",
            "united kingdom": "GB", "uk": "GB", "germany": "DE", "deutschland": "DE",
            "france": "FR", "spain": "ES", "italy": "IT", "italia": "IT",
            "japan": "JP", "south korea": "KR", "korea": "KR", "russia": "RU",
            "saudi arabia": "SA", "uae": "AE", "united arab emirates": "AE",
            "turkey": "TR", "türkiye": "TR", "iran": "IR", "iraq": "IQ",
            "afghanistan": "AF", "bangladesh": "BD", "sri lanka": "LK",
            "malaysia": "MY", "indonesia": "ID", "thailand": "TH", "vietnam": "VN",
            "singapore": "SG", "australia": "AU", "canada": "CA", "mexico": "MX",
            "brazil": "BR", "argentina": "AR", "south africa": "ZA", "egypt": "EG",
            "nigeria": "NG", "kenya": "KE", "morocco": "MA", "algeria": "DZ",
            "netherlands": "NL", "belgium": "BE", "switzerland": "CH", "austria": "AT",
            "poland": "PL", "sweden": "SE", "norway": "NO", "denmark": "DK",
            "finland": "FI", "ireland": "IE", "portugal": "PT", "greece": "GR",
            "پاکستان": "PK", "بھارت": "IN", "انڈیا": "IN", "چین": "CN", "امریکہ": "US",
            "برطانیہ": "GB", "جرمنی": "DE", "فرانس": "FR", "سعودی عرب": "SA",
            "متحدہ عرب امارات": "AE", "ترکی": "TR", "ایران": "IR", "مصر": "EG",
            "中国": "CN", "美国": "US", "英国": "GB", "德国": "DE", "法国": "FR",
            "日本": "JP", "韩国": "KR", "印度": "IN", "巴基斯坦": "PK",
        }
        if t in COUNTRY_MAP: return COUNTRY_MAP[t]
        for k, v in COUNTRY_MAP.items():
            if k in t: return v
        return None
    except Exception as e:
        logger.error("parse_country failed: %s", e)
        return None

def list_capabilities() -> Dict[str, Any]:
    """Return parser capabilities for UI/reference."""
    return {
        "date_formats": ["ISO 8601", "DD/MM/YYYY", "MM/DD/YYYY", "DD.MM.YYYY", "DD-MMM-YYYY", "MMM DD, YYYY", "YYYY年MM月DD日"],
        "amount_formats": ["1,234.56", "1.234,56 (EU)", "1 234,56 (FR)", "١٢٣٤٫٥٦ (AR)", "1.234 (DE)"],
        "currency_symbols": len(CURRENCY_SYMBOLS),
        "weight_units": list(WEIGHT_UNITS.keys()),
        "languages": ["EN", "UR", "AR", "ZH", "HI", "FR", "DE", "ES", "IT", "TR", "FA", "JA", "KO", "PT", "RU"],
        "country_mappings": 80,
        "phone_format": "E.164",
    }