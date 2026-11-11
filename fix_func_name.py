import os

print("--- Fixing Function Name Mismatch in Report Generator ---")
file_path = "backend/services/report_generator_v2.py"

if os.path.exists(file_path):
    with open(file_path, "r", encoding="utf-8") as f:
        content = f.read()

    # Check if the expected function name (generate_report) exists
    if "def generate_report(" not in content:
        # Add an alias/wrapper at the end of the file so both names work
        wrapper_code = """

# Enterprise Fix: Backward compatibility wrapper
def generate_report(analysis_data, output_path):
    return generate_report_pdf(analysis_data, output_path)
"""
        with open(file_path, "a", encoding="utf-8") as f:
            f.write(wrapper_code)
        print("[OK] Added 'generate_report' wrapper to report_generator_v2.py")
    else:
        print("[INFO] 'generate_report' already exists in the file.")
else:
    print("[ERROR] File not found.")

print("\n--- RESTARTING BACKEND & TESTING ---")
