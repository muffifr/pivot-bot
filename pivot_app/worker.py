"""Worker process. Owns the Pivot browser (Playwright) and runs jobs.

It talks to the server with JSON lines:  server -> worker on stdin, worker -> server on the real stdout.
Everything the engine prints is turned into {"type": "log"} events.  Because it is a separate process the
server can kill it instantly (Force stop).

Add a new worker command with the @command("name") decorator below.
"""
from __future__ import annotations

import argparse
import json
import os
import queue
import re
import sys
import subprocess
import threading
import time
import traceback
from pathlib import Path


def _std(fd, mode):
    s = sys.stdout if fd == 1 else sys.stdin
    return s if s is not None else os.fdopen(fd, mode, encoding="utf-8", buffering=1 if fd == 1 else -1)


PROTO = _std(1, "w")                    # the real stdout: protocol messages only
STDIN = _std(0, "r")
_send_lock = threading.Lock()


def send(**obj):
    with _send_lock:
        PROTO.write(json.dumps(obj, default=str) + "\n")
        PROTO.flush()


class LogWriter:
    """Replaces sys.stdout/stderr: every printed line becomes a log event."""

    def __init__(self, kind="log"):
        self.buf, self.kind = "", kind

    def write(self, s):
        self.buf += s
        while "\n" in self.buf:
            line, self.buf = self.buf.split("\n", 1)
            send(type=self.kind, line=line)
        return len(s)

    def flush(self):
        pass


sys.stdout = LogWriter("log")
sys.stderr = LogWriter("log")

from . import engine as E   # noqa: E402  (after stdout is redirected on purpose)

ANSWERS: dict = {}
ANS_CV = threading.Condition()
CMDS: "queue.Queue[dict|None]" = queue.Queue()
HANDLERS = {}
STATE = {"pw": None, "ctx": None, "args": None}


def command(name):
    def deco(fn):
        HANDLERS[name] = fn
        return fn
    return deco


class JsonIO:
    """What the engine uses to ask the human: it becomes a dialog in the web page."""

    def __init__(self):
        self.n = 0

    def alert(self, kind, text=""):
        send(type="alert", kind=kind, text=text, at=time.time())

    def ask(self, kind, text, choices=None, allow_text=False, placeholder="", default=""):
        self.n += 1
        qid = self.n
        send(type="ask", id=qid, kind=kind, text=text, choices=[[v, l] for v, l in (choices or [])],
             allow_text=allow_text, placeholder=placeholder, default=default)
        with ANS_CV:
            while qid not in ANSWERS:
                if E.STOP.is_set():
                    send(type="ask_closed", id=qid)
                    raise E.Stopped()
                ANS_CV.wait(0.3)
            return ANSWERS.pop(qid)


def make_args(settings: dict):
    s = settings or {}
    return argparse.Namespace(
        profile=s.get("profile") or "pivot_profile", headless=bool(s.get("headless")),
        slow=int(s.get("slow") or 0), channel=(s.get("channel") or None), url=s.get("url") or E.DEFAULT_URL,
        wait_minutes=float(s.get("wait_minutes") or 1440), poll_seconds=float(s.get("poll_seconds") or 60),
        yes=False, location=s.get("location") or E.LOCATION,
        work_orders_url=s.get("work_orders_url") or E.DEFAULT_WO_URL,
        sync_delay=float(s.get("sync_delay") if s.get("sync_delay") not in (None, "") else 5),
        items_url=s.get("items_url") or "https://mcfoods.pivot-erp.com/items",
        boms_url=s.get("boms_url") or "https://mcfoods.pivot-erp.com/production/boms",
        debug_port=int(s.get("_debug_port") or 0), app_origin=s.get("_app_origin") or "",
        embedded=(s.get("browser_view") or "outside") == "inside")


