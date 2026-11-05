# File: backend/services/hs_code_service.py
# Purpose: HS Code lookup, chapter/section mapping (WCO HS standard)
# Version: 1.0.0
# Dependencies: re, logging

import re
import logging
from backend.services.hs_code_database import lookup_heading

logger = logging.getLogger(__name__)

# WCO Harmonized System - 21 Sections
HS_SECTIONS = {
    "I":    (1, 5,    "Live animals; animal products"),
    "II":   (6, 14,   "Vegetable products"),
    "III":  (15, 15,  "Animal or vegetable fats and oils"),
    "IV":   (16, 24,  "Prepared foodstuffs; beverages, spirits and vinegar; tobacco"),
    "V":    (25, 27,  "Mineral products"),
    "VI":   (28, 38,  "Products of the chemical or allied industries"),
    "VII":  (39, 40,  "Plastics and articles thereof; rubber and articles thereof"),
    "VIII": (41, 43,  "Raw hides and skins, leather, furskins and articles thereof"),
    "IX":   (44, 46,  "Wood and articles of wood; cork; straw; basketware"),
    "X":    (47, 49,  "Pulp of wood; paper and paperboard; printed books"),
    "XI":   (50, 63,  "Textiles and textile articles"),
    "XII":  (64, 67,  "Footwear, headgear, umbrellas, walking-sticks"),
    "XIII": (68, 70,  "Articles of stone, plaster, cement, ceramics, glass"),
    "XIV":  (71, 71,  "Natural or cultured pearls, precious metals"),
    "XV":   (72, 83,  "Base metals and articles of base metal"),
    "XVI":  (84, 85,  "Machinery and mechanical appliances; electrical equipment"),
    "XVII": (86, 89,  "Vehicles, aircraft, vessels and associated transport equipment"),
    "XVIII":(90, 92,  "Optical, photographic, measuring, musical instruments"),
    "XIX":  (93, 93,  "Arms and ammunition; parts and accessories"),
    "XX":   (94, 96,  "Miscellaneous manufactured articles"),
    "XXI":  (97, 97,  "Works of art, collectors pieces and antiques"),
}

# Key HS Chapters (common in international trade)
HS_CHAPTERS = {
    1: "Live animals",
    2: "Meat and edible meat offal",
    3: "Fish and crustaceans, molluscs",
    4: "Dairy produce; birds eggs; natural honey",
    7: "Edible vegetables and certain roots and tubers",
    8: "Edible fruit and nuts; peel of citrus fruit",
    9: "Coffee, tea, mate and spices",
    10: "Cereals",
    15: "Animal or vegetable fats and oils",
    17: "Sugars and sugar confectionery",
    22: "Beverages, spirits and vinegar",
    24: "Tobacco and manufactured tobacco substitutes",
    25: "Salt; sulphur; earths and stone; plastering materials",
    27: "Mineral fuels, oils and products of their distillation",
    28: "Inorganic chemicals; compounds of precious metals",
    29: "Organic chemicals",
    30: "Pharmaceutical products",
    31: "Fertilisers",
    32: "Tanning or dyeing extracts; dyes, pigments, paints",
    33: "Essential oils and resinoids; perfumery, cosmetic",
    34: "Soap, organic surface-active agents, washing preparations",
    38: "Miscellaneous chemical products",
    39: "Plastics and articles thereof",
    40: "Rubber and articles thereof",
    42: "Articles of leather; saddlery and harness; travel goods",
    44: "Wood and articles of wood; wood charcoal",
    48: "Paper and paperboard; articles of paper pulp",
    49: "Printed books, newspapers, pictures",
    50: "Silk",
    51: "Wool, fine or coarse animal hair; horsehair yarn",
    52: "Cotton",
    53: "Other vegetable textile fibres; paper yarn",
    54: "Man-made filaments; strip and the like",
    55: "Man-made staple fibres",
    56: "Wadding, felt and nonwovens; special yarns; twine",
    57: "Carpets and other textile floor coverings",
    58: "Special woven fabrics; tufted textile fabrics; lace",
    59: "Impregnated, coated, covered or laminated textile fabrics",
    60: "Knitted or crocheted fabrics",
    61: "Articles of apparel and clothing accessories, knitted",
    62: "Articles of apparel and clothing accessories, not knitted",
    63: "Other made up textile articles; sets; worn clothing",
    64: "Footwear, gaiters and the like",
    65: "Headgear and parts thereof",
    68: "Articles of stone, plaster, cement, asbestos, mica",
    69: "Ceramic products",
    70: "Glass and glassware",
    71: "Natural or cultured pearls, precious or semi-precious stones",
    72: "Iron and steel",
    73: "Articles of iron or steel",
    74: "Copper and articles thereof",
    75: "Nickel and articles thereof",
    76: "Aluminium and articles thereof",
    78: "Lead and articles thereof",
    79: "Zinc and articles thereof",
    82: "Tools, implements, cutlery, spoons and forks, of base metal",
    83: "Miscellaneous articles of base metal",
    84: "Nuclear reactors, boilers, machinery and mechanical appliances",
    85: "Electrical machinery and equipment and parts thereof",
    86: "Railway or tramway locomotives, rolling-stock",
    87: "Vehicles other than railway or tramway rolling-stock",
    88: "Aircraft, spacecraft, and parts thereof",
    89: "Ships, boats and floating structures",
    90: "Optical, photographic, cinematographic, measuring instruments",
    91: "Clocks and watches and parts thereof",
    92: "Musical instruments; parts and accessories",
    93: "Arms and ammunition; parts and accessories thereof",
    94: "Furniture; bedding, mattresses; lamps and lighting fittings",
    95: "Toys, games and sports requisites; parts and accessories",
    96: "Miscellaneous manufactured articles",
    97: "Works of art, collectors pieces and antiques",
}

