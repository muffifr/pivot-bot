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
import urllib.parse
import urllib.request

DEFAULT_SERVER = os.environ.get("PIVOT_NTFY_SERVER") or "https://ntfy.sh"     # env: for tests only
KINDS = {"needs": "al_needs", "materials": "al_materials", "error": "al_error", "done": "al_done", "stuck": "al_stuck",
         "approved": "al_approved", "reply": "al_cmds", "daily": "al_daily"}
STYLE = {   # title, priority (5 = urgent: loud, breaks through), tag (emoji in the notification)
    "needs": ("Pivot Bot needs you", "5", "raising_hand"),
    "materials": ("Waiting for materials", "5", "package"),
    "error": ("Pivot Bot stopped", "5", "x"),
    "done": ("Pivot Bot finished", "3", "white_check_mark"),
    "stuck": ("Work order stuck", "4", "hourglass"),
    "approved": ("Materials approved", "4", "white_check_mark"),
    "reply": ("Pivot Bot", "3", "robot"),
    "daily": ("Daily summary", "3", "clipboard"),
    "test": ("Pivot Bot", "4", "bell"),
}
_last = {}                      # throttle: key -> time sent
SENT_IDS = set()                # ids of messages this app sent (commands on the same channel ignore them)
_lock = threading.Lock()


def new_topic() -> str:
    """Short and easy to type, but still yours: pivot-bot-k7m2 (no 0/o/1/l mix-ups)."""
    abc = "abcdefghijkmnpqrstuvwxyz23456789"
    return "pivot-bot-" + "".join(secrets.choice(abc) for _ in range(4))


def clean_topic(t: str) -> str:
    return re.sub(r"[^A-Za-z0-9_-]", "", str(t or ""))[:64]


# alerts that could not be sent (connection cut): sent later, oldest first, marked with the time they were meant for
OUTBOX = []
OUTBOX_MAX, OUTBOX_HOURS = 30, 6


def flush_outbox() -> int:
    """Try the kept alerts again. Stops at the first one that still fails. -> how many were sent."""
    sent = 0
    while OUTBOX:
        m = OUTBOX[0]
        if time.time() - m["ts"] > OUTBOX_HOURS * 3600:        # too old to be useful
            OUTBOX.pop(0)
            continue
        ok, _ = send(m["server"], m["topic"], f"(delayed: from {time.strftime('%H:%M', time.localtime(m['ts']))}) "
                     + m["text"], m["kind"], keep=False)
        if not ok:
            break
        OUTBOX.pop(0)
        sent += 1
    return sent


def send(server: str, topic: str, text: str, kind: str = "test", keep: bool = True) -> tuple:
    """-> (ok, message). Blocking; call it from a thread. If the connection fails, the alert is kept and sent later
    (flush_outbox), except test messages."""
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
    # several ways to connect, twice: antivirus web shields and flaky lines sometimes cut one way but not another
    errors, body = [], None
    for attempt in range(2):
        for name, fn in (("Windows certificates", lambda: _post(url, data, headers, U._ssl_context())),
                         ("Python certificates", lambda: _post(url, data, headers, _plain_context())),
                         ("curl", lambda: _curl(url, data, headers))):
            try:
                body = fn()
                if body is not None:
                    break
            except Exception as e:
                errors.append(f"{name}: {_short(e)}")
        if body is not None:
            break
        time.sleep(2)
    if body is None:
        seen = list(dict.fromkeys(errors))
        kept = ""
        if keep and kind != "test":
            OUTBOX.append({"server": server, "topic": topic, "text": text, "kind": kind, "ts": time.time()})
            del OUTBOX[:-OUTBOX_MAX]
            kept = " Kept: it is sent as soon as the connection works again."
        return False, f"Could not reach {server} (tried {len(errors)} times).{kept} " + " | ".join(seen[:4])
    try:
        mid = json.loads(body).get("id")
        if mid:
            SENT_IDS.add(mid)
            return True, "Alert sent"
    except ValueError:
        pass
    return False, "ntfy says: " + re.sub(r"\s+", " ", body)[:200]


def read_since(server: str, topic: str, since: str) -> list:
    """Messages on the channel after `since` (a unix time, a message id, or e.g. '60s'). None if it cannot be read."""
    from . import updater as U
    topic = clean_topic(topic)
    server = (server or DEFAULT_SERVER).strip().rstrip("/")
    if not re.match(r"https?://", server):
        server = "https://" + server
    url = f"{server}/{topic}/json?poll=1&since={urllib.parse.quote(str(since))}"
    headers = {"User-Agent": "PivotBot-Alerts"}
    body = None
    for fn in (lambda: _get(url, headers, U._ssl_context()), lambda: _get(url, headers, _plain_context()),
               lambda: _curl(url, None, headers)):
        try:
            body = fn()
            if body is not None:
                break
        except Exception:
            continue
    if body is None:
        return None
    out = []
    for line in body.splitlines():
        try:
            m = json.loads(line)
        except ValueError:
            continue
        if isinstance(m, dict) and m.get("error") and not m.get("event"):
            return None                                   # ntfy answered with an error (e.g. too many requests)
        if isinstance(m, dict) and m.get("event") == "message":
            out.append(m)
    return out


def _get(url, headers, ctx):
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=20, context=ctx) as r:
        return r.read(200000).decode("utf-8", "replace")


def _post(url, data, headers, ctx):
    req = urllib.request.Request(url, data=data, headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=20, context=ctx) as r:
        return r.read(20000).decode("utf-8", "replace")


def _plain_context():
    import ssl
    ctx = ssl.create_default_context()
    try:
        import certifi
        ctx.load_verify_locations(certifi.where())
    except Exception:
        pass
    return ctx


def _short(e) -> str:
    s = str(getattr(e, "reason", "") or e)
    return (type(e).__name__ + ": " + s)[:160]


def _curl(url, data, headers):
    """Fallback for PCs whose Python cannot check certificates: Windows' curl.exe."""
    import shutil
    import subprocess
    curl = shutil.which("curl.exe" if os.name == "nt" else "curl")
    if not curl:
        return None
    cmd = [curl, "-sS", "--max-time", "20"] + (["--data-binary", "@-"] if data is not None else [])
    for k, v in headers.items():
        cmd += ["-H", f"{k}: {v}"]
    r = subprocess.run(cmd + [url], input=data, capture_output=True, timeout=30,
                       **({"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}))
    if r.returncode != 0:
        raise RuntimeError((r.stderr.decode("utf-8", "replace").strip() or f"exit code {r.returncode}")[:160])
    return r.stdout.decode("utf-8", "replace")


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