def reader():
    for line in STDIN:
        try:
            msg = json.loads(line)
        except ValueError:
            continue
        c = msg.get("cmd")
        if c == "answer":
            with ANS_CV:
                ANSWERS[msg["id"]] = msg.get("value", "")
                ANS_CV.notify_all()
        elif c == "mode":                              # Ask <-> Auto while a run goes on
            E.LIVE["auto"] = bool(msg.get("auto"))
            print(f"Mode switched to {'AUTO: the bot no longer asks before saving' if E.LIVE['auto'] else 'ASK: the bot asks before each save again'}"
                  + (f" ({msg['by']})" if msg.get("by") else ""), flush=True)
            send(type="mode", auto=E.LIVE["auto"])
        elif c == "unpark":                            # show the browser window now, even while a run uses it
            STATE["embedded"] = False                  # and stop hiding its taskbar button
            n = 0
            if os.name == "nt":
                try:
                    from . import win_taskbar
                    n = win_taskbar.show_windows(os.getpid())
                except Exception:
                    n = 0
            if n:
                print(f"The Pivot browser is on screen now, in its own window ({n})", flush=True)
            else:
                CMDS.put({"cmd": "window", "where": "outside"})
        elif c == "stop":
            E.STOP.set()
            with ANS_CV:
                ANS_CV.notify_all()
        else:
            CMDS.put(msg)
    # The app went away (closed, crashed or killed): stop any job, close the browser, never linger as an orphan.
    E.STOP.set()
    CMDS.put(None)
    time.sleep(8)
    os._exit(0)


def ctx_alive():
    """True if the browser really still runs. A real round trip: Playwright only notices a closed window when it
    talks to the browser, so its own list of pages can still look 'open' long after you closed it."""
    ctx = STATE["ctx"]
    if not ctx:
        return False
    try:
        ctx.cookies()
        return True
    except Exception:
        STATE["ctx"] = None
        try:
            ctx.close()
        except Exception:
            pass
        return False


def browser_alive():
    if not ctx_alive():
        return False
    try:
        return bool([p for p in STATE["ctx"].pages if not p.is_closed()])
    except Exception:
        return False


def announce():
    send(type="browser", ready=browser_alive())


def free_profile(profile):
    """A Pivot browser that was closed can linger a few seconds (or hang) and keep its profile locked; then a new one
    cannot start. End only browsers that use THIS profile (never your own Chrome/Edge) and drop stale lock files."""
    prof = str(Path(profile).resolve()) if profile else ""
    if not prof:
        return
    try:
        if os.name == "nt":
            ps = ("Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -and $_.CommandLine.Contains('"
                  + prof.replace("'", "''") + "') -and $_.ProcessId -ne " + str(os.getpid())
                  + " } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue; $_.ProcessId }")
            r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps], capture_output=True,
                               text=True, timeout=20, creationflags=subprocess.CREATE_NO_WINDOW)
            n = len([x for x in r.stdout.split() if x.strip().isdigit()])
        else:
            r = subprocess.run(["pkill", "-f", "user-data-dir=" + prof], capture_output=True, timeout=10)
            n = 1 if r.returncode == 0 else 0
        if n:
            print(f"Ended {n} leftover Pivot browser process(es) that still held the profile", flush=True)
            time.sleep(1.5)
    except Exception as e:
        print(f"(could not check for a leftover Pivot browser: {e})", flush=True)
    for name in ("SingletonLock", "SingletonCookie", "SingletonSocket", "lockfile"):
        try:
            (Path(prof) / name).unlink()
        except OSError:
            pass


def _restart_playwright():
    try:
        if STATE["pw"]:
            STATE["pw"].stop()
    except Exception:
        pass
    from playwright.sync_api import sync_playwright
    STATE["pw"] = sync_playwright().start()


