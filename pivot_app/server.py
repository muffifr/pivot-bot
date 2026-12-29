"""Local web server for the Pivot Bot app (standard library only).

  python run_app.py            starts the server and opens your browser at http://127.0.0.1:8765

Layout (so features are easy to add later):
  engine.py    the automation (rules, Playwright steps)           <- change how Pivot is driven
  worker.py    a separate process that owns the Pivot browser     <- add worker commands with @command
  server.py    this file: API + live events + templates/history  <- add API routes with @route
  web/         the control panel (index.html, app.js, style.css)  <- add built-in tabs with App.addTab
  plugins/     drop-in extras: a folder with plugin.json (+ plugin.py, + a .js tab). See plugins/README.md
"""
from __future__ import annotations

import collections
import importlib.util
import json
import mimetypes
import os
import queue
import re
import secrets
import shlex
import shutil
import signal
import subprocess
import sys
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from . import __version__
from . import calendar_store as calstore
from . import engine as E
from . import forms as F
from . import procconfig as PC
from . import installed as INST
from . import updater as U

APP_DIR = Path(__file__).resolve().parent
WEB = APP_DIR / "web"
PLUGINS = APP_DIR / "plugins"
FROZEN = bool(getattr(sys, "frozen", False))


def data_dir() -> Path:
    d = os.environ.get("PIVOT_APP_DATA")
    p = Path(d) if d else (Path(sys.executable).parent if FROZEN else Path.cwd()) / "pivot_data"
    p.mkdir(parents=True, exist_ok=True)
    return p


DATA = data_dir()
TOKEN = secrets.token_hex(16)
NOWIN = ({"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {})   # never flash a console window

DEFAULT_SETTINGS = {
    "url": E.DEFAULT_URL, "work_orders_url": E.DEFAULT_WO_URL, "location": E.LOCATION, "channel": "", "slow": 0,
    "wait_minutes": 1440, "wait_day": True, "poll_seconds": 60, "sync_delay": 5, "default_mode": "ask", "headless": False,
    "update_url": "", "auto_check": True, "sound_alerts": True, "items_url": "https://mcfoods.pivot-erp.com/items",
    "boms_url": "https://mcfoods.pivot-erp.com/production/boms",
    "browser_view": "outside",           # "outside": its own normal window (default); "inside": shown in the Pivot tab
    # phone alerts (ntfy push app)
    "al_on": False, "al_server": "https://ntfy.sh", "al_topic": "", "al_needs": True, "al_materials": True,
    "al_error": False, "al_done": False, "al_every": 15, "al_stuck": False, "al_approved": True,
    "al_cmds": True, "al_daily": False, "al_daily_time": "18:00",
    # calendar: sync by itself every N minutes while the bot is idle (0 = off); warn when a work order stays on the
    # same step for more than N days (0 = off)
    "cal_auto_min": 30, "stuck_days": 3, "idle_close_min": 0,
    "forms_auto": True,                  # start approved WhatsApp forms by itself (Forms tab)
}


# ----------------------------------------------------------------------------- settings / templates

def load_settings() -> dict:
    s = dict(DEFAULT_SETTINGS)
    f = DATA / "settings.json"
    if f.exists():
        try:
            saved = json.loads(f.read_text(encoding="utf-8"))
            # saved before the wait became a day: 60 was only the old default. wait_day is saved from now on, so a 60
            # you type yourself stays
            if "wait_day" not in saved and str(saved.get("wait_minutes")) in ("60", "60.0"):
                del saved["wait_minutes"]
            s.update(saved)
        except ValueError:
            pass
    for k in ("url", "work_orders_url", "items_url", "boms_url"):
        s[k] = E.new_address(s[k])
    s["profile"] = str(DATA / "pivot_profile")
    return s


def save_settings(new: dict) -> dict:
    s = load_settings()
    for k in DEFAULT_SETTINGS:
        if k in new:
            s[k] = new[k]
    (DATA / "settings.json").write_text(json.dumps({k: s[k] for k in DEFAULT_SETTINGS}, indent=2), encoding="utf-8")
    return load_settings()


def safe_name(n: str) -> str:
    n = re.sub(r"[^\w\- .]", "_", str(n)).strip(" .")
    if not n:
        raise ValueError("a name is required")
    return n[:80]


def templates_dir() -> Path:
    d = DATA / "templates"
    d.mkdir(exist_ok=True)
    return d


# ----------------------------------------------------------------------------- data <-> engine

def normalize_data(raw: dict) -> dict:
    """The form sends strings; the engine wants the same structure parse_text produces."""
    g = lambda k: str(raw.get(k) or "").strip()
    d = {"production_item": g("production_item"), "bom": g("bom") or None, "date": g("date"),
         "quantity": g("quantity") or None, "batch": g("batch"), "sheet": {}, "outputs": {}, "machines": {},
         "run_optional": [k for k in (raw.get("run_optional") or []) if k in E.OPTIONAL_KEYS]}
    sheet = raw.get("sheet") or {}
    hw = sheet.get("homogenizer_weights")
    if isinstance(hw, str):
        hw = E.parse_weights(hw) if hw.strip() else None
    if hw:
        d["sheet"]["homogenizer_weights"] = hw
    for k in ("total_pury", "total_trays", "difference"):
        v = str(sheet.get(k) or "").strip()
        if v:
            d["sheet"][k] = v
    for k, v in (raw.get("outputs") or {}).items():
        if k not in E.KEYS:
            raise E.DataError(f"unknown operation '{k}'")
        if isinstance(v, str):
            v = E.parse_output_value(v)
        if v:
            d["outputs"][k] = v
    for k, v in (raw.get("machines") or {}).items():
        if k in E.KEYS and str(v or "").strip():
            d["machines"][k] = str(v).strip()
    return d


def plan_summary(plan: dict) -> dict:
    ops = []
    for o in plan["ops"]:
        if o["action"] == "run":
            out = (", ".join(f"{n.title()}={E.fmt(v)}" for n, v in o["by_item"].items()) if o.get("by_item")
                   else f"{E.fmt(o['value'])} {E.UOM_HINT.get(o['key'], '')}".strip())
        else:
            out = ""
        ops.append({"key": o["key"], "code": o["code"], "name": o["name"], "action": o["action"], "output": out,
                    "source": o["source"], "machine": o.get("machine") or "",
                    "bom_rule_pending": bool(o.get("bom_rule_pending"))})
    return {"item": plan["item"], "bom": plan["bom"], "date": plan["date"].strftime("%d %b %Y") if plan["date"] else "",
            "qty": E.fmt(plan["qty"]) if plan["qty"] else "", "qty_note": plan["qty_note"],
            "drums": plan["drums"], "ops": ops, "notes": plan["notes"],
            "warnings": plan["warnings"]}


def open_path(path: Path):
    try:
        if sys.platform.startswith("win"):
            os.startfile(str(path))      # noqa
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(path)])
        else:
            subprocess.Popen(["xdg-open", str(path)])
    except Exception:
        pass


# ----------------------------------------------------------------------------- worker management

def kill_tree(proc):
    if proc is None or proc.poll() is not None:
        return
    try:
        if os.name == "nt":
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], capture_output=True, **NOWIN)
        else:
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass


