import os
import json
import csv
import logging
import threading
from pathlib import Path

import os
import time
from filelock import FileLock, Timeout

def _lock_for(lock_path: str, timeout: int = 60):
    """Enterprise File Lock to prevent concurrent write corruption."""
    os.makedirs(os.path.dirname(lock_path), exist_ok=True)
    try:
        lock = FileLock(lock_path, timeout=timeout)
        lock.acquire()
        return lock
    except Timeout:
        raise TimeoutError(f"Could not acquire lock for {lock_path} within {timeout} seconds.")


logger = logging.getLogger(__name__)

# ============================================================
# 1. PATHS & CACHE SETUP
# ============================================================
# Resolves to backend/data/ dynamically (Linux/Windows compatible)
BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = os.environ.get("ORBIT_DATA_DIR", BASE_DIR / "data")

# Thread-safe Memory Cache
_CACHE = {
    "sanctions": None,
    "vessels": None,
    "pep": None,
    "hs_codes": None,
    "fatf": None,
    "currency": None
}
_CACHE_LOCK = threading.Lock()

def clear_cache():
    """Force reload of all data on next call."""
    with _CACHE_LOCK:
        for key in _CACHE.keys():
            _CACHE[key] = None
    logger.info("[DataLoader] Memory cache cleared.")

def _read_json(filename: str) -> list:
    path = Path(DATA_DIR) / filename
    if not path.exists():
        logger.warning(f"[DataLoader] File missing: {path}")
        return []
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception as e:
        logger.error(f"[DataLoader] Failed to read {filename}: {e}")
        return []

def _read_csv(filename: str) -> list:
    path = Path(DATA_DIR) / filename
    if not path.exists():
        logger.warning(f"[DataLoader] File missing: {path}")
        return []
    try:
        with open(path, "r", encoding="utf-8", errors="ignore") as f:
            reader = csv.reader(f)
            return list(reader)
    except Exception as e:
        logger.error(f"[DataLoader] Failed to read {filename}: {e}")
        return []

# ============================================================
# 2. DATA LOADERS (Lazy Loading with Cache)
# ============================================================
def load_sanctions() -> list:
    """Combines OFAC, UN, and EU sanctions into one flat list of names."""
    global _CACHE
    if _CACHE["sanctions"] is not None:
        return _CACHE["sanctions"]
    
    with _CACHE_LOCK:
        if _CACHE["sanctions"] is not None:
            return _CACHE["sanctions"]
            
        all_sanctions = []
        # Load JSON-based sanctions (UN/EU)
        for file in ["ofac.json", "un.json", "eu.json", "sanctions.json"]:
            data = _read_json(file)
            if isinstance(data, list):
                all_sanctions.extend(data)
            elif isinstance(data, dict) and "names" in data:
                all_sanctions.extend(data["names"])
                
        # Load CSV-based sanctions (OFAC SDN list usually .csv)
        for file in ["ofac.csv", "sdn.csv"]:
            rows = _read_csv(file)
            for row in rows:
                if len(row) > 1:
                    # Usually the name is in the second or third column
                    name = (row[1] + " " + row[2]).strip() if len(row) > 2 else row[1].strip()
                    if name: all_sanctions.append(name)

        # Deduplicate and clean
        _CACHE["sanctions"] = list(set(str(x).strip() for x in all_sanctions if x))
        logger.info(f"[DataLoader] Loaded {len(_CACHE['sanctions'])} sanctions entities.")
        return _CACHE["sanctions"]

def load_vessels() -> list:
    """Loads sanctioned vessels (ships/aircraft)."""
    global _CACHE
    if _CACHE["vessels"] is not None:
        return _CACHE["vessels"]
    with _CACHE_LOCK:
        data = _read_json("vessels.json")
        _CACHE["vessels"] = [str(v).strip() for v in data if v]
        logger.info(f"[DataLoader] Loaded {len(_CACHE['vessels'])} sanctioned vessels.")
        return _CACHE["vessels"]

def load_pep() -> list:
    """Loads Politically Exposed Persons."""
    global _CACHE
    if _CACHE["pep"] is not None:
        return _CACHE["pep"]
    with _CACHE_LOCK:
        data = _read_json("pep.json")
        _CACHE["pep"] = [str(p).strip() for p in data if p]
        logger.info(f"[DataLoader] Loaded {len(_CACHE['pep'])} PEP records.")
        return _CACHE["pep"]

def load_hs_codes() -> dict:
    """Loads valid Harmonized System Codes."""
    global _CACHE
    if _CACHE["hs_codes"] is not None:
        return _CACHE["hs_codes"]
    with _CACHE_LOCK:
        data = _read_csv("hs_codes.csv")
        hs_dict = {}
        for row in data:
            if len(row) >= 2 and row[0].strip().isdigit():
                hs_dict[row[0].strip()] = row[1].strip() if len(row) > 1 else ""
        _CACHE["hs_codes"] = hs_dict
        logger.info(f"[DataLoader] Loaded {len(_CACHE['hs_codes'])} HS codes.")
        return _CACHE["hs_codes"]

def load_fatf_blacklist() -> list:
    """Loads FATF high-risk jurisdictions."""
    global _CACHE
    if _CACHE["fatf"] is not None:
        return _CACHE["fatf"]
    with _CACHE_LOCK:
        data = _read_json("fatf.json")
        if isinstance(data, dict):
            # If JSON is {"IR": "Iran", "KP": "North Korea"}
            _CACHE["fatf"] = list(data.keys())
        elif isinstance(data, list):
            _CACHE["fatf"] = data
        else:
            _CACHE["fatf"] = ["IR", "KP", "MM", "SY"] # Safety Fallback
            
        logger.info(f"[DataLoader] Loaded FATF Blacklist: {_CACHE['fatf']}")
        return _CACHE["fatf"]

def load_currency_rates() -> dict:
    """Loads exchange rates."""
    global _CACHE
    if _CACHE["currency"] is not None:
        return _CACHE["currency"]
    with _CACHE_LOCK:
        data = _read_json("currency_rates.json")
        _CACHE["currency"] = data if isinstance(data, dict) else {}
        logger.info(f"[DataLoader] Loaded currency rates.")
        return _CACHE["currency"]

# ============================================================
# 3. STARTUP VALIDATION (Called by data guardian or main.py)
# ============================================================
def warmup():
    """Pre-loads all heavy data into RAM for instant lookups."""
    logger.info("[DataLoader] Starting memory warmup...")
    load_sanctions()
    load_vessels()
    load_pep()
    load_hs_codes()
    load_fatf_blacklist()
    load_currency_rates()
    logger.info("[DataLoader] Warmup complete. System is LIVE and ready.")

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    warmup()