@command("open_browser")
def open_browser(msg):
    if browser_alive():
        announce()
        return
    from playwright.sync_api import sync_playwright
    args = make_args(msg.get("settings"))
    STATE["args"] = args
    STATE["idle_min"] = float((msg.get("settings") or {}).get("idle_close_min") or 0)
    if ctx_alive():                       # browser still runs but all its tabs were closed: open a new tab
        STATE["ctx"].new_page().goto(args.url)
        announce()
        return
    if STATE["pw"] is None:
        STATE["pw"] = sync_playwright().start()
    free_profile(args.profile)                         # a closed browser may still hold the profile
    try:
        ctx, page = E.launch(STATE["pw"], args)
    except Exception as e:
        print(f"The Pivot browser did not start ({type(e).__name__}: {str(e)[:200]}). Cleaning up and trying again...", flush=True)
        free_profile(args.profile)
        _restart_playwright()
        try:
            ctx, page = E.launch(STATE["pw"], args)
        except Exception as e2:
            send(type="browser", ready=False)
            send(type="error", text=f"The Pivot browser could not start: {type(e2).__name__}: {str(e2)[:200]}. "
                 "Try again; if it keeps failing, restart Pivot Bot.")
            print(f"The Pivot browser could not start: {e2}", flush=True)
            return
    STATE["ctx"] = ctx
    page.goto(args.url)
    print("Browser open. Log into Pivot there if asked, then open a work order.")
    STATE["embedded"] = bool(getattr(args, "embedded", False) and getattr(args, "debug_port", 0) and not args.headless)
    if STATE["embedded"]:
        window({"where": "inside"})                  # shown in the app's Pivot tab: park the real window off-screen
        hide_taskbar_button()
        announce()
        check_view_link(args)
    else:
        announce()


def hide_taskbar_button():
    """Windows: while it is shown inside the app, the parked browser gets no taskbar button (and no Alt+Tab)."""
    if os.name != "nt" or not STATE.get("embedded"):
        return
    try:
        from . import win_taskbar
        n = win_taskbar.hide_buttons(os.getpid())
        if n:
            print(f"Pivot browser hidden from the taskbar ({n} window{'s' if n > 1 else ''})")
    except Exception:
        pass


def check_view_link(args):
    """Can the app's Pivot tab reach this browser? Says why not (shown in the Live run log and the Pivot tab)."""
    port = getattr(args, "debug_port", 0)
    if not port:
        return
    import urllib.request
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    err = ""
    for _ in range(10):
        try:
            with opener.open(f"http://127.0.0.1:{port}/json/version", timeout=2) as r:
                v = json.loads(r.read().decode("utf-8")).get("Browser", "?")
            print(f"Pivot tab link OK (port {port}, {v})")
            send(type="viewlink", ok=True, port=port, text=v)
            return
        except Exception as e:
            err = f"{type(e).__name__}: {e}"
            time.sleep(0.5)
    print(f"WARNING: the Pivot tab cannot reach the browser (port {port}): {err}")
    send(type="viewlink", ok=False, port=port, text=err)


@command("window")
def window(msg):
    """Put the browser window on screen ("outside") or park it off-screen ("inside"). Uses the bot's own control
    line, so it works even when the Pivot tab cannot reach the browser."""
    if not browser_alive():
        return
    page = E.live_page(STATE["ctx"])
    try:
        s = STATE["ctx"].new_cdp_session(page)
        wid = s.send("Browser.getWindowForTarget")["windowId"]
        s.send("Browser.setWindowBounds", {"windowId": wid, "bounds": {"windowState": "normal"}})
        if msg.get("where") == "outside":
            s.send("Browser.setWindowBounds", {"windowId": wid, "bounds": {"left": 40, "top": 40, "width": 1400, "height": 900}})
            s.send("Browser.setWindowBounds", {"windowId": wid, "bounds": {"windowState": "maximized"}})
            page.bring_to_front()
        else:
            s.send("Browser.setWindowBounds", {"windowId": wid, "bounds": {"left": E.OFFSCREEN, "top": E.OFFSCREEN}})
        s.detach()
    except Exception as e:
        print(f"WARNING: could not move the browser window: {e}")


@command("goto")
def goto(msg):
    E.live_page(STATE["ctx"]).goto(msg.get("url") or STATE["args"].url)


@command("probe")
def probe(msg):
    run = E.Run(STATE["args"], False, JsonIO())
    run.debug(E.live_page(STATE["ctx"]), "probe")
    send(type="probe", dir=str(run.dir))


