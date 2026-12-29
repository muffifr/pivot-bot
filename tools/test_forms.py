"""Checks the WhatsApp forms feature (forms.py): the drop folder, the status file, what may start, and one form's run.

  python tools/test_forms.py          (nothing real is touched; writes only to a temporary folder)
"""
import argparse
import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.chdir(tempfile.mkdtemp())
os.environ["PIVOT_APP_DATA"] = os.getcwd()
from pivot_app import engine as E, forms as F  # noqa: E402

FORM = """# from the photo
Production item: SFG038
BOM: BOM-003-ML-Bites v1 drum
Date: 22/12/2026
Batch: 7860671M
Homogenizer weights: 200.4, 200.8
Total pury: 546.2
Total trays: 564
Difference: No
Sheet cling: 564
Cutting:
Air drying:
Run optional: sheet cling
"""


def store(files, wos=None):
    """A fresh forms folder with these files. wos: work orders the calendar knows."""
    d = Path(tempfile.mkdtemp())
    (d / "forms").mkdir()
    for name, text in files.items():
        (d / "forms" / name).write_text(text, encoding="utf-8")
    return F.Forms(d, lambda: wos or {})


def one(s):
    return next(iter(s.refresh().values()))


def test_a_form_without_approval_is_only_listed():
    s = store({"a.txt": FORM})
    f = one(s)
    assert (f["batch"], f["status"], f["item"]) == ("7860671M", "pending", "SFG038")
    assert s.next_ready() is None


def test_an_approved_form_starts_once():
    s = store({"a.txt": FORM + "Approved: 2026-12-29 16:00\n"})
    assert s.next_ready() == "7860671M"
    s.begin("7860671M")
    s.event("7860671M", "running")
    s.finish("7860671M", dict(docno="WO-2026-120009", stopped="broke", last_ok="x", step="Mixing"))
    assert s.next_ready() is None                                  # the same OK is never used twice
    (s.dir / "a.txt").write_text(FORM + "Approved: 2026-12-29 18:00\n", encoding="utf-8")
    assert s.next_ready() == "7860671M"
    assert s.job("7860671M")["wo"] == "WO-2026-120009"             # and it goes on with the same order


def test_hold_is_never_started():
    s = store({"a.txt": FORM + "Approved: now\nHold: owner will explain\n"})
    assert one(s)["status"] == "hold" and s.next_ready() is None
    try:
        s.begin("7860671M")
    except E.DataError:
        return
    raise AssertionError("a form on hold was started")


def test_only_one_form_at_a_time():
    s = store({"a.txt": FORM + "Approved: x\n", "b.txt": FORM.replace("671M", "672S") + "Approved: x\n"})
    s.begin(s.next_ready())
    assert s.next_ready() is None


def test_a_run_that_died_is_never_remade():
    s = store({"a.txt": FORM + "Approved: x\n"})
    s.begin("7860671M")
    s.event("7860671M", "running")
    s = F.Forms(s.dir.parent, dict)                                # the app was closed and started again
    s.settle()
    assert one(s)["status"] == "check in Pivot"
    (s.dir / "a.txt").write_text(FORM + "Approved: y\n", encoding="utf-8")
    assert s.next_ready() is None
    s.link("7860671M", "")                                         # you looked: no order in Pivot
    assert s.next_ready() == "7860671M"


def test_a_run_that_never_began_is_pending_again():
    s = store({"a.txt": FORM + "Approved: x\n"})
    s.begin("7860671M")
    s.settle()
    assert one(s)["status"] == "pending"


def test_stopped_before_save_can_be_made_again_but_not_after():
    for last, want in (("", "stopped"), ("batch", "stopped"), ("header", "check in Pivot"), ("lifecycle:Save", "check in Pivot")):
        s = store({"a.txt": FORM + "Approved: x\n"})
        s.begin("7860671M")
        s.finish("7860671M", dict(docno="not yet assigned", stopped="broke", last_ok=last, step=""))
        assert one(s)["status"] == want, last


