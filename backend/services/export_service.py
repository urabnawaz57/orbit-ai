# File: backend/services/export_service.py
# Purpose: Export extracted data to Excel/CSV
# Version: 1.0.0
import pandas as pd
import os
from io import BytesIO

def generate_excel(result):
    try:
        extracted = result.get("extracted", {})
        rows = []
        
        for doc_type, fields in extracted.items():
            if not fields or "_error" in fields: continue
            row = {"Document": doc_type.upper()}
            for k, v in fields.items():
                if k.startswith("_") or k == "doc_type": continue
                row[k] = v.get("value") if isinstance(v, dict) else v
            rows.append(row)
            
        if not rows:
            return False, "No data to export", None
            
        df = pd.DataFrame(rows)
        output = BytesIO()
        
        # Write to Excel
        with pd.ExcelWriter(output, engine='openpyxl') as writer:
            df.to_excel(writer, index=False, sheet_name='Extracted Data')
            
        output.seek(0)
        return True, "Success", output
    except Exception as e:
        return False, str(e), None
