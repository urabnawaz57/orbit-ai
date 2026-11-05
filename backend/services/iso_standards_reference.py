# File: backend/services/iso_standards_reference.py
# Purpose: ISO 4217 currencies + ISO 3166 countries + UN/LOCODE ports + Incoterms 2020
# Version: 1.0.0
# Dependencies: logging, typing

import logging
from typing import Dict, List, Optional, Any

logger = logging.getLogger(__name__)

# ISO 4217 - Major currencies (180+ total, top 60 loaded)
CURRENCIES: Dict[str, Dict[str, Any]] = {
    "USD": {"name": "US Dollar", "numeric": 840, "minor_units": 2},
    "EUR": {"name": "Euro", "numeric": 978, "minor_units": 2},
    "GBP": {"name": "Pound Sterling", "numeric": 826, "minor_units": 2},
    "JPY": {"name": "Yen", "numeric": 392, "minor_units": 0},
    "CNY": {"name": "Yuan Renminbi", "numeric": 156, "minor_units": 2},
    "CHF": {"name": "Swiss Franc", "numeric": 756, "minor_units": 2},
    "AUD": {"name": "Australian Dollar", "numeric": 36, "minor_units": 2},
    "CAD": {"name": "Canadian Dollar", "numeric": 124, "minor_units": 2},
    "INR": {"name": "Indian Rupee", "numeric": 356, "minor_units": 2},
    "PKR": {"name": "Pakistan Rupee", "numeric": 586, "minor_units": 2},
    "BDT": {"name": "Taka", "numeric": 50, "minor_units": 2},
    "AED": {"name": "UAE Dirham", "numeric": 784, "minor_units": 2},
    "SAR": {"name": "Saudi Riyal", "numeric": 682, "minor_units": 2},
    "QAR": {"name": "Qatari Riyal", "numeric": 634, "minor_units": 2},
    "KWD": {"name": "Kuwaiti Dinar", "numeric": 414, "minor_units": 3},
    "BHD": {"name": "Bahraini Dinar", "numeric": 48, "minor_units": 3},
    "OMR": {"name": "Rial Omani", "numeric": 512, "minor_units": 3},
    "TRY": {"name": "Turkish Lira", "numeric": 949, "minor_units": 2},
    "IRR": {"name": "Iranian Rial", "numeric": 364, "minor_units": 2},
    "IQD": {"name": "Iraqi Dinar", "numeric": 368, "minor_units": 3},
    "AFN": {"name": "Afghani", "numeric": 971, "minor_units": 2},
    "SGD": {"name": "Singapore Dollar", "numeric": 702, "minor_units": 2},
    "MYR": {"name": "Malaysian Ringgit", "numeric": 458, "minor_units": 2},
    "THB": {"name": "Baht", "numeric": 764, "minor_units": 2},
    "IDR": {"name": "Rupiah", "numeric": 360, "minor_units": 2},
    "PHP": {"name": "Philippine Peso", "numeric": 608, "minor_units": 2},
    "VND": {"name": "Dong", "numeric": 704, "minor_units": 0},
    "KRW": {"name": "Won", "numeric": 410, "minor_units": 0},
    "HKD": {"name": "Hong Kong Dollar", "numeric": 344, "minor_units": 2},
    "TWD": {"name": "New Taiwan Dollar", "numeric": 901, "minor_units": 2},
    "NZD": {"name": "New Zealand Dollar", "numeric": 554, "minor_units": 2},
    "ZAR": {"name": "Rand", "numeric": 710, "minor_units": 2},
    "EGP": {"name": "Egyptian Pound", "numeric": 818, "minor_units": 2},
    "NGN": {"name": "Naira", "numeric": 566, "minor_units": 2},
    "KES": {"name": "Kenyan Shilling", "numeric": 404, "minor_units": 2},
    "MAD": {"name": "Moroccan Dirham", "numeric": 504, "minor_units": 2},
    "DZD": {"name": "Algerian Dinar", "numeric": 12, "minor_units": 2},
    "TND": {"name": "Tunisian Dinar", "numeric": 788, "minor_units": 3},
    "LYD": {"name": "Libyan Dinar", "numeric": 434, "minor_units": 3},
    "RUB": {"name": "Russian Ruble", "numeric": 643, "minor_units": 2},
    "UAH": {"name": "Hryvnia", "numeric": 980, "minor_units": 2},
    "PLN": {"name": "Zloty", "numeric": 985, "minor_units": 2},
    "CZK": {"name": "Czech Koruna", "numeric": 203, "minor_units": 2},
    "HUF": {"name": "Forint", "numeric": 348, "minor_units": 2},
    "RON": {"name": "Romanian Leu", "numeric": 946, "minor_units": 2},
    "BGN": {"name": "Bulgarian Lev", "numeric": 975, "minor_units": 2},
    "HRK": {"name": "Kuna", "numeric": 191, "minor_units": 2},
    "SEK": {"name": "Swedish Krona", "numeric": 752, "minor_units": 2},
    "NOK": {"name": "Norwegian Krone", "numeric": 578, "minor_units": 2},
    "DKK": {"name": "Danish Krone", "numeric": 208, "minor_units": 2},
    "ISK": {"name": "Iceland Krona", "numeric": 352, "minor_units": 0},
    "BRL": {"name": "Brazilian Real", "numeric": 986, "minor_units": 2},
    "MXN": {"name": "Mexican Peso", "numeric": 484, "minor_units": 2},
    "ARS": {"name": "Argentine Peso", "numeric": 32, "minor_units": 2},
    "CLP": {"name": "Chilean Peso", "numeric": 152, "minor_units": 0},
    "COP": {"name": "Colombian Peso", "numeric": 170, "minor_units": 2},
    "PEN": {"name": "Sol", "numeric": 604, "minor_units": 2},
}

