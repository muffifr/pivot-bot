"""Publish an update to everyone using the app (needs git and this folder pushed to GitHub).

   python tools/release.py 2.3.3 "What changed"

Sets the version in pivot_app/__init__.py, commits everything, tags v2.3.3 and pushes. GitHub then builds
pivot-app.zip + version.json and makes a Release (see the Actions tab). Each app sees it on its next update check.
"""
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
INIT = ROOT / "pivot_app" / "__init__.py"


def git(*a, check=True):
    return subprocess.run(["git", *a], cwd=ROOT, check=check, text=True, capture_output=True).stdout.strip()


def vt(v):
    return tuple(int(x) for x in re.findall(r"\d+", v))


if len(sys.argv) < 2 or not re.fullmatch(r"\d+\.\d+\.\d+", sys.argv[1]):
    sys.exit(__doc__)
new, notes = sys.argv[1], (sys.argv[2] if len(sys.argv) > 2 else f"Pivot Bot {sys.argv[1]}")
src = INIT.read_text(encoding="utf-8")
cur = re.search(r'__version__\s*=\s*"([^"]+)"', src).group(1)
if vt(new) <= vt(cur):
    sys.exit(f"{new} must be higher than the current version {cur}, or the apps will not offer it.")
if git("tag", "-l", f"v{new}"):
    sys.exit(f"v{new} was already released. Pick a higher number.")
INIT.write_text(src.replace(f'"{cur}"', f'"{new}"', 1), encoding="utf-8")
try:
    git("add", "-A")
    git("commit", "-m", f"Release {new}\n\n{notes}")
    git("tag", "-a", f"v{new}", "-m", notes)
    git("push")
    git("push", "origin", f"v{new}")
except subprocess.CalledProcessError as e:
    sys.exit(f"git failed: {e.stderr or e.stdout}")
print(f"Released v{new}. GitHub is building it now (Actions tab); apps will offer it within a minute or two.")