@command("run")
def run_job(msg):
    if not browser_alive():
        send(type="job", state="error", text="The Pivot browser is not open. Click 'Open Pivot browser' first.")
        return
    args = make_args(msg.get("settings"))
    E.LIVE["auto"] = bool(msg.get("auto"))
    E.STOP.clear()
    try:
        E.apply_config(msg.get("config"))
        plan = E.build_plan(msg["data"])
    except (E.DataError, E.PC.ConfigError) as e:
        send(type="job", state="error", text=f"DATA PROBLEM: {e}")
        return
    send(type="job", state="running", mode=msg.get("mode"), auto=bool(msg.get("auto")))
    E.show_plan(plan)
    run = E.execute(E.live_page(STATE["ctx"]), args, plan, resume=(msg.get("mode") == "resume"),
                    auto=bool(msg.get("auto")), io=JsonIO())
    try:
        if str(run.docno).startswith("WO-") and plan["date"] and plan["item"]:
            import re as _re
            st = _re.sub(r"^\s*Status\s*", "", E.read_field(E.live_page(STATE["ctx"]), "Status"), flags=_re.I).strip()
            send(type="sync_rows", source="bot", rows=[{"doc": run.docno, "date": plan["date"].isoformat(), "item": plan["item"],
                                                         "status": st, "bom": plan["bom"] or "",
                                                         "batch": plan["batch"] if msg.get("mode") != "resume" else "",
                                                         "qty": E.fmt(plan["qty"]) if plan["qty"] else ""}])
    except Exception:
        pass
    send(type="job", state="finished", run_dir=str(run.dir), stopped=run.stopped, docno=run.docno,
         warnings=run.warnings, results=run.results)


@command("form")
def form(msg):
    """Forms tab: make or go on with the work order of one WhatsApp form (see forms.py)."""
    from . import forms as F
    batch, auto = msg["batch"], bool(msg.get("auto"))
    if not browser_alive():
        send(type="job", state="error", mode="form", text="The Pivot browser is not open. Click 'Open Pivot browser' first.")
        return
    args = make_args(msg.get("settings"))
    E.LIVE["auto"] = auto
    E.STOP.clear()
    try:
        E.apply_config(msg.get("config"))
        plan = E.build_plan(msg["data"])
        send(type="job", state="running", mode="form", auto=auto)
        report = lambda **k: send(type="form", batch=batch, **k)
        report(status="running")
        E.show_plan(plan)
        page = E.live_page(STATE["ctx"])
        run = F.run_form(page, args, plan, msg.get("wo") or "", auto, F.FormIO(JsonIO(), report))
        try:
            st = re.sub(r"^\s*Status\s*", "", E.read_field(page, "Status"), flags=re.I).strip()
            if run.docno.startswith("WO-") and run.results:
                send(type="sync_rows", source="bot", rows=[{"doc": run.docno, "date": plan["date"].isoformat(),
                                                            "item": plan["item"], "status": st, "bom": plan["bom"] or "",
                                                            "batch": batch}])
        except Exception:
            pass
        send(type="form", batch=batch, done=dict(docno=run.docno, stopped=run.stopped, last_ok=run.last_ok,
                                                 step=F.next_step(run, plan)))
        send(type="job", state="finished", mode="form", run_dir=str(run.dir), stopped=run.stopped, docno=run.docno,
             warnings=run.warnings, results=run.results)
    except Exception as e:                           # mode: tells the app that this form's run is over
        traceback.print_exc()
        send(type="job", state="error", mode="form", text=f"{type(e).__name__}: {str(e)[:300]}")


def _sync_log(text):
    send(type="sync", state="running", text=text)


def _in_new_tab():
    page = STATE["ctx"].new_page()
    return page


