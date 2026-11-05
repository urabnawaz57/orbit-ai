
import json
import os
from datetime import datetime

def calculate_risk_and_duty(hs_code, invoice_value, destination_country, bl_date_str=None):
    config_path = os.path.join(os.path.dirname(__file__), "config_duty.json")
    try:
        with open(config_path, "r", encoding="utf-8") as f:
            config = json.load(f)
    except:
        config = {"default_duty_rates": {}, "shipping_lines": {}}
    
    rate = config.get("default_duty_rates", {}).get(destination_country, 0.05)
    
    try:
        val = float(str(invoice_value).replace(",", "").replace("$", "").strip())
        duty = round(val * rate, 2)
        demurrage = 0
        rate_config = config.get("shipping_lines", {}).get("Default", {"free_days": 7, "daily_rate": 100})
        
        if bl_date_str:
            dt_bl = None
            for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%m/%d/%Y"):
                try: 
                    dt_bl = datetime.strptime(bl_date_str, fmt)
                    break
                except: pass
            if dt_bl:
                days_passed = (datetime.now() - dt_bl).days
                billable_days = max(0, days_passed - rate_config["free_days"])
                demurrage = billable_days * rate_config["daily_rate"]

        return {"estimated_duty": duty, "demurrage_risk": demurrage}
    except:
        return {"estimated_duty": 0, "demurrage_risk": 0}
