import os
import json
import logging
import threading

logger = logging.getLogger(__name__)
DATA_DIR = os.path.join(os.getcwd(), "data")

class InternationalDataLoader:
    def __init__(self):
        self.sanctions_data = []
        self.hs_codes = {}
        self.dual_use = []
        self.lock = threading.Lock()
        self.file_timestamps = {}

    def _load_file(self, filename, data_key):
        filepath = os.path.join(DATA_DIR, filename)
        if not os.path.exists(filepath):
            return None
        
        # Check if file was updated by background task
        mtime = os.path.getmtime(filepath)
        if filename in self.file_timestamps and self.file_timestamps[filename] == mtime:
            return None # File hasn't changed
            
        try:
            with open(filepath, 'r', encoding='utf-8') as f:
                data = json.load(f)
                self.file_timestamps[filename] = mtime
                return data
        except Exception as e:
            logger.error(f"Error reading {filename}: {e}")
            return None

    def load_sanctions(self):
        with self.lock:
            # OpenSanctions is newline-delimited JSON, not a single JSON array
            filepath = os.path.join(DATA_DIR, "sanctions_master.json")
            if os.path.exists(filepath):
                mtime = os.path.getmtime(filepath)
                if self.file_timestamps.get("sanctions") != mtime:
                    new_data = []
                    with open(filepath, 'r', encoding='utf-8') as f:
                        for line in f:
                            if line.strip():
                                try: new_data.append(json.loads(line))
                                except: pass
                    self.sanctions_data = new_data
                    self.file_timestamps["sanctions"] = mtime
                    logger.info(f"Reloaded {len(self.sanctions_data)} sanction entities.")
            return self.sanctions_data

    def load_hs_codes(self):
        with self.lock:
            new_data = self._load_file("hs_codes_master.json", "hs_codes")
            if new_data is not None:
                self.hs_codes = new_data
                logger.info("Reloaded HS Codes.")
            return self.hs_codes

    def warmup(self):
        """Called on FastAPI startup to pre-load data."""
        logger.info("Warming up International Data Loader...")
        self.load_sanctions()
        self.load_hs_codes()

# Global instance
data_loader = InternationalDataLoader()