@command("sync_list")
def sync_list(msg):
    """Read the whole Work Orders list from Pivot (in its own tab) for the calendar."""
    from . import calendar_reader as R
    if not browser_alive():
        send(type="sync", state="error", text="Open the Pivot browser first.")
        return
    args = make_args(msg.get("settings"))
    R.set_delay(args.sync_delay)
    E.STOP.clear()
    dbg = E.Run(args, False, JsonIO())
    page = None
    send(type="sync", state="running", text="Opening the Work Orders list in a separate tab...")
    try:
        page = _in_new_tab()
        R.open_work_orders(page, args.work_orders_url, _sync_log)
        raw, cols, total = R.read_list(page, _sync_log)
        recs, undated, order = R.to_records(raw)
        short = bool(total and len({r["doc"] for r in recs}) < total)
        send(type="sync_rows", rows=recs, source="pivot", complete=bool(recs) and not short)
        send(type="sync", state="error" if short else "done", count=len(recs), undated=undated, order=order,
             text=f"Read {len(recs)} work orders from Pivot" + (f" (Pivot says {total}: some were missed, sync again)" if short else "")
             + (f" ({undated} without a readable date)" if undated else ""))
    except E.Quit:
        send(type="sync", state="error", text="Stopped.")
    except Exception as e:
        try:
            if page:
                dbg.debug(page, "sync_list")
        except Exception:
            pass
        send(type="sync", state="error", text=f"{e}  (a snapshot of the page was saved in {dbg.dir})")
    finally:
        try:
            if page:
                page.close()
        except Exception:
            pass


@command("sync_details")
def sync_details(msg):
    """Open the given work orders (read-only) and read their steps."""
    from . import calendar_reader as R
    if not browser_alive():
        send(type="sync", state="error", text="Open the Pivot browser first.")
        return
    args = make_args(msg.get("settings"))
    R.set_delay(args.sync_delay)
    E.STOP.clear()
    dbg = E.Run(args, False, JsonIO())
    docs = msg.get("docs") or []
    page = None
    failed = []
    try:
        page = _in_new_tab()
        for n, doc in enumerate(docs, 1):
            send(type="sync", state="running", text=f"Reading steps of {doc} ({n}/{len(docs)})...")
            try:
                send(type="sync_details", doc=doc, details=R.read_details(page, doc, args.work_orders_url, lambda m: None))
            except E.Quit:
                raise
            except Exception as e:
                try:
                    dbg.debug(page, f"details_{doc}")
                except Exception:
                    pass
                failed.append(doc)
                send(type="sync_details", doc=doc, details={"error": str(e) or type(e).__name__})
        ok = len(docs) - len(failed)
        if failed:
            send(type="sync", state="error", text=f"Steps loaded for {ok} of {len(docs)} work order(s). Failed: "
                 f"{', '.join(failed)} (reason on each card; page snapshots saved in {dbg.dir})")
        else:
            send(type="sync", state="done", text=f"Steps loaded for {len(docs)} work order(s)")
    except E.Quit:
        send(type="sync", state="error", text="Stopped.")
    except Exception as e:
        send(type="sync", state="error", text=str(e))
    finally:
        try:
            if page:
                page.close()
        except Exception:
            pass


@command("create_items")
def create_items(msg):
    """Create items in Pivot from an item template (Items tab)."""
    from . import items as I
    if not browser_alive():
        send(type="job", state="error", text="The Pivot browser is not open. Click 'Open Pivot browser' first.")
        return
    args = make_args(msg.get("settings"))
    auto = bool(msg.get("auto"))
    E.LIVE["auto"] = auto
    E.STOP.clear()
    send(type="job", state="running", mode="items", auto=auto)
    run = I.create_items(E.live_page(STATE["ctx"]), args, msg.get("items") or [], auto, io=JsonIO())
    send(type="job", state="finished", mode="items", run_dir=str(run.dir), stopped=run.stopped, docno="",
         warnings=run.warnings, results=run.results)


@command("rename_items")
def rename_items(msg):
    """Rename items in Pivot (old name -> new name)."""
    from . import items as I
    if not browser_alive():
        send(type="job", state="error", text="The Pivot browser is not open. Click 'Open Pivot browser' first.")
        return
    args = make_args(msg.get("settings"))
    auto = bool(msg.get("auto"))
    E.LIVE["auto"] = auto
    E.STOP.clear()
    send(type="job", state="running", mode="rename", auto=auto)
    run = I.rename_items(E.live_page(STATE["ctx"]), args, msg.get("pairs") or [], auto, io=JsonIO())
    send(type="job", state="finished", mode="rename", run_dir=str(run.dir), stopped=run.stopped, docno="",
         warnings=run.warnings, results=run.results)