class Core:
    def __init__(self):
        self.proc = None
        self.lock = threading.Lock()
        self.subs: list[queue.Queue] = []
        self.buffer = collections.deque(maxlen=4000)
        self.state = {"worker": False, "browser": False, "job": "idle", "pending_ask": None, "last_result": None, "auto": False}
        self.clients = 0                  # open control-panel windows (live event connections)
        self.seen_client = False
        self.gone_since = None

    # --- events
    def publish(self, ev: dict):
        t = ev.get("type")
        if t == "sync_rows":                                  # rows read from Pivot (or from the bot's own runs)
            rows = ev.get("rows", [])
            STORE.upsert(rows, ev.get("source", "pivot"), sync=ev.get("source") == "pivot")
            if ev.get("complete"):                            # full list read: forget bot WOs deleted in Pivot
                dates = sorted(r["date"] for r in rows if r.get("date"))
                self.pruned = STORE.prune_missing([r.get("doc", "") for r in rows],
                                                      dates[0] if dates else None)   # newer than the list's oldest
            self.forms_news(ev)
            return self.publish({"type": "calendar", "state": "updated"})
        try:
            self.phone_alerts(ev)
        except Exception:
            pass
        if t == "viewlink":
            self.viewlink = {"ok": ev.get("ok"), "text": ev.get("text", ""), "port": ev.get("port")}
        if t == "sync" and ev.get("state") == "done" and getattr(self, "pruned", None):
            ev["text"] = ev.get("text", "") + f". Removed {len(self.pruned)} voided/deleted: {', '.join(self.pruned)}"
            self.pruned = None
        if t == "sync_details":
            STORE.set_details(ev.get("doc", ""), ev.get("details", {}))
            return self.publish({"type": "calendar", "state": "updated"})
        self.forms_news(ev)
        if t == "sync":
            self.state["sync"] = {"state": ev.get("state"), "text": ev.get("text", "")}
        if t == "worker":
            self.state["worker"] = bool(ev.get("ready"))
            if not ev.get("ready"):
                self.state.update(browser=False, job="idle", pending_ask=None)
        elif t == "browser":
            self.state["browser"] = bool(ev.get("ready"))
        elif t == "job":
            if ev.get("state") == "running":
                self.state.update(job="running", last_result=None, auto=bool(ev.get("auto")))
            elif ev.get("state") in ("finished", "error"):
                self.close_pending()
                self.state.update(job="idle", last_result=ev)
                if ev.get("run_dir"):
                    self.last_run_dir = ev["run_dir"]
                stp = str(ev.get("stopped") or "")
                if ev.get("state") == "finished" and stp and not re.match(r"(finished|stopped by you)", stp, re.I) \
                        and not (ev.get("mode") == "form" and F.normal_stop(stp)):
                    threading.Thread(target=lambda d=ev.get("run_dir"): self.publish(copy_debug(d)), daemon=True).start()
        elif t == "mode":
            self.state["auto"] = bool(ev.get("auto"))
        elif t == "ask":
            self.state["pending_ask"] = ev
        elif t == "ask_closed":
            self.state["pending_ask"] = None
        ev["ts"] = time.strftime("%H:%M:%S")
        with self.lock:
            self.buffer.append(ev)
            for q in list(self.subs):
                q.put(ev)

    def forms_news(self, ev):
        """Keep the forms' status file right. Never raises: this runs in the thread that listens to the bot."""
        t = ev.get("type")
        try:
            if t == "form" and "done" in ev:
                FORMS.finish(ev["batch"], ev["done"])
            elif t == "form":
                FORMS.event(ev["batch"], ev.get("status", ""), ev.get("step", ""), ev.get("wo", ""))
            elif t == "job" and ev.get("state") in ("finished", "error"):
                FORMS.settle(only_begun=ev.get("mode") != "form")
            elif t == "worker" and not ev.get("ready"):
                FORMS.settle()
            elif t == "sync_rows":
                FORMS.refresh()
        except Exception as e:
            print(f"forms: {type(e).__name__}: {e}", flush=True)

    def phone_alerts(self, ev):
        """Phone alerts (ntfy) for the events switched on in Settings."""
        from . import phone_alerts as P
        t = ev.get("type")
        if t == "alert":
            note_materials(ev.get("kind"), str(ev.get("text") or ""))
        if t == "log" and ev.get("line"):
            self.last_line = str(ev["line"])[:200]
        if t == "alert" and ev.get("kind") == "materials":
            self.waiting = self.waiting if getattr(self, "waiting", None) and self.waiting["text"] == ev.get("text") \
                else {"text": str(ev.get("text") or ""), "since": time.time()}
        if t == "alert" and ev.get("kind") == "materials_ok":
            self.waiting = None
        if t == "job" and ev.get("state") in ("finished", "error"):
            self.waiting = None
            if ev.get("mode") == "items":
                remember_created_items(ev)
            if ev.get("mode") == "rename":
                renamed_items(ev)
            if ev.get("mode") == "undo":
                forget_deleted_items([r["name"] for r in (ev.get("results") or []) if r.get("result") in ("deleted", "not found")])
        if t == "sync" and ev.get("state") in ("done", "error") and getattr(self, "sync_reply", None):
            s0 = load_settings()
            self.sync_reply = None
            threading.Thread(target=lambda: P.send(s0.get("al_server"), s0.get("al_topic"), "Sync: " + str(ev.get("text") or ""), "reply"),
                             daemon=True).start()
        if t not in ("ask", "alert", "job", "sync"):
            return
        s = load_settings()
        if not s.get("al_on"):
            return
        log = lambda ok, msg: None if ok else self.publish({"type": "log", "line": f"WARNING: phone alert not sent: {msg}"})
        if t == "ask":
            text = re.sub(r"\s+", " ", str(ev.get("text") or "")).strip()
            P.notify(s, "needs", text[:600], throttle_key="ask:" + text[:120], every_min=2, log=log)
        elif t == "alert" and ev.get("kind") == "materials":
            text = str(ev.get("text") or "waiting for materials approval")
            P.notify(s, "materials", text, throttle_key="mat:" + text, every_min=float(s.get("al_every") or 15), log=log)
        elif t == "alert" and ev.get("kind") == "materials_ok":
            P.notify(s, "approved", str(ev.get("text") or "materials approved"), log=log)
        elif t == "sync" and ev.get("state") == "done" and s.get("al_stuck"):
            days = float(s.get("stuck_days") or 0)
            for it in STORE.snapshot(days)["items"] if days else []:
                if it.get("stuck"):                         # once a day per work order
                    P.notify(s, "stuck", f"{it['doc']} ({it.get('item', '')}) has been on '{it.get('step') or it.get('status')}' "
                             f"for {it['days_on_step']:.0f} days", throttle_key="stuck:" + it["doc"], every_min=24 * 60, log=log)
        elif t == "job" and ev.get("state") in ("finished", "error"):
            P.forget("mat:")
            stp = str(ev.get("stopped") or ev.get("text") or "")
            if ev.get("state") == "finished" and re.match(r"finished", stp, re.I) or (ev.get("state") == "finished" and not stp):
                P.notify(s, "done", stp[:300] + (f" ({ev['docno']})" if str(ev.get("docno", "")).startswith("WO-") else ""), log=log)
            elif not re.match(r"stopped by you", stp, re.I) and not (ev.get("mode") == "form" and F.normal_stop(stp)):
                P.notify(s, "error", stp[:600], log=log)

    def close_pending(self):
        ask = self.state.get("pending_ask")
        if ask:
            self.state["pending_ask"] = None
            self.publish({"type": "ask_closed", "id": ask.get("id")})

    def subscribe(self):
        q: queue.Queue = queue.Queue()
        with self.lock:
            self.clients += 1
            self.seen_client = True
            self.gone_since = None
            for ev in self.buffer:
                q.put(ev)
            self.subs.append(q)
        return q

    def unsubscribe(self, q):
        with self.lock:
            if q in self.subs:
                self.subs.remove(q)
            self.clients = max(0, self.clients - 1)
            if self.clients == 0:
                self.gone_since = time.time()

    # --- process
    def alive(self):
        return self.proc is not None and self.proc.poll() is None

    def start_worker(self):
        if self.alive():
            return
        exe = sys.executable
        if exe.lower().endswith("pythonw.exe") and Path(exe[:-5] + ".exe").exists():
            exe = exe[:-5] + ".exe"                      # the worker needs real stdin/stdout pipes
        cmd = [exe, "--worker"] if FROZEN else [exe, str(APP_DIR.parent / "run_app.py"), "--worker"]
        env = dict(os.environ, PYTHONUNBUFFERED="1", PYTHONIOENCODING="utf-8")
        kw = ({"start_new_session": True} if os.name != "nt"
              else {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW})
        self.proc = subprocess.Popen(cmd, cwd=str(DATA), env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace",
                                     bufsize=1, **kw)
        threading.Thread(target=self._read, args=(self.proc,), daemon=True).start()

    def _read(self, proc):
        for line in proc.stdout:
            line = line.rstrip("\n")
            try:
                ev = json.loads(line)
                if not isinstance(ev, dict):
                    raise ValueError
            except ValueError:
                ev = {"type": "log", "line": line}
            self.publish(ev)
        if proc is self.proc:
            self.publish({"type": "worker", "ready": False, "reason": "the bot process ended"})

    def send(self, obj: dict):
        if not self.alive():
            raise RuntimeError("the bot is not running: click 'Open Pivot browser'")
        self.proc.stdin.write(json.dumps(obj) + "\n")
        self.proc.stdin.flush()

    def force_stop(self):
        proc, self.proc = self.proc, None
        kill_tree(proc)
        self.close_pending()
        self.publish({"type": "log", "line": "!!! FORCE STOP: the bot and its browser were killed. If a work order was "
                                              "partly entered, open it in Pivot and use Resume."})
        self.publish({"type": "worker", "ready": False, "reason": "force stopped"})
        self.publish({"type": "job", "state": "finished", "stopped": "FORCE STOPPED by you", "run_dir": "",
                      "docno": "", "warnings": [], "results": []})

    def shutdown(self):
        try:
            if self.alive():
                self.send({"cmd": "quit"})
                self.proc.wait(timeout=3)
        except Exception:
            pass
        kill_tree(self.proc)


CONFIG_FILE = DATA / "config.json"


def load_config_raw() -> dict:
    try:
        return json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def apply_saved_config():
    try:
        E.apply_config(load_config_raw())
    except PC.ConfigError:
        E.apply_config({})


apply_saved_config()
STORE = calstore.Store(DATA / "workorders.json")
FORMS = F.Forms(DATA, lambda: dict(STORE.data["items"]))
CORE = Core()


# ----------------------------------------------------------------------------- API routes

ROUTES: dict = {}


def route(method: str, path: str):
    def deco(fn):
        ROUTES[(method, path)] = fn
        return fn
    return deco


def ping_payload():
    return {"app": "pivot-bot", "version": __version__, "pid": os.getpid()}


# ----------------------------------------------------------------------------- alert sound (your own, kept by updates)

SOUND_EXTS = (".mp3", ".wav", ".ogg", ".m4a", ".aac", ".opus", ".webm", ".flac")


def _sound_meta() -> dict:
    try:
        m = json.loads((DATA / "alert_sound.json").read_text(encoding="utf-8"))
        return m if isinstance(m, dict) else {}
    except (OSError, ValueError):
        return {}


def custom_sound():
    """Your own alert sound, or None for the default. alert_sound.json says which: Windows can refuse to delete a file
    that is still open somewhere (an antivirus scan, the sound playing), so a reset must not depend on deleting it."""
    m = _sound_meta()
    if m.get("default"):
        return None
    if m.get("file"):
        f = DATA / Path(str(m["file"])).name
        return f if f.is_file() and f.suffix.lower() in SOUND_EXTS else None
    for f in sorted(DATA.glob("alert_sound*")):                 # older versions kept no "file" in the json
        if f.suffix.lower() in SOUND_EXTS:
            return f
    return None


def _drop_old_sounds(keep=None):
    """Delete the sound files we no longer use; one still open stays and goes next time."""
    for f in DATA.glob("alert_sound*"):
        if f.suffix.lower() in SOUND_EXTS and f.name != keep:
            try:
                f.unlink()
            except OSError:
                pass


def _sound_changed():
    CORE.publish({"type": "sound", "custom": bool(custom_sound())})   # every open window loads the new sound now


@route("GET", "/api/sound")
def api_sound_info(q, body):
    f = custom_sound()
    return {"custom": bool(f), "name": (_sound_meta().get("name") or f.name) if f else ""}


@route("POST", "/api/sound")
def api_sound_save(q, body):
    import base64
    name = str(body.get("name") or "sound.mp3")
    ext = Path(name).suffix.lower()
    if ext not in SOUND_EXTS:
        return {"ok": False, "error": "Use an audio file: " + ", ".join(SOUND_EXTS)}
    try:
        data = base64.b64decode(body.get("b64") or "")
    except ValueError:
        return {"ok": False, "error": "The file could not be read."}
    if not data or len(data) > 8 * 1024 * 1024:
        return {"ok": False, "error": "The file is empty or bigger than 8 MB."}
    fn = f"alert_sound_{int(time.time() * 1000)}{ext}"     # a new name each time: never writes over a file in use
    (DATA / fn).write_bytes(data)
    (DATA / "alert_sound.json").write_text(json.dumps({"name": name, "file": fn}), encoding="utf-8")
    _drop_old_sounds(keep=fn)
    _sound_changed()
    return {"ok": True, "name": name}


