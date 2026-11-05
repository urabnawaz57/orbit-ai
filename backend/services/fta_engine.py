
import json
import os

def check_fta_eligibility(origin_country, destination_country, product_desc, hs_code):
    if not origin_country or not destination_country: return None
    config_path = os.path.join(os.path.dirname(__file__), "fta_db.json")
    try:
        with open(config_path, "r", encoding="utf-8") as f:
            fta_db = json.load(f)
    except:
        return None
    
    orig = str(origin_country).upper().strip()
    dest = str(destination_country).upper().strip()
    
    if dest in fta_db and orig in fta_db[dest]:
        return {"type": "INFO", "field": "FTA Exemption", "message": f"Reason: FTA between {orig} and {dest} is active ({fta_db[dest][orig]}). Action: Estimated Duty is $0, provide Certificate of Origin."}
    return None
