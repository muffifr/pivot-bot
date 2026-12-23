"""Checks the engine against a small mock of Pivot's work order page (no login, nothing real is touched).

  python tools/test_engine.py          (needs the bot's own requirements; writes only to a temporary folder)
"""
import argparse
import json
import os
import sys
import tempfile
import time
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.chdir(tempfile.mkdtemp())                     # the engine makes runs/ in the current folder
os.environ["PIVOT_APP_DATA"] = os.getcwd()
from playwright.sync_api import TimeoutError as PWTimeout, sync_playwright  # noqa: E402
from pivot_app import engine as E  # noqa: E402

_until = E.until
E.until = lambda fn, timeout=15.0, every=0.4: _until(fn, min(timeout, 1.5), 0.05)
E.nap = lambda s: time.sleep(min(s, 0.05))
URL = "http://pivot.test/production/workorder/1"


class IO:
    def ask(self, kind, text, *a, **k):
        raise AssertionError("asked: " + text)


def new_run():
    return E.Run(argparse.Namespace(wait_minutes=1, poll_seconds=0.2), auto=True, io=IO())


def card(name, state, body="", extra=""):
    return (f'<div class="v-expansion-panel"><button aria-expanded="true" id="h">10 OP-00 — {name} '
            f'<span id="st">{state}</span></button><div id="b">{body}</div></div>{extra}')


def serve(page, html):
    """html: text, or a function called on every load."""
    page.unroute("**/*")
    page.route("**/*", lambda r: r.fulfill(content_type="text/html; charset=utf-8",
                                           body="<meta charset=utf-8>" + (html() if callable(html) else html)))
    page.goto(URL)


def op(key, name, **k):
    return dict(dict(key=key, code="OP-00", name=name, optional=False, action="run", value=Decimal(5), source=""), **k)


def test_slow_typing(page):
    class Field:
        value = ""

        def fill(self, t): self.value = t
        def press_sequentially(self, t, delay=0): raise PWTimeout("slow")
        def input_value(self): return self.value
    f = Field()
    assert E.type_full(f, "WO-2026-080001") and f.value == "WO-2026-080001"


def test_submit_pressed_again(page):
    serve(page, """<button onclick="n.save++;show('Save','Submit')">Save</button><div id=x></div><script>
      n={save:0,sub:0}; function show(...b){document.body.innerHTML='<div id=e></div>'+b.map(t=>`<button onclick="go('${t}')">${t}</button>`).join('')}
      function go(t){ if(t=='Save'){n.save++} if(t=='Approve')show('Release'); if(t=='Release')show('OP-00 — MIXING');
        if(t=='Submit'){ if(++n.sub==1) e.innerHTML='<div class="v-alert text-error">Production item is required.</div>'; else show('Approve') } }
      </script>""")
    run = new_run()
    E.lifecycle(page, run)
    assert page.evaluate("[n.save, n.sub]") == [1, 2]
    assert "Production item is required." in (run.dir / "run.log").read_text(encoding="utf-8")


def test_frozen_while_waiting(page):
    """The second Request materials press hangs (spinner); after a reload Pivot shows Start run."""
    loads = []

    def html():
        loads.append(1)
        out = '<table><thead><tr><th>Item</th><th>Actual output</th></tr></thead><tr><td>Mix</td><td><input></td></tr></table>'
        first = '<button onclick="if(this.p)this.disabled=true;this.p=1">Request materials</button>'
        start = '<button onclick="st.textContent=`Running`;b.innerHTML=out.innerHTML">Start run</button>'
        return (card("MIXING", "In setup", first if len(loads) == 1 else start)
                + f'<template id=out>{out}<button onclick="v=b.querySelector(`input`).value;b.querySelector(`td+td`).textContent=v;'
                  'this.remove();st.textContent=`Completed`">Complete</button></template>')
    serve(page, html)
    run = new_run()
    assert E.run_operation(page, run, op("mixing", "Mixing"), None) == [("Mix", Decimal(5))], run.stopped
    assert len(loads) == 2


def test_skip_step_the_order_lacks(page):
    serve(page, card("SHEET CLING", "Completed"))
    run = new_run()
    E.operations(page, run, dict(ops=[op("syrup_cleaning", "Syrup Cleaning", action="skip", optional=True)]))
    assert run.results[0][2] == "NOT IN THIS ORDER" and not run.stopped
    try:                                         # a step that must run is never passed over
        E.operations(page, run, dict(ops=[op("mixing", "Mixing")]))
    except E.Quit:
        return
    raise AssertionError("a missing Mixing step did not stop the run")


def test_machine_refused(page):
    serve(page, card("MIXING", "Pending", '<button onclick="d.hidden=false">Start setup</button>', """
      <div id=e></div><div role=dialog id=d hidden><input role=combobox><div role=listbox>
      <div role=option onclick="m=0">MC-01 — MIXER 01</div><div role=option onclick="m=1">MC-07 — DRYER 02</div></div>
      <button onclick="d.hidden=true;if(m)st.textContent='In setup';else e.innerHTML='<div class=\\'v-alert text-error\\'>Machine is busy</div>'">Confirm</button></div>"""))
    run = new_run()
    o = op("mixing", "Mixing")
    hdr, c = E.op_card(page, o)
    assert "DRYER 02" in E.setup_with_retry(page, run, o, c, hdr)
    assert "Machine is busy" in run.warnings[0] and "DRYER 02" in run.warnings[0]


def test_password_not_saved(page):
    serve(page, '<input type=password value="secret1"><input value="shown">')
    run = new_run()
    run.debug(page, "login")
    txt = next(run.dir.glob("*_controls.txt")).read_text(encoding="utf-8")
    assert "secret1" not in txt and "shown" in txt


def test_wait_a_day_for_materials(page):
    from pivot_app import server as S
    f = S.DATA / "settings.json"
    f.write_text(json.dumps({"wait_minutes": 60, "poll_seconds": 30}))          # saved by an older version
    assert S.load_settings()["wait_minutes"] == 1440 and S.load_settings()["poll_seconds"] == 30
    f.write_text(json.dumps({"wait_minutes": 90}))
    assert S.load_settings()["wait_minutes"] == 90
    S.save_settings({"wait_minutes": 60})                                       # typed by you: kept
    assert S.load_settings()["wait_minutes"] == 60


if __name__ == "__main__":
    failed = 0
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=os.environ.get("CHROMIUM") or None)
        for name, fn in [(n, f) for n, f in list(globals().items()) if n.startswith("test_")]:
            pg = browser.new_page()
            pg.set_default_timeout(1500)
            try:
                fn(pg)
                print("PASS", name)
            except (Exception, AssertionError) as e:
                failed += 1
                print("FAIL", name, type(e).__name__, str(e)[:300])
            pg.close()
        browser.close()
    sys.exit(1 if failed else 0)
