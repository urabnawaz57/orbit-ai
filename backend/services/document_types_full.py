# File: backend/services/document_types_full.py
# Purpose: 30+ international trade document types - multi-language recognition + required fields
# Version: 1.0.0
# Dependencies: logging, re, typing

import re
import logging
from typing import Dict, List, Optional, Any

logger = logging.getLogger(__name__)

# Each document type: multilingual names + required fields + international standard
DOCUMENT_TYPES: Dict[str, Dict[str, Any]] = {
    "COMMERCIAL_INVOICE": {
        "names": ["commercial invoice", "facture commerciale", "handelsrechnung", "factura comercial", "فاتورة تجارية", "商业发票", "वाणिज्यिक चालान", "تجارتی رسید"],
        "standard": "UCP 600 Article 18",
        "required_fields": ["seller_name","buyer_name","invoice_number","invoice_date","goods_description","quantity","unit_price","total_amount","currency"],
        "optional_fields": ["incoterms","hs_code","po_number","payment_terms"],
        "hs_prefixes": ["49"],
    },
    "PROFORMA_INVOICE": {
        "names": ["proforma invoice", "pro forma invoice", "facture proforma", "proforma rechnung", "factura proforma", "فاتورة أولية", "形式发票"],
        "standard": "ICC Guide on Trade Finance",
        "required_fields": ["seller_name","buyer_name","invoice_number","invoice_date","goods_description","total_amount","currency","validity"],
    },
    "PACKING_LIST": {
        "names": ["packing list", "liste de colisage", "packliste", "lista de empaque", "قائمة التعبئة", "装箱单", "पैकिंग सूची"],
        "standard": "UCP 600 Article 14 + ISBP 745 M",
        "required_fields": ["seller_name","buyer_name","invoice_number","number_of_packages","gross_weight","net_weight","description"],
        "optional_fields": ["dimensions","marks_and_numbers"],
    },
    "BILL_OF_LADING": {
        "names": ["bill of lading", "b/l", "connaissement", "seefrachtbrief", "conocimiento de embarque", "بوليصة شحن", "提单"],
        "standard": "UCP 600 Article 20 + ISBP 745 G",
        "required_fields": ["shipper","consignee","notify_party","vessel_name","voyage_number","port_of_loading","port_of_discharge","on_board_date","bl_number","number_of_originals"],
    },
    "SEA_WAYBILL": {
        "names": ["sea waybill", "non-negotiable waybill", "connaissement maritime", "seefrachtbrief nicht verhandelbar", "carta de porte marítima"],
        "standard": "UCP 600 Article 21",
        "required_fields": ["shipper","consignee","vessel_name","port_of_loading","port_of_discharge","waybill_number"],
    },
    "AIR_WAYBILL": {
        "names": ["air waybill", "awb", "hawb", "lettre de transport aérien", "luftfrachtbrief", "carta de porte aéreo", "بوليصة جوية", "空运单"],
        "standard": "UCP 600 Article 23 + IATA Resolution 600a",
        "required_fields": ["shipper","consignee","awb_number","airport_of_departure","airport_of_destination","flight_number","flight_date","number_of_originals"],
    },
    "CMR": {
        "names": ["cmr", "road consignment note", "lettre de voiture", "frachtbrief", "carta de porte por carretera"],
        "standard": "UCP 600 Article 24 + CMR Convention 1956",
        "required_fields": ["sender","carrier","consignee","place_of_taking","place_of_delivery","cmr_number"],
    },
    "RAIL_WAYBILL": {
        "names": ["rail waybill", "cim", "lettre de voiture ferroviaire", "eisenbahnfrachtbrief"],
        "standard": "UCP 600 Article 24 + CIM Convention",
        "required_fields": ["sender","carrier","consignee","station_of_departure","station_of_destination"],
    },
    "CERTIFICATE_OF_ORIGIN": {
        "names": ["certificate of origin", "coo", "certificat d'origine", "ursprungszeugnis", "certificado de origen", "شهادة المنشأ", "原产地证书"],
        "standard": "ICC/World Customs Organization + ISBP 745 L",
        "required_fields": ["exporter","consignee","origin_country","issuing_authority","goods_description","certificate_number"],
    },
    "INSURANCE_CERTIFICATE": {
        "names": ["insurance certificate", "insurance policy", "certificat d'assurance", "versicherungszertifikat", "certificado de seguro", "شهادة تأمين"],
        "standard": "UCP 600 Article 28 + ISBP 745 J",
        "required_fields": ["insured_name","insurer_name","policy_number","coverage_amount","currency","risks_covered","claims_payable_at"],
    },
    "INSPECTION_CERTIFICATE": {
        "names": ["inspection certificate", "certificat d'inspection", "inspektionszertifikat", "certificado de inspección", "شهادة فحص"],
        "standard": "UCP 600 Article 14",
        "required_fields": ["inspector_name","inspection_date","goods_description","inspection_result","certificate_number"],
    },
    "PHYTOSANITARY": {
        "names": ["phytosanitary certificate", "certificat phytosanitaire", "pflanzengesundheitszeugnis", "certificado fitosanitario", "شهادة صحة نباتية"],
        "standard": "IPPC - International Plant Protection Convention",
        "required_fields": ["exporter","consignee","origin_country","destination_country","botanical_name","quantity","issuing_authority"],
    },
    "FUMIGATION_CERTIFICATE": {
        "names": ["fumigation certificate", "certificat de fumigation", "begasungszertifikat"],
        "standard": "ISPM 15",
        "required_fields": ["exporter","consignee","fumigant_used","treatment_date","dosage","temperature","issuing_authority"],
    },
    "HEALTH_CERTIFICATE": {
        "names": ["health certificate", "certificat sanitaire", "gesundheitszeugnis", "certificado sanitario", "شهادة صحية"],
        "standard": "WHO International Health Regulations",
        "required_fields": ["exporter","consignee","product_description","health_status","issuing_authority"],
    },
    "HALAL_CERTIFICATE": {
        "names": ["halal certificate", "certificat halal", "halal zertifikat", "شهادة حلال"],
        "standard": "OIC/SMIIC Standards",
        "required_fields": ["producer_name","product_list","issuing_authority","certificate_number","validity"],
    },
    "VETERINARY_CERTIFICATE": {
        "names": ["veterinary certificate", "certificat vétérinaire", "veterinärzertifikat", "شهادة بيطرية"],
        "standard": "WOAH - World Organisation for Animal Health",
        "required_fields": ["exporter","consignee","animal_origin","health_status","issuing_authority"],
    },
    "EUR1": {
        "names": ["eur1", "eur.1", "movement certificate", "certificat de circulation"],
        "standard": "EU Preferential Origin",
        "required_fields": ["exporter","consignee","origin_country","destination_country","goods_description","certificate_number"],
    },
    "FORM_A": {
        "names": ["form a", "gsp certificate", "certificate of origin form a"],
        "standard": "GSP - Generalized System of Preferences",
        "required_fields": ["exporter","consignee","origin_country","destination_country","goods_description"],
    },
    "BENEFICIARY_CERTIFICATE": {
        "names": ["beneficiary certificate", "certificat du bénéficiaire", "begünstigtenerklärung"],
        "standard": "UCP 600 Article 14 + ISBP 745 C",
        "required_fields": ["beneficiary_name","statement","issue_date","signature"],
    },
    "DRAFT_BILL_OF_EXCHANGE": {
        "names": ["bill of exchange", "draft", "lettre de change", "wechsel", "letra de cambio", "كمبيالة"],
        "standard": "UCP 600 Article 14 + ISBP 745 D + Geneva Convention 1930",
        "required_fields": ["drawer","drawee","payee","amount","currency","tenor","date","drawing_reference"],
    },
    "SHIPPING_GUARANTEE": {
        "names": ["shipping guarantee", "letter of indemnity", "loi", "garantie de transport"],
        "standard": "ICC Uniform Rules for Demand Guarantees (URDG 758)",
        "required_fields": ["issuing_bank","beneficiary","amount","currency","validity","purpose"],
    },
    "BANK_GUARANTEE": {
        "names": ["bank guarantee", "garantie bancaire", "bankgarantie", "garantía bancaria", "ضمان مصرفي"],
        "standard": "URDG 758",
        "required_fields": ["guarantor_bank","applicant","beneficiary","amount","currency","validity","guarantee_number"],
    },
    "SBLC": {
        "names": ["standby letter of credit", "sblc", "lettre de crédit stand-by"],
        "standard": "ISP98 + UCP 600",
        "required_fields": ["issuing_bank","applicant","beneficiary","amount","currency","expiry","sblc_number"],
    },
    "LETTER_OF_CREDIT": {
        "names": ["letter of credit", "l/c", "lc", "crédit documentaire", "akkreditiv", "carta de crédito", "خطاب اعتماد", "信用证"],
        "standard": "UCP 600 + ISBP 745",
        "required_fields": ["issuing_bank","applicant","beneficiary","amount","currency","expiry_date","latest_shipment_date","documents_required"],
    },
    "CUSTOMS_DECLARATION": {
        "names": ["customs declaration", "déclaration en douane", "zollerklärung", "declaración de aduana", "بيان جمركي"],
        "standard": "WCO Revised Kyoto Convention + EU UCC",
        "required_fields": ["declarant","consignee","hs_code","goods_description","customs_value","origin_country","destination_country"],
    },
    "DELIVERY_NOTE": {
        "names": ["delivery note", "bon de livraison", "lieferschein", "nota de entrega"],
        "standard": "Incoterms 2020",
        "required_fields": ["supplier","recipient","delivery_date","goods_description","quantity"],
    },
    "QUALITY_CERTIFICATE": {
        "names": ["quality certificate", "certificat de qualité", "qualitätszertifikat", "certificado de calidad"],
        "standard": "ISO 9001 + ISO/IEC 17025",
        "required_fields": ["issuing_body","product_name","test_standard","test_result","certificate_number","issue_date"],
    },
    "WEIGHT_CERTIFICATE": {
        "names": ["weight certificate", "certificat de poids", "gewichtsbescheinigung"],
        "standard": "OIML - International Organization of Legal Metrology",
        "required_fields": ["issuing_authority","gross_weight","net_weight","weighing_method","certificate_number"],
    },
    "ANALYSIS_CERTIFICATE": {
        "names": ["certificate of analysis", "coa", "analysenzertifikat", "certificado de análisis"],
        "standard": "ISO/IEC 17025",
        "required_fields": ["lab_name","sample_id","components_analyzed","results","method_used","issue_date"],
    },
    "MILLING_CERTIFICATE": {
        "names": ["milling certificate", "certificat de mouture"],
        "standard": "ICC Trade Terms",
        "required_fields": ["miller_name","product","milling_date","specifications"],
    },
    "MANUFACTURER_CERTIFICATE": {
        "names": ["manufacturer certificate", "certificate of manufacture", "herstellerzertifikat"],
        "standard": "UCP 600 Article 14 + ISBP 745 C",
        "required_fields": ["manufacturer_name","product_name","country_of_manufacture","issue_date","signature"],
    },
    "FREE_SALE_CERTIFICATE": {
        "names": ["free sale certificate", "certificate of free sale", "certificat de libre vente"],
        "standard": "WTO TBT Agreement",
        "required_fields": ["issuing_authority","product_name","country_of_origin","statement","issue_date"],
    },
}