def test_outcomes():
    for stopped, want in (("", "complete"), ("waiting for the Cutting number", "waiting for number"),
                          ("materials for OP-00 Decanting not approved after 20 minutes. Use resume once they are.",
                           "waiting for materials"), ("stopped by you (Stop button)", "stopped")):
        s = store({"a.txt": FORM + "Approved: x\n"})
        s.begin("7860671M")
        s.finish("7860671M", dict(docno="WO-2026-120009", stopped=stopped, last_ok="x", step="Cutting"))
        assert one(s)["status"] == want, stopped


def test_materials_are_looked_at_again_after_other_forms():
    s = store({"a.txt": FORM + "Approved: x\n", "b.txt": FORM.replace("671M", "672S") + "Approved: x\n"})
    s.begin("7860671M")
    s.finish("7860671M", dict(docno="WO-2026-120009", stopped="materials for X not approved after 20 minutes.",
                              last_ok="x", step="Decanting"))
    assert s.next_ready() == "7860672S"
    s.begin("7860672S")
    s.finish("7860672S", dict(docno="WO-2026-120010", stopped="", last_ok="x", step=""))
    assert s.next_ready() is None                                  # too soon
    s.rec["7860671M"]["at"] -= F.RECHECK_SECONDS + 1
    assert s.next_ready() == "7860671M"


def test_cutting_numbers_need_cutting_complete():
    cut = FORM.replace("Cutting:", "Cutting: 120").replace("Air drying:", "Air drying: 95")
    s = store({"a.txt": cut})
    assert "cutting" not in s.job("7860671M")["data"]["outputs"] and "not complete" in one(s)["note"]
    s = store({"a.txt": cut + "Cutting complete: yes\n"})
    assert s.job("7860671M")["data"]["outputs"]["cutting"] == "120"
    assert s.job("7860671M")["data"]["outputs"]["air_drying"] == "95"


def test_a_batch_already_made_is_continued():
    s = store({"a.txt": FORM + "Work order: WO-2026-120008\n"})
    assert s.job("7860671M")["wo"] == "WO-2026-120008"
    s = store({"a.txt": FORM}, {"WO-2026-120011": {"batch": "7860671m", "status": "In progress", "step": "Mixing"}})
    f = one(s)
    assert (f["work_order"], f["step"], f["pivot_status"]) == ("WO-2026-120011", "Mixing", "In progress")
    s = store({"a.txt": FORM}, {"WO-2026-120011": {"batch": "7860671M", "status": "Voided"}})
    assert one(s)["work_order"] == ""


def test_finished_by_hand_in_pivot():
    s = store({"a.txt": FORM + "Work order: WO-2026-120008\nApproved: x\n"}, {"WO-2026-120008": {"status": "Completed"}})
    assert one(s)["status"] == "complete" and s.next_ready() is None


def test_bad_files_are_shown_and_never_started():
    s = store({"a.txt": FORM + "Approved: x\n", "b.txt": FORM + "Approved: x\n", "c.txt": "nonsense",
               "d.txt": FORM.replace("Batch: 7860671M", "Batch:") + "Approved: x\n",
               "e.txt": FORM.replace("671M", "673M").replace("Date: 22/12/2026", "Date: soon") + "Approved: x\n",
               "f.txt": FORM.replace("671M", "674M") + "Approved: x\nWork order: 120\n"})
    got = s.refresh()
    assert sorted(f["status"] for f in got.values()) == ["error"] * 5, got     # a+b: the same batch twice, one entry
    assert s.next_ready() is None


def test_an_unreadable_record_starts_nothing():
    s = store({"a.txt": FORM + "Approved: x\n"})
    s.file.write_text("{half", encoding="utf-8")
    s = F.Forms(s.dir.parent, dict)
    assert one(s)["status"] == "error" and s.next_ready() is None
    assert s.file.read_text(encoding="utf-8") == "{half"


def test_status_file_has_no_quantities():
    s = store({"a.txt": FORM + "Approved: x\n"})
    s.begin("7860671M")
    s.finish("7860671M", dict(docno="WO-2026-120009", stopped="'Sugar' shows 12.5 but 13.25 was used", last_ok="x", step="Mixing"))
    s.refresh()
    text = (s.dir.parent / "forms_status.json").read_text(encoding="utf-8")
    assert "WO-2026-120009" in text and "Mixing" in text
    for secret in ("Sugar", "12.5", "13.25", "200.4", "546.2", "564"):
        assert secret not in text, secret


