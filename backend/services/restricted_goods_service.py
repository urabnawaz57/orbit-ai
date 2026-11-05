# File: backend/services/restricted_goods_service.py
# Purpose: 22 international regimes - UN, CITES, CWC, IAEA, Wassenaar, ITAR, Basel, Montreal, Ottawa, Oslo, UN CAT, EU 2021/821, US EAR
# Version: 1.0.0
# Dependencies: logging, re, typing

import re
import logging
from typing import Dict, List, Optional, Any

logger = logging.getLogger(__name__)

REGIMES: Dict[str, Dict[str, Any]] = {
    "UN_CONVENTIONAL_ARMS": {"citation": "UN Register of Conventional Arms", "severity": "CRITICAL", "action": "BLOCK", "hs_prefixes": ["93"], "keywords_en": ["tank","armored vehicle","artillery","combat aircraft","attack helicopter","warship","missile"]},
    "WASSENAAR": {"citation": "Wassenaar Arrangement Munitions List", "severity": "CRITICAL", "action": "BLOCK", "hs_prefixes": ["93","88","89","8710"], "keywords_en": ["munitions","warhead","propellant","explosive","detonator","gun barrel"]},
    "ITAR_USML": {"citation": "US ITAR Munitions List (22 CFR 121)", "severity": "CRITICAL", "action": "BLOCK", "hs_prefixes": ["93","88","89"], "keywords_en": ["firearm","rifle","pistol","ammunition","missile","torpedo","bomb","grenade"]},
    "IAEA_NUCLEAR": {"citation": "IAEA INFCIRC/254 NSG", "severity": "CRITICAL", "action": "BLOCK", "hs_prefixes": ["2844","2845","8401","8543"], "keywords_en": ["enriched uranium","plutonium","nuclear reactor","radioactive isotope","centrifuge","heavy water"]},
    "CWC_CHEMICAL": {"citation": "Chemical Weapons Convention Schedules 1/2/3", "severity": "CRITICAL", "action": "BLOCK", "hs_prefixes": ["29","2920","2921","2931","2934"], "keywords_en": ["sarin","soman","tabun","vx agent","mustard gas","lewisite","phosgene","thiodiglycol"]},
    "BWC_BIOLOGICAL": {"citation": "Biological Weapons Convention", "severity": "CRITICAL", "action": "BLOCK", "hs_prefixes": ["30","3001","3002"], "keywords_en": ["anthrax","botulinum","plague","smallpox","tularemia","ebola","ricin"]},
    "AUSTRALIA_GROUP": {"citation": "Australia Group dual-use", "severity": "HIGH", "action": "REVIEW", "hs_prefixes": ["29","30","38","84"], "keywords_en": ["biosafety cabinet","fermenter","chemical precursor","pathogen","toxin"]},
    "INCB_YELLOW": {"citation": "INCB Yellow List - Narcotic Drugs", "severity": "CRITICAL", "action": "BLOCK", "hs_prefixes": ["1302","2939","3004"], "keywords_en": ["opium","morphine","heroin","codeine","cocaine","cannabis","methadone","fentanyl"]},
    "INCB_RED": {"citation": "INCB Red List - Precursors", "severity": "CRITICAL", "action": "BLOCK", "hs_prefixes": ["2914","2915","2922","2924","2932","2933"], "keywords_en": ["ephedrine","pseudoephedrine","piperonal","safrole","phenylacetic acid"]},
    "INCB_GREEN": {"citation": "INCB Green List - Psychotropic", "severity": "CRITICAL", "action": "BLOCK", "hs_prefixes": ["2933","2934","3004"], "keywords_en": ["amphetamine","methamphetamine","mdma","lsd","diazepam","ketamine"]},
    "EU_DRUG_PRECURSORS": {"citation": "EU Reg 273/2004", "severity": "HIGH", "action": "REVIEW", "hs_prefixes": ["2914","2915","2922","2924"], "keywords_en": ["acetic anhydride","potassium permanganate","sulphuric acid","toluene","acetone"]},
    "EU_EXPLOSIVE_PRECURSORS": {"citation": "EU Reg 2019/1148", "severity": "HIGH", "action": "REVIEW", "hs_prefixes": ["2829","2834","2841","2842"], "keywords_en": ["hydrogen peroxide concentrated","nitric acid","ammonium nitrate","potassium chlorate"]},
    "CITES": {"citation": "CITES Appendices I/II/III", "severity": "CRITICAL", "action": "BLOCK", "hs_prefixes": ["01","02","03","05","06","41","42","43"], "keywords_en": ["ivory","rhino horn","tiger","pangolin","turtle shell","coral","orchid","rosewood","crocodile","whale","shark fin"]},
    "UNESCO_CULTURAL": {"citation": "UNESCO 1970 + UNIDROIT 1995", "severity": "HIGH", "action": "REVIEW", "hs_prefixes": ["97"], "keywords_en": ["antique","archaeological","manuscript","artifact","ancient coin"]},
    "BASEL_HAZARDOUS": {"citation": "Basel Convention", "severity": "HIGH", "action": "REVIEW", "hs_prefixes": ["3825","2618","2619","2620","2621"], "keywords_en": ["hazardous waste","asbestos","clinical waste","e-waste","electronic scrap","pcb","mercury waste"]},
    "MONTREAL_OZONE": {"citation": "Montreal Protocol Annex A-F", "severity": "HIGH", "action": "BLOCK", "hs_prefixes": ["2903","3824","3827"], "keywords_en": ["cfc-11","cfc-12","halon","carbon tetrachloride","methyl bromide","hcfc","ozone depleting"]},
    "OTTAWA_MINES": {"citation": "Ottawa Treaty", "severity": "CRITICAL", "action": "BLOCK", "hs_prefixes": ["9306"], "keywords_en": ["antipersonnel mine","landmine","anti-personnel mine"]},
    "OSLO_CLUSTER": {"citation": "Oslo Convention", "severity": "CRITICAL", "action": "BLOCK", "hs_prefixes": ["9306","9301"], "keywords_en": ["cluster munition","cluster bomb","submunition"]},
    "UN_FIREARMS": {"citation": "UN Firearms Protocol", "severity": "CRITICAL", "action": "BLOCK", "hs_prefixes": ["93"], "keywords_en": ["firearm","pistol","revolver","rifle","shotgun","carbine","machine gun","cartridge"]},
    "UN_CAT_TORTURE": {"citation": "UN CAT", "severity": "CRITICAL", "action": "BLOCK", "hs_prefixes": ["9304","8208","8205","8204"], "keywords_en": ["shackle","leg iron","thumb screw","torture chair","spiked baton","electroshock weapon"]},
    "EU_DUAL_USE_2021_821": {"citation": "EU Reg 2021/821 Annex I", "severity": "HIGH", "action": "REVIEW", "hs_prefixes": ["84","85","90","8802","9013","9027"], "keywords_en": ["dual-use","encryption","inertial navigation","vacuum pump","frequency converter","laser","infrared detector"]},
    "US_EAR_CCL": {"citation": "US BIS EAR Commerce Control List", "severity": "HIGH", "action": "REVIEW", "hs_prefixes": ["84","85","90","88","89"], "keywords_en": ["eccn","export controlled","nuclear equipment","avionics","radiation hardened","composite material"]},
}

