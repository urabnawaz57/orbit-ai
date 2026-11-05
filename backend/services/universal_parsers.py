# File: backend/services/universal_parsers.py
# Purpose: Universal parsers (100% stdlib, no external deps)
# Version: 2.0.0

import re
import unicodedata
import difflib
from datetime import datetime
from decimal import Decimal, InvalidOperation

# ═══════════════════════════════════════════════════════════════
# DIGIT NORMALIZATION
# ═══════════════════════════════════════════════════════════════
_DIGITS = {
    "\u0660":"0","\u0661":"1","\u0662":"2","\u0663":"3","\u0664":"4",
    "\u0665":"5","\u0666":"6","\u0667":"7","\u0668":"8","\u0669":"9",
    "\u06f0":"0","\u06f1":"1","\u06f2":"2","\u06f3":"3","\u06f4":"4",
    "\u06f5":"5","\u06f6":"6","\u06f7":"7","\u06f8":"8","\u06f9":"9",
    "\u0966":"0","\u0967":"1","\u0968":"2","\u0969":"3","\u096a":"4",
    "\u096b":"5","\u096c":"6","\u096d":"7","\u096e":"8","\u096f":"9",
    "\uff10":"0","\uff11":"1","\uff12":"2","\uff13":"3","\uff14":"4",
    "\uff15":"5","\uff16":"6","\uff17":"7","\uff18":"8","\uff19":"9",
}

def normalize_digits(text):
    if not text or not isinstance(text, str):
        return text
    return "".join(_DIGITS.get(c, c) for c in text)

# ═══════════════════════════════════════════════════════════════
# TRANSLITERATION (Arabic/Urdu/Persian → ASCII)
# ═══════════════════════════════════════════════════════════════
_ARABIC_TRANSLIT = {
    "\u0627":"a","\u0623":"a","\u0625":"i","\u0622":"a",
    "\u0628":"b","\u062a":"t","\u062b":"th","\u062c":"j","\u062d":"h",
    "\u062e":"kh","\u062f":"d","\u0630":"dh","\u0631":"r","\u0632":"z",
    "\u0633":"s","\u0634":"sh","\u0635":"s","\u0636":"d","\u0637":"t",
    "\u0638":"z","\u0639":"","\u063a":"gh","\u0641":"f","\u0642":"q",
    "\u0643":"k","\u0644":"l","\u0645":"m","\u0646":"n","\u0647":"h",
    "\u0648":"w","\u064a":"y","\u0649":"a","\u0629":"h",
    "\u0679":"t","\u0688":"d","\u0691":"r","\u06ba":"n",
    "\u06be":"h","\u06c1":"h","\u06c2":"h","\u06c3":"h",
    "\u067e":"p","\u0686":"ch","\u0698":"zh","\u06af":"g",
    "\u06a9":"k","\u06cc":"y","\u06d2":"e",
    "\u064e":"a","\u0650":"i","\u064f":"u","\u0652":"",
    "\u064b":"an","\u064d":"in","\u064c":"un",
}

def _transliterate(text):
    if not text:
        return text
    out = []
    for c in text:
        if c in _ARABIC_TRANSLIT:
            out.append(_ARABIC_TRANSLIT[c])
        else:
            out.append(c)
    return "".join(out)

def _strip_accents(text):
    if not text:
        return text
    nfkd = unicodedata.normalize("NFKD", text)
    return "".join(c for c in nfkd if not unicodedata.combining(c))

# ═══════════════════════════════════════════════════════════════
# DATE PARSING
# ═══════════════════════════════════════════════════════════════
_MONTHS = {
    "jan":"01","feb":"02","mar":"03","apr":"04","may":"05","jun":"06",
    "jul":"07","aug":"08","sep":"09","oct":"10","nov":"11","dec":"12",
    "january":"01","february":"02","march":"03","april":"04","june":"06",
    "july":"07","august":"08","september":"09","october":"10",
    "november":"11","december":"12",
}

