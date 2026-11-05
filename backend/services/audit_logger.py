import json
import os
from datetime import datetime

LOG_FILE = os.path.join(os.path.dirname(__file__), "..", "..", "data", "audit_log.json")

def log_action(action_type, details):
    os.makedirs(os.path.dirname(LOG_FILE), exist_ok=True)
    logs = []
    if os.path.exists(LOG_FILE):
        try:
            with open(LOG_FILE, "r", encoding="utf-8") as f:
                logs = json.load(f)
        except: pass
        
    log_entry = {
        "timestamp": datetime.now().isoformat(),
        "action": action_type,
        "details": details
    }
    logs.append(log_entry)
    
    # Keep only last 5000 logs to prevent file getting too huge
    if len(logs) > 5000:
        logs = logs[-5000:]
        
    with open(LOG_FILE, "w", encoding="utf-8") as f:
        json.dump(logs, f, indent=2)

def get_recent_logs(limit=50):
    if not os.path.exists(LOG_FILE): return []
    with open(LOG_FILE, "r", encoding="utf-8") as f:
        return json.load(f)[-limit:]