def _normalize(text: str) -> str:
    if not text or not isinstance(text, str): return ""
    return re.sub(r"\s+", " ", text.lower().strip())[:2000]

def detect_type(text: str) -> Dict[str, Any]:
    """Detect document type from text using multi-language keyword matching."""
    try:
        if not text or not isinstance(text, str):
            return {"type": "UNKNOWN", "confidence": 0.0, "reason": "empty_text"}
        normalized = _normalize(text)
        best_type = "UNKNOWN"
        best_score = 0.0
        best_matched = []
        for dtype, info in DOCUMENT_TYPES.items():
            matched = [n for n in info["names"] if n in normalized]
            if not matched: continue
            score = len(matched) / len(info["names"])
            if score > best_score:
                best_score = score
                best_type = dtype
                best_matched = matched
        return {
            "type": best_type,
            "confidence": round(best_score, 3),
            "matched_keywords": best_matched,
            "standard": DOCUMENT_TYPES.get(best_type, {}).get("standard", ""),
        }
    except Exception as e:
        logger.error("detect_type failed: %s", e, exc_info=True)
        return {"type": "UNKNOWN", "confidence": 0.0, "reason": str(e)}

def get_required_fields(doc_type: str) -> List[str]:
    try:
        return DOCUMENT_TYPES.get(doc_type.upper(), {}).get("required_fields", [])
    except Exception as e:
        logger.error("get_required_fields failed: %s", e)
        return []

def validate_fields(doc_type: str, fields: Dict[str, Any]) -> Dict[str, Any]:
    try:
        required = get_required_fields(doc_type)
        if not required:
            return {"valid": False, "reason": "unknown_document_type"}
        missing = [f for f in required if not fields.get(f)]
        return {
            "valid": len(missing) == 0,
            "missing_fields": missing,
            "required_count": len(required),
            "provided_count": sum(1 for f in required if fields.get(f)),
        }
    except Exception as e:
        logger.error("validate_fields failed: %s", e, exc_info=True)
        return {"valid": False, "reason": str(e)}

def list_types() -> List[Dict[str, str]]:
    return [{"type": k, "standard": v["standard"], "required_fields_count": len(v["required_fields"])} for k, v in DOCUMENT_TYPES.items()]