_DATE_FORMATS = [
    "%Y-%m-%d","%Y/%m/%d","%Y.%m.%d",
    "%d-%m-%Y","%d/%m/%Y","%d.%m.%Y",
    "%m/%d/%Y","%m-%d-%Y",
    "%d-%m-%y","%d/%m/%y","%m/%d/%y",
    "%d %b %Y","%d %B %Y","%b %d %Y","%B %d %Y","%b %d, %Y","%B %d, %Y",
]

def parse_universal_date(value, prefer_day_first=False):
    if not value:
        return None, "empty"
    s = normalize_digits(str(value)).strip()
    s = re.sub(r"\s+", " ", s)
    if not s:
        return None, "empty"

    for fmt in _DATE_FORMATS:
        try:
            d = datetime.strptime(s, fmt)
            if d.year < 1900: d = d.replace(year=d.year + 2000)
            if 1900 <= d.year <= 2100:
                return d.strftime("%Y-%m-%d"), None
        except ValueError:
            continue

    m = re.match(r"^(\d{1,2})[\s\-/.](\w+)[\s\-/.](\d{2,4})$", s)
    if m:
        day, mon_name, year = m.group(1), m.group(2).lower(), m.group(3)
        if mon_name in _MONTHS:
            mon = _MONTHS[mon_name]
            y = int(year)
            if y < 100: y += 2000
            try:
                d = datetime(y, int(mon), int(day))
                return d.strftime("%Y-%m-%d"), None
            except ValueError:
                pass

    return None, "unparseable: " + s[:40]

# ═══════════════════════════════════════════════════════════════
# NUMBER PARSING
# ═══════════════════════════════════════════════════════════════
def parse_universal_number(value):
    if value is None or value == "":
        return None, "empty"
    s = normalize_digits(str(value)).strip()
    s = re.sub(r"[\$\u20ac\u00a3\u00a5\u20a8\u20b9]|USD|EUR|GBP|PKR|AED|SAR|JPY|CNY|CHF|INR",
               "", s, flags=re.IGNORECASE).strip()
    s = s.replace(" ", "").replace("\u00a0", "").replace("\u2009", "")
    if not s:
        return None, "empty_after_clean"
    has_comma = "," in s
    has_dot = "." in s
    try:
        if has_comma and has_dot:
            if s.rfind(",") > s.rfind("."):
                s = s.replace(".", "").replace(",", ".")
            else:
                s = s.replace(",", "")
        elif has_comma:
            parts = s.split(",")
            if len(parts) == 2 and len(parts[1]) in (1, 2):
                s = s.replace(",", ".")
            else:
                s = s.replace(",", "")
        d = Decimal(s)
        if abs(d) > Decimal("1e15"):
            return None, "too_large"
        # Preserve integer form when value is whole
        if d == d.to_integral_value():
            return int(d), None
        return float(d), None
    except (InvalidOperation, ValueError) as exc:
        return None, "unparseable: " + str(exc)[:60]

def parse_amount_to_cents(value):
    f, err = parse_universal_number(value)
    if f is None:
        return None, err
    cents = int(Decimal(str(f)).quantize(Decimal("0.01"),
                                          rounding="ROUND_HALF_UP") * 100)
    return cents, None

# ═══════════════════════════════════════════════════════════════
# NAME NORMALIZATION
# ═══════════════════════════════════════════════════════════════
NAME_VARIANTS = {
    "muhammad": {"mohammed","mohammad","mohamed","muhammed","mohamad","mohd","md","mahmoud","mehmet","mohamad"},
    "ali": {"aly"},
    "hassan": {"hasan"},
    "hussein": {"husain","hussain","husayn"},
    "usman": {"uthman","osman"},
    "umar": {"omar","umer"},
    "ahmed": {"ahmad","ahmet"},
    "abdullah": {"abdulla","abdallah"},
    "khan": {"khaan"},
    "jose": {"joseph"},
    "john": {"jon"},
    "william": {"bill","will"},
    "robert": {"bob","rob"},
    "elizabeth": {"liz","beth"},
    "mary": {"marie","maria"},
    "peter": {"pete"},
    "catherine": {"katherine","kate"},
    "steven": {"stephen","steve"},
    "samuel": {"sam"},
    "alexander": {"alex"},
    "viktor": {"victor"},
    "yusuf": {"yousef","joseph"},
}

