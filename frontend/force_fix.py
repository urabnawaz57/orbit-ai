import os
import re

# --- FIX 1: FORCE CLEAN app/layout.tsx ---
layout_path = "frontend/app/layout.tsx"
clean_layout = """import './globals.css';

export const metadata = {
  title: 'Orbit AI - Enterprise Trade Compliance',
  description: 'Global protocol for trade compliance.',
};

export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
"""
with open(layout_path, "w", encoding="utf-8") as f:
    f.write(clean_layout)
print("[OK] Forcefully cleaned app/layout.tsx")

# --- FIX 2: STRIP AppShell/Shell from ai-docs/page.tsx ---
page_path = "frontend/app/ai-docs/page.tsx"
if os.path.exists(page_path):
    with open(page_path, "r", encoding="utf-8") as f:
        content = f.read()
    
    # Remove imports
    content = re.sub(r'import\s+.*?(AppShell|Shell).*?from.*?;?\n', '', content)
    
    # Remove wrapper tags
    content = re.sub(r'<(AppShell|Shell)[^>]*>', '', content)
    content = re.sub(r'</(AppShell|Shell)>', '', content)
    
    with open(page_path, "w", encoding="utf-8") as f:
        f.write(content)
    print("[OK] Removed double Shell wrappers from ai-docs/page.tsx")
else:
    print("[WARNING] ai-docs/page.tsx not found.")
