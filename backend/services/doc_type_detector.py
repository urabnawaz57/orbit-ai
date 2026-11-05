# File: backend/services/doc_type_detector.py
# Purpose: Strict document detection with negative keywords
# Version: 3.0.0

import re
import logging
from typing import Dict, Any, List, Tuple

logger = logging.getLogger(__name__)

SIGNATURES = {
    "invoice": ["commercial invoice", "tax invoice", "proforma invoice", "فاتورة", "发票"],
    "packing_list": ["packing list", "装箱单", "قائمة التعبئة"],
    "bill_of_lading": ["bill of lading", "提单", "بوليصة"],
    "escrow_agreement": ["escrow agreement", "arbitration", "orbit trust core"],
    "certificate_of_origin": ["certificate of origin", "原产地证书"],
}

NEGATIVE_MATCHES = {
    "escrow_agreement": ["escrow", "arbitration", "platform fee", "safe pay"],
}

def detect(filename: str = "", text: str = "") -> Dict[str, Any]:
    t = text.lower()[:5000]
    
    # 1. Check for Negative/Escrow first
    for escrow_kw in NEGATIVE_MATCHES["escrow_agreement"]:
        if escrow_kw in t:
            return {"type": "escrow_agreement", "confidence": 0.95, "method": "negative_match"}
            
    # 2. Check standard signatures
    scores = {}
    for dtype, sigs in SIGNATURES.items():
        hits = sum(1 for s in sigs if s in t)
        if hits > 0: scores[dtype] = hits
        
    if scores:
        best = max(scores, key=scores.get)
        return {"type": best, "confidence": min(0.95, 0.6 + scores[best]*0.1), "method": "text_signature"}
        
    # 3. Fallback to filename
    fname = filename.lower()
    if "invoice" in fname: return {"type": "invoice", "confidence": 0.6, "method": "filename"}
    if "pack" in fname: return {"type": "packing_list", "confidence": 0.6, "method": "filename"}
    
    return {"type": "unknown", "confidence": 0.0, "method": "none"}
