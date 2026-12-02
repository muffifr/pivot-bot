"""Phone alerts on WhatsApp through CallMeBot (free service: https://www.callmebot.com).

One-time setup on the phone gives an API key; the number and key go in Settings. The app sends a message when the
bot needs you, is waiting for materials, stopped with an error, or finished (each can be switched on/off).
Messages go: this PC -> api.callmebot.com -> your WhatsApp. Nothing else is sent anywhere.
"""
from __future__ import annotations

import os
import re
import threading
import time
import urllib.parse
import urllib.request

API = os.environ.get("PIVOT_CALLMEBOT_API") or "https://api.callmebot.com/whatsapp.php"   # env: for tests only
KINDS = {"needs": "wa_needs", "materials": "wa_materials", "error": "wa_error", "done": "wa_done"}
_last = {}                      # throttle: key -> time sent
_lock = threading.Lock()


def clean_phone(p: str) -> str:
    d = re.sub(r"[^\d]", "", str(p or ""))
    return "+" + d if d else ""


def send(phone: str, key: str, text: str) -> tuple:
    """-> (ok, message). Blocking; call it from a thread."""
    from . import updater as U
    phone, key = clean_phone(phone), str(key or "").strip()
    if not phone or not key:
        return False, "Fill in your WhatsApp number and the CallMeBot key first."
    url = API + "?" + urllib.parse.urlencode({"phone": phone, "text": text[:900], "apikey": key})
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "PivotBot-Alerts"})
        with urllib.request.urlopen(req, timeout=30, context=U._ssl_context()) as r:
            body = r.read(20000).decode("utf-8", "replace")
    except Exception as e:
        try:
            body = U._fetch_curl(url, 20000).decode("utf-8", "replace")
        except Exception as e2:
            return False, f"Could not reach CallMeBot: {e}" + (f" / {e2}" if str(e2) != "no curl" else "")
    plain = re.sub(r"<[^>]+>", " ", body)
    plain = re.sub(r"\s+", " ", plain).strip()
    if re.search(r"queued|sent|will be sent", plain, re.I) and not re.search(r"invalid|error|not ", plain, re.I):
        return True, "Message sent"
    return False, "CallMeBot says: " + (plain[:200] or "no answer")


def notify(settings: dict, kind: str, text: str, throttle_key: str = "", every_min: float = 0, log=None):
    """Send `text` if alerts and this kind are switched on. Never blocks, never raises."""
    s = settings or {}
    if not s.get("wa_on") or not s.get(KINDS.get(kind, ""), False):
        return
    if throttle_key:
        with _lock:
            t = _last.get(throttle_key, 0)
            if every_min and time.time() - t < every_min * 60:
                return
            _last[throttle_key] = time.time()

    def go():
        ok, msg = send(s.get("wa_phone"), s.get("wa_key"), f"Pivot Bot ({time.strftime('%H:%M')}): {text}")
        if log:
            log(ok, msg)
    threading.Thread(target=go, daemon=True).start()


def forget(prefix: str = ""):
    """Reset reminders (e.g. when a run ends) so the next wait alerts at once."""
    with _lock:
        for k in [k for k in _last if k.startswith(prefix)]:
            del _last[k]
