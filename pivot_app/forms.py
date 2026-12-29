"""WhatsApp forms: one text file per batch in pivot_data/forms/ becomes a work order (Forms tab).

Claude reads the photo, asks the owner, and writes the file; the bot makes the order, runs it up to the first step
without a number (normally Cutting), and goes on once the numbers are added. The files use the same "Label: value" lines
as the New work order import, plus:
  Approved: <when the owner said yes>     the bot starts a form by itself only with this line, once per value
  Cutting complete: yes                   without it the Cutting and Air drying numbers are not used
  Work order: WO-2026-120008              the batch is already made: go on with that order, never make another
  Hold: <reason>                          listed, never started
pivot_data/forms_status.json says how far each batch is (no quantities), for Claude's reports.
"""
from __future__ import annotations

import functools
import json
import os
import re
import threading
import time
from pathlib import Path

from . import engine as E
from . import packing as P
from .calendar_store import is_complete, is_void

OWN_LABELS = {"approved": "approved", "cutting complete": "cut_done", "work order": "wo", "hold": "hold"}
AFTER_CUTTING = ("cutting", "air_drying")
WO_RE = re.compile(r"WO-\d{4}-\d+", re.I)
WAIT_MINUTES = 20               # one order waiting for materials must not hold up the others for a day...
RECHECK_SECONDS = 10 * 60       # ...it is looked at again after this
MATERIALS_RE = re.compile(r"materials for .* not approved|waiting for materials", re.I)
NUMBER_RE = re.compile(r"waiting for the .* number", re.I)


def normal_stop(text) -> bool:
    """A form's run ended where it should (it goes on later): nothing went wrong."""
    return bool(MATERIALS_RE.search(text or "") or NUMBER_RE.search(text or ""))


def _yes(v) -> bool:
    return str(v or "").strip().lower() in ("yes", "y", "true", "done")


def parse(text: str) -> dict:
    """-> {batch, wo, approved, hold, note, data (for build_plan)}. Raises E.DataError."""
    own, rest = {}, []
    for line in text.splitlines():
        key = OWN_LABELS.get(E._k(line.split(":", 1)[0])) if ":" in line else None
        if key:
            own[key] = line.split(":", 1)[1].strip()
        else:
            rest.append(line)
    data = E.parse_text_content("\n".join(rest))
    batch = str(data.get("batch") or "").strip().upper()
    if not batch:
        raise E.DataError("no Batch line")
    wo = own.get("wo", "").upper()
    if wo and not WO_RE.fullmatch(wo):
        raise E.DataError(f"Work order '{wo}' should look like WO-2026-120008")
    note = ""
    if not _yes(own.get("cut_done")) and any(data["outputs"].pop(k, None) for k in AFTER_CUTTING):
        note = "cutting numbers not used: cutting is not complete"
    E.build_plan(data)                                       # finds wrong numbers and dates now, not during the run
    approved = own.get("approved", "")
    return dict(batch=batch, wo=wo, hold=own.get("hold", ""), note=note, data=data,
                approved="" if approved.lower() == "no" else approved)


def _locked(fn):
    @functools.wraps(fn)
    def inner(self, *a, **k):
        with self.lock:
            return fn(self, *a, **k)
    return inner