_VARIANT_INDEX = {}
for canonical, variants in NAME_VARIANTS.items():
    _VARIANT_INDEX[canonical] = canonical
    for v in variants:
        _VARIANT_INDEX[v] = canonical

def normalize_name(name):
    if not name or not isinstance(name, str):
        return ""
    s = _transliterate(name)
    s = _strip_accents(s).lower().strip()
    s = re.sub(r"[^a-z0-9 ]", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    tokens = s.split()
    return " ".join(_VARIANT_INDEX.get(t, t) for t in tokens)

def _jaro_winkler(s1, s2):
    if s1 == s2:
        return 1.0
    l1, l2 = len(s1), len(s2)
    if l1 == 0 or l2 == 0:
        return 0.0
    md = max(l1, l2) // 2 - 1
    if md < 0: md = 0
    m1 = [False] * l1
    m2 = [False] * l2
    matches = 0
    for i in range(l1):
        start = max(0, i - md)
        end = min(i + md + 1, l2)
        for j in range(start, end):
            if m2[j] or s1[i] != s2[j]:
                continue
            m1[i] = True
            m2[j] = True
            matches += 1
            break
    if matches == 0:
        return 0.0
    k, trans = 0, 0
    for i in range(l1):
        if not m1[i]: continue
        while not m2[k]: k += 1
        if s1[i] != s2[k]: trans += 1
        k += 1
    trans //= 2
    jaro = (matches/l1 + matches/l2 + (matches-trans)/matches) / 3
    prefix = 0
    for i in range(min(4, min(l1, l2))):
        if s1[i] == s2[i]: prefix += 1
        else: break
    return jaro + prefix * 0.1 * (1 - jaro)

def name_similarity(a, b):
    na = normalize_name(a)
    nb = normalize_name(b)
    if not na or not nb:
        return 0.0
    if na == nb:
        return 1.0
    ta, tb = set(na.split()), set(nb.split())
    if ta == tb:
        return 1.0
    jw = _jaro_winkler(na, nb)
    overlap = len(ta & tb) / max(len(ta), len(tb)) if ta and tb else 0.0
    ratio = difflib.SequenceMatcher(None, na, nb).ratio()
    return round(max(jw, overlap, ratio), 4)

def names_match(a, b, threshold=0.85):
    return name_similarity(a, b) >= threshold

# ═══════════════════════════════════════════════════════════════
# COUNTRIES (ISO 3166-1 static)
# ═══════════════════════════════════════════════════════════════
_COUNTRY_MAP = {
    "uae":"AE","united arab emirates":"AE","emirates":"AE",
    "usa":"US","united states":"US","united states of america":"US","america":"US",
    "uk":"GB","united kingdom":"GB","britain":"GB","great britain":"GB","england":"GB",
    "pakistan":"PK","islamic republic of pakistan":"PK",
    "saudi arabia":"SA","ksa":"SA","kingdom of saudi arabia":"SA",
    "china":"CN","prc":"CN","peoples republic of china":"CN",
    "india":"IN","republic of india":"IN","bharat":"IN",
    "germany":"DE","deutschland":"DE","federal republic of germany":"DE",
    "france":"FR","french republic":"FR",
    "japan":"JP","nippon":"JP",
    "russia":"RU","russian federation":"RU",
    "iran":"IR","islamic republic of iran":"IR",
    "north korea":"KP","dprk":"KP","korea democratic peoples republic":"KP",
    "south korea":"KR","korea":"KR","republic of korea":"KR",
    "turkey":"TR","turkiye":"TR","republic of turkey":"TR",
    "netherlands":"NL","holland":"NL","the netherlands":"NL",
    "czech republic":"CZ","czechia":"CZ",
    "vietnam":"VN","viet nam":"VN",
    "myanmar":"MM","burma":"MM",
    "syria":"SY","syrian arab republic":"SY",
    "canada":"CA","australia":"AU","brazil":"BR","mexico":"MX",
    "italy":"IT","italia":"IT","spain":"ES","espana":"ES",
    "belgium":"BE","switzerland":"CH","schweiz":"CH","suisse":"CH",
    "sweden":"SE","norway":"NO","denmark":"DK","finland":"FI",
    "poland":"PL","portugal":"PT","greece":"GR","ireland":"IE",
    "austria":"AT","hungary":"HU","romania":"RO","bulgaria":"BG",
    "ukraine":"UA","belarus":"BY","georgia":"GE","armenia":"AM",
    "azerbaijan":"AZ","kazakhstan":"KZ","uzbekistan":"UZ",
    "afghanistan":"AF","bangladesh":"BD","sri lanka":"LK","nepal":"NP",
    "malaysia":"MY","singapore":"SG","indonesia":"ID","thailand":"TH",
    "philippines":"PH","hong kong":"HK","taiwan":"TW",
    "egypt":"EG","morocco":"MA","algeria":"DZ","tunisia":"TN",
    "libya":"LY","sudan":"SD","ethiopia":"ET","kenya":"KE",
    "nigeria":"NG","south africa":"ZA","ghana":"GH",
    "israel":"IL","lebanon":"LB","jordan":"JO","iraq":"IQ",
    "kuwait":"KW","qatar":"QA","bahrain":"BH","oman":"OM","yemen":"YE",
    "cuba":"CU","venezuela":"VE","colombia":"CO","peru":"PE",
    "chile":"CL","argentina":"AR","new zealand":"NZ",
}

def normalize_country(value):
    if not value or not isinstance(value, str):
        return None, "empty"
    s = _transliterate(value).lower().strip()
    s = _strip_accents(s)
    s = re.sub(r"\s+", " ", s)
    if not s:
        return None, "empty"
    if s in _COUNTRY_MAP:
        return _COUNTRY_MAP[s], None
    if len(s) == 2 and s.isalpha():
        return s.upper(), None
    if len(s) == 3 and s.isalpha():
        for k, v in _COUNTRY_MAP.items():
            if k[:3] == s:
                return v, None
    best, best_score = None, 0
    for name, iso in _COUNTRY_MAP.items():
        score = difflib.SequenceMatcher(None, s, name).ratio()
        if score > best_score:
            best_score = score
            best = iso
    if best and best_score >= 0.85:
        return best, None
    return None, "unknown_country"

# ═══════════════════════════════════════════════════════════════
# CURRENCIES (ISO 4217)
# ═══════════════════════════════════════════════════════════════
_CURRENCY_MAP = {
    "dollar":"USD","us dollar":"USD","usd":"USD","$":"USD","us$":"USD",
    "euro":"EUR","eur":"EUR","\u20ac":"EUR",
    "pound":"GBP","gbp":"GBP","sterling":"GBP","\u00a3":"GBP",
    "yen":"JPY","jpy":"JPY","\u00a5":"JPY",
    "yuan":"CNY","rmb":"CNY","cny":"CNY","renminbi":"CNY",
    "rupee":"PKR","pkr":"PKR","\u20a8":"PKR",
    "indian rupee":"INR","inr":"INR",
    "dirham":"AED","aed":"AED",
    "riyal":"SAR","sar":"SAR","saudi riyal":"SAR",
    "franc":"CHF","chf":"CHF","swiss franc":"CHF",
    "ruble":"RUB","rub":"RUB",
    "lira":"TRY","try":"TRY","turkish lira":"TRY",
}

def normalize_currency(value):
    if not value or not isinstance(value, str):
        return None, "empty"
    s = value.strip().lower()
    if s in _CURRENCY_MAP:
        return _CURRENCY_MAP[s], None
    if len(s) == 3 and s.isalpha():
        return s.upper(), None
    return None, "unknown_currency"

# ═══════════════════════════════════════════════════════════════
# UNITS (UN/CEFACT Rec 20)
# ═══════════════════════════════════════════════════════════════
_UNIT_MAP = {
    "kg":"KGM","kilogram":"KGM","kilograms":"KGM","kgs":"KGM",
    "g":"GRM","gram":"GRM","grams":"GRM",
    "t":"TNE","ton":"TNE","tonne":"TNE","tonnes":"TNE","metric ton":"TNE",
    "lb":"LBR","lbs":"LBR","pound":"LBR","pounds":"LBR",
    "oz":"ONZ","ounce":"ONZ","ounces":"ONZ",
    "l":"LTR","liter":"LTR","litre":"LTR","liters":"LTR","litres":"LTR",
    "ml":"MLT","milliliter":"MLT","millilitre":"MLT",
    "m":"MTR","meter":"MTR","metre":"MTR","meters":"MTR",
    "cm":"CMT","centimeter":"CMT","centimetre":"CMT",
    "m2":"SQM","sqm":"SQM","square meter":"SQM",
    "m3":"CBM","cbm":"CBM","cubic meter":"CBM",
    "ft":"FOT","foot":"FOT","feet":"FOT",
    "pc":"PCE","pcs":"PCE","piece":"PCE","pieces":"PCE",
    "each":"PCE","ea":"PCE","unit":"PCE","units":"PCE",
    "box":"BOX","boxes":"BOX",
    "carton":"CTN","cartons":"CTN","ctn":"CTN",
    "pallet":"PLT","pallets":"PLT","plt":"PLT",
    "drum":"DRM","drums":"DRM",
    "bag":"BAG","bags":"BAG",
    "bottle":"BO","bottles":"BO",
    "pack":"PK","packs":"PK","package":"PKG","packages":"PKG",
}

def normalize_unit(value):
    if not value or not isinstance(value, str):
        return None, "empty"
    s = value.strip().lower()
    if s in _UNIT_MAP:
        return _UNIT_MAP[s], None
    if len(s) <= 3 and s.isupper():
        return s, None
    return None, "unknown_unit"

# ═══════════════════════════════════════════════════════════════
# HS CODE (WCO)
# ═══════════════════════════════════════════════════════════════
def normalize_hs_code_universal(value):
    if not value:
        return None, "empty"
    s = normalize_digits(str(value))
    digits = re.sub(r"[^0-9]", "", s)
    if len(digits) < 6:
        return None, "needs_min_6_digits"
    if len(digits) > 10:
        return None, "too_long"
    return digits, None

# ═══════════════════════════════════════════════════════════════
# BATCH PARSING
# ═══════════════════════════════════════════════════════════════
def parse_all(fields, prefer_day_first=False):
    if not isinstance(fields, dict):
        raise ValueError("fields_must_be_dict")
    normalized = dict(fields)
    errors = []

    if fields.get("document_issue_date"):
        d, e = parse_universal_date(fields["document_issue_date"], prefer_day_first)
        if d: normalized["document_issue_date"] = d
        else: errors.append("document_issue_date: " + str(e))

    for k in ("total_invoice_amount", "invoice_line_amount"):
        if fields.get(k) not in (None, ""):
            c, e = parse_amount_to_cents(fields[k])
            if c is not None: normalized[k] = c
            else: errors.append(k + ": " + str(e))

    for k in ("quantity", "gross_weight", "net_weight"):
        if fields.get(k) not in (None, ""):
            n, e = parse_universal_number(fields[k])
            if n is not None: normalized[k] = n
            else: errors.append(k + ": " + str(e))

    if fields.get("number_of_packages") not in (None, ""):
        n, e = parse_universal_number(fields["number_of_packages"])
        if n is not None: normalized["number_of_packages"] = int(n)
        else: errors.append("number_of_packages: " + str(e))

    if fields.get("document_currency_code"):
        c, e = normalize_currency(fields["document_currency_code"])
        if c: normalized["document_currency_code"] = c
        else: errors.append("document_currency_code: " + str(e))

    if fields.get("unit_of_measure"):
        u, e = normalize_unit(fields["unit_of_measure"])
        if u: normalized["unit_of_measure"] = u
        else: errors.append("unit_of_measure: " + str(e))

    if fields.get("hs_code"):
        h, e = normalize_hs_code_universal(fields["hs_code"])
        if h: normalized["hs_code"] = h
        else: errors.append("hs_code: " + str(e))

    for k in ("port_of_loading", "port_of_discharge"):
        if fields.get(k):
            normalized[k] = normalize_digits(str(fields[k])).upper().replace(" ", "")

    return {"normalized": normalized, "errors": errors}
