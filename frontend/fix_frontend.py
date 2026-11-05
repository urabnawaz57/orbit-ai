import os
import re

print("--- STEP 1: Fixing AvatarUrl Bug in Frontend ---")
files_to_fix = [
    "frontend/app/profile/page.tsx",
    "frontend/components/TopBar.tsx"
]

for file_path in files_to_fix:
    if os.path.exists(file_path):
        with open(file_path, "r", encoding="utf-8") as f:
            content = f.read()
        
        # Replace user.avatarUrl with user?.avatarUrl to prevent crash
        # Also handle session.user.avatarUrl just in case
        content = content.replace("user.avatarUrl", "user?.avatarUrl")
        content = content.replace("session.user.avatarUrl", "session?.user?.avatarUrl")
        
        # Add a default fallback image if undefined (International standard)
        # We replace the image src with a fallback
        content = re.sub(r'src=\{user\?\.avatarUrl\}', 'src={user?.avatarUrl || "https://ui-avatars.com/api/?name=User&background=0D8ABC&color=fff"}', content)

        with open(file_path, "w", encoding="utf-8") as f:
            f.write(content)
        print(f"[OK] Fixed {file_path}")
    else:
        print(f"[WARNING] File not found: {file_path}")

print("\n--- STEP 2: Bypassing PowerShell Security for NPM ---")
print("Run the following command manually to start the frontend:\n")
print("   cmd /c \"npm run dev\"")