class Forms:
    """The drop folder and what happened to each batch. Only the server uses it, so only one process writes the file."""

    def __init__(self, data_dir, work_orders):
        self.dir, self.file = Path(data_dir) / "forms", Path(data_dir) / "forms_status.json"
        self.dir.mkdir(parents=True, exist_ok=True)
        self.work_orders = work_orders                       # () -> {doc: calendar item}
        self.lock = threading.RLock()
        self.rec = {}                                        # batch -> what the bot did; kept when the file goes away
        self.fault = ""
        if self.file.exists():
            try:
                self.rec = json.loads(self.file.read_text(encoding="utf-8")).get("record") or {}
            except (OSError, ValueError) as e:               # never start from nothing: that could make orders twice
                self.fault = f"forms_status.json could not be read ({e}): no form is started until it is fixed"

    def _files(self) -> dict:
        """key (batch, or the file's name when it has none) -> parsed form, or {error}."""
        out = {}
        for f in sorted(self.dir.glob("*.txt")):
            text = ""
            try:
                text = f.read_text(encoding="utf-8-sig", errors="replace")
                form = dict(parse(text), mtime=f.stat().st_mtime)
                key = form["batch"]
                if key in out:
                    form = {"batch": key, "error": f"two files for batch {key} ({f.name} and another)"}
            except (E.DataError, OSError) as e:
                form = {"batch": "", "error": f"{f.name}: {e}"}
                key = f.name
                m = re.search(r"^[ \t]*Batch(?: no| number)?[ \t]*:[ \t]*(\S+)", text, re.I | re.M)
                if m and m.group(1).upper() not in out:
                    key = form["batch"] = m.group(1).upper()
            out[key] = form
        return out

    def _entry(self, key, form, wos) -> dict:
        r = self.rec.get(key, {})
        wo = form.get("wo") or r.get("wo") or next((d for d, w in wos.items() if str(w.get("batch") or "").upper() == key
                                                    and not is_void(w.get("status"))), "")
        piv = wos.get(wo) or {}
        status, note = r.get("state") or "pending", r.get("note") or form.get("note") or ""
        if is_complete(piv.get("status")):
            status = "complete"
        elif form.get("error") and not r.get("active"):
            status, note = "error", form["error"]
        elif form.get("hold") and not r.get("active"):
            status, note = "hold", form["hold"]
        newer = r.get("step") and r["updated"] >= piv.get("seen", "")          # than the last calendar sync
        step = r["step"] if newer else piv.get("step") or r.get("step", "")
        return dict(batch=form.get("batch") or r.get("batch", ""), item=(form.get("data") or {}).get("production_item") or r.get("item", ""),
                    form_date=(form.get("data") or {}).get("date") or r.get("form_date", ""), work_order=wo, status=status,
                    step=step, pivot_status=piv.get("status", ""), approved=form.get("approved", ""), note=note,
                    updated=max(r.get("updated", ""), piv.get("seen", "")))

    @_locked
    def refresh(self) -> dict:
        """Read the folder again, write the status file, return {key: entry}."""
        files, wos = self._files(), self.work_orders()
        out = {k: self._entry(k, files.get(k, {}), wos) for k in [*files, *(b for b in self.rec if b not in files)]}
        if self.fault:
            return {k: dict(e, status="error", note=self.fault) for k, e in out.items()}
        text = json.dumps({"forms": list(out.values()), "record": self.rec}, indent=1, ensure_ascii=False)
        if not self.file.exists() or self.file.read_text(encoding="utf-8") != text:
            tmp = self.file.with_suffix(".tmp")
            tmp.write_text(text, encoding="utf-8")
            os.replace(tmp, self.file)
        return out

    @_locked
    def next_ready(self, min_age=0):
        """The batch to run now, or None. min_age: leave a file alone that was written less than this many seconds ago."""
        files, entries = self._files(), self.refresh()
        if any(r.get("active") for r in self.rec.values()):
            return None
        able = [k for k, e in entries.items() if k in files and files[k].get("approved")
                and e["status"] not in ("error", "hold", "complete", "check in Pivot")
                and time.time() - files[k]["mtime"] >= min_age]
        fresh = [k for k in able if files[k]["approved"] != self.rec.get(k, {}).get("used")]
        again = [k for k in able if entries[k]["status"] == "waiting for materials"
                 and time.time() - self.rec[k]["at"] > RECHECK_SECONDS]
        return next(iter(fresh + again), None)

    @_locked
    def job(self, batch) -> dict:
        """{data, wo} for the run. Raises E.DataError when this form must not run."""
        if self.fault:
            raise E.DataError(self.fault)
        files = self._files()
        if batch not in files:
            raise E.DataError(f"no form for batch {batch}")
        e = self._entry(batch, files[batch], self.work_orders())
        if e["status"] in ("error", "hold", "complete", "check in Pivot"):
            raise E.DataError(f"{batch}: {e['status']}" + (f" ({e['note']})" if e["note"] else ""))
        return {"data": files[batch]["data"], "wo": e["work_order"], "approved": files[batch]["approved"], "item": e["item"],
                "form_date": e["form_date"]}

    @_locked
    def begin(self, batch) -> dict:
        busy = next((b for b, r in self.rec.items() if r.get("active")), None)
        if busy:
            raise E.DataError(f"{busy} is running")
        j = self.job(batch)
        r = self.rec.setdefault(batch, {"batch": batch})
        r.update(active=True, begun=False, state="starting", used=j["approved"], wo=j["wo"], item=j["item"],
                 form_date=j["form_date"], note="")
        self._stamp(r)
        return j

    def _stamp(self, r):
        r.update(at=time.time(), updated=time.strftime("%Y-%m-%d %H:%M"))
        self.refresh()

    @_locked
    def event(self, batch, status="", step="", wo=""):
        """News from the run that is going on."""
        r = self.rec[batch]
        r["begun"] = True
        r.update({k: v for k, v in (("state", status), ("step", step), ("wo", wo)) if v})
        self._stamp(r)

    @_locked
    def finish(self, batch, res):
        """res: {docno, stopped, last_ok, step}. The reason itself is not kept: it can name recipe quantities."""
        r = self.rec[batch]
        if WO_RE.fullmatch(res["docno"]):
            r["wo"] = res["docno"]
        stopped, note = res["stopped"], ""
        if not r.get("wo") and (res["last_ok"] == "header" or res["last_ok"].startswith("lifecycle")) \
                and stopped != "you did not approve the header":
            state, note = "check in Pivot", "Save was pressed but no order number was seen"
        elif not stopped:
            state = "complete"
        elif MATERIALS_RE.search(stopped):
            state = "waiting for materials"
        elif NUMBER_RE.search(stopped):
            state = "waiting for number"
        else:
            state, note = "stopped", "stopped by you" if stopped.startswith("stopped by you") else "the reason is in the app's History"
        r.update(active=False, state=state, step=res["step"], note=note)
        self._stamp(r)

    @_locked
    def settle(self, only_begun=False):
        """No run is going on any more (it died, or never started): nothing may stay 'running'."""
        for r in self.rec.values():
            if not r.get("active") or (only_begun and not r.get("begun")):
                continue
            if not r.get("begun"):
                r.update(state="pending", note="the last start did not go through: press Start or approve it again")
            elif r.get("wo"):
                r.update(state="stopped", note="the run was cut off")
            else:
                r.update(state="check in Pivot", note="the run was cut off: an order may exist")
            r["active"] = False
            self._stamp(r)

    @_locked
    def link(self, batch, wo):
        """The person looked in Pivot: this is the batch's order, or ('') there is none."""
        wo = str(wo or "").strip().upper()
        if wo and not WO_RE.fullmatch(wo):
            raise E.DataError(f"'{wo}' should look like WO-2026-120008")
        if self.fault:
            raise E.DataError(self.fault)
        r = self.rec.setdefault(batch, {"batch": batch})
        if r.get("active"):
            raise E.DataError(f"{batch} is running")
        r.update(wo=wo, state="pending", used="", note="", step="")
        self._stamp(r)


