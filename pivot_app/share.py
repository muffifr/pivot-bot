"""Make a ready-to-send zip of this app (Settings -> Share this app).

The app itself always goes in. Of your data (pivot_data/) only what you tick goes in. Things that tie the app to this
PC never go in (.setup_done / .pythonw point to this PC's Python; logs, the app window's own profile, the port file).
The zip unpacks to a "pivot-app" folder; the other person double-clicks Start Pivot Bot.vbs (first-time setup runs).
"""
from __future__ import annotations

import json
import os
import re
import time
import zipfile
from pathlib import Path

# id -> (label, default on, paths inside pivot_data, note)
PARTS = {
    "settings":   ("Settings and the update link", True, ["settings.json"], ""),
    "processes":  ("Process list and rules", True, ["config.json"], ""),
    "templates":  ("Work order templates", True, ["templates"], ""),
    "items":      ("Item templates (e.g. Frupia)", True, ["item_templates.json"], ""),
    "recent":     ("Remembered values (flavours, BOM codes...)", True, ["recent.json"], ""),
    "notes":      ("Notes", False, ["notes.txt"], ""),
    "forms":      ("WhatsApp forms and their status", False, ["forms", "forms_status.json"], ""),
    "calendar":   ("Calendar data (work orders read from Pivot)", False, ["workorders.json"], ""),
    "alerts":     ("Your phone alert channel", False, [], "their alerts would go to YOUR phone"),
    "runs":       ("Run history and debug files", False, ["runs"], "can be big"),
    "backups":    ("Backups of older versions", False, ["backups"], "big"),
    "login":      ("Your Pivot login (the logged-in browser)", False, ["pivot_profile"], "they would be signed into Pivot AS YOU"),
}
NEVER_ROOT = {".setup_done", ".pythonw", "work_order.txt", "last_data.txt", "pivot_data", "runs", ".git", ".github",
              "tools", "CLAUDE.md", ".gitignore"}
NEVER_ANY = {"__pycache__", ".pytest_cache"}
NEVER_SCRIPTS = {"runs", "last_data.txt"}


def parts_info():
    return [{"id": k, "label": v[0], "on": v[1], "note": v[3]} for k, v in PARTS.items()]


def _clean_settings(data_dir: Path, keep_alerts: bool) -> str:
    try:
        s = json.loads((data_dir / "settings.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return "{}"
    s.pop("profile", None)                                     # a path on this PC
    if not keep_alerts:
        for k in [k for k in s if k.startswith("al_") or k.startswith("wa_")]:
            s.pop(k)
    return json.dumps(s, indent=2)


def out_folder() -> Path:
    for d in (Path.home() / "Downloads", Path.home() / "Desktop", Path.home()):
        if d.is_dir() and os.access(d, os.W_OK):
            return d
    return Path.cwd()


def make_zip(root: Path, data_dir: Path, chosen: dict, out_dir: Path | None = None, log=None) -> dict:
    """chosen: {part id: bool}. Returns {path, files, size, parts}."""
    root, data_dir = Path(root), Path(data_dir)
    on = {k: bool(chosen.get(k, PARTS[k][1])) for k in PARTS}
    out_dir = Path(out_dir) if out_dir else out_folder()
    path = out_dir / f"Pivot Bot (shared {time.strftime('%Y-%m-%d %H%M')}).zip"
    n = 0

    def add_tree(z, src: Path, arc: str, skip=frozenset()):
        nonlocal n
        if src.is_file():
            z.write(src, arc)
            n += 1
            return
        for p in sorted(src.rglob("*")):
            rel = p.relative_to(src)
            if any(part in NEVER_ANY for part in rel.parts) or (rel.parts and rel.parts[0] in skip):
                continue
            if p.is_file():
                try:
                    z.write(p, f"{arc}/{rel.as_posix()}")
                    n += 1
                except (OSError, PermissionError):
                    pass                                           # e.g. a file the browser keeps locked

    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        # the app
        for p in sorted(root.iterdir()):
            if p.name in NEVER_ROOT or p.name in NEVER_ANY or p.resolve() == data_dir.resolve():
                continue
            if p.name.lower().endswith(".zip"):
                continue
            add_tree(z, p, f"pivot-app/{p.name}", skip=NEVER_SCRIPTS if p.name == "scripts" else frozenset())
        # your data
        base = "pivot-app/pivot_data"
        for k, (label, _d, paths, _n) in PARTS.items():
            if not on[k]:
                continue
            for rel in paths:
                src = data_dir / rel
                if rel == "settings.json":
                    if src.exists():
                        z.writestr(f"{base}/settings.json", _clean_settings(data_dir, on["alerts"]))
                        n += 1
                elif src.exists():
                    if log:
                        log(f"adding {label}...")
                    add_tree(z, src, f"{base}/{rel}")
        z.writestr("pivot-app/HOW TO START.txt",
                   "Pivot Bot\r\n\r\n1. Install Python 3.10 or newer from python.org (tick 'Add python.exe to PATH').\r\n"
                   "2. Unzip this folder somewhere normal, e.g. Documents.\r\n"
                   "3. Double-click 'Start Pivot Bot.vbs'. The first time, a setup window runs for a few minutes.\r\n"
                   "4. Optional: double-click 'Create Desktop Shortcut.vbs'.\r\n"
                   + ("" if on["login"] else "5. Click 'Open Pivot browser' and log into Pivot with your own account.\r\n")
                   + ("" if on["alerts"] else "Phone alerts: Settings -> Phone alerts, then set up your own channel.\r\n"))
    return {"path": str(path), "files": n, "size": path.stat().st_size, "parts": [PARTS[k][0] for k in PARTS if on[k]]}


def human(size: int) -> str:
    for unit in ("bytes", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{size:.0f} {unit}" if unit == "bytes" else f"{size:.1f} {unit}"
        size /= 1024