@command("delete_items")
def delete_items(msg):
    """Undo the last Items run: delete exactly the items it created."""
    from . import items as I
    if not browser_alive():
        send(type="job", state="error", text="The Pivot browser is not open. Click 'Open Pivot browser' first.")
        return
    args = make_args(msg.get("settings"))
    auto = bool(msg.get("auto"))
    E.LIVE["auto"] = auto
    E.STOP.clear()
    send(type="job", state="running", mode="undo", auto=auto)
    run = I.delete_items(E.live_page(STATE["ctx"]), args, msg.get("names") or [], auto, io=JsonIO())
    send(type="job", state="finished", mode="undo", run_dir=str(run.dir), stopped=run.stopped, docno="",
         warnings=run.warnings, results=run.results)


@command("make_bom")
def make_bom(msg):
    """Make a new BOM for another flavour by duplicating a base BOM (BOMs tab)."""
    from . import boms as B
    if not browser_alive():
        send(type="job", state="error", text="The Pivot browser is not open. Click 'Open Pivot browser' first.")
        return
    args = make_args(msg.get("settings"))
    auto = bool(msg.get("auto"))
    E.LIVE["auto"] = auto
    E.STOP.clear()
    send(type="job", state="running", mode="bom", auto=auto)
    note = ""
    if msg.get("items"):                             # new flavour in one go: make the items first
        from . import items as I
        r1 = I.create_items(E.live_page(STATE["ctx"]), args, msg["items"], auto, io=JsonIO())
        if not r1.stopped.startswith("finished"):
            send(type="job", state="finished", mode="bom", run_dir=str(r1.dir), docno="", warnings=r1.warnings,
                 results=r1.results, stopped=f"items step: {r1.stopped} (the BOM was not started)")
            return
        note = " (items: " + r1.stopped[len("finished: "):] + ")"
    run = B.make_bom(E.live_page(STATE["ctx"]), args, msg.get("req") or {}, auto, io=JsonIO())
    send(type="job", state="finished", mode="bom", run_dir=str(run.dir), stopped=run.stopped + note, docno="",
         warnings=run.warnings, results=run.results)


@command("packing")
def packing(msg):
    """Packing tab: packing BOM for a size (made only if it does not exist), then the work order."""
    from . import packing as P
    if not browser_alive():
        send(type="job", state="error", text="The Pivot browser is not open. Click 'Open Pivot browser' first.")
        return
    args = make_args(msg.get("settings"))
    auto = bool(msg.get("auto"))
    E.LIVE["auto"] = auto
    E.STOP.clear()
    send(type="job", state="running", mode="pack", auto=auto)
    req = msg.get("req") or {}
    page = E.live_page(STATE["ctx"])
    run = (P.finish_open(page, args, req, auto, io=JsonIO()) if req.get("finish")
           else P.run_packing(page, args, req, auto, io=JsonIO()))
    plan = getattr(run, "plan", None)
    try:
        if plan and plan.get("date") and str(run.docno).startswith("WO-"):
            import re as _re
            st = _re.sub(r"^\s*Status\s*", "", E.read_field(E.live_page(STATE["ctx"]), "Status"), flags=_re.I).strip()
            send(type="sync_rows", source="bot", rows=[{"doc": run.docno, "date": plan["date"].isoformat(), "item": plan["item"],
                                                         "status": st, "bom": plan["bom"], "qty": E.fmt(plan["qty"])}])
    except Exception:
        pass
    send(type="job", state="finished", mode="pack", run_dir=str(run.dir), stopped=run.stopped, docno=run.docno,
         warnings=run.warnings, results=run.results)


