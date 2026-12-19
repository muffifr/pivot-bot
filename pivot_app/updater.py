"""In-app updates. The app is a plain folder of Python files, so an update = replace that folder.

Your data (pivot_data/: settings, templates, runs, calendar cache, browser login) is never touched.
The update link can be:
  * a direct link to pivot-app.zip, or
  * a link to a small version.json:  {"version": "2.2.0", "zip": "https://.../pivot-app.zip", "notes": "...", "sha256": "..."}
Google Drive and GitHub "share" links are converted to direct download links automatically.
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
import zipfile
from pathlib import Path

from . import __version__

APP_DIR = Path(__file__).resolve().parent
ROOT = APP_DIR.parent
KEEP = {".setup_done", ".pythonw", "work_order.txt", "last_data.txt", "pivot_data"}      # never overwritten
KEEP_PATHS = {"scripts/work_order.txt", "scripts/last_data.txt"}                            # never overwritten either

# Files that moved or went away in the 4.3 tidy-up (they now live in scripts/ and tools/). Removed from the app folder
# when the new version starts. Only these exact names: nothing else in the folder is touched.
OBSOLETE_FILES = ["PivotApp.bat", "PivotApp.sh", "pivot.bat", "pivot.sh", "pivot_entry.py", "release.bat",
                  "build_exe.bat", "README_APP.md", "README_CLI.md", "CLAUDE.md",
                  "tools/release.py", "tools/make_version_json.py",
                  "pivot_app/packing_lists/catchup-2026-aug-nov-40-100gm.txt",     # offered again as -v2 (4.7.7)
                  "pivot_app/packing_lists/catchup-2026-aug-nov-40-100gm-v2.txt",  # and -v3 (4.7.8)
                  "pivot_app/web/sounds/materials.mp3"]  # was the owner's own clip; default is now the built-in alarm (4.7.10). tools/ is for publishing only
# test logs that were shipped by mistake in 4.0.0-4.2.0 (runs/<these>); real runs live in pivot_data/runs
OBSOLETE_RUNS = ["20261201_110325", "20261201_110335", "20261201_114116", "20261201_114156", "20261201_114158",
                 "20261201_114200", "20261201_124914", "20261201_124944", "20261201_130817", "20261201_130853",
                 "20261201_131018", "20261201_131839", "20261201_132737", "20261202_052623", "20261202_052652"]


def cleanup_obsolete() -> list:
    """Remove the old copies of moved files. Never raises. Returns what was removed."""
    gone = []
    # never in a developer copy (git checkout): tools/ and CLAUDE.md belong there
    if not (ROOT / "scripts").is_dir() or getattr(sys, "frozen", False) or (ROOT / ".git").exists():
        return gone
    for name in OBSOLETE_FILES:
        f = ROOT / name
        try:
            if f.is_file():
                f.unlink()
                gone.append(name)
        except OSError:
            pass
    for name in OBSOLETE_RUNS:
        d = ROOT / "runs" / name
        try:
            if d.is_dir():
                shutil.rmtree(d)
                gone.append("runs/" + name)
        except OSError:
            pass
    for d in ("runs", "tools/__pycache__", "tools"):          # only if empty now
        try:
            if (ROOT / d).is_dir() and d.endswith("__pycache__"):
                shutil.rmtree(ROOT / d)
            elif (ROOT / d).is_dir() and not any((ROOT / d).iterdir()):
                (ROOT / d).rmdir()
        except OSError:
            pass
    return gone
MAX_BYTES = 60 * 1024 * 1024


class UpdateError(Exception):
    pass


def vtuple(v):
    return tuple(int(x) for x in re.findall(r"\d+", v or "0")[:4]) or (0,)


def direct_url(u: str) -> str:
    u = (u or "").strip()
    m = re.search(r"drive\.google\.com/file/d/([\w-]+)", u) or re.search(r"drive\.google\.com/(?:open|uc)\?(?:.*&)?id=([\w-]+)", u)
    if m:
        return f"https://drive.google.com/uc?export=download&id={m.group(1)}"
    m = re.match(r"https://github\.com/([^/]+)/([^/]+)/blob/(.+)", u)
    if m:
        return f"https://raw.githubusercontent.com/{m.group(1)}/{m.group(2)}/{m.group(3)}"
    if "dropbox.com" in u:
        return re.sub(r"[?&]dl=0", "", u) + ("&" if "?" in u else "?") + "dl=1"
    return u


def _ssl_context():
    """Certificates to trust: Windows/macOS own store (truststore, follows antivirus and company proxies like the
    browser does), else Python's defaults plus certifi's list. Verification is never switched off."""
    import ssl
    try:
        import truststore
        return truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    except Exception:
        pass
    ctx = ssl.create_default_context()
    try:
        import certifi
        ctx.load_verify_locations(certifi.where())
    except Exception:
        pass
    return ctx


def _fetch_curl(url: str, limit: int) -> bytes:
    """Fallback: Windows 10/11 ship curl.exe, which checks certificates with Windows itself (same as the browser)."""
    curl = shutil.which("curl.exe" if os.name == "nt" else "curl")
    if not curl:
        raise UpdateError("no curl")
    fd, tmp = tempfile.mkstemp(prefix="pivot_dl_")
    os.close(fd)
    try:
        r = subprocess.run([curl, "-sS", "-L", "--fail", "--max-time", "120", "--max-filesize", str(limit),
                            "-A", "PivotBot-Updater", "-H", "Cache-Control: no-cache",
                            "-H", "Pragma: no-cache", "-o", tmp, url], capture_output=True, text=True,
                           **({"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}))
        if r.returncode != 0:
            raise UpdateError((r.stderr or "").strip() or f"curl exit code {r.returncode}")
        return Path(tmp).read_bytes()
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass


NO_CACHE = {"Cache-Control": "no-cache", "Pragma": "no-cache"}


def fresh(url: str) -> str:
    """Ask every cache on the way (antivirus, company proxy, CDN) for a fresh copy: add ?t=<now> (signed links are
    left alone: changing them breaks them)."""
    if re.search(r"[?&](X-Amz-|Signature=|sig=|token=)", url, re.I):
        return url
    return url + ("&" if "?" in url else "?") + f"t={int(time.time())}"


def fetch(url: str, limit=MAX_BYTES) -> bytes:
    url = direct_url(url)
    if not (url.startswith("https://") or url.startswith("http://127.0.0.1") or url.startswith("http://localhost")):
        raise UpdateError("The update link must start with https://")
    url = fresh(url)
    req = urllib.request.Request(url, headers={"User-Agent": "PivotBot-Updater", **NO_CACHE})
    try:
        with urllib.request.urlopen(req, timeout=30, context=_ssl_context()) as r:
            data = r.read(limit + 1)
    except Exception as e:
        try:
            data = _fetch_curl(url, limit)          # e.g. CERTIFICATE_VERIFY_FAILED behind antivirus / company network
        except UpdateError as e2:
            raise UpdateError(f"Could not download the update: {e}" + ("" if str(e2) == "no curl" else f" (also tried curl: {e2})"))
    if len(data) > limit:
        raise UpdateError("The update file is too large.")
    return data


def zip_version(data: bytes) -> str:
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        raise UpdateError("The link did not return a zip file (for Google Drive the file must be shared as 'Anyone with the link').")
    for n in z.namelist():
        if n.endswith("pivot_app/__init__.py"):
            m = re.search(r'__version__\s*=\s*"([^"]+)"', z.read(n).decode("utf-8", "replace"))
            if m:
                return m.group(1)
    raise UpdateError("That zip is not a Pivot Bot package (pivot_app/__init__.py not found).")


def check(url: str) -> dict:
    """-> {current, latest, available, notes, zip_bytes?}"""
    data = fetch(url)
    notes, sha, zip_data = "", None, None
    if data.lstrip()[:1] == b"{":
        try:
            m = json.loads(data.decode("utf-8"))
        except ValueError:
            raise UpdateError("The version.json at that link is not valid.")
        latest, notes, sha = str(m.get("version", "")), m.get("notes", ""), m.get("sha256")
        zip_url = m.get("zip")
        if not zip_url:
            raise UpdateError("version.json has no 'zip' link.")
    else:
        zip_data = data
        latest, zip_url = zip_version(data), url
    return {"current": __version__, "latest": latest, "available": vtuple(latest) > vtuple(__version__),
            "notes": notes, "zip_url": zip_url, "sha256": sha, "_zip": zip_data}


def backups_dir(data_dir: Path) -> Path:
    d = Path(data_dir) / "backups"
    d.mkdir(parents=True, exist_ok=True)
    return d


def install_zip(data: bytes, data_dir: Path, sha256: str | None = None) -> dict:
    if getattr(sys, "frozen", False):
        raise UpdateError("This is the packaged .exe build: it cannot update itself. Use the Python version, or rebuild the exe.")
    if sha256 and hashlib.sha256(data).hexdigest().lower() != sha256.lower():
        raise UpdateError("The downloaded file does not match its checksum (sha256). Nothing was changed.")
    new_ver = zip_version(data)
    z = zipfile.ZipFile(io.BytesIO(data))
    names = [n for n in z.namelist() if not n.endswith("/")]
    prefix = ""
    for n in names:
        if n.endswith("run_app.py"):
            prefix = n[: -len("run_app.py")]
            break
    else:
        raise UpdateError("That zip has no run_app.py: not a Pivot Bot package.")
    if not os.access(ROOT, os.W_OK):
        raise UpdateError(f"No permission to write to {ROOT}. Move the app to a normal folder (e.g. Documents).")
    tmp = Path(tempfile.mkdtemp(prefix="pivot_update_"))
    try:
        for n in names:
            if not n.startswith(prefix):
                continue
            rel = n[len(prefix):]
            if (not rel or ".." in rel.split("/") or rel.split("/")[0] in KEEP or rel.startswith("__")
                    or (rel in KEEP_PATHS and (ROOT / rel).exists())):
                continue
            dest = tmp / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(z.read(n))
        if not (tmp / "pivot_app" / "__init__.py").exists():
            raise UpdateError("The update is missing pivot_app/.")
        # back up what is installed now
        bk = backups_dir(data_dir) / f"v{__version__}_{time.strftime('%Y%m%d_%H%M%S')}"
        bk.mkdir(parents=True)
        shutil.copytree(APP_DIR, bk / "pivot_app", ignore=shutil.ignore_patterns("__pycache__"))
        for f in ROOT.iterdir():
            if f.is_file() and f.name not in KEEP:
                shutil.copy2(f, bk / f.name)
        old_req = (ROOT / "requirements.txt").read_text(encoding="utf-8") if (ROOT / "requirements.txt").exists() else ""
        # swap in the new code
        shutil.rmtree(APP_DIR, ignore_errors=True)
        shutil.copytree(tmp / "pivot_app", APP_DIR)
        from .installed import is_installed
        inst = is_installed()
        for f in tmp.iterdir():
            if f.is_file():
                if inst and f.suffix.lower() in (".vbs", ".bat"):
                    continue                          # the installed app starts from its Start menu icon instead
                shutil.copy2(f, ROOT / f.name)
            elif f.is_dir() and f.name != "pivot_app":
                shutil.copytree(f, ROOT / f.name, dirs_exist_ok=True)
        new_req = (ROOT / "requirements.txt").read_text(encoding="utf-8") if (ROOT / "requirements.txt").exists() else ""
        pip_note = ""
        if new_req.strip() != old_req.strip():
            r = subprocess.run([sys.executable.replace("pythonw.exe", "python.exe"), "-m", "pip", "install", "-q", "-r",
                                str(ROOT / "requirements.txt")], capture_output=True, text=True,
                               **({"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}))
            pip_note = "" if r.returncode == 0 else ("Some new components could not be installed automatically. "
                                                     + ("Install the latest PivotBot-Setup.exe over this one." if inst
                                                        else "Run Setup.bat."))
            if r.returncode == 0 and inst:            # a newer Playwright may need its matching browser
                subprocess.run([sys.executable.replace("pythonw.exe", "python.exe"), "-m", "playwright", "install",
                                "chromium"], capture_output=True, text=True,
                               **({"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}))
        return {"version": new_ver, "backup": str(bk), "note": pip_note}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def tidy(data_dir: Path, keep_backups: int = 5, debug_days: int = 60) -> dict:
    """Free disk space: keep only the newest update backups, and drop old debug screenshots/pages from runs/.
    Run logs (History) are kept. Never raises."""
    out = {"backups": 0, "debug_files": 0, "bytes": 0}
    try:
        bks = sorted((b for b in backups_dir(data_dir).iterdir() if b.is_dir()), key=lambda b: b.stat().st_mtime, reverse=True)
        for b in bks[keep_backups:]:
            out["bytes"] += sum(f.stat().st_size for f in b.rglob("*") if f.is_file())
            shutil.rmtree(b, ignore_errors=True)
            out["backups"] += 1
    except OSError:
        pass
    cut = time.time() - debug_days * 86400
    runs = Path(data_dir) / "runs"
    if runs.is_dir():
        for d in runs.iterdir():
            try:
                if not d.is_dir() or d.stat().st_mtime > cut:
                    continue
                for f in d.iterdir():
                    if f.is_file() and (f.suffix.lower() in (".png", ".html", ".mhtml") or f.name.endswith("_controls.txt")) \
                            and f.stat().st_mtime < cut:
                        out["bytes"] += f.stat().st_size
                        f.unlink()
                        out["debug_files"] += 1
            except OSError:
                pass
    return out


def list_backups(data_dir: Path):
    return sorted([b.name for b in backups_dir(data_dir).iterdir() if b.is_dir()], reverse=True)


def rollback(data_dir: Path, name: str | None = None) -> dict:
    bs = list_backups(data_dir)
    if not bs:
        raise UpdateError("There is no backup to go back to.")
    src = backups_dir(data_dir) / (name or bs[0])
    if not (src / "pivot_app").is_dir():
        raise UpdateError("That backup is incomplete.")
    ver = re.search(r'__version__\s*=\s*"([^"]+)"', (src / "pivot_app" / "__init__.py").read_text(encoding="utf-8")).group(1)
    shutil.rmtree(APP_DIR, ignore_errors=True)
    shutil.copytree(src / "pivot_app", APP_DIR)
    for f in src.iterdir():
        if f.is_file():
            shutil.copy2(f, ROOT / f.name)
    return {"version": ver, "from": src.name}


def restart_command(port: int):
    exe = sys.executable
    if exe.lower().endswith("python.exe") and Path(exe[:-10] + "pythonw.exe").exists():
        exe = exe[:-10] + "pythonw.exe"
    return [exe, str(ROOT / "run_app.py"), "--restart", "--port", str(port)]