# ---- the run itself, on a mock page

class IO:
    def __init__(self): self.docs, self.asked = [], []

    def alert(self, kind, text=""): pass
    def docno(self, wo): self.docs.append(wo)

    def ask(self, kind, text, *a, **k):
        self.asked.append(text)
        return "q"


ARGS = argparse.Namespace(wait_minutes=1, poll_seconds=0.2, work_orders_url="http://pivot.test/production/workorder")


def panel(n, name, state="Pending", body=""):
    return (f'<div class="v-expansion-panel"><button aria-expanded="true">{n}0 OP-0{n} — {name} {state}</button>'
            f'<div>{body}</div></div>')


def wo_page(remarks):
    done = '<table><thead><tr><th>Item</th><th>Actual output</th></tr></thead><tr><td>Sheet</td><td>564</td></tr></table>'
    return (f'<div class="v-input"><label for=r>Remarks</label><input id=r value="{remarks}"></div><p>WO-2026-120008</p>'
            + panel(0, "SHEET CLING", "Completed", done) + panel(1, "CUTTING", "Pending", "<button onclick='clicked=1'>Start setup</button>"))


LIST = ('<label for=s>Search</label><input id=s><table><tbody><tr><td><a href="/production/workorder/8">WO-2026-120008</a>'
        '</td></tr></tbody></table>')


def serve(page, remarks):
    page.route("**/*", lambda r: r.fulfill(content_type="text/html; charset=utf-8", body="<meta charset=utf-8>" + (
        wo_page(remarks) if r.request.url.endswith("/8") else LIST)))


def plan():
    p = E.build_plan(E.parse_text_content(FORM))
    p["ops"] = [o for o in p["ops"] if o["key"] in ("sheet_cling", "cutting")]
    return p


def test_run_continues_an_order_and_stops_at_cutting(page):
    serve(page, "7860671M")
    io = IO()
    run = F.run_form(page, ARGS, plan(), "WO-2026-120008", True, io)
    assert run.stopped == "waiting for the Cutting number", run.stopped
    assert run.docno == "WO-2026-120008" and not io.asked
    assert page.evaluate("typeof clicked") == "undefined"
    assert F.next_step(run, plan()) == "Cutting"


def test_run_refuses_an_order_of_another_batch(page):
    serve(page, "7860999X")
    run = F.run_form(page, ARGS, plan(), "WO-2026-120008", True, IO())
    assert "7860999X" in run.stopped and not run.results


def test_new_order_number_is_reported_at_once(page):
    page.route("**/*", lambda r: r.fulfill(content_type="text/html; charset=utf-8", body="""<meta charset=utf-8><body><script>
      const b=(...x)=>document.body.innerHTML='WO-2026-120077'+x.map(t=>`<button onclick="go('${t}')">${t}</button>`).join('');
      function go(t){({Save:()=>b('Submit'),Submit:()=>b('Approve'),Approve:()=>b('Release'),Release:()=>b('OP-00 — MIXING')})[t]()}
      document.body.innerHTML=`<button onclick="go('Save')">Save</button>`</script>"""))
    page.goto("http://pivot.test/new")
    io = IO()
    E.lifecycle(page, E.Run(ARGS, True, io))
    assert io.docs[0] == "WO-2026-120077"


if __name__ == "__main__":
    from playwright.sync_api import sync_playwright
    _until = E.until
    E.until = lambda fn, timeout=15.0, every=0.4: _until(fn, min(timeout, 2), 0.05)
    E.nap = lambda s: time.sleep(min(s, 0.05))
    failed = 0
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=os.environ.get("CHROMIUM") or None)
        for name, fn in [(n, f) for n, f in list(globals().items()) if n.startswith("test_")]:
            pg = browser.new_page()
            pg.set_default_timeout(2000)
            try:
                fn(pg) if fn.__code__.co_argcount else fn()
                print("PASS", name)
            except (Exception, AssertionError) as e:
                failed += 1
                print("FAIL", name, type(e).__name__, str(e)[:300])
            pg.close()
        browser.close()
    sys.exit(1 if failed else 0)