@command("packing_list")
def packing_list(msg):
    """Packing tab, Packing list: one packing work order per row, one after another (see packing.run_list)."""
    from . import packing as P
    if not browser_alive():
        send(type="job", state="error", text="The Pivot browser is not open. Click 'Open Pivot browser' first.")
        return
    args = make_args(msg.get("settings"))
    auto = bool(msg.get("auto"))
    E.LIVE["auto"] = auto
    E.STOP.clear()
    send(type="job", state="running", mode="pack", auto=auto)
    rows = msg.get("rows") or []
    io = JsonIO()
    last = {"run": None}

    def on_row(i, r, run):
        last["run"] = run
        plan = getattr(run, "plan", None)
        ok = str(run.stopped).startswith("finished")
        print(f"=== Packing list row {i}/{len(rows)} ({r['flavour']} {r['size']}, {r['date']}, batch {r['batch']}): "
              + (f"done, {run.docno}" if ok else f"NOT done: {run.stopped}"), flush=True)
        try:
            if plan and plan.get("date") and str(run.docno).startswith("WO-"):
                import re as _re
                st = _re.sub(r"^\s*Status\s*", "", E.read_field(E.live_page(STATE["ctx"]), "Status"), flags=_re.I).strip()
                send(type="sync_rows", source="bot", rows=[{"doc": run.docno, "date": plan["date"].isoformat(), "item": plan["item"],
                                                             "status": st, "bom": plan["bom"], "qty": E.fmt(plan["qty"])}])
        except Exception:
            pass

    summary = P.run_list(lambda: E.live_page(STATE["ctx"]), args, rows, auto, io, int(msg.get("start") or 1), on_row)
    run = last["run"]
    send(type="job", state="finished", mode="pack", run_dir=str(run.dir) if run else "", stopped=summary,
         docno=run.docno if run else "", warnings=run.warnings if run else [], results=run.results if run else [])


@command("open_wo")
def open_wo(msg):
    """Calendar: show one work order in the Pivot browser (its saved link, else found in the Work Orders list)."""
    from . import calendar_reader as R
    if not browser_alive():
        send(type="sync", state="error", text="Open the Pivot browser first.")
        return
    doc, href = msg.get("doc", ""), msg.get("href", "")
    page = E.live_page(STATE["ctx"])
    try:
        if href:
            page.goto(href)
        else:
            args = make_args(msg.get("settings"))
            R.set_delay(min(args.sync_delay, 3))
            send(type="sync", state="running", text=f"Looking for {doc} in the Work Orders list...")
            R.open_work_orders(page, args.work_orders_url, lambda m: None)
            row = R.locate_row(page, doc, lambda m: None)
            if row is None:
                raise R.ReaderError(f"{doc} was not found in the Work Orders list.")
            link = row.locator("a", has_text=doc)
            (link.first if link.count() else row).click()
        send(type="sync", state="done", text=f"{doc} is open in the Pivot browser")
    except Exception as e:
        send(type="sync", state="error", text=f"Could not open {doc}: {e}")


@command("read_processes")
def read_processes(msg):
    """Read the step names/order from the work order that is open in the Pivot browser."""
    if not browser_alive():
        send(type="processes_read", error="Open the Pivot browser first.")
        return
    found = E.page_process_names(E.live_page(STATE["ctx"]))
    if not found:
        send(type="processes_read", error="No steps found on the open page. Open a work order (it lists steps like "
                                          "'10 OP-00 - DECANTING') and try again.")
        return
    send(type="processes_read", processes=[{"name": n, "optional": o, "machine": ""} for n, o in found])


