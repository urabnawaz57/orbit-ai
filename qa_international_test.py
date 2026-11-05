import time
import json
import traceback
from backend.services import cross_matcher, compliance_engine_v2, combined_analysis_service
import os

print("🔴 STARTING INTERNATIONAL ENTERPRISE QA TEST 🔴")
print("Testing: cross_matcher, compliance_engine, rules_db, orchestrator\n")

# ==========================================
# SCENARIO 1: The "Impossible" Document (Rules Engine Stress)
# ==========================================
print("🛡️ TEST 1: Extreme Edge Cases (What if the data is crazy?)")
mock_data_1 = {
    "invoice": {
        "gross_weight": {"value": "-500 kg"}, # Negative weight
        "total_amount": {"value": "$1,000,000,000"}, # 1 Billion
        "invoice_date": {"value": "2099-12-31"}, # Future date
        "incoterms": {"value": "FOB"},
        "hs_code": {"value": "123"}, # Invalid HS
        "country_of_origin": {"value": "AE"}
    },
    "packing_list": {"gross_weight": {"value": "500"}},
    "bill_of_lading": {
        "bl_date": {"value": "2020-01-01"},
        "freight_terms": {"value": "Prepaid"},
        "seal_number": {"value": "SEAL-1"},
        "port_of_loading": {"value": "IRAN"}
    }
}

try:
    result = cross_matcher.run_cross_match(mock_data_1, "", "US")
    print(f"   ✅ PASS: System did not crash on extreme data.")
    print(f"   📊 Caught {result['executive_summary']['failures']} failures. (Expected: > 3)")
except Exception as e:
    print(f"   ❌ CRITICAL FAIL: Engine crashed on extreme data! Error: {e}")


# ==========================================
# SCENARIO 2: Sanctions Evasion (Compliance Stress)
# ==========================================
print("\n🛡️ TEST 2: Sanctions Evasion (Hacker trying to bypass blacklist)")
mock_data_2 = {
    "invoice": {
        "buyer_name": {"value": "B.A.N.N.E.D C.O.M.P.A.N.Y"}, # Spaced out
        "seller_name": {"value": "Terror Corp"}, # Simple match
        "country_of_origin": {"value": "KP"} # North Korea
    },
    "bill_of_lading": {}
}

try:
    result = compliance_engine_v2.run_full_screening(mock_data_2, "IR")
    print(f"   ✅ PASS: System did not crash.")
    if result['status'] == 'CRITICAL_FAIL':
        print(f"   🎯 EXCELLENT: Caught the evasion attempt!")
    else:
        print(f"   ⚠️ WARNING: Missed the evasion attempt. (Check Fuzzy Match threshold).")
except Exception as e:
    print(f"   ❌ CRITICAL FAIL: Compliance engine crashed! Error: {e}")


# ==========================================
# SCENARIO 3: The "Empty" File (Zero-Crash Orchestrator)
# ==========================================
print("\n🛡️ TEST 3: Orchestrator Zero-Crash (What if user uploads blank PDFs?)")
# We pass non-existent file paths to simulate missing files
try:
    result = combined_analysis_service.analyze_documents(
        invoice_path="E:\\fake_file_1.pdf",
        packing_list_path="E:\\fake_file_2.pdf",
        bill_of_lading_path="E:\\fake_file_3.pdf",
        destination_country="US"
    )
    print(f"   ✅ PASS: Orchestrator did not crash.")
    print(f"   📊 Status: {result['overall']} (Expected: FAILED - Missing files)")
except Exception as e:
    print(f"   ❌ CRITICAL FAIL: Orchestrator crashed! Error: {e}")


# ==========================================
# SCENARIO 4: Rules DB Integrity (Data Schema)
# ==========================================
print("\n🛡️ TEST 4: Rules DB Integrity (Is the data structured correctly?)")
try:
    db_path = os.path.join("backend", "services", "rules_db.json")
    if os.path.exists(db_path):
        with open(db_path, "r", encoding="utf-8") as f:
            db = json.load(f)
        required_keys = ["US", "EU", "UK", "GCC", "PK", "CN", "DEFAULT"]
        missing = [k for k in required_keys if k not in db]
        if missing:
            print(f"   ❌ FAIL: Missing country keys in DB: {missing}")
        else:
            print("   ✅ PASS: Rules DB is valid JSON and contains all required countries.")
    else:
        print(f"   ❌ FAIL: rules_db.json not found at {db_path}!")
except Exception as e:
    print(f"   ❌ CRITICAL FAIL: DB parsing error! Error: {e}")

print("\n🏁 QA TEST FINISHED 🏁")