# HS Code structure: 6 digits = international, 8 = AHTN (ASEAN), 10 = national
HS_CODE_PATTERN = re.compile(r"^\d{6,10}$")


def normalize_hs_code(code):
    """Remove non-digits, return as string."""
    if code is None:
        return None
    return "".join(c for c in str(code) if c.isdigit())


def get_chapter(hs_code):
    """Extract 2-digit chapter number. Returns int or None."""
    s = normalize_hs_code(hs_code)
    if not s or len(s) < 2:
        return None
    try:
        return int(s[:2])
    except ValueError:
        return None


def get_section(hs_code):
    """Return (section_code, section_description) or (None, None)."""
    ch = get_chapter(hs_code)
    if ch is None or ch < 1 or ch > 97:
        return None, None
    for code, (start, end, desc) in HS_SECTIONS.items():
        if start <= ch <= end:
            return code, desc
    return None, None


def describe_chapter(hs_code):
    """Return chapter description or generic fallback."""
    ch = get_chapter(hs_code)
    if ch is None:
        return None
    return HS_CHAPTERS.get(ch, "Chapter " + str(ch) + " (see WCO HS)")


def validate_hs_structure(hs_code):
    """Check 6-10 digits. Returns (ok, normalized_code_or_error)."""
    s = normalize_hs_code(hs_code)
    if not s:
        return False, "hs_code_missing_or_empty"
    if not HS_CODE_PATTERN.match(s):
        return False, "hs_must_be_6_to_10_digits: " + s
    ch = int(s[:2])
    if ch < 1 or ch > 97:
        return False, "chapter_out_of_range (1-97): " + str(ch)
    return True, s


def lookup_hs_code(hs_code):
    """Return dict with chapter, section, description, or error."""
    ok, normalized = validate_hs_structure(hs_code)
    if not ok:
        return {"ok": False, "error": normalized, "input": hs_code}

    chapter = int(normalized[:2])
    section_code, section_desc = get_section(normalized)
    chapter_desc = describe_chapter(normalized)

    heading_desc = lookup_heading(normalized)
    return {
        "ok": True,
        "normalized": normalized,
        "heading_description": heading_desc,
        "length": len(normalized),
        "level": {
            6: "international (WCO HS)",
            8: "AHTN / regional",
            10: "national",
        }.get(len(normalized), "custom"),
        "chapter": chapter,
        "chapter_description": chapter_desc,
        "section": section_code,
        "section_description": section_desc,
    }


def classify_risk_band(hs_code):
    """
    Return a coarse risk band for compliance purposes.
    (Not a substitute for proper dual-use classification.)
    """
    ch = get_chapter(hs_code)
    if ch is None:
        return "unknown"
    # Chapter 93 = arms; high risk
    if ch == 93:
        return "restricted"
    # Dual-use prone: chemicals, machinery, electronics, aerospace
    if ch in (28, 29, 38, 84, 85, 88, 90):
        return "dual_use_review"
    # Food, pharma, agriculture - regulated
    if ch in (1, 2, 3, 4, 16, 17, 19, 22, 30):
        return "regulated"
    return "civilian"