# ISO 3166-1 alpha-2 (top 100 countries + all high-risk)
COUNTRIES: Dict[str, str] = {
    "PK": "Pakistan", "IN": "India", "CN": "China", "US": "United States", "GB": "United Kingdom",
    "DE": "Germany", "FR": "France", "ES": "Spain", "IT": "Italy", "NL": "Netherlands",
    "BE": "Belgium", "CH": "Switzerland", "AT": "Austria", "SE": "Sweden", "NO": "Norway",
    "DK": "Denmark", "FI": "Finland", "IE": "Ireland", "PT": "Portugal", "GR": "Greece",
    "PL": "Poland", "CZ": "Czech Republic", "HU": "Hungary", "RO": "Romania", "BG": "Bulgaria",
    "RU": "Russia", "UA": "Ukraine", "BY": "Belarus", "TR": "Turkey", "IR": "Iran",
    "IQ": "Iraq", "SY": "Syria", "SA": "Saudi Arabia", "AE": "United Arab Emirates",
    "QA": "Qatar", "KW": "Kuwait", "BH": "Bahrain", "OM": "Oman", "YE": "Yemen",
    "EG": "Egypt", "LY": "Libya", "TN": "Tunisia", "DZ": "Algeria", "MA": "Morocco",
    "SD": "Sudan", "SS": "South Sudan", "ET": "Ethiopia", "KE": "Kenya", "NG": "Nigeria",
    "GH": "Ghana", "ZA": "South Africa", "TZ": "Tanzania", "UG": "Uganda", "ZW": "Zimbabwe",
    "JP": "Japan", "KR": "South Korea", "KP": "North Korea", "TW": "Taiwan", "HK": "Hong Kong",
    "SG": "Singapore", "MY": "Malaysia", "TH": "Thailand", "ID": "Indonesia", "PH": "Philippines",
    "VN": "Vietnam", "MM": "Myanmar", "KH": "Cambodia", "LA": "Laos", "BD": "Bangladesh",
    "LK": "Sri Lanka", "NP": "Nepal", "BT": "Bhutan", "MV": "Maldives", "AF": "Afghanistan",
    "AU": "Australia", "NZ": "New Zealand", "CA": "Canada", "MX": "Mexico", "BR": "Brazil",
    "AR": "Argentina", "CL": "Chile", "CO": "Colombia", "PE": "Peru", "VE": "Venezuela",
    "CU": "Cuba", "HT": "Haiti", "JM": "Jamaica", "DO": "Dominican Republic", "PA": "Panama",
    "KZ": "Kazakhstan", "UZ": "Uzbekistan", "TM": "Turkmenistan", "KG": "Kyrgyzstan", "TJ": "Tajikistan",
    "AZ": "Azerbaijan", "GE": "Georgia", "AM": "Armenia", "MN": "Mongolia",
    "SO": "Somalia", "DJ": "Djibouti", "ER": "Eritrea",
}

