"""Phone alerts through ntfy (free push app: https://ntfy.sh, Android and iPhone, no account).

The app makes a long random channel name ("topic"); you subscribe to it once in the ntfy app on your phone. Alerts:
the bot needs you, waiting for materials, stopped with an error, finished (each can be switched on/off in Settings).
Messages go: this PC -> the ntfy server -> your phone. Anyone who knows the exact channel name could read them, which
is why the name is long and random.
"""
from __future__ import annotations

import json
import os
import re
import secrets
import threading
import time
import urllib.request

DEFAULT_SERVER = os.environ.get("PIVOT_NTFY_SERVER") or "https://ntfy.sh"     # env: for tests only
KINDS = {"needs": "al_needs", "materials": "al_materials", "error": "al_error", "done": "al_done"}
STYLE = {   # title, priority (5 = urgent: loud, breaks through), tag (emoji in the notification)
    "needs": ("Pivot Bot needs you", "5", "raising_hand"),
    "materials": ("Waiting for materials", "5", "package"),
    "error": ("Pivot Bot stopped", "5", "x"),
    "done": ("Pivot Bot finished", "3", "white_check_mark"),
    "test": ("Pivot Bot", "4", "bell"),
}
_last = {}                      # throttle: key -> time sent
_lock = threading.Lock()


def new_topic() -> str:
    """Short and easy to type, but still yours: pivot-bot-k7m2 (no 0/o/1/l mix-ups)."""
    abc = "abcdefghijkmnpqrstuvwxyz23456789"
    return "pivot-bot-" + "".join(secrets.choice(abc) for _ in range(4))


def clean_topic(t: str) -> str:
    return re.sub(r"[^A-Za-z0-9_-]", "", str(t or ""))[:64]


def send(server: str, topic: str, text: str, kind: str = "test") -> tuple:
    """-> (ok, message). Blocking; call it from a thread."""
    from . import updater as U
    topic = clean_topic(topic)
    if len(topic) < 5:
        return False, "Type a channel name first (at least 5 letters/digits), or click 'New channel name'."
    server = (server or DEFAULT_SERVER).strip().rstrip("/")
    if not re.match(r"https?://", server):
        server = "https://" + server
    url = f"{server}/{topic}"
    title, prio, tag = STYLE.get(kind, STYLE["test"])
    data = text[:3000].encode("utf-8")
    headers = {"Title": title, "Priority": prio, "Tags": tag, "User-Agent": "PivotBot-Alerts"}
    try:
        req = urllib.request.Request(url, data=data, headers=headers, method="POST")
        with urllib.request.urlopen(req, timeout=20, context=U._ssl_context()) as r:
            body = r.read(20000).decode("utf-8", "replace")
    except Exception as e:
        body = _curl(url, data, headers)
        if body is None:
            return False, f"Could not reach {server}: {e}"
    try:
        if json.loads(body).get("id"):
            return True, "Alert sent"
    except ValueError:
        pass
    return False, "ntfy says: " + re.sub(r"\s+", " ", body)[:200]


def _curl(url, data, headers):
    """Fallback for PCs whose Python cannot check certificates: Windows' curl.exe."""
    import shutil
    import subprocess
    curl = shutil.which("curl.exe" if os.name == "nt" else "curl")
    if not curl:
        return None
    cmd = [curl, "-sS", "--max-time", "20", "--data-binary", "@-"]
    for k, v in headers.items():
        cmd += ["-H", f"{k}: {v}"]
    r = subprocess.run(cmd + [url], input=data, capture_output=True,
                       **({"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}))
    return r.stdout.decode("utf-8", "replace") if r.returncode == 0 else None


def notify(settings: dict, kind: str, text: str, throttle_key: str = "", every_min: float = 0, log=None):
    """Send `text` if alerts and this kind are switched on. Never blocks, never raises."""
    s = settings or {}
    if not s.get("al_on") or not s.get(KINDS.get(kind, ""), False):
        return
    if throttle_key:
        with _lock:
            t = _last.get(throttle_key, 0)
            if every_min and time.time() - t < every_min * 60:
                return
            _last[throttle_key] = time.time()

    def go():
        ok, msg = send(s.get("al_server"), s.get("al_topic"), f"{text}\n({time.strftime('%H:%M')})", kind)
        if log:
            log(ok, msg)
    threading.Thread(target=go, daemon=True).start()


def forget(prefix: str = ""):
    """Reset reminders (e.g. when a run ends) so the next wait alerts at once."""
    with _lock:
        for k in [k for k in _last if k.startswith(prefix)]:
            del _last[k]