# ----------------------------------------------------------------------------- the run (worker process)

class FormIO:
    """Passes everything on to the app and reports the form's status on the way. report(status=, step=, wo=)."""

    def __init__(self, io, report):
        self.io, self.report = io, report

    def docno(self, wo):
        self.report(wo=wo)

    def alert(self, kind, text=""):
        m = re.match(r"\S+ OP-\d+ (.+?): materials", text or "")
        if kind in ("materials", "materials_ok"):
            self.report(status="waiting for materials" if kind == "materials" else "running", step=m.group(1) if m else "")
        self.io.alert(kind, text)

    def ask(self, *a, **k):
        self.report(status="needs you")
        ans = self.io.ask(*a, **k)
        self.report(status="running")
        return ans


def next_step(run, plan) -> str:
    done = {r[1] for r in run.results}
    return next((o["name"] for o in plan["ops"] if o["name"] not in done), "")


def run_form(page, args, plan, wo, auto, io):
    """Make the form's work order, or go on with `wo`, up to the first step without a number. Returns the Run."""
    plan["stop_no_number"] = True
    if not wo:
        return E.execute(page, args, plan, resume=False, auto=auto, io=io)
    run = E.Run(args, auto, io)
    run.docno = wo
    try:
        P.open_wo(page, run, args, wo)
        remarks = E.norm(page.get_by_label("Remarks", exact=True).first.input_value(timeout=5000))
        if remarks and plan["batch"].lower() not in remarks.lower():      # never put numbers in another batch's order
            run.stopped = f"{wo} has '{remarks}' in Remarks, not batch {plan['batch']}"
    except E.Quit as e:
        run.stopped = run.stopped or ("stopped by you (Stop button)" if isinstance(e, E.Stopped) else "stopped")
    except Exception as e:
        run.stopped = f"could not open {wo}: {type(e).__name__}: {str(e)[:200]}"
        run.debug(page, "form_open")
    if run.stopped:
        run.log("STOP: " + run.stopped)
        return run
    return E.execute(page, args, plan, resume=True, auto=auto, io=io)