@route("POST", "/api/sound/reset")
def api_sound_reset(q, body):
    (DATA / "alert_sound.json").write_text(json.dumps({"default": True}), encoding="utf-8")
    _drop_old_sounds()
    _sound_changed()
    return {"ok": True, "custom": bool(custom_sound())}


@route("GET", "/api/state")
def api_state(q, body):
    return {**CORE.state, "version": __version__, "data_dir": str(DATA), "clients": CORE.clients}


@route("POST", "/api/plan")
def api_plan(q, body):
    try:
        data = normalize_data(body["data"])
        if body.get("mode") == "resume":
            data["_resume"] = True
        return {"ok": True, "plan": plan_summary(E.build_plan(data)), "data": data}
    except (E.DataError, KeyError) as e:
        return {"ok": False, "error": str(e)}


def free_port() -> int:
    import socket
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@route("POST", "/api/open_browser")
def api_open_browser(q, body):
    CORE.start_worker()
    s = load_settings()
    if not CORE.state.get("browser"):
        CORE.debug_port = free_port()
    try:
        app_port = int((DATA / "app.port").read_text())
    except Exception:
        app_port = 8765
    s.update(_debug_port=getattr(CORE, "debug_port", 0), _app_origin=f"http://127.0.0.1:{app_port}")
    CORE.send({"cmd": "open_browser", "settings": s})
    return {"ok": True, "window": s.get("browser_view", "outside")}


@route("POST", "/api/client_log")
def api_client_log(q, body):
    """A line from the panel for the Live run log (e.g. Pivot tab sizes, to fix click positions)."""
    CORE.publish({"type": "log", "line": str(body.get("line") or "")[:400]})
    return {"ok": True}


@route("POST", "/api/browser_window")
def api_browser_window(q, body):
    """Switch between its own window and inside the app: the browser closes and opens again the other way (your Pivot
    login is kept). Never moves windows around: that went wrong on Windows (stuck off-screen, wrong scaling)."""
    where = "inside" if body.get("where") == "inside" else "outside"
    save_settings({"browser_view": where})
    reopened = False
    st = CORE.state
    busy = st.get("job") == "running" or (st.get("sync") or {}).get("state") == "running"
    if CORE.alive() and st.get("browser") and busy:
        # a run uses the browser: never close it. Going "outside": show the window now (it reopens normally next time)
        if where == "outside":
            CORE.send({"cmd": "unpark"})
        return {"ok": True, "window": where, "reopened": False, "later": where == "inside"}
    if CORE.alive() and CORE.state.get("browser"):
        CORE.send({"cmd": "close_browser"})
        CORE.state["browser"] = False
        api_open_browser(q, {})
        reopened = True
    return {"ok": True, "window": where, "reopened": reopened}


@route("GET", "/api/pivotview")
def api_pivotview(q, body):
    """Tabs of the Pivot browser, for the app's Pivot tab (it then talks to the tab directly)."""
    port = getattr(CORE, "debug_port", 0)
    out = {"port": port, "window": load_settings().get("browser_view", "outside"), "browser": CORE.state.get("browser"),
           "link": getattr(CORE, "viewlink", None),
           "headless": bool(load_settings().get("headless")), "pages": []}
    if not port or not CORE.state.get("browser"):
        return out
    import urllib.request
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))      # local: never via a proxy
        with opener.open(f"http://127.0.0.1:{port}/json/list", timeout=2) as r:
            for t in json.loads(r.read().decode("utf-8")):
                if t.get("type") == "page" and not str(t.get("url", "")).startswith("devtools://"):
                    out["pages"].append({"id": t["id"], "title": t.get("title", ""), "url": t.get("url", ""),
                                         "ws": t.get("webSocketDebuggerUrl", "")})
    except Exception as e:
        out["error"] = str(e)
    return out


@route("POST", "/api/close_browser")
def api_close_browser(q, body):
    if CORE.alive():
        CORE.send({"cmd": "close_browser"})
    return {"ok": True}


# ----------------------------------------------------------------------------- notes on work orders

@route("POST", "/api/calendar/note")
def api_cal_note(q, body):
    STORE.set_note(str(body.get("doc") or ""), str(body.get("note") or ""))
    CORE.publish({"type": "calendar", "state": "updated"})
    return {"ok": True}


# ----------------------------------------------------------------------------- undo the last Items run

LAST_ITEMS = DATA / "last_items.json"


def remember_created_items(ev):
    made = [r["name"] for r in (ev.get("results") or []) if r.get("result") == "created" and r.get("name")]
    if made:
        LAST_ITEMS.write_text(json.dumps({"when": time.strftime("%Y-%m-%d %H:%M"), "items": made}, indent=1), encoding="utf-8")


@route("GET", "/api/items/last")
def api_items_last(q, body):
    try:
        return json.loads(LAST_ITEMS.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"when": None, "items": []}


@route("POST", "/api/items/undo")
def api_items_undo(q, body):
    if CORE.state["job"] == "running":
        return {"ok": False, "error": "a job is already running"}
    if not CORE.alive() or not CORE.state["browser"]:
        return {"ok": False, "error": "Open the Pivot browser first."}
    last = api_items_last(q, body)
    names = [n for n in last.get("items", []) if n in set(body.get("names") or last.get("items", []))]
    if not names:
        return {"ok": False, "error": "Nothing to undo."}
    CORE.send({"cmd": "delete_items", "names": names, "auto": bool(body.get("auto")), "settings": load_settings()})
    return {"ok": True, "names": names}


@route("POST", "/api/items/rename_plan")
def api_items_rename_plan(q, body):
    """Preview: old -> new names for a template + flavour (to another template and/or flavour)."""
    from . import items as I
    try:
        T = {t["name"]: t for t in I.load_templates(DATA)}
        a, b = T.get(body.get("from") or ""), T.get(body.get("to") or body.get("from") or "")
        if not a or not b:
            return {"ok": False, "error": "Pick the templates."}
        return {"ok": True, "pairs": I.rename_plan(a, body.get("flavour") or "", b, body.get("new_flavour") or "")}
    except I.TemplateError as e:
        return {"ok": False, "error": str(e)}


@route("POST", "/api/items/rename")
def api_items_rename(q, body):
    from . import items as I
    if CORE.state["job"] == "running":
        return {"ok": False, "error": "a job is already running"}
    if not CORE.alive() or not CORE.state["browser"]:
        return {"ok": False, "error": "Open the Pivot browser first."}
    pairs = I.clean_pairs(body.get("pairs"))
    if not pairs:
        return {"ok": False, "error": "Nothing to rename (give old and new names that differ)."}
    CORE.send({"cmd": "rename_items", "pairs": pairs, "auto": bool(body.get("auto")), "settings": load_settings()})
    return {"ok": True, "pairs": pairs}


def renamed_items(ev):
    """Keep the "Last Items run" list (Undo) right when its items get renamed."""
    try:
        m = {r["old"]: r["name"] for r in (ev.get("results") or []) if str(r.get("result", "")).startswith("renamed")}
        if not m:
            return
        last = json.loads(LAST_ITEMS.read_text(encoding="utf-8"))
        last["items"] = [m.get(n, n) for n in last.get("items", [])]
        LAST_ITEMS.write_text(json.dumps(last, indent=1), encoding="utf-8")
    except (OSError, ValueError, KeyError):
        pass


def forget_deleted_items(deleted):
    try:
        last = json.loads(LAST_ITEMS.read_text(encoding="utf-8"))
        last["items"] = [n for n in last.get("items", []) if n not in set(deleted)]
        LAST_ITEMS.write_text(json.dumps(last, indent=1), encoding="utf-8")
    except (OSError, ValueError):
        pass


# ----------------------------------------------------------------------------- phone: commands and daily summary

PHONE_STATE = DATA / "phone_state.json"
COMMANDS = ("help", "status", "today", "stuck", "waiting", "wo", "find", "sync", "auto", "ask", "mode", "update", "restart")


