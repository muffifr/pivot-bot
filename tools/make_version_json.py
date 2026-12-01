"""Makes the small version.json that goes next to pivot-app.zip on your hosting (optional, but gives the app a
changelog and a checksum).

   python tools/make_version_json.py pivot-app.zip https://github.com/YOU/REPO/releases/latest/download/pivot-app.zip "What changed"

Upload BOTH files, then put the link to version.json in the app (Updates tab). Or skip this and point the app straight at the zip.
"""
import hashlib
import io
import json
import re
import sys
import zipfile

if len(sys.argv) < 3:
    sys.exit(__doc__)
path, url = sys.argv[1], sys.argv[2]
notes = sys.argv[3] if len(sys.argv) > 3 else ""
data = open(path, "rb").read()
z = zipfile.ZipFile(io.BytesIO(data))
init = next(n for n in z.namelist() if n.endswith("pivot_app/__init__.py"))
version = re.search(r'__version__\s*=\s*"([^"]+)"', z.read(init).decode()).group(1)
json.dump({"version": version, "zip": url, "notes": notes, "sha256": hashlib.sha256(data).hexdigest()},
          open("version.json", "w"), indent=2)
print(f"version.json written for v{version}")
