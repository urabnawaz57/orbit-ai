# File: backend/services/data_residency_service.py
# Purpose: Data residency compliance (SBP + GDPR + Pakistan PECA 2016)
# Version: 1.0.0
# Dependencies: os, logging

import os
import logging

logger = logging.getLogger(__name__)

# Region requirements per compliance framework
REGION_REQUIREMENTS = {
    "SBP": {  # State Bank of Pakistan
        "allowed_regions": ["ap-south-1", "ap-southeast-1", "me-south-1"],
        "preferred": "ap-south-1",  # Mumbai
        "note": "Pakistan banking data must remain in-region or approved jurisdictions",
    },
    "GDPR": {  # EU
        "allowed_regions": ["eu-central-1", "eu-west-1", "eu-west-2",
                            "eu-north-1", "eu-south-1"],
        "preferred": "eu-central-1",
        "note": "EU personal data must remain in EU or adequacy-approved countries",
    },
    "PECA": {  # Pakistan
        "allowed_regions": ["ap-south-1", "ap-southeast-1"],
        "preferred": "ap-south-1",
        "note": "Pakistan cybercrime law — data protection obligations",
    },
    "default": {
        "allowed_regions": ["ap-south-1", "ap-southeast-1",
                            "eu-central-1", "us-east-1"],
        "preferred": "ap-south-1",
        "note": "Multi-jurisdiction default",
    },
}

CURRENT_REGION = os.getenv("DATA_RESIDENCY_REGION", "ap-south-1").strip()
ENCRYPTION_AT_REST = os.getenv("ENCRYPTION_AT_REST", "AES-256").strip()
ENCRYPTION_IN_TRANSIT = os.getenv("ENCRYPTION_IN_TRANSIT", "TLS1.3").strip()


def get_requirement(framework="default"):
    if framework not in REGION_REQUIREMENTS:
        framework = "default"
    return REGION_REQUIREMENTS[framework]


def is_region_compliant(framework="default", region=None):
    region = (region or CURRENT_REGION).strip()
    req = get_requirement(framework)
    return region in req["allowed_regions"]


def check_compliance(frameworks=None):
    """Check current region against multiple frameworks."""
    if not frameworks:
        frameworks = ["SBP", "PECA", "GDPR", "default"]
    results = {}
    for fw in frameworks:
        ok = is_region_compliant(fw)
        req = get_requirement(fw)
        results[fw] = {
            "compliant": ok,
            "current_region": CURRENT_REGION,
            "preferred": req["preferred"],
            "allowed": req["allowed_regions"],
            "note": req["note"],
        }
    overall = all(r["compliant"] for r in results.values())
    return {
        "overall": "COMPLIANT" if overall else "REVIEW",
        "region": CURRENT_REGION,
        "encryption_at_rest": ENCRYPTION_AT_REST,
        "encryption_in_transit": ENCRYPTION_IN_TRANSIT,
        "frameworks": results,
    }


def residency_summary():
    return {
        "region": CURRENT_REGION,
        "at_rest": ENCRYPTION_AT_REST,
        "in_transit": ENCRYPTION_IN_TRANSIT,
        "frameworks": ["SBP", "PECA", "GDPR"],
        "standards": [
            "State Bank of Pakistan (data localization)",
            "Pakistan PECA 2016",
            "EU GDPR Chapter V (cross-border transfers)",
            "ISO 27001 A.13 (communications security)",
        ],
    }