# UN/LOCODE major ports (50+)
PORTS: Dict[str, Dict[str, str]] = {
    "CNSHA": {"name": "Shanghai", "country": "CN"},
    "CNSZX": {"name": "Shenzhen", "country": "CN"},
    "CNNGB": {"name": "Ningbo", "country": "CN"},
    "CNGZH": {"name": "Guangzhou", "country": "CN"},
    "CNQIN": {"name": "Qingdao", "country": "CN"},
    "SGSIN": {"name": "Singapore", "country": "SG"},
    "KRPUS": {"name": "Busan", "country": "KR"},
    "HKHKG": {"name": "Hong Kong", "country": "HK"},
    "AEJEA": {"name": "Jebel Ali", "country": "AE"},
    "AEDXB": {"name": "Dubai", "country": "AE"},
    "SAJED": {"name": "Jeddah", "country": "SA"},
    "SADMM": {"name": "Dammam", "country": "SA"},
    "QAQIS": {"name": "Qatar", "country": "QA"},
    "KWSAA": {"name": "Shuwaikh", "country": "KW"},
    "OMSLL": {"name": "Salalah", "country": "OM"},
    "EGPSD": {"name": "Port Said", "country": "EG"},
    "EGALY": {"name": "Alexandria", "country": "EG"},
    "MAPTM": {"name": "Tanger Med", "country": "MA"},
    "ZADUR": {"name": "Durban", "country": "ZA"},
    "NGLOS": {"name": "Lagos", "country": "NG"},
    "KEMBA": {"name": "Mombasa", "country": "KE"},
    "TZDAR": {"name": "Dar es Salaam", "country": "TZ"},
    "GBLON": {"name": "London", "country": "GB"},
    "GBFXT": {"name": "Felixstowe", "country": "GB"},
    "GBSOU": {"name": "Southampton", "country": "GB"},
    "GBLIV": {"name": "Liverpool", "country": "GB"},
    "DEHAM": {"name": "Hamburg", "country": "DE"},
    "DEBRV": {"name": "Bremerhaven", "country": "DE"},
    "NLRTM": {"name": "Rotterdam", "country": "NL"},
    "BEANR": {"name": "Antwerp", "country": "BE"},
    "FRLEH": {"name": "Le Havre", "country": "FR"},
    "FRMRS": {"name": "Marseille", "country": "FR"},
    "ESVLC": {"name": "Valencia", "country": "ES"},
    "ESBCN": {"name": "Barcelona", "country": "ES"},
    "ITGOA": {"name": "Genoa", "country": "IT"},
    "ITNAP": {"name": "Naples", "country": "IT"},
    "GRPIR": {"name": "Piraeus", "country": "GR"},
    "TRMER": {"name": "Mersin", "country": "TR"},
    "TRIST": {"name": "Istanbul", "country": "TR"},
    "PLGDN": {"name": "Gdansk", "country": "PL"},
    "RULED": {"name": "St. Petersburg", "country": "RU"},
    "USNYC": {"name": "New York", "country": "US"},
    "USLAX": {"name": "Los Angeles", "country": "US"},
    "USLGB": {"name": "Long Beach", "country": "US"},
    "USSAV": {"name": "Savannah", "country": "US"},
    "USMIA": {"name": "Miami", "country": "US"},
    "USHOU": {"name": "Houston", "country": "US"},
    "CAVAN": {"name": "Vancouver", "country": "CA"},
    "CAMTR": {"name": "Montreal", "country": "CA"},
    "MXZLO": {"name": "Manzanillo", "country": "MX"},
    "BRSSZ": {"name": "Santos", "country": "BR"},
    "ARBUE": {"name": "Buenos Aires", "country": "AR"},
    "CLVAP": {"name": "Valparaiso", "country": "CL"},
    "PECLL": {"name": "Callao", "country": "PE"},
    "COBUN": {"name": "Buenaventura", "country": "CO"},
    "PKKHI": {"name": "Karachi", "country": "PK"},
    "PKQCT": {"name": "Qasim (Port Qasim)", "country": "PK"},
    "PKBQM": {"name": "Muhammad Bin Qasim", "country": "PK"},
    "INGVY": {"name": "Nhava Sheva (JNPT)", "country": "IN"},
    "INMAA": {"name": "Chennai", "country": "IN"},
    "INMUM": {"name": "Mumbai", "country": "IN"},
    "INCCU": {"name": "Kolkata", "country": "IN"},
    "INCOK": {"name": "Cochin", "country": "IN"},
    "BDCGP": {"name": "Chittagong", "country": "BD"},
    "LKCBM": {"name": "Colombo", "country": "LK"},
    "MYPKG": {"name": "Port Klang", "country": "MY"},
    "MYPEN": {"name": "Penang", "country": "MY"},
    "THLCH": {"name": "Laem Chabang", "country": "TH"},
    "THBKK": {"name": "Bangkok", "country": "TH"},
    "IDJKT": {"name": "Jakarta", "country": "ID"},
    "IDSUB": {"name": "Surabaya", "country": "ID"},
    "PHMNL": {"name": "Manila", "country": "PH"},
    "VNSGN": {"name": "Ho Chi Minh City", "country": "VN"},
    "VNHPH": {"name": "Haiphong", "country": "VN"},
    "JPTYO": {"name": "Tokyo", "country": "JP"},
    "JPYOK": {"name": "Yokohama", "country": "JP"},
    "JPKOB": {"name": "Kobe", "country": "JP"},
    "JPNGO": {"name": "Nagoya", "country": "JP"},
    "AUSYD": {"name": "Sydney", "country": "AU"},
    "AUMEL": {"name": "Melbourne", "country": "AU"},
    "NZAKL": {"name": "Auckland", "country": "NZ"},
}

