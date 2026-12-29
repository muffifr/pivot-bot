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


def test_materials_alert_says_what_to_approve(page):
    """The phone and the store's WhatsApp get the same words: order, step, requisition, batch and date."""
    alerts = []

    class Alerts(IO):
        def alert(self, kind, text=""):
            alerts.append((kind, text))
    serve(page, '<div class=v-input><label for=r>Remarks</label><input id=r value=7860671M></div>'
                '<div class=v-input><label for=d>Document date</label><input id=d value=2026-12-22></div>'
          + card("MIXING", "In setup", '<button onclick="q.textContent=`MR-2026-120021`">Request materials</button><i id=q></i>'))
    run = E.Run(argparse.Namespace(wait_minutes=0.01, poll_seconds=0.2), auto=True, io=Alerts())
    run.docno = "WO-2026-120009"
    try:
        E.run_operation(page, run, op("mixing", "Mixing"), None)
    except E.Quit:
        pass
    assert set(alerts) == {("materials", "WO-2026-120009 OP-00 Mixing: materials not approved/issued yet "
                                         "(MR-2026-120021, batch 7860671M, dated 22/12/2026)")}, alerts


def test_materials_waiting_file(page):
    from pivot_app import server as S
    f = S.DATA / "materials_waiting.json"
    text = "WO-2026-120009 OP-00 Decanting: materials not approved/issued yet (MR-2026-120021, batch 7860671M, dated 22/12/2026)"
    S.CORE.publish({"type": "alert", "kind": "materials", "text": text})
    first = json.loads(f.read_text(encoding="utf-8"))
    S.CORE.publish({"type": "alert", "kind": "materials", "text": "row 1/3: " + text})      # the alert repeats: still one entry
    assert json.loads(f.read_text(encoding="utf-8")) == first and len(first) == 1
    e = first["WO-2026-120009 MR-2026-120021"]
    assert (e["text"], e["step"], e["approved"]) == (text, "Decanting", "") and e["since"]
    S.CORE.publish({"type": "alert", "kind": "materials_ok", "text": "WO-2026-120009 OP-00 Decanting: materials approved after 5 min"})
    assert json.loads(f.read_text(encoding="utf-8"))["WO-2026-120009 MR-2026-120021"]["approved"]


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


def test_machine_record(page):
    """MC-01 is refused once; the next step goes straight to a free machine, and never leaves MC-01 out for good."""
    html = card("MIXING", "Pending", '<button onclick="d.hidden=false">Start setup</button>', """
      <div id=e></div><div role=dialog id=d hidden><input role=combobox><div role=listbox>
      <div role=option onclick="m=0">MC-01 — MIXER 01</div><div role=option onclick="m=1">MC-07 — DRYER 02</div></div>
      <button onclick="d.hidden=true;if(m)st.textContent='In setup';else e.innerHTML='<div class=\\'v-alert text-error\\'>Machine is busy</div>'">Confirm</button></div>""")
    for tries in (2, 1):
        serve(page, html)
        run = new_run()
        o = op("mixing", "Mixing")
        hdr, c = E.op_card(page, o)
        assert "DRYER 02" in E.setup_with_retry(page, run, o, c, hdr)
        log = (run.dir / "run.log").read_text(encoding="utf-8")
        assert log.count("trying machine") == tries, log
        rec = E.machine_record()
        assert (rec["MC-01"]["state"], rec["MC-01"]["why"], rec["MC-07"]["state"]) == ("refused", "Machine is busy", "ours")
        E.save_machine(run, "MC-07 — DRYER 02", "free")
    rec = E.machine_record()
    cands = [(0, "MC-01 — MIXER 01", False), (1, "MC-07 — DRYER 02", False)]
    first = lambda **k: E.machine_order(cands, o, rec=rec, **k)[0][0]
    assert len(E.machine_order(cands, o, rec=rec)) == 2 and first() == 1 and first(requested="MC-01") == 0
    rec["MC-01"]["at"] = "2020-01-01T00:00:00"                                  # refused long ago: worth another try
    assert first() == 0


SHORT = """<table><thead><tr><th>Item</th><th>Actual output</th></tr></thead><tr><td>Pulp</td><td><input></td></tr></table>
  <p>Expected ideal 400 (min 350). Actual 5.</p><div id=y %s><label for=r>Yield shortfall reason</label><textarea id=r></textarea></div>
  <button onclick="if(!r.value){y.hidden=false;return} v=b.querySelector('input').value;b.querySelector('td+td').textContent=v;
  y.remove();this.remove();st.textContent='Completed';b.insertAdjacentHTML('beforeend','<p>Yield shortfall — next operation blocked until approved. Reason: x</p>')">Complete</button>"""


class Answers(IO):
    def __init__(self, *a): self.a, self.asked = list(a), []

    def ask(self, kind, text, *a, **k):
        self.asked.append(text)
        return self.a.pop(0)


def test_shortfall_reason(page):
    for hidden in ("", "hidden"):                # the box is there before Complete, or only after it
        serve(page, card("DECANTING", "Running", SHORT % hidden))
        run = new_run()
        run.io = Answers("", "Light drums")      # an empty answer is asked again
        assert E.run_operation(page, run, op("decanting", "Decanting"), None) == [("Pulp", Decimal(5))]
        assert len(run.io.asked) == 2 and "min 350" in run.io.asked[0]
        assert "shortfall_reason Light drums" in (run.dir / "run.log").read_text(encoding="utf-8")
    serve(page, card("DECANTING", "Running", SHORT % ""))
    run = new_run()
    run.io = Answers("q")
    try:
        E.run_operation(page, run, op("decanting", "Decanting"), None)
    except E.Quit:
        assert "no reason" in run.stopped and "Running" in page.inner_text("#h")
        return
    raise AssertionError("Stop did not stop")


def test_shortfall_waits_for_approval(page):
    done = '<table><tr><th>Item</th><th>Actual output</th></tr><tr><td>Pulp</td><td>5</td></tr></table>'
    loads = []

    def html():
        loads.append(1)
        return card("DECANTING", "Completed", done + ("" if len(loads) > 2 else "<p>next operation blocked until approved.</p>"))
    serve(page, html)
    run = new_run()
    run.io = Answers("done", "done")             # the first "approved" came too early
    o = op("decanting", "Decanting")
    hdr, c = E.op_card(page, o)
    E.yield_approval(page, run, hdr, c, o)
    assert len(run.io.asked) == 2 and len(loads) == 3
    loads.clear()
    serve(page, html)
    run.io = Answers("q")
    try:
        E.operations(page, run, dict(ops=[o, op("mixing", "Mixing")]))
    except E.Quit:
        assert "not approved" in run.stopped
        return
    raise AssertionError("went on without the approval")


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


def test_new_pivot_address(page):
    """Pivot moved to mcfoods.pivot-erp.com: addresses saved by older versions follow, others stay."""
    from pivot_app import server as S
    f = S.DATA / "settings.json"
    f.write_text(json.dumps({"url": "https://pivot-erp.com", "items_url": "http://www.pivot-erp.com/items", "boms_url": "http://127.0.0.1/boms"}))
    s = S.load_settings()
    assert (s["url"], s["items_url"], s["boms_url"], s["work_orders_url"]) == (
        "https://mcfoods.pivot-erp.com", "https://mcfoods.pivot-erp.com/items", "http://127.0.0.1/boms",
        "https://mcfoods.pivot-erp.com/production/workorder")
    f.unlink()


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