_HS_RE = re.compile(r"^\d{2,10}$")

def _validate_hs(hs_code):
    if not hs_code or not isinstance(hs_code, str): return None
    c = hs_code.replace(".", "").replace(" ", "").strip()
    return c if _HS_RE.match(c) else None

def _validate_desc(desc):
    if not desc or not isinstance(desc, str): return ""
    return desc.lower().strip()[:2000]

def screen_goods(hs_code=None, description=None, quantity=None, destination_country=None):
    try:
        hs = _validate_hs(hs_code)
        desc = _validate_desc(description)
        matches = []
        for rname, r in REGIMES.items():
            m = {"regime": rname, "citation": r["citation"], "severity": r["severity"], "hs_match": False, "keyword_match": False, "matched_keywords": []}
            if hs:
                for p in r["hs_prefixes"]:
                    if hs.startswith(p): m["hs_match"] = True; break
            if desc:
                for kw in r["keywords_en"]:
                    if kw in desc: m["keyword_match"] = True; m["matched_keywords"].append(kw)
            if m["hs_match"] or m["keyword_match"]: matches.append(m)
        action = "CLEAR"
        if any(x["severity"] == "CRITICAL" for x in matches): action = "BLOCK"
        elif matches: action = "REVIEW"
        return {"action": action, "matches": matches, "hs_code": hs, "checked_regimes": len(REGIMES)}
    except Exception as e:
        logger.error("restricted_goods screen failed: %s", e, exc_info=True)
        return {"action": "REVIEW", "matches": [], "error": str(e), "checked_regimes": 0}

def list_regimes():
    return [{"name": k, "citation": v["citation"], "severity": v["severity"]} for k, v in REGIMES.items()]