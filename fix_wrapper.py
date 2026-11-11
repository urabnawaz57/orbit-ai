import os

print("--- Fixing generate_report() Parameter Issue ---")
file_path = "backend/services/report_generator_v2.py"

if os.path.exists(file_path):
    # Read the file
    with open(file_path, "r", encoding="utf-8") as f:
        lines = f.readlines()

    # Find where we added the previous wrapper and remove it
    clean_lines = []
    skip = False
    for line in lines:
        if "# Enterprise Fix: Backward compatibility wrapper" in line:
            skip = True
        if not skip:
            clean_lines.append(line)
            
    # The correct wrapper that expects 1 argument, creates a temp file internally, 
    # and returns the PDF bytes.
    wrapper_code = """

# Enterprise Fix: Backward compatibility wrapper (Handles temp file internally)
def generate_report(analysis_data):
    import tempfile
    # Create a temporary file path
    temp_dir = tempfile.gettempdir()
    output_path = os.path.join(temp_dir, f"report_{analysis_data.get('analysis_id', 'temp')}.pdf")
    
    # Call the original function
    success = generate_report_pdf(analysis_data, output_path)
    
    # If successful, read the bytes, delete the temp file, and return the bytes
    if success and os.path.exists(output_path):
        with open(output_path, "rb") as f:
            pdf_bytes = f.read()
        try:
            os.remove(output_path)
        except:
            pass
        return pdf_bytes
    
    return None
"""
    # Append the new wrapper
    with open(file_path, "w", encoding="utf-8") as f:
        f.writelines(clean_lines)
        f.write(wrapper_code)
    print("[OK] Fixed the generate_report wrapper in report_generator_v2.py")
else:
    print("[ERROR] File not found.")
