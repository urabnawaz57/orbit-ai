import os
import sys
import importlib
import traceback

# رنگوں کی ترتیب برائے ٹرمینل
GREEN = '\033[92m'
RED = '\033[91m'
YELLOW = '\033[93m'
RESET = '\033[0m'

# وہ تمام فائلیں جنہیں ٹیسٹ کرنا ہے
FILES_TO_TEST = [
    "backend.main",
    "backend.api.ai_trade_integration",
    "backend.api.superadmin",
    "backend.api.user_system",
    "backend.services.combined_analysis_service",
    "backend.services.cross_matcher",
    "backend.services.database_service",
    "backend.services.document_parser_v2",
    "backend.services.field_extractor_v2",
    "backend.services.api_router",
    "backend.services.compliance_engine_v2",
    "backend.services.enterprise_data_guardian",
    "backend.services.international_data_loader",
    "backend.services.hs_semantic_engine",
    "backend.services.ai_reviewer",
    "backend.services.report_generator_v2"
]

print(f"{YELLOW}🔍 Starting Enterprise Backend Audit...{RESET}\n")

# 1. سسٹم میں موجود پائتھون پاتھ کو سیٹ کریں
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__))))

errors_found = 0

# 2. ہر فائل کو امپورٹ کر کے دیکھیں
for module_name in FILES_TO_TEST:
    try:
        # یہ لائن فائل کو لوڈ کرنے کی کوشش کرے گی
        importlib.import_module(module_name)
        print(f"{GREEN}✅ OK: {module_name}{RESET}")
    except ImportError as e:
        print(f"{RED}❌ IMPORT ERROR: {module_name}{RESET}")
        print(f"   {RED}Reason: {e}{RESET}")
        errors_found += 1
    except SyntaxError as e:
        print(f"{RED}❌ SYNTAX ERROR: {module_name}{RESET}")
        print(f"   {RED}Line {e.lineno}: {e.msg}{RESET}")
        errors_found += 1
    except Exception as e:
        print(f"{RED}❌ UNKNOWN CRASH: {module_name}{RESET}")
        print(f"   {RED}Error: {e}{RESET}")
        errors_found += 1

# 3. فائنل رپورٹ
print("\n" + "="*50)
if errors_found == 0:
    print(f"{GREEN}🎉 SYSTEM CHECK PASSED! 🎉{RESET}")
    print("تمام فائلیں ایک دوسرے سے جڑی ہوئی ہیں اور کوئی سینٹیکس یا امپورٹ کا ایرر نہیں ہے۔")
    print("اب آپ بغیر کسی ڈر کے 'uvicorn backend.main:app --reload' چلا سکتے ہیں۔")
else:
    print(f"{RED}⚠️ SYSTEM CHECK FAILED! ⚠️{RESET}")
    print(f"کل {errors_found} غلطیاں ملی ہیں۔ اوپر دی گئی تفصیلات کو دیکھیں۔")
print("="*50)