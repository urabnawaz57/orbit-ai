import urllib.request
import os

font_dir = r".\backend\services\fonts"
os.makedirs(font_dir, exist_ok=True)

urls = {
    "DejaVuSans.ttf": "https://github.com/dejavu-fonts/dejavu-fonts/raw/master/ttf/DejaVuSans.ttf",
    "DejaVuSans-Bold.ttf": "https://github.com/dejavu-fonts/dejavu-fonts/raw/master/ttf/DejaVuSans-Bold.ttf"
}

for name, url in urls.items():
    path = os.path.join(font_dir, name)
    print(f"Downloading {name}...")
    try:
        urllib.request.urlretrieve(url, path)
        print(f"✅ Success: {path}")
    except Exception as e:
        print(f"❌ Failed to download {name}: {e}")

print("\nAll done! Ab aap server restart karein.")