def _phone_state() -> dict:
    try:
        return json.loads(PHONE_STATE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def phone_restart() -> str:
    """Phone command "restart": restart the app (closes the Pivot browser). Replies before and when it is back."""
    from . import phone_alerts as P
    st = CORE.state
    if st.get("job") == "running" or st.get("pending_ask") or (st.get("sync") or {}).get("state") == "running":
        return "Busy: a run or sync is going on. Send  restart  again when it is done (or stop the run first)."
    s = load_settings()
    P.send(s.get("al_server"), s.get("al_topic"), "Restarting Pivot Bot (the Pivot browser closes). I will message when it is back.", "reply")
    state = _phone_state()
    state["update"] = {"from": __version__, "to": __version__, "since": getattr(CORE, "phone_msg_id", None), "ts": time.time()}
    PHONE_STATE.write_text(json.dumps(state), encoding="utf-8")
    CORE.publish({"type": "log", "line": "Restarting (asked from the phone)..."})
    _restart_later()
    return ""


def phone_update() -> str:
    """Phone command "update": install the newest version and restart. Replies before the restart itself."""
    from . import phone_alerts as P
    s = load_settings()
    url = s.get("update_url")
    if not url:
        return "No update link is set in the app (Updates tab)."
    st = CORE.state
    if st.get("job") == "running" or st.get("pending_ask") or (st.get("sync") or {}).get("state") == "running":
        return "Busy: a run or sync is going on. Send  update  again when it is done."
    P.send(s.get("al_server"), s.get("al_topic"), f"Got it: checking for updates (you have v{__version__})...", "reply")
    try:
        r = U.check(url)
    except U.UpdateError as e:
        return f"Could not check for updates: {e}"
    if not r.get("available"):
        return f"Already up to date (v{__version__})."
    P.send(s.get("al_server"), s.get("al_topic"), f"Updating v{__version__} -> v{r['latest']}"
           + (f"\n{str(r.get('notes') or '')[:300]}" if r.get("notes") else "")
           + "\nThe app restarts; I will message when it is back.", "reply")
    state = _phone_state()
    state["update"] = {"from": __version__, "to": r["latest"], "since": getattr(CORE, "phone_msg_id", None), "ts": time.time()}
    PHONE_STATE.write_text(json.dumps(state), encoding="utf-8")
    try:
        data = r.get("_zip") or U.fetch(r["zip_url"])
    except U.UpdateError as e:
        data, err = None, str(e)
    res = _install(data, r.get("sha256")) if data else {"ok": False, "error": err}
    if not res.get("ok"):
        state.pop("update", None)
        PHONE_STATE.write_text(json.dumps(state), encoding="utf-8")
        return "Update failed: " + str(res.get("error"))
    CORE.publish({"type": "log", "line": f"Updating to v{r['latest']} (asked from the phone). Restarting..."})
    return ""


def switch_mode(auto: bool, by: str = "") -> str:
    """Ask <-> Auto for the run going on now. Returns "" when done, else why not."""
    st = CORE.state
    if st.get("job") != "running" or not CORE.alive():
        return "No run is going on."
    CORE.send({"cmd": "mode", "auto": bool(auto), "by": by})
    return ""


def wo_line(it) -> str:
    bits = [it["doc"], re.sub(r"^\S+\s+[—–]\s+", "", it.get("item") or ""), it.get("step") or it.get("status") or ""]
    if it.get("stuck"):
        bits.append(f"STUCK {int(it.get('days_on_step') or 0)}d")
    if it.get("note"):
        bits.append("note: " + it["note"])
    return " · ".join(b for b in bits if b)


def cal_items():
    snap = STORE.snapshot(float(load_settings().get("stuck_days") or 0))
    return [it for it in snap["items"] if not it.get("void")]


def summary_text() -> str:
    today = time.strftime("%Y-%m-%d")
    items = cal_items()
    t = [it for it in items if it.get("date") == today]
    done = [it for it in t if it.get("complete")]
    open_ = [it for it in items if not it.get("complete") and it.get("date") and it["date"] <= today]
    stuck = [it for it in items if it.get("stuck")]
    w = getattr(CORE, "waiting", None)
    lines = [f"Today: {len(t)} work order(s), {len(done)} done."]
    if open_:
        lines.append(f"Open ({len(open_)}):")
        lines += ["- " + wo_line(it) for it in sorted(open_, key=lambda x: x["date"], reverse=True)[:8]]
    if stuck:
        lines.append(f"Stuck ({len(stuck)}):")
        lines += ["- " + wo_line(it) for it in stuck[:6]]
    lines.append("Waiting for materials: " + (f"{w['text']} ({int((time.time() - w['since']) / 60)} min)" if w else "nothing"))
    return "\n".join(lines)


def command_word(text: str) -> str:
    """'Update.' / 'UPDATE!' / 'update' -> 'update' (phone keyboards add capitals and full stops)."""
    words = str(text or "").strip().split()
    return re.sub(r"[^\w]", "", words[0]).lower() if words else ""


def answer_command(text: str) -> str:
    words = text.strip().split()
    cmd, rest = command_word(text), " ".join(words[1:])
    st = CORE.state
    if cmd == "help":
        return ("Commands: status · today · stuck · waiting · wo <number> · find <words> · sync · auto · ask · update · restart\n"
                "e.g.  wo 110050   or   find mango cutting\n"
                "auto / ask switch the run going on now (auto = no questions before saving).\n"
                "update installs the newest version and restarts the app; restart just restarts it.")
    if cmd == "update":
        return phone_update()
    if cmd == "restart":
        return phone_restart()
    if cmd in ("auto", "ask", "mode"):
        if cmd == "mode":
            return ("Run going on in " + ("AUTO" if st.get("auto") else "ASK") + " mode. Send  auto  or  ask  to switch."
                    if st.get("job") == "running" else "No run is going on.")
        why = switch_mode(cmd == "auto", "from the phone")
        if why:
            return why
        return ("Switched to AUTO: the bot goes on without asking before saves." if cmd == "auto" else
                "Switched to ASK: the bot asks before each save again (answer on the PC).") + (
                "\nA question is open on the PC right now: it still needs an answer." if st.get("pending_ask") else "")
    if cmd == "status":
        ask = st.get("pending_ask")
        bits = ["Pivot browser " + ("open" if st.get("browser") else "closed"),
                ("running in " + ("AUTO" if st.get("auto") else "ASK") + " mode: " + (getattr(CORE, "last_line", "") or "a job"))
                if st.get("job") == "running" else "bot idle"]
        if ask:
            bits.append("WAITING FOR YOU: " + str(ask.get("text") or "").split("\n")[0][:200])
        w = getattr(CORE, "waiting", None)
        if w:
            bits.append(f"waiting for materials: {w['text']}")
        bits.append(f"last sync {STORE.data.get('last_sync') or 'never'}")
        return "\n".join(bits)
    if cmd == "today":
        return summary_text()
    if cmd == "stuck":
        s = [it for it in cal_items() if it.get("stuck")]
        return ("Stuck:\n" + "\n".join("- " + wo_line(it) for it in s[:12])) if s else "Nothing is stuck."
    if cmd == "waiting":
        w = getattr(CORE, "waiting", None)
        return f"Waiting for materials: {w['text']} ({int((time.time() - w['since']) / 60)} min)" if w else "Nothing is waiting for materials."
    if cmd == "wo":
        if not rest:
            return "Which one? e.g.  wo 110050"
        hits = [it for it in cal_items() if rest.lower() in it["doc"].lower()]
        if not hits:
            return f"No work order matching {rest}. (Synced: {STORE.data.get('last_sync') or 'never'})"
        it = hits[0]
        return (f"{it['doc']} ({it.get('date') or 'no date'})\n{it.get('item') or ''}\nStatus: {it.get('status') or '?'}"
                + (f"\nStep: {it['step']}" if it.get("step") else "")
                + (f"\nOn this step for {it.get('days_on_step')} days" + (" (STUCK)" if it.get("stuck") else "") if it.get("days_on_step") else "")
                + (f"\nNote: {it['note']}" if it.get("note") else ""))
    if cmd == "find":
        ws = rest.lower().split()
        if not ws:
            return "Find what? e.g.  find mango cutting"
        hits = [it for it in cal_items() if all(w in " ".join(str(it.get(k) or "") for k in ("doc", "item", "bom", "status", "step", "date", "note")).lower() for w in ws)]
        hits.sort(key=lambda x: x.get("date") or "", reverse=True)
        return (f"Found {len(hits)}:\n" + "\n".join(f"- {it.get('date') or '?'} " + wo_line(it) for it in hits[:10])) if hits else f"Nothing found for: {rest}"
    if cmd == "sync":
        if not CORE.alive() or not st.get("browser"):
            return "Cannot sync: the Pivot browser is closed on the PC."
        if st.get("job") == "running" or (st.get("sync") or {}).get("state") == "running":
            return "Busy right now: try again in a few minutes."
        CORE.sync_reply = True
        CORE.send({"cmd": "sync_list", "settings": load_settings()})
        return "Syncing the calendar now. I will send the result."
    return ""


def phone_loop():
    """Every 10 s: answer commands sent to the alert channel from the phone; send the daily summary once a day."""
    from . import phone_alerts as P
    # where we are in the channel: a TIME, not a message id (an id ntfy no longer has made it answer "nothing new"
    # forever). A small overlap + the ids already seen make sure no message is missed or answered twice.
    since_ts = int(time.time()) - 30
    seen = collections.deque(maxlen=500)
    last_fail_note = 0.0
    last_flush = 0.0
    upd = _phone_state().get("update")                  # restarted by the phone's "update": say how it went
    while True:
        time.sleep(10)
        try:
            s = load_settings()
            if upd:
                if time.time() - float(upd.get("ts") or 0) < 1800:
                    since_ts = int(float(upd.get("ts") or time.time()))   # do not read the "update" message again
                    if upd.get("since"):
                        seen.append(upd["since"])
                    if s.get("al_on"):
                        ok = __version__ == upd.get("to")
                        P.send(s.get("al_server"), s.get("al_topic"), f"Pivot Bot is back: now v{__version__}." if ok else
                               f"Pivot Bot is back but still v{__version__} (the update to v{upd.get('to')} did not take). "
                               "Check the Updates tab on the PC.", "reply")
                state = _phone_state()
                state.pop("update", None)
                PHONE_STATE.write_text(json.dumps(state), encoding="utf-8")
                upd = None
            if not s.get("al_on") or not P.clean_topic(s.get("al_topic")):
                since_ts = int(time.time()) - 30
                continue
            if P.OUTBOX and time.time() - last_flush > 60:      # alerts that could not be sent: try again
                last_flush = time.time()
                n = P.flush_outbox()
                if n:
                    CORE.publish({"type": "log", "line": f"Phone: the connection is back, sent {n} delayed alert(s)"})
            if s.get("al_cmds"):
                started = int(time.time())
                msgs = P.read_since(s.get("al_server"), s.get("al_topic"), str(max(0, since_ts - 5)))
                if msgs is None:
                    if time.time() - last_fail_note > 600:
                        last_fail_note = time.time()
                        CORE.publish({"type": "log", "line": "Phone commands: cannot read the ntfy channel right now (no internet, or ntfy is busy). Trying again every 10 s."})
                    msgs = []
                else:
                    since_ts = started
                for m in msgs:
                    if m.get("id") in seen:
                        continue
                    seen.append(m.get("id"))
                    text = str(m.get("message") or "").strip()
                    if m.get("id") in P.SENT_IDS or m.get("title") or not text:
                        continue                              # our own messages (they always have a title)
                    if command_word(text) not in COMMANDS:
                        continue
                    CORE.phone_msg_id = m.get("id")
                    try:
                        reply = answer_command(text)
                    except Exception as e:                  # never stay silent: say what went wrong
                        reply = f"Could not do '{text[:40]}': {type(e).__name__}: {str(e)[:200]}"
                    if reply:
                        CORE.publish({"type": "log", "line": f"Phone asked: {text[:60]}"})
                        P.send(s.get("al_server"), s.get("al_topic"), reply, "reply")
            if s.get("al_daily"):
                hhmm = str(s.get("al_daily_time") or "18:00")
                try:
                    state = json.loads(PHONE_STATE.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    state = {}
                today = time.strftime("%Y-%m-%d")
                if time.strftime("%H:%M") >= hhmm and state.get("daily") != today:
                    ok, _ = P.send(s.get("al_server"), s.get("al_topic"), summary_text(), "daily")
                    if ok:
                        state["daily"] = today
                        PHONE_STATE.write_text(json.dumps(state), encoding="utf-8")
        except Exception:
            pass


# ----------------------------------------------------------------------------- calendar: sync by itself

def auto_sync_loop():
    """Every N minutes (Settings, 0 = off) sync the calendar while the Pivot browser is open and the bot is idle."""
    last_auto = time.time()
    while True:
        time.sleep(30)
        try:
            s = load_settings()
            every = float(s.get("cal_auto_min") or 0) * 60
            st = CORE.state
            if every <= 0 or not CORE.alive() or not st.get("browser") or st.get("job") == "running" \
                    or st.get("pending_ask") or (st.get("sync") or {}).get("state") == "running":
                continue
            try:
                last = time.mktime(time.strptime(STORE.data.get("last_sync") or "", "%Y-%m-%d %H:%M"))
            except (ValueError, TypeError):
                last = 0
            if time.time() - max(last, last_auto) < every:
                continue
            last_auto = time.time()
            CORE.publish({"type": "log", "line": f"Calendar: syncing by itself (every {every / 60:.0f} min, see Settings)"})
            CORE.send({"cmd": "sync_list", "settings": s})
        except Exception:
            pass


# ----------------------------------------------------------------------------- recent values (suggestions)

RECENT_KINDS = ("flavour", "base_bom", "bom_code", "item", "wo_bom")


def load_recent() -> dict:
    try:
        r = json.loads((DATA / "recent.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        r = {}
    return {k: [v for v in r.get(k, []) if isinstance(v, str)] for k in RECENT_KINDS}


def remember(**values):
    """Newest first, no duplicates (any capitals), 25 per kind. Kept in pivot_data/recent.json (survives updates)."""
    r = load_recent()
    for k, v in values.items():
        v = re.sub(r"\s+", " ", str(v or "")).strip()
        if k in r and v:
            r[k] = [v] + [x for x in r[k] if x.lower() != v.lower()][:24]
    try:
        (DATA / "recent.json").write_text(json.dumps(r, indent=1), encoding="utf-8")
    except OSError:
        pass


@route("POST", "/api/phone/test")
def api_phone_test(q, body):
    from . import phone_alerts as P
    s = load_settings()
    ok, msg = P.send(body.get("al_server") or s.get("al_server"), body.get("al_topic") or s.get("al_topic"),
                     "Test alert: phone alerts work.")
    return {"ok": ok, "message": msg}


@route("GET", "/api/phone/topic")
def api_phone_topic(q, body):
    from . import phone_alerts as P
    return {"topic": P.new_topic()}


@route("GET", "/api/recent")
def api_recent(q, body):
    return load_recent()


@route("POST", "/api/run")
def api_run(q, body):
    if CORE.state["job"] == "running":
        return {"ok": False, "error": "a job is already running"}
    try:
        data = normalize_data(body["data"])
        if body.get("mode") == "resume":
            data["_resume"] = True
        E.build_plan(data)
    except (E.DataError, KeyError) as e:
        return {"ok": False, "error": str(e)}
    if data.get("production_item"):
        remember(item=data.get("production_item"), wo_bom=data.get("bom"))
    CORE.send({"cmd": "run", "mode": body.get("mode", "new"), "auto": bool(body.get("auto")), "data": data,
               "settings": load_settings(), "config": {"processes": [{k: p[k] for k in ("name", "optional", "machine")} for p in E.PROCESSES],
                                                       "rules": {k: dict(v) for k, v in E.RULES_CFG.items()}}})
    return {"ok": True}


@route("GET", "/api/item_templates")
def api_item_templates(q, body):
    from . import items as I
    return I.load_templates(DATA)


@route("POST", "/api/item_templates")
def api_item_templates_save(q, body):
    from . import items as I
    try:
        return {"ok": True, "templates": I.save_templates(DATA, body.get("templates") or [])}
    except I.TemplateError as e:
        return {"ok": False, "error": str(e)}


@route("POST", "/api/items/preview")
def api_items_preview(q, body):
    from . import items as I
    try:
        return {"ok": True, "items": I.plan_items(body.get("template") or {}, body.get("flavour", ""))}
    except I.TemplateError as e:
        return {"ok": False, "error": str(e)}


@route("POST", "/api/items/run")
def api_items_run(q, body):
    from . import items as I
    if CORE.state["job"] == "running":
        return {"ok": False, "error": "a job is already running"}
    if not CORE.alive() or not CORE.state["browser"]:
        return {"ok": False, "error": "Open the Pivot browser first."}
    try:
        its = I.plan_items(body.get("template") or {}, body.get("flavour", ""))
    except I.TemplateError as e:
        return {"ok": False, "error": str(e)}
    remember(flavour=I.nice_flavour(body.get("flavour", "")))
    CORE.send({"cmd": "create_items", "items": its, "auto": bool(body.get("auto")), "settings": load_settings()})
    return {"ok": True, "items": its}


@route("GET", "/api/bom_rules")
def api_bom_rules(q, body):
    from . import boms as B
    return B.load_rules(DATA)


@route("POST", "/api/bom_rules")
def api_bom_rules_save(q, body):
    from . import boms as B
    try:
        return {"ok": True, "rules": B.save_rules(DATA, body.get("rules") or [])}
    except ValueError as e:
        return {"ok": False, "error": str(e)}


@route("POST", "/api/boms/run")
def api_boms_run(q, body):
    if CORE.state["job"] == "running":
        return {"ok": False, "error": "a job is already running"}
    if not CORE.alive() or not CORE.state["browser"]:
        return {"ok": False, "error": "Open the Pivot browser first."}
    req = {k: str(body.get(k) or "").strip() for k in ("base", "flavour", "code")}
    missing = [n for k, n in (("base", "base BOM"), ("flavour", "new flavour")) if not req[k]]
    if missing:
        return {"ok": False, "error": "Fill in: " + ", ".join(missing)}
    items = None
    if body.get("make_items"):                       # new flavour in one go: the items first, then the BOM
        from . import items as I
        try:
            items = I.plan_items(body.get("template") or {}, req["flavour"])
        except I.TemplateError as e:
            return {"ok": False, "error": str(e)}
    from . import items as I
    remember(flavour=I.nice_flavour(req["flavour"]), base_bom=req["base"], bom_code=req["code"])
    from . import boms as B
    req["rules"] = B.load_rules(DATA)
    CORE.send({"cmd": "make_bom", "req": req, "items": items, "auto": bool(body.get("auto")), "settings": load_settings()})
    return {"ok": True}


@route("POST", "/api/packing/run")
def api_packing_run(q, body):
    if CORE.state["job"] == "running":
        return {"ok": False, "error": "a job is already running"}
    if not CORE.alive() or not CORE.state["browser"]:
        return {"ok": False, "error": "Open the Pivot browser first."}
    from . import packing as P
    if body.get("finish"):                          # finish the packing work order open in the Pivot browser
        q = str(body.get("qty") or "").strip()
        if q and (P.B.to_number(q) or 0) <= 0:
            return {"ok": False, "error": f"Packed quantity '{q}' is not a number above 0"}
        kg = str(body.get("bites_kg") or "").strip()
        if kg and (P.B.to_number(kg) or 0) <= 0:
            return {"ok": False, "error": f"Bites used '{kg}' is not a number of kg above 0"}
        CORE.send({"cmd": "packing", "req": {"finish": True, "qty": q, "bites_kg": kg}, "auto": bool(body.get("auto")), "settings": load_settings()})
        return {"ok": True}
    req = {k: str(body.get(k) or "").strip() for k in ("flavour", "size", "base", "base_size", "code", "qty", "date", "bites", "steps",
                                               "bites_kg", "brand", "base_brand", "batch")}
    try:
        req["base_size"] = P.nice_size(req["base_size"] or P.DEFAULT_BASE_SIZE)
        req["size"] = P.nice_size(req["size"] or req["base_size"])
        if req["date"]:
            E.parse_date(req["date"])
    except (P.SizeError, E.DataError) as e:
        return {"ok": False, "error": str(e)}
    if req["size"] == req["base_size"] and not req["flavour"] and not req["brand"]:
        return {"ok": False, "error": f"Fill in the flavour, brand or another size than {req['size']}: the base BOM is already for that"}
    if req["qty"] and (P.B.to_number(req["qty"]) or 0) <= 0:
        return {"ok": False, "error": f"Packed quantity '{req['qty']}' is not a number above 0"}
    if req["bites_kg"] and (P.B.to_number(req["bites_kg"]) or 0) <= 0:
        return {"ok": False, "error": f"Bites used '{req['bites_kg']}' is not a number of kg above 0"}
    from . import items as I
    remember(base_bom=req["base"], flavour=I.nice_flavour(req["flavour"]))
    CORE.send({"cmd": "packing", "req": req, "auto": bool(body.get("auto")), "settings": load_settings()})
    return {"ok": True}


@route("POST", "/api/packing/list")
def api_packing_list(q, body):
    """Packing list: rows pasted from Excel (Date, Batch, Flavour, Pack size, Packed, Bites kg, Brand), run one by one."""
    from . import packing as P
    try:
        rows = P.parse_list(body.get("text") or "")
    except E.DataError as e:
        return {"ok": False, "error": str(e)}
    try:
        start = int(str(body.get("start") or "1").strip() or 1)
    except ValueError:
        return {"ok": False, "error": "Start from row must be a whole number"}
    if not 1 <= start <= len(rows):
        return {"ok": False, "error": f"Start from row must be 1 to {len(rows)}"}
    if body.get("check"):
        return {"ok": True, "rows": rows}
    if CORE.state["job"] == "running":
        return {"ok": False, "error": "a job is already running"}
    if not CORE.alive() or not CORE.state["browser"]:
        return {"ok": False, "error": "Open the Pivot browser first."}
    CORE.send({"cmd": "packing_list", "rows": rows, "start": start, "auto": bool(body.get("auto")), "settings": load_settings()})
    return {"ok": True, "rows": len(rows)}


@route("GET", "/api/packing/preset")
def api_packing_preset(q, body):
    """The first packing list shipped with an update that this app has not offered yet (see packing.presets)."""
    from . import packing as P
    f = DATA / "packing_presets_seen.json"
    try:
        seen = set(json.loads(f.read_text(encoding="utf-8"))) if f.exists() else set()
    except ValueError:
        seen = set()
    for p in P.presets():
        if p["id"] in seen:
            continue
        try:
            n = len(P.parse_list(p["text"]))
        except E.DataError as e:
            return {"ok": False, "error": f"packing list {p['id']}: {e}"}
        return {"ok": True, "id": p["id"], "title": p["title"], "text": p["text"], "rows": n}
    return {"ok": True, "id": ""}


@route("POST", "/api/packing/preset_seen")
def api_packing_preset_seen(q, body):
    f = DATA / "packing_presets_seen.json"
    try:
        seen = json.loads(f.read_text(encoding="utf-8")) if f.exists() else []
    except ValueError:
        seen = []
    if body.get("id") and body["id"] not in seen:
        seen.append(body["id"])
        f.write_text(json.dumps(seen), encoding="utf-8")
    return {"ok": True}


# ----------------------------------------------------------------------------- orders waiting for materials

def note_materials(kind, text):
    """pivot_data/materials_waiting.json: one entry per requisition, with the words of the phone alert. Claude sends each
    new one once to the store's WhatsApp chat; the bot itself has no WhatsApp."""
    m = re.search(r"(WO-\d{4}-\d+) OP-\d+ (.+?): materials.*", text, re.S)
    if kind not in ("materials", "materials_ok") or not m:
        return
    f, now = DATA / "materials_waiting.json", time.strftime("%Y-%m-%d %H:%M")
    try:
        rec = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        rec = {}
    if kind == "materials":
        key = f"{m.group(1)} {E.find_requisition(text) or m.group(2)}"
        if key in rec and not rec[key]["approved"]:
            return
        rec[key] = {"wo": m.group(1), "step": m.group(2), "text": m.group(0), "since": now, "approved": ""}
    else:
        for e in rec.values():
            if (e["wo"], e["step"]) == (m.group(1), m.group(2)) and not e["approved"]:
                e["approved"] = now
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(rec, indent=1, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, f)


# ----------------------------------------------------------------------------- WhatsApp forms

@route("GET", "/api/forms")
def api_forms(q, body):
    return {"ok": True, "forms": [dict(e, key=k) for k, e in FORMS.refresh().items()], "folder": str(FORMS.dir),
            "auto": bool(load_settings().get("forms_auto"))}


def start_form(batch, auto) -> str:
    """Make or go on with this form's work order. -> why it could not start, or ''."""
    if CORE.state["job"] == "running":
        return "a job is already running"
    if not CORE.alive() or not CORE.state["browser"]:
        return "Open the Pivot browser first."
    s = load_settings()
    if auto and s.get("forms_auto"):                 # it comes back to this one, so do not keep the others waiting
        s["wait_minutes"] = F.WAIT_MINUTES
    try:
        j = FORMS.begin(batch)
    except E.DataError as e:
        return str(e)
    try:
        CORE.send({"cmd": "form", "batch": batch, "wo": j["wo"], "data": j["data"], "auto": auto, "settings": s,
                   "config": current_config()})
    except Exception as e:
        FORMS.settle()
        return str(e)
    return ""


@route("POST", "/api/forms/run")
def api_forms_run(q, body):
    why = start_form(str(body.get("batch") or ""), bool(body.get("auto")))
    return {"ok": not why, "error": why}


@route("POST", "/api/forms/link")
def api_forms_link(q, body):
    """You looked in Pivot: the batch's work order number, or '' when there is none."""
    try:
        FORMS.link(str(body.get("batch") or ""), body.get("wo"))
    except E.DataError as e:
        return {"ok": False, "error": str(e)}
    return {"ok": True}


def forms_loop():
    """Start approved forms by itself while the bot is idle (switch on the Forms tab), opening the Pivot browser if needed."""
    opened = 0
    while True:
        time.sleep(10)
        try:
            st = CORE.state
            if not load_settings().get("forms_auto") or st["job"] == "running" or st.get("pending_ask") \
                    or (st.get("sync") or {}).get("state") == "running":
                continue
            batch = FORMS.next_ready(min_age=3)      # not a file that is still being written
            if not batch:
                continue
            if not CORE.alive() or not st["browser"]:
                if time.time() - opened > 300:
                    opened = time.time()
                    CORE.publish({"type": "log", "line": f"Forms: {batch} is approved, opening the Pivot browser"})
                    api_open_browser({}, {})
                continue
            CORE.publish({"type": "log", "line": f"Forms: starting batch {batch}"})
            why = start_form(batch, True)
            if why:
                CORE.publish({"type": "log", "line": f"Forms: {batch} not started: {why}"})
        except Exception as e:
            print(f"forms: {type(e).__name__}: {e}", flush=True)


@route("POST", "/api/answer")
def api_answer(q, body):
    CORE.send({"cmd": "answer", "id": body["id"], "value": body.get("value", "")})
    CORE.close_pending()
    return {"ok": True}


@route("POST", "/api/stop")
def api_stop(q, body):
    if CORE.alive():
        CORE.send({"cmd": "stop"})
        CORE.publish({"type": "log", "line": "Stop requested: finishing the current click, then stopping..."})
    return {"ok": True}


@route("POST", "/api/force_stop")
def api_force_stop(q, body):
    CORE.force_stop()
    return {"ok": True}


@route("POST", "/api/goto")
def api_goto(q, body):
    CORE.send({"cmd": "goto", "url": body.get("url", "")})
    return {"ok": True}


# ----------------------------------------------------------------------------- debug files -> clipboard

def debug_files(run_dir) -> list:
    """The newest debug bundle of a run (screenshot, page, controls) + its run.log."""
    d = Path(run_dir) if run_dir else None
    if d is not None and not d.is_absolute():
        d = DATA / d
    if d is None or not d.is_dir():
        return []
    bundles = sorted({re.match(r"(debug\d+)", f.name).group(1) for f in d.glob("debug*") if re.match(r"debug\d+", f.name)})
    files = sorted(d.glob(bundles[-1] + "*")) if bundles else []
    if (d / "run.log").exists():
        files.append(d / "run.log")
    return files


def copy_files_to_clipboard(files) -> str:
    """Put the files on the clipboard (Windows), ready to paste into a chat. Returns '' or the reason it failed."""
    if os.name != "nt":
        return "copying files to the clipboard only works on Windows"
    paths = ",".join("'" + str(f).replace("'", "''") + "'" for f in files)
    r = subprocess.run(["powershell", "-NoProfile", "-STA", "-Command", f"Set-Clipboard -Path {paths}"],
                       capture_output=True, text=True, timeout=30, **NOWIN)
    return "" if r.returncode == 0 else (r.stderr or "PowerShell failed").strip()[:300]


def copy_debug(run_dir) -> dict:
    files = debug_files(run_dir)
    if not files:
        return {"type": "clipboard", "ok": False, "error": "no debug files for this run"}
    try:
        err = copy_files_to_clipboard(files)
    except Exception as e:
        err = str(e)
    return {"type": "clipboard", "ok": not err, "error": err, "files": [f.name for f in files],
            "folder": str(files[0].parent)}


@route("POST", "/api/copy_debug")
def api_copy_debug(q, body):
    d = body.get("run_dir") or getattr(CORE, "last_run_dir", None)
    if not d:
        runs = sorted((DATA / "runs").glob("*"), key=lambda p: p.stat().st_mtime) if (DATA / "runs").exists() else []
        d = str(runs[-1]) if runs else None
    ev = copy_debug(d)
    CORE.publish(ev)
    return {"ok": ev["ok"], "error": ev.get("error", "")}


@route("POST", "/api/probe")
def api_probe(q, body):
    CORE.send({"cmd": "probe"})
    return {"ok": True}


@route("POST", "/api/import_text")
def api_import_text(q, body):
    try:
        return {"ok": True, "data": E.parse_text_content(body.get("text", ""))}
    except E.DataError as e:
        return {"ok": False, "error": str(e)}


@route("POST", "/api/export_text")
def api_export_text(q, body):
    try:
        return {"ok": True, "text": E.data_to_text(normalize_data(body["data"]))}
    except (E.DataError, KeyError) as e:
        return {"ok": False, "error": str(e)}


@route("GET", "/api/settings")
def api_get_settings(q, body):
    return load_settings()


@route("POST", "/api/settings")
def api_set_settings(q, body):
    r = save_settings(body)
    if "idle_close_min" in body and CORE.alive():
        CORE.send({"cmd": "idle_close", "min": load_settings().get("idle_close_min") or 0})
    return r


@route("GET", "/api/templates")
def api_templates(q, body):
    out = []
    for f in sorted(templates_dir().glob("*.json")):
        try:
            cfg = json.loads(f.read_text(encoding="utf-8")).get("config") or {}
        except (OSError, ValueError):
            cfg = {}
        out.append({"name": f.stem, "mtime": f.stat().st_mtime, "steps": [p.get("name") for p in cfg.get("processes") or []]})
    return out


@route("POST", "/api/templates/save")
def api_tpl_save(q, body):
    name = safe_name(body.get("name"))
    data = dict(body["data"])
    data.setdefault("config", current_config())          # the process list and rules go with the template
    (templates_dir() / f"{name}.json").write_text(json.dumps(data, indent=2), encoding="utf-8")
    return {"ok": True, "name": name}


@route("GET", "/api/templates/load")
def api_tpl_load(q, body):
    f = templates_dir() / f"{safe_name(q.get('name', [''])[0])}.json"
    return {"ok": f.exists(), "data": json.loads(f.read_text(encoding="utf-8")) if f.exists() else None}


@route("POST", "/api/templates/delete")
def api_tpl_delete(q, body):
    f = templates_dir() / f"{safe_name(body.get('name'))}.json"
    if f.exists():
        f.unlink()
    return {"ok": True}


@route("GET", "/api/runs")
def api_runs(q, body):
    """Past runs, newest first. ?q=words: only runs whose log contains all the words (any capitals), searching
    further back, with the first matching line."""
    root = DATA / "runs"
    words = [w.lower() for w in (q.get("q", [""])[0] or "").split()]
    out = []
    for d in sorted(root.glob("*"), reverse=True)[:(1000 if words else 120)] if root.exists() else []:
        log = d / "run.log"
        lines = []
        if log.exists():
            lines = [l for l in log.read_text(encoding="utf-8", errors="replace").splitlines() if l.strip()]
        dbg = [f.name for f in d.glob("debug*")]
        if not lines and not dbg:
            continue                                  # e.g. a calendar sync that went fine: nothing to show
        hit = ""
        if words:
            text = "\n".join(lines).lower()
            if not all(w in text for w in words):
                continue
            hit = next((l for l in lines if any(w in l.lower() for w in words)), "")[:200]
        out.append({"id": d.name, "kind": run_kind(lines, dbg), "debug_files": len(dbg),
                    "tail": lines[-1][:160] if lines else "", "hit": hit})
        if len(out) >= (100 if words else 60):
            break
    return out


def run_kind(lines, debug_names) -> str:
    text = "\n".join(lines[:5])
    if re.search(r"Creating \d+ item\(s\)", text):
        return "items"
    if re.search(r"Renaming \d+ item\(s\)", text):
        return "rename"
    if re.search(r"Undo: deleting \d+ item\(s\)", text):
        return "undo"
    if "New BOM for" in text:
        return "bom"
    if "Packing: " in text:
        return "pack"
    if any(re.search(r"sync_list|details_", n) for n in debug_names):
        return "sync"
    if any("probe" in n for n in debug_names) and all("debug bundle saved" in l for l in lines):
        return "snapshot"
    return "wo"


@route("GET", "/api/runs/log")
def api_run_log(q, body):
    f = DATA / "runs" / safe_name(q.get("id", [""])[0]) / "run.log"
    return {"text": f.read_text(encoding="utf-8", errors="replace")[-200000:] if f.exists() else ""}


@route("GET", "/api/share")
def api_share_parts(q, body):
    from . import share as SH
    return SH.parts_info()


@route("POST", "/api/share")
def api_share(q, body):
    """Make a ready-to-send zip of the app with the parts you ticked; show it in its folder."""
    from . import share as SH
    try:
        r = SH.make_zip(U.ROOT, DATA, body.get("parts") or {})
    except Exception as e:
        return {"ok": False, "error": f"Could not make the zip: {type(e).__name__}: {e}"}
    try:
        if sys.platform.startswith("win"):
            subprocess.Popen(["explorer", "/select,", r["path"]], **NOWIN)
        else:
            open_path(Path(r["path"]).parent)
    except Exception:
        pass
    return {"ok": True, **r, "size_text": SH.human(r["size"])}


@route("POST", "/api/open_folder")
def api_open_folder(q, body):
    p = DATA / "runs" / safe_name(body["id"]) if body.get("id") else DATA
    open_path(p)
    return {"ok": True}


@route("POST", "/api/shutdown")
def api_shutdown(q, body):
    """Quit at once: never wait on a stuck bot (it is killed after 3 s; the app exits after 5 s whatever happens)."""
    def go():
        time.sleep(0.3)
        try:
            CORE.shutdown()
        finally:
            os._exit(0)
    threading.Thread(target=go, daemon=True).start()
    threading.Thread(target=lambda: (time.sleep(5), os._exit(0)), daemon=True).start()
    return {"ok": True}


# ----------------------------------------------------------------------------- processes and rules

def config_payload() -> dict:
    rules = [dict(id=r["id"], scope=r["scope"], title=r["title"], desc=r["desc"], enabled=E.RULES_CFG[r["id"]]["enabled"],
                  params=E.RULES_CFG[r["id"]]["params"]) for r in PC.RULES]
    return {"processes": [dict(p) for p in E.PROCESSES], "rules": rules, "defaults": PC.DEFAULT_PROCESSES}


@route("GET", "/api/config")
def api_config(q, body):
    return config_payload()


@route("POST", "/api/config/save")
def api_config_save(q, body):
    cur = {"processes": [{k: p[k] for k in ("name", "optional", "machine")} for p in E.PROCESSES],
           "rules": {k: dict(v) for k, v in E.RULES_CFG.items()}}
    new = dict(cur)
    if "processes" in body:
        new["processes"] = body["processes"]
    if "rules" in body:
        new["rules"] = {**cur["rules"], **body["rules"]}
    try:
        E.apply_config(new)
    except PC.ConfigError as e:
        E.apply_config(cur)
        return {"ok": False, "error": str(e)}
    out = {"processes": [{k: p[k] for k in ("name", "optional", "machine")} for p in E.PROCESSES],
           "rules": {k: dict(v) for k, v in E.RULES_CFG.items()}}
    CONFIG_FILE.write_text(json.dumps(out, indent=1), encoding="utf-8")
    CORE.publish({"type": "config", "state": "saved"})
    return {"ok": True}


@route("POST", "/api/config/reset")
def api_config_reset(q, body):
    if CONFIG_FILE.exists():
        CONFIG_FILE.unlink()
    E.apply_config({})
    CORE.publish({"type": "config", "state": "saved"})
    return {"ok": True}


@route("POST", "/api/wo/import")
def api_wo_import(q, body):
    """Fill the New work order form from the work order open in Pivot (the answer comes as a 'wo_read' event)."""
    if not CORE.alive() or not CORE.state["browser"]:
        return {"ok": False, "error": "Open the Pivot browser first."}
    if CORE.state["job"] == "running":
        return {"ok": False, "error": "A run is going on: wait for it to finish."}
    CORE.send({"cmd": "read_wo"})
    return {"ok": True}


def current_config() -> dict:
    return {"processes": [{k: p[k] for k in ("name", "optional", "machine")} for p in E.PROCESSES],
            "rules": {k: dict(v) for k, v in E.RULES_CFG.items()}}


@route("POST", "/api/config/import")
def api_config_import(q, body):
    if not CORE.alive() or not CORE.state["browser"]:
        return {"ok": False, "error": "Open the Pivot browser first."}
    CORE.send({"cmd": "read_processes"})
    return {"ok": True}


# ----------------------------------------------------------------------------- calendar

@route("GET", "/api/calendar")
def api_calendar(q, body):
    return STORE.snapshot(float(load_settings().get("stuck_days") or 0))


def _need_browser():
    if not CORE.alive() or not CORE.state["browser"]:
        raise RuntimeError("Open the Pivot browser first.")
    if CORE.state["job"] == "running":
        raise RuntimeError("A run is in progress: wait for it to finish or stop it.")
    if (CORE.state.get("sync") or {}).get("state") == "running":
        raise RuntimeError("A sync is already running.")


@route("POST", "/api/calendar/sync")
def api_cal_sync(q, body):
    _need_browser()
    CORE.send({"cmd": "sync_list", "settings": load_settings()})
    return {"ok": True}


@route("POST", "/api/calendar/details")
def api_cal_details(q, body):
    _need_browser()
    docs = [d for d in (body.get("docs") or []) if d]
    CORE.send({"cmd": "sync_details", "docs": docs, "settings": load_settings()})
    return {"ok": True}


@route("POST", "/api/calendar/open")
def api_cal_open(q, body):
    _need_browser()
    doc = str(body.get("doc") or "").strip()
    it = STORE.data["items"].get(doc, {})
    CORE.send({"cmd": "open_wo", "doc": doc, "href": E.new_address(it.get("href", "")), "settings": load_settings()})
    return {"ok": True, "window": load_settings().get("browser_view", "outside")}


@route("POST", "/api/calendar/clear")
def api_cal_clear(q, body):
    STORE.clear()
    CORE.publish({"type": "calendar", "state": "updated"})
    return {"ok": True}


# ----------------------------------------------------------------------------- updates

_PENDING = {}


def _restart_later():
    def go():
        time.sleep(1.2)
        try:
            port = int((DATA / "app.port").read_text())
        except Exception:
            port = 8765
        cmd = U.restart_command(port)
        CORE.shutdown()
        subprocess.Popen(cmd, cwd=str(U.ROOT), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **NOWIN)
        os._exit(0)
    threading.Thread(target=go, daemon=True).start()


@route("GET", "/api/update/status")
def api_upd_status(q, body):
    url = load_settings().get("update_url", "")
    m = re.match(r"(https://github\.com/[^/]+/[^/]+/releases/(?:latest/download|download/[^/]+))/", url or "")
    moved = DATA / "moved_from.txt"
    return {"current": __version__, "backups": U.list_backups(DATA), "frozen": FROZEN, "url": url,
            "installed": INST.is_installed(), "root": str(U.ROOT), "data": str(DATA),
            "moved_from": moved.read_text(encoding="utf-8") if moved.exists() else "",
            "old": str(INST.old_data() or ""),
            "setup_url": (m.group(1) + "/PivotBot-Setup.exe") if m else ""}


@route("POST", "/api/job/mode")
def api_job_mode(q, body):
    why = switch_mode(bool(body.get("auto")), "")
    return {"ok": not why, "error": why}


@route("POST", "/api/install/bring_over")
def api_bring_over(q, body):
    """Installed app: copy settings, templates, calendar, history and the Pivot login from the old folder version."""
    if not INST.is_installed():
        return {"ok": False, "error": "This is the folder version: there is nothing to bring over."}
    if CORE.state["job"] == "running" or CORE.state.get("browser"):
        return {"ok": False, "error": "Close the Pivot browser (and wait for any run to finish) first."}
    path = (body.get("path") or "").strip().strip('"')
    r = INST.bring_over(DATA, Path(path) if path else None)
    if r.get("ok"):
        _restart_later()
    return r


@route("POST", "/api/update/check")
def api_upd_check(q, body):
    url = body.get("url") or load_settings().get("update_url")
    if not url:
        return {"ok": False, "error": "Set the update link first."}
    try:
        r = U.check(url)
    except U.UpdateError as e:
        return {"ok": False, "error": str(e)}
    _PENDING.clear()
    _PENDING.update(zip_bytes=r.pop("_zip"), zip_url=r["zip_url"], sha256=r["sha256"], latest=r["latest"])
    return {"ok": True, **r}


def _install(data: bytes, sha=None):
    if CORE.state["job"] == "running":
        return {"ok": False, "error": "A run is in progress: wait for it to finish or stop it first."}
    try:
        res = U.install_zip(data, DATA, sha)
    except U.UpdateError as e:
        return {"ok": False, "error": str(e)}
    _restart_later()
    return {"ok": True, "restarting": True, **res}


@route("POST", "/api/update/install")
def api_upd_install(q, body):
    if not _PENDING:
        return {"ok": False, "error": "Check for updates first."}
    try:
        data = _PENDING.get("zip_bytes") or U.fetch(_PENDING["zip_url"])
    except U.UpdateError as e:
        return {"ok": False, "error": str(e)}
    return _install(data, _PENDING.get("sha256"))


@route("POST", "/api/update/file")
def api_upd_file(q, body):
    import base64
    return _install(base64.b64decode(body.get("b64", "")))


@route("POST", "/api/update/rollback")
def api_upd_rollback(q, body):
    if CORE.state["job"] == "running":
        return {"ok": False, "error": "A run is in progress."}
    try:
        res = U.rollback(DATA, body.get("name"))
    except U.UpdateError as e:
        return {"ok": False, "error": str(e)}
    _restart_later()
    return {"ok": True, "restarting": True, **res}


# ----------------------------------------------------------------------------- plugins

PLUGIN_LIST: list = []


class PluginAPI:
    """What a plugin's register(api) receives."""

    def __init__(self, name):
        self.name, self.core, self.data_dir, self.engine = name, CORE, DATA, E

    def route(self, method, path):
        return route(method, f"/api/plugins/{self.name}{path}")


def load_plugins():
    if not PLUGINS.exists():
        return
    for d in sorted(PLUGINS.iterdir()):
        meta_f = d / "plugin.json"
        if not meta_f.exists():
            continue
        try:
            meta = json.loads(meta_f.read_text(encoding="utf-8"))
            if (d / "plugin.py").exists():
                spec = importlib.util.spec_from_file_location(f"pivot_plugin_{d.name}", d / "plugin.py")
                mod = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(mod)
                if hasattr(mod, "register"):
                    mod.register(PluginAPI(d.name))
            PLUGIN_LIST.append({"name": d.name, "title": meta.get("title", d.name), "script": meta.get("script", "")})
        except Exception as e:
            print(f"plugin {d.name} failed to load: {e}")


@route("GET", "/api/plugins")
def api_plugins(q, body):
    return PLUGIN_LIST


# ----------------------------------------------------------------------------- HTTP

class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "PivotBot"

    def log_message(self, *a):
        pass

    def _host_ok(self):
        host = (self.headers.get("Host") or "").split(":")[0]
        return host in ("127.0.0.1", "localhost")

    def _send(self, code, payload, ctype="application/json"):
        data = payload if isinstance(payload, bytes) else (json.dumps(payload, default=str).encode("utf-8")
                                                          if ctype == "application/json" else payload.encode("utf-8"))
        self.send_response(code)
        self.send_header("Content-Type", ctype + ("; charset=utf-8" if ctype.startswith("text") or "json" in ctype else ""))
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _static(self, base: Path, rel: str):
        f = (base / rel).resolve()
        if base.resolve() not in f.parents and f != base.resolve() or not f.is_file():
            return self._send(404, {"error": "not found"})
        ctype = mimetypes.guess_type(str(f))[0] or "application/octet-stream"
        self._send(200, f.read_bytes(), ctype)

    def _handle(self, method):
        if not self._host_ok():
            return self._send(403, {"error": "bad host"})
        u = urlparse(self.path)
        q = parse_qs(u.query)
        if method == "GET" and u.path in ("/", "/index.html"):
            html = (WEB / "index.html").read_text(encoding="utf-8").replace("__TOKEN__", TOKEN)
            return self._send(200, html, "text/html")
        if method == "GET" and u.path.startswith("/static/"):
            return self._static(WEB, u.path[len("/static/"):])
        if method == "GET" and u.path.startswith("/plugins/"):
            rel = u.path[len("/plugins/"):]
            return self._static(PLUGINS, rel)
        if u.path == "/api/ping":
            return self._send(200, ping_payload())
        if method == "GET" and u.path == "/sound":                # the alert sound: yours if you chose one
            f = custom_sound()
            if f:
                return self._send(200, f.read_bytes(), mimetypes.guess_type(str(f))[0] or "audio/mpeg")
            return self._send(404, {"error": "no sound file: the app plays its built-in alarm"})
        if not u.path.startswith("/api/"):
            return self._send(404, {"error": "not found"})
        if (self.headers.get("X-Token") or (q.get("token") or [""])[0]) != TOKEN:
            return self._send(403, {"error": "bad token"})
        if u.path == "/api/events":
            return self._events()
        fn = ROUTES.get((method, u.path))
        if not fn:
            return self._send(404, {"error": f"no such API {u.path}"})
        body = {}
        if method == "POST":
            n = int(self.headers.get("Content-Length") or 0)
            if n:
                try:
                    body = json.loads(self.rfile.read(n).decode("utf-8"))
                except ValueError:
                    return self._send(400, {"error": "bad json"})
        try:
            self._send(200, fn(q, body))
        except Exception as e:
            self._send(200, {"ok": False, "error": f"{type(e).__name__}: {e}"})

    def _events(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "keep-alive")
        self.end_headers()
        q = CORE.subscribe()
        try:
            while True:
                try:
                    ev = q.get(timeout=2)
                    self.wfile.write(b"data: " + json.dumps(ev, default=str).encode("utf-8") + b"\n\n")
                except queue.Empty:
                    self.wfile.write(b": keepalive\n\n")
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass
        finally:
            CORE.unsubscribe(q)

    def do_GET(self):
        self._handle("GET")

    def do_POST(self):
        self._handle("POST")


def find_app_browser():
    """Edge or Chrome, to show the panel as its own window (no tabs, no address bar)."""
    env = os.environ.get("PIVOT_BROWSER")
    if env and Path(env).exists():
        return env
    cands = []
    if sys.platform.startswith("win"):
        for base in filter(None, [os.environ.get("ProgramFiles(x86)"), os.environ.get("ProgramFiles"),
                                  os.environ.get("LocalAppData")]):
            cands += [Path(base) / "Microsoft/Edge/Application/msedge.exe", Path(base) / "Google/Chrome/Application/chrome.exe"]
    elif sys.platform == "darwin":
        cands = [Path("/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"),
                 Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")]
    else:
        cands = [Path(w) for n in ("microsoft-edge", "google-chrome", "chromium", "chromium-browser", "chrome")
                 for w in [shutil.which(n)] if w]
    return next((str(c) for c in cands if c.exists()), None)


def open_app_window(url: str) -> bool:
    exe = find_app_browser()
    if exe:
        args = [exe, f"--app={url}", f"--user-data-dir={DATA / 'ui_profile'}", "--window-size=1400,920",
                "--no-first-run", "--no-default-browser-check", "--disable-session-crashed-bubble",
                "--autoplay-policy=no-user-gesture-required",   # the materials alarm rings even if nobody clicked the window yet
                # lighter: none of the browser's own background work (updates, sync, translate, shopping, suggestions)
                "--disable-background-networking", "--disable-component-update", "--disable-sync",
                "--disable-default-apps", "--disable-extensions", "--no-pings", "--disable-breakpad",
                "--disable-client-side-phishing-detection", "--metrics-recording-only",
                "--disable-features=ElasticOverscroll,OverscrollHistoryNavigation,Translate,MediaRouter,"
                "OptimizationHints,AutofillServerCommunication,msEdgeShoppingUI,msEdgeCollections,msShowSidebar"]
        args += shlex.split(os.environ.get("PIVOT_BROWSER_ARGS", ""))
        try:
            subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **NOWIN)
            return True
        except OSError:
            pass
    webbrowser.open(url)
    return False


def existing_instance():
    """Port of a Pivot Bot that is already running, else None."""
    f = DATA / "app.port"
    try:
        port = int(f.read_text().strip())
        import urllib.request
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/ping", timeout=1.5) as r:
            if json.loads(r.read().decode()).get("app") == "pivot-bot":
                return port
    except Exception:
        pass
    return None


def main(argv=None):
    threading.Thread(target=auto_sync_loop, daemon=True).start()
    threading.Thread(target=phone_loop, daemon=True).start()
    try:
        threading.Thread(target=lambda: print("Tidy:", U.tidy(DATA), flush=True), daemon=True).start()
        gone = U.cleanup_obsolete()
        if gone:
            print("Tidied the app folder (moved to scripts/ and tools/): " + ", ".join(gone), flush=True)
    except Exception:
        pass
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--no-browser", action="store_true", help="do not open a window (also keeps the app running)")
    ap.add_argument("--keep-alive", action="store_true", help="do not quit when the last window closes")
    ap.add_argument("--restart", action="store_true", help="internal: started by an update; waits for the old app to exit")
    args = ap.parse_args(argv)
    if args.restart:                                   # wait for the old instance to let go of its port
        t0 = time.time()
        while time.time() - t0 < 25 and existing_instance():
            time.sleep(0.4)
        time.sleep(0.5)
    running = None if args.restart else existing_instance()
    if running and not args.no_browser:
        open_app_window(f"http://127.0.0.1:{running}/")          # already running: just open another window
        return
    load_plugins()
    FORMS.settle()                                     # a form's run that was going on when the app was closed
    threading.Thread(target=forms_loop, daemon=True).start()
    srv = None
    for port in range(args.port, args.port + 20):
        try:
            srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
            srv.daemon_threads = True
            break
        except OSError:
            continue
    if srv is None:
        sys.exit("No free port found near " + str(args.port))
    port = srv.server_address[1]
    url = f"http://127.0.0.1:{port}/"
    (DATA / "app.port").write_text(str(port))
    print(f"Pivot Bot {__version__} is running at {url}   (data folder: {DATA})", flush=True)
    for sig in ("SIGTERM", "SIGBREAK", "SIGHUP"):
        if hasattr(signal, sig):
            try:
                signal.signal(getattr(signal, sig), lambda *a: sys.exit(0))
            except (ValueError, OSError):
                pass
    auto_exit = not (args.no_browser or args.keep_alive)

    def watchdog():
        """Quit when the last window has been closed (unless a run or a question is still open)."""
        start = time.time()
        while True:
            time.sleep(1)
            busy = CORE.state["job"] == "running" or CORE.state["pending_ask"]
            if CORE.clients == 0 and not busy:
                gone = CORE.gone_since or start
                if (CORE.seen_client and time.time() - gone > 5) or (not CORE.seen_client and time.time() - start > 45):
                    CORE.shutdown()
                    os._exit(0)

    if args.restart:
        def reopen():
            """Restarted (update, phone "restart"): the open window reloads by itself; if none comes back, open one."""
            time.sleep(15)
            if not CORE.seen_client and CORE.clients == 0:
                print("No window came back after the restart: opening one", flush=True)
                open_app_window(url)
        threading.Thread(target=reopen, daemon=True).start()
    if auto_exit:
        threading.Thread(target=watchdog, daemon=True).start()
    if not (args.no_browser or args.restart):
        threading.Timer(0.4, lambda: open_app_window(url)).start()
    try:
        srv.serve_forever()
    except (KeyboardInterrupt, SystemExit):
        pass
    finally:
        CORE.shutdown()
        try:
            (DATA / "app.port").unlink()
        except OSError:
            pass


if __name__ == "__main__":
    main()