@command("read_wo")
def read_wo(msg):
    """Read the work order open in the Pivot browser, for the New work order form: item, BOM, date, planned qty and
    the actual output of every completed step. Read-only."""
    import re as _re
    if not browser_alive():
        send(type="wo_read", error="Open the Pivot browser first.")
        return
    page = E.live_page(STATE["ctx"])
    found = E.page_process_names(page)
    if not found:
        send(type="wo_read", error="No work order is open in the Pivot browser. Open one (it lists steps like "
                                   "'10 OP-00 - DECANTING') and try again.")
        return

    def val(label):
        try:
            return (page.get_by_label(label, exact=True).first.input_value() or "").strip()
        except Exception:
            return ""
    item = _re.sub(r"\s*Production item\s*$|^\s*Production item\s*", "", E.read_field(page, "Production item"), flags=_re.I).strip()
    bom = E.bom_text(page)
    m = _re.match(r"^(\S+)\s+v", bom)                 # "BOM-002-P-10gm-Bar vWastage + 1 drum" -> the code
    doc = val("Document number")
    if not _re.match(r"WO-", doc):
        m2 = _re.search(r"WO-\d{4}-\d+", page.inner_text("body"))
        doc = m2.group(0) if m2 else ""
    date = val("Document date")
    outputs, steps = [], []
    for name, optional in found:
        hdr, card = E.op_card(page, {"name": name})
        try:
            st = E.op_state(hdr)
        except Exception:
            st = "unknown"
        steps.append({"name": name, "state": st})
        if st != "completed":
            continue
        try:
            E.ensure_open(hdr)
            outs = E.read_outputs(card)
        except Exception:
            outs = []
        if not outs or any(a is None for _, a in outs):
            continue
        v = E.fmt(outs[0][1]) if len(outs) == 1 else ", ".join(f"{i}={E.fmt(a)}" for i, a in outs)
        outputs.append({"k": E.PC.slug(name), "v": v, "name": name})
    send(type="wo_read", data={"doc": doc, "item": item.split("—")[0].strip() if "—" in item else item,
                               "item_full": item, "bom": m.group(1) if m else bom, "date": date if _re.match(r"\d{4}-\d{2}-\d{2}$", date) else "",
                               "qty": val("Planned qty"), "outputs": outputs, "steps": steps})


@command("idle_close")
def idle_close(msg):
    """Settings changed: close the Pivot browser after this many idle minutes (0 = never)."""
    STATE["idle_min"] = float(msg.get("min") or 0)


@command("close_browser")
def close_browser(msg):
    try:
        if STATE["ctx"]:
            STATE["ctx"].close()
    except Exception:
        pass
    STATE["ctx"] = None
    announce()


def main():
    threading.Thread(target=reader, daemon=True).start()
    send(type="worker", ready=True)
    was_open = False
    last_active, last_pages = time.time(), None
    while True:
        try:
            msg = CMDS.get(timeout=2)
        except queue.Empty:
            if STATE["ctx"] or was_open:              # notice a browser window you closed
                now = browser_alive()
                if now != was_open:
                    announce()
                    last_active = time.time()
                was_open = now
                if now:
                    hide_taskbar_button()             # a new Chrome window (e.g. a popup) gets no button either
                    # idle: no command for a while and no page in the Pivot browser moved (Settings, 0 = never)
                    idle = float(STATE.get("idle_min") or 0)
                    try:
                        pages = tuple(pg.url for pg in STATE["ctx"].pages)
                    except Exception:
                        pages = last_pages
                    if pages != last_pages:
                        last_pages, last_active = pages, time.time()
                    elif idle > 0 and time.time() - last_active > idle * 60:
                        print(f"Closed the Pivot browser: nothing happened in it for {idle:g} min (Settings > Pivot browser). "
                              "Your login is kept: open it again any time.", flush=True)
                        close_browser({})
                        was_open = False
            continue
        last_active = time.time()
        if msg is None or msg.get("cmd") == "quit":
            break
        fn = HANDLERS.get(msg.get("cmd"))
        if not fn:
            send(type="error", text=f"unknown worker command {msg.get('cmd')}")
            continue
        try:
            fn(msg)
            was_open = browser_alive() if msg.get("cmd") in ("open_browser", "close_browser") else was_open
        except E.Quit:
            send(type="job", state="finished", stopped="stopped by you")
        except Exception as e:           # never let the worker die silently
            traceback.print_exc()
            send(type="job", state="error", text=f"{type(e).__name__}: {str(e)[:300]}")
    close_browser({})
    try:
        if STATE["pw"]:
            STATE["pw"].stop()
    except Exception:
        pass


if __name__ == "__main__":
    main()