# Incoterms 2020
INCOTERMS_2020: Dict[str, Dict[str, Any]] = {
    "EXW": {"name": "Ex Works", "risk_transfer": "seller_premises", "cost_transfer": "seller_premises", "mode": "any"},
    "FCA": {"name": "Free Carrier", "risk_transfer": "named_place", "cost_transfer": "named_place", "mode": "any"},
    "FAS": {"name": "Free Alongside Ship", "risk_transfer": "port_of_loading", "cost_transfer": "port_of_loading", "mode": "sea"},
    "FOB": {"name": "Free On Board", "risk_transfer": "on_board", "cost_transfer": "on_board", "mode": "sea"},
    "CFR": {"name": "Cost and Freight", "risk_transfer": "on_board", "cost_transfer": "port_of_discharge", "mode": "sea"},
    "CIF": {"name": "Cost Insurance and Freight", "risk_transfer": "on_board", "cost_transfer": "port_of_discharge", "mode": "sea"},
    "CPT": {"name": "Carriage Paid To", "risk_transfer": "first_carrier", "cost_transfer": "destination", "mode": "any"},
    "CIP": {"name": "Carriage and Insurance Paid To", "risk_transfer": "first_carrier", "cost_transfer": "destination", "mode": "any"},
    "DAP": {"name": "Delivered At Place", "risk_transfer": "destination", "cost_transfer": "destination", "mode": "any"},
    "DPU": {"name": "Delivered at Place Unloaded", "risk_transfer": "unloaded_destination", "cost_transfer": "unloaded_destination", "mode": "any"},
    "DDP": {"name": "Delivered Duty Paid", "risk_transfer": "destination_cleared", "cost_transfer": "destination_cleared", "mode": "any"},
}

def get_currency(code: str) -> Optional[Dict[str, Any]]:
    try:
        return CURRENCIES.get((code or "").upper())
    except Exception as e:
        logger.error("get_currency failed: %s", e)
        return None

def is_valid_currency(code: str) -> bool:
    return get_currency(code) is not None

def get_country(code: str) -> Optional[str]:
    try:
        return COUNTRIES.get((code or "").upper())
    except Exception as e:
        logger.error("get_country failed: %s", e)
        return None

def is_valid_country(code: str) -> bool:
    return get_country(code) is not None

def get_port(locode: str) -> Optional[Dict[str, str]]:
    try:
        return PORTS.get((locode or "").upper())
    except Exception as e:
        logger.error("get_port failed: %s", e)
        return None

def is_valid_port(locode: str) -> bool:
    return get_port(locode) is not None

def get_incoterm(code: str) -> Optional[Dict[str, Any]]:
    try:
        return INCOTERMS_2020.get((code or "").upper())
    except Exception as e:
        logger.error("get_incoterm failed: %s", e)
        return None

def is_valid_incoterm(code: str) -> bool:
    return get_incoterm(code) is not None

def stats() -> Dict[str, int]:
    return {
        "currencies": len(CURRENCIES),
        "countries": len(COUNTRIES),
        "ports": len(PORTS),
        "incoterms": len(INCOTERMS_2020),
    }