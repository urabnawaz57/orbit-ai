# File: backend/services/sanctions_data_loader.py
# Purpose: Load sanctions entities from CSV/JSON with algorithm + download URL registry
# Version: 1.0.0
# Dependencies: logging, csv, json, typing, pathlib

import csv
import json
import logging
from pathlib import Path
from typing import Dict, List, Optional, Any

logger = logging.getLogger(__name__)

# Official public download URLs (no API keys, no signup)
DOWNLOAD_SOURCES = {
    "OFAC_SDN": {
        "url": "https://www.treasury.gov/ofac/downloads/sdn.csv",
        "format": "csv",
        "name_column": "SDN_Name",
        "country_column": "SDN_Country",
        "program_column": "Program",
    },
    "OFAC_ALT_NAMES": {
        "url": "https://www.treasury.gov/ofac/downloads/alt.csv",
        "format": "csv",
        "name_column": "Alt_Name",
    },
    "UN_CONSOLIDATED": {
        "url": "https://scsanctions.un.org/resources/xml/en/consolidated.xml",
        "format": "xml",
    },
    "EU_CONSOLIDATED": {
        "url": "https://webgate.ec.europa.eu/fsd/fsf/public/files/xmlFullSanctionsList_1_1/content",
        "format": "xml",
    },
    "US_CONSOLIDATED": {
        "url": "https://www.treasury.gov/ofac/downloads/consolidated/cons_prim.csv",
        "format": "csv",
        "name_column": "Name",
    },
    "BIS_DENIED": {
        "url": "https://www.bis.doc.gov/index.php/documents/consolidated-screening-list/2785-dpl-2024/file",
        "format": "csv",
    },
    "INTERPOL_RED": {
        "url": "https://ws-public.interpol.int/notices/v1/red",
        "format": "json",
    },
}

DATA_DIR = Path(r"E:\orbit\data\sanctions")

def ensure_data_dir() -> Path:
    try:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        return DATA_DIR
    except Exception as e:
        logger.error("ensure_data_dir failed: %s", e)
        return DATA_DIR

def load_csv_entities(path: Path, name_column: Optional[str] = None) -> List[Dict[str, Any]]:
    """Load CSV entities algorithmically — detect name column if not given."""
    try:
        if not path.exists():
            return []
        entities = []
        with path.open("r", encoding="utf-8", errors="ignore") as f:
            reader = csv.reader(f)
            header = next(reader, None)
            if not header:
                return []
            # Detect name column
            if not name_column:
                candidates = [h for h in header if any(k in h.lower() for k in ["name", "caption", "entity", "party", "individual"])]
                name_column = candidates[0] if candidates else header[1] if len(header) > 1 else header[0]
            try:
                name_idx = [h.lower() for h in header].index(name_column.lower())
            except ValueError:
                name_idx = 1
            country_idx = next((i for i, h in enumerate(header) if "country" in h.lower()), None)
            program_idx = next((i for i, h in enumerate(header) if "program" in h.lower()), None)
            for row in reader:
                if len(row) <= name_idx: continue
                name = row[name_idx].strip().strip('"')
                if not name or name.lower() in ("name", "sdn_name"): continue
                entry = {"name": name}
                if country_idx and len(row) > country_idx:
                    entry["country"] = row[country_idx].strip().strip('"')
                if program_idx and len(row) > program_idx:
                    entry["program"] = row[program_idx].strip().strip('"')
                entities.append(entry)
        logger.info("Loaded %d entities from %s", len(entities), path.name)
        return entities
    except Exception as e:
        logger.error("load_csv_entities failed: %s", e, exc_info=True)
        return []

def load_json_entities(path: Path) -> List[Dict[str, Any]]:
    try:
        if not path.exists(): return []
        with path.open(encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, list):
            return data
        if isinstance(data, dict):
            return data.get("entities") or data.get("results") or data.get("data") or []
        return []
    except Exception as e:
        logger.error("load_json_entities failed: %s", e, exc_info=True)
        return []

def load_all_local() -> Dict[str, List[Dict[str, Any]]]:
    """Load all local sanction files in E:\\orbit\\data\\sanctions\\. """
    try:
        ensure_data_dir()
        out: Dict[str, List[Dict[str, Any]]] = {}
        for source_name in DOWNLOAD_SOURCES.keys():
            for ext in (".csv", ".json"):
                p = DATA_DIR / f"{source_name}{ext}"
                if p.exists():
                    out[source_name] = load_csv_entities(p) if ext == ".csv" else load_json_entities(p)
                    break
        return out
    except Exception as e:
        logger.error("load_all_local failed: %s", e, exc_info=True)
        return {}

def download_instructions() -> List[Dict[str, str]]:
    return [
        {"name": k, "url": v["url"], "save_as": f"E:\\orbit\\data\\sanctions\\{k}.csv", "format": v["format"]}
        for k, v in DOWNLOAD_SOURCES.items()
    ]

def stats() -> Dict[str, Any]:
    loaded = load_all_local()
    return {
        "sources_available": len(DOWNLOAD_SOURCES),
        "sources_loaded": len(loaded),
        "total_entities": sum(len(v) for v in loaded.values()),
        "data_dir": str(DATA_DIR),
    }