# فائل: backend/services/ingestion_pipeline.py
# مرکزی آرکسٹریٹر — دونوں فارمیٹس (flat اور documents) لوٹاتا ہے

import logging
from typing import List, Dict, Any
import fitz

from .document_parser_v2 import extract_text_any
from .document_classifier import (
    classify_text, DOC_INVOICE, DOC_PACKING, DOC_TRANSPORT, DOC_LC, DOC_UNKNOWN
)
from .field_extractor_v2 import extract_fields
from . import extraction_pipeline as xpipe

logger = logging.getLogger(__name__)

def _digital_pages(path: str) -> List[str]:
    try:
        doc = fitz.open(path)
        pages = [p.get_text("text") or "" for p in doc]
        doc.close()
        return pages
    except Exception:
        return []

def _review_flag(fields: Dict[str, Any]) -> List[str]:
    if fields.get("_review_fields"):
        return fields["_review_fields"].get("value", [])
    return []

def _merge_docs(target: Dict[str, Any], src: Dict[str, Any]) -> None:
    for k, v in src.items():
        if k not in target or (isinstance(target[k], dict) and target[k].get("value") == "MISSING"):
            target[k] = v

def process_batch(file_paths: List[str]) -> Dict[str, Any]:
    documents: Dict[str, Any] = {}
    lc_present = False
    transport_modes = []

    for path in file_paths:
        pages = _digital_pages(path)
        if pages and any(p.strip() for p in pages):
            for idx, txt in enumerate(pages):
                if not txt.strip(): continue
                dtype, tmode = classify_text(txt)
                if dtype == DOC_UNKNOWN: continue
                fields = xpipe.extract_document_text(txt)
                fields["_document_type"] = {"value": dtype, "source": "classifier", "confidence": 0.95}
                if tmode:
                    fields["_transport_mode"] = {"value": tmode, "source": "classifier", "confidence": 0.95}
                if dtype == DOC_INVOICE:
                    _merge_docs(documents.setdefault("invoice", {}), fields)
                elif dtype == DOC_PACKING:
                    _merge_docs(documents.setdefault("packing_list", {}), fields)
                elif dtype == DOC_TRANSPORT:
                    _merge_docs(documents.setdefault("transport_doc", {}), fields)
                    documents["bill_of_lading"] = documents["transport_doc"]
                    if tmode: transport_modes.append(tmode)
                elif dtype == DOC_LC:
                    documents["letter_of_credit"] = fields
                    lc_present = True
        else:
            res = extract_text_any(path)
            if res.get("vision_fields"):
                fields = res["vision_fields"]
                dtype = fields.get("_document_type", {}).get("value", DOC_UNKNOWN)
                tmode = fields.get("_transport_mode", {}).get("value")
            else:
                txt = res.get("text", "")
                dtype, tmode = classify_text(txt)
                fields = xpipe.extract_document_text(txt) if txt and len(txt.strip()) > 150 else xpipe.extract_document(path=path)
            if fields and dtype == DOC_UNKNOWN:
                dtype = fields.get("_document_type", {}).get("value", DOC_UNKNOWN)
                tmode = fields.get("_transport_mode", {}).get("value") or tmode
            if not fields or dtype == DOC_UNKNOWN:
                continue
            fields["_document_type"] = {"value": dtype, "source": "vision/classifier", "confidence": 0.95}
            if dtype == DOC_INVOICE:
                _merge_docs(documents.setdefault("invoice", {}), fields)
            elif dtype == DOC_PACKING:
                _merge_docs(documents.setdefault("packing_list", {}), fields)
            elif dtype == DOC_TRANSPORT:
                _merge_docs(documents.setdefault("transport_doc", {}), fields)
                documents["bill_of_lading"] = documents["transport_doc"]
                if tmode: transport_modes.append(tmode)
            elif dtype == DOC_LC:
                documents["letter_of_credit"] = fields
                lc_present = True

    transport_mode = "AIR" if "AIR" in transport_modes else "SEA"
    review_fields = []
    for doc_name, fields in documents.items():
        if not isinstance(fields, dict): continue
        for k in _review_flag(fields):
            review_fields.append(f"{doc_name}.{k}")

    # دونوں شکلیں: flat + documents wrapper
    flat_result = dict(documents)
    flat_result["routing"] = {"lc_mode": lc_present, "transport_mode": transport_mode}
    flat_result["documents"] = documents
    flat_result["review_required"] = bool(review_fields)
    flat_result["review_fields"] = review_fields
    return flat_result