# File: backend/services/sanctions_fuzzy_matcher.py
# Purpose: Multi-algorithm sanctions name matcher - Jaro-Winkler, Levenshtein, Soundex, token-set
# Version: 1.0.0
# Dependencies: logging, unicodedata, re, typing

import re
import unicodedata
import logging
from typing import Dict, List, Optional, Any, Tuple

logger = logging.getLogger(__name__)

ARABIC_TRANSLIT = {"a":"ا","b":"ب","t":"ت","th":"ث","j":"ج","h":"ح","kh":"خ","d":"د","dh":"ذ","r":"ر","z":"ز","s":"س","sh":"ش","s2":"ص","d2":"ض","t2":"ط","z2":"ظ","a2":"ع","gh":"غ","f":"ف","q":"ق","k":"ك","l":"ل","m":"م","n":"ن","h2":"ه","w":"و","y":"ي"}

def _strip_accents(text: str) -> str:
    nfkd = unicodedata.normalize("NFKD", text)
    return "".join(c for c in nfkd if not unicodedata.combining(c))

def _normalize(name: str) -> str:
    if not name or not isinstance(name, str):
        return ""
    n = _strip_accents(name.lower())
    n = re.sub(r"[^\w\s]", " ", n)
    n = re.sub(r"\s+", " ", n).strip()
    return n

def _tokens(name: str) -> List[str]:
    return sorted(set(_normalize(name).split()))

def _soundex(token: str) -> str:
    if not token:
        return ""
    token = token.upper()
    codes = {"B":"1","F":"1","P":"1","V":"1","C":"2","G":"2","J":"2","K":"2","Q":"2","S":"2","X":"2","Z":"2","D":"3","T":"3","L":"4","M":"5","N":"5","R":"6"}
    first = token[0]
    rest = ""
    prev = codes.get(first, "")
    for ch in token[1:]:
        code = codes.get(ch, "")
        if code and code != prev:
            rest += code
        if ch not in "HW":
            prev = code
    return (first + rest + "000")[:4]

def _levenshtein(a: str, b: str) -> int:
    if not a: return len(b)
    if not b: return len(a)
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(cur[j-1] + 1, prev[j] + 1, prev[j-1] + (ca != cb)))
        prev = cur
    return prev[-1]

def _jaro_winkler(s1: str, s2: str) -> float:
    if not s1 or not s2:
        return 0.0
    if s1 == s2:
        return 1.0
    len1, len2 = len(s1), len(s2)
    match_dist = max(len1, len2) // 2 - 1
    match_dist = max(0, match_dist)
    s1_matches = [False] * len1
    s2_matches = [False] * len2
    matches = 0
    for i in range(len1):
        start = max(0, i - match_dist)
        end = min(i + match_dist + 1, len2)
        for j in range(start, end):
            if s2_matches[j]: continue
            if s1[i] != s2[j]: continue
            s1_matches[i] = True
            s2_matches[j] = True
            matches += 1
            break
    if matches == 0:
        return 0.0
    t = 0
    k = 0
    for i in range(len1):
        if not s1_matches[i]: continue
        while not s2_matches[k]: k += 1
        if s1[i] != s2[k]: t += 1
        k += 1
    t //= 2
    jaro = (matches / len1 + matches / len2 + (matches - t) / matches) / 3
    prefix = 0
    for i in range(min(4, len1, len2)):
        if s1[i] == s2[i]: prefix += 1
        else: break
    return jaro + prefix * 0.1 * (1 - jaro)

def similarity(a: str, b: str) -> Dict[str, float]:
    try:
        na, nb = _normalize(a), _normalize(b)
        if not na or not nb:
            return {"jaro_winkler": 0.0, "levenshtein_ratio": 0.0, "token_set": 0.0, "soundex_match": 0.0, "combined": 0.0}
        jw = _jaro_winkler(na, nb)
        lev = _levenshtein(na, nb)
        lev_ratio = 1.0 - (lev / max(len(na), len(nb)))
        ta, tb = set(_tokens(a)), set(_tokens(b))
        token_set = len(ta & tb) / len(ta | tb) if (ta | tb) else 0.0
        sa = _soundex(ta.pop()) if ta else ""
        sb = _soundex(tb.pop()) if tb else ""
        sex = 1.0 if sa and sa == sb else 0.0
        combined = (jw * 0.4) + (lev_ratio * 0.3) + (token_set * 0.2) + (sex * 0.1)
        return {
            "jaro_winkler": round(jw, 4),
            "levenshtein_ratio": round(lev_ratio, 4),
            "token_set": round(token_set, 4),
            "soundex_match": sex,
            "combined": round(combined, 4),
        }
    except Exception as e:
        logger.error("similarity failed: %s", e, exc_info=True)
        return {"jaro_winkler": 0.0, "levenshtein_ratio": 0.0, "token_set": 0.0, "soundex_match": 0.0, "combined": 0.0}

def find_matches(query: str, candidates: List[Dict[str, Any]], threshold: float = 0.85, name_key: str = "name") -> List[Dict[str, Any]]:
    try:
        if not query or not candidates:
            return []
        results = []
        for c in candidates:
            cand_name = c.get(name_key, "")
            if not cand_name: continue
            sim = similarity(query, cand_name)
            if sim["combined"] >= threshold:
                results.append({"candidate": c, "score": sim["combined"], "breakdown": sim})
        results.sort(key=lambda x: x["score"], reverse=True)
        return results
    except Exception as e:
        logger.error("find_matches failed: %s", e, exc_info=True)
        return []

def batch_screen(queries: List[str], candidates: List[Dict[str, Any]], threshold: float = 0.85) -> Dict[str, List[Dict[str, Any]]]:
    try:
        return {q: find_matches(q, candidates, threshold) for q in queries if q}
    except Exception as e:
        logger.error("batch_screen failed: %s", e, exc_info=True)
        return {}

def explain_algorithm() -> Dict[str, str]:
    return {
        "jaro_winkler": "Transposition-tolerant, prefix bonus - good for minor typos",
        "levenshtein_ratio": "Edit distance - good for missing/extra chars",
        "token_set": "Word set overlap - good for reordered names",
        "soundex_match": "Phonetic - good for transliteration variants (Muhammad/Mohammed)",
        "combined": "Weighted: 40% JW + 30% Lev + 20% Token + 10% Soundex",
    }