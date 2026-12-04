"""The installed app (PivotBot-Setup.exe) vs. the plain folder version.

Installed = the app folder has its own Python in python/ and its own Pivot browser in browsers/.
Only the standard library is used here: run_app.py imports this before anything else.

Moving over from the folder version: every start of the folder version writes where its data lives to
%LOCALAPPDATA%/PivotBot/old_app.txt. The first start of the installed app copies that data (settings, templates,
calendar, history, Pivot login) into its own pivot_data, once, while its own pivot_data is still empty.
"""
from __future__ import annotations

import os
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MARK_DIR = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "PivotBot"
MARK = MARK_DIR / "old_app.txt"
# not worth copying: browser caches (big, rebuilt by themselves), update backups, files of the running app
SKIP = {"backups", "Cache", "Code Cache", "GPUCache", "GrShaderCache", "ShaderCache", "DawnCache", "DawnGraphiteCache",
        "DawnWebGPUCache", "Crashpad", "app.port", "app.log", "SingletonLock", "SingletonCookie", "SingletonSocket",
        "lockfile"}


def is_installed() -> bool:
    return (ROOT / "python").is_dir() and (ROOT / "browsers").is_dir()


def setup_env():
    """Point the app at its own data folder and its own browser. Inherited by the worker process."""
    if not is_installed():
        return
    os.environ.setdefault("PIVOT_APP_DATA", str(ROOT / "pivot_data"))
    os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", str(ROOT / "browsers"))


def note_location(data: Path):
    """Folder version: remember where the data is, so the installer version can bring it over."""
    if is_installed():
        return
    try:
        MARK_DIR.mkdir(parents=True, exist_ok=True)
        MARK.write_text(str(Path(data).resolve()), encoding="utf-8")
    except OSError:
        pass


def _copy(src: Path, dst: Path, errors: list):
    for f in src.iterdir():
        if f.name in SKIP:
            continue
        t = dst / f.name
        try:
            if f.is_dir():
                t.mkdir(exist_ok=True)
                _copy(f, t, errors)
            else:
                shutil.copy2(f, t)
        except OSError as e:
            errors.append(f"{f}: {e}")


def old_data() -> Path | None:
    try:
        p = Path(MARK.read_text(encoding="utf-8").strip())
    except OSError:
        return None
    return p if (p / "settings.json").is_file() and p.resolve() != (ROOT / "pivot_data").resolve() else None


def bring_over(data: Path, src: Path | None = None) -> dict:
    """Copy the folder version's data into this one. Never overwrites settings that already exist unless src is given."""
    data = Path(data)
    src = Path(src) if src else old_data()
    if src and src.name != "pivot_data" and (src / "pivot_data" / "settings.json").is_file():
        src = src / "pivot_data"                       # the user picked the app folder, not its data folder
    if not src or not (src / "settings.json").is_file():
        return {"ok": False, "error": "No Pivot Bot data found there (looked for pivot_data\\settings.json)."}
    if src.resolve() == data.resolve():
        return {"ok": False, "error": "That is this app's own data folder."}
    data.mkdir(parents=True, exist_ok=True)
    errors = []
    _copy(src, data, errors)
    try:
        (data / "moved_from.txt").write_text(str(src), encoding="utf-8")
    except OSError:
        pass
    return {"ok": True, "from": str(src), "errors": errors[:20], "error_count": len(errors)}


def first_start(data: Path) -> dict | None:
    """Installed app, first start: bring the old data over if this app has none yet."""
    data = Path(data)
    if not is_installed() or (data / "settings.json").exists() or (data / "moved_from.txt").exists():
        return None
    if not old_data():
        return None
    return bring_over(data)
