# File: backend/services/country_check.py
# Purpose: Country sanctions / embargo check (UN, OFAC, EU)
# Version: 1.1.0
# Dependencies: logging

import logging

logger = logging.getLogger(__name__)

# Full ISO 3166-1 alpha-2 (official 249 codes)
ISO_3166_ALPHA2 = {
    "AD","AE","AF","AG","AI","AL","AM","AO","AQ","AR","AS","AT","AU","AW",
    "AX","AZ","BA","BB","BD","BE","BF","BG","BH","BI","BJ","BL","BM","BN",
    "BO","BQ","BR","BS","BT","BV","BW","BY","BZ","CA","CC","CD","CF","CG",
    "CH","CI","CK","CL","CM","CN","CO","CR","CU","CV","CW","CX","CY","CZ",
    "DE","DJ","DK","DM","DO","DZ","EC","EE","EG","EH","ER","ES","ET","FI",
    "FJ","FK","FM","FO","FR","GA","GB","GD","GE","GF","GG","GH","GI","GL",
    "GM","GN","GP","GQ","GR","GS","GT","GU","GW","GY","HK","HM","HN","HR",
    "HT","HU","ID","IE","IL","IM","IN","IO","IQ","IR","IS","IT","JE","JM",
    "JO","JP","KE","KG","KH","KI","KM","KN","KP","KR","KW","KY","KZ","LA",
    "LB","LC","LI","LK","LR","LS","LT","LU","LV","LY","MA","MC","MD","ME",
    "MF","MG","MH","MK","ML","MM","MN","MO","MP","MQ","MR","MS","MT","MU",
    "MV","MW","MX","MY","MZ","NA","NC","NE","NF","NG","NI","NL","NO","NP",
    "NR","NU","NZ","OM","PA","PE","PF","PG","PH","PK","PL","PM","PN","PR",
    "PS","PT","PW","PY","QA","RE","RO","RS","RU","RW","SA","SB","SC","SD",
    "SE","SG","SH","SI","SJ","SK","SL","SM","SN","SO","SR","SS","ST","SV",
    "SX","SY","SZ","TC","TD","TF","TG","TH","TJ","TK","TL","TM","TN","TO",
    "TR","TT","TV","TW","TZ","UA","UG","UM","US","UY","UZ","VA","VC","VE",
    "VG","VI","VN","VU","WF","WS","YE","YT","ZA","ZM","ZW",
}

COMPREHENSIVE_SANCTIONS = {
    "KP": "North Korea (UN SC comprehensive)",
    "IR": "Iran (partial - US, EU)",
    "SY": "Syria (UN SC, US, EU)",
    "CU": "Cuba (US embargo)",
    "RU": "Russia (partial - sectoral)",
    "BY": "Belarus (US, EU sectoral)",
    "MM": "Myanmar (US, EU sectoral)",
    "VE": "Venezuela (US, EU)",
    "LY": "Libya (UN partial)",
    "SO": "Somalia (UN arms embargo)",
    "SS": "South Sudan (UN arms embargo)",
    "CF": "Central African Republic (UN arms embargo)",
    "CD": "DRC (UN arms embargo)",
    "ML": "Mali (UN arms embargo)",
    "YE": "Yemen (UN arms embargo)",
}

SECTORAL_SANCTIONS = {
    "RU": "Financial, energy, defense sectors",
    "BY": "Financial, energy sectors",
    "MM": "Military, financial",
    "VE": "Financial, oil",
    "IR": "Oil, banking, shipping",
}


def check_country(country_code):
    if not country_code or not isinstance(country_code, str):
        return {"status": "REVIEW", "reason": "missing_country"}
    cc = country_code.strip().upper()
    if cc not in ISO_3166_ALPHA2:
        return {"status": "REVIEW", "reason": "invalid_iso3166_alpha2",
                "input": country_code}

    if cc in COMPREHENSIVE_SANCTIONS:
        return {
            "status": "BLOCKED",
            "country": cc,
            "reason": COMPREHENSIVE_SANCTIONS[cc],
            "level": "comprehensive",
        }

    if cc in SECTORAL_SANCTIONS:
        return {
            "status": "REVIEW",
            "country": cc,
            "reason": SECTORAL_SANCTIONS[cc],
            "level": "sectoral",
        }

    return {"status": "CLEAR", "country": cc, "level": "none"}


# Common English 2-letter words that must NOT be treated as countries
_ENG_STOPWORDS = {
    "NO","IN","AN","AT","TO","OF","OR","BY","IS","AS","BE","DO","GO",
    "HE","IF","IT","ME","MY","SO","UP","US","WE","ON","AM","HI","OK",
}


def extract_country(address):
    """Extract ISO 3166-1 alpha-2 from free-text address (validated whitelist)."""
    if not address or not isinstance(address, str):
        return None
    # Try explicit pattern: last comma-token as country (e.g., "Karachi, PK")
    parts = [p.strip() for p in address.split(",")]
    if len(parts) >= 2:
        tail = parts[-1].upper().split()
        if tail and len(tail[0]) == 2 and tail[0] in ISO_3166_ALPHA2:
            return tail[0]
    # Fallback: scan all 2-letter alpha tokens, must be in ISO whitelist
    tokens = address.upper().replace(",", " ").split()
    for t in tokens:
        if len(t) == 2 and t.isalpha() and t in ISO_3166_ALPHA2 and t not in _ENG_STOPWORDS:
            return t
    return None


def check_parties(fields):
    """Check buyer and seller country."""
    results = {}
    for role, addr_field in (("buyer", "buyer_address"),
                             ("seller", "seller_address")):
        addr = fields.get(addr_field) if isinstance(fields, dict) else None
        cc = extract_country(addr) if addr else None
        if cc:
            results[role] = check_country(cc)
        else:
            results[role] = {"status": "REVIEW", "reason": "no_country_found",
                             "source_field": addr_field}

    statuses = [r["status"] for r in results.values()]
    if "BLOCKED" in statuses:
        overall = "BLOCKED"
    elif "REVIEW" in statuses:
        overall = "REVIEW"
    else:
        overall = "CLEAR"

    return {"overall": overall, "parties": results}
