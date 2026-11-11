import os

print("--- Removing BOM at Byte Level from main.py ---")
main_path = "backend/main.py"

if os.path.exists(main_path):
    # Read the file as raw bytes
    with open(main_path, "rb") as f:
        content = f.read()

    # The UTF-8 BOM character is represented by these 3 bytes: \xef\xbb\xbf
    if content.startswith(b'\xef\xbb\xbf'):
        content = content[3:] # Remove the 3 bytes
        print("[OK] Found and removed BOM bytes.")
    else:
        print("[INFO] No BOM found at the start, checking for hidden characters...")
        # Fallback: remove it if it's anywhere
        content = content.replace(b'\xef\xbb\xbf', b'')

    # Write the clean bytes back
    with open(main_path, "wb") as f:
        f.write(content)
        
    print("[SUCCESS] main.py is now 100% clean at the byte level.")
else:
    print("[ERROR] backend/main.py not found.")
