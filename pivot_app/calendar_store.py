"""Work order cache behind the calendar (pivot_data/workorders.json).

Rows come from the Pivot Work Orders list (sync) and from runs the bot did itself.
A day is GREEN when every (non-void) work order on it is complete, AMBER when at least one is not.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import threading
import time
from pathlib import Path

COMPLETE_RE = re.compile(r"^\s*(completed?|closed|done|finished)\s*$", re.I)
VOID_RE = re.compile(r"void|cancel", re.I)
MONTHS = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}


def is_complete(status: str) -> bool:
    return bool(COMPLETE_RE.match(status or ""))


def is_void(status: str) -> bool:
    return bool(VOID_RE.search(status or ""))


def infer_order(texts):
    """For dates like 11/12/2026: 'dm' (day first) or 'md' (month first), judged from all rows. Default day first."""
    dm = md = 0
    for t in texts:
        m = re.match(r"^\s*(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{2,4})", t or "")
        if m:
            a, b = int(m.group(1)), int(m.group(2))
            dm += a > 12
            md += b > 12
    return "md" if md > dm else "dm"


def norm_date(text: str, order: str = "dm"):
    """-> 'YYYY-MM-DD' or None."""
    t = (text or "").strip()
    if not t:
        return None
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})", t)
    if m:
        return f"{m.group(1)}-{m.group(2)}-{m.group(3)}"
    m = re.match(r"^(\d{1,2})[ \-/]([A-Za-z]{3})[a-z]*[ \-/,]*(\d{4})", t)           # 18 Nov 2026 / 18-Nov-2026
    if m and m.group(2).lower() in MONTHS:
        return f"{int(m.group(3)):04d}-{MONTHS[m.group(2).lower()]:02d}-{int(m.group(1)):02d}"
    m = re.match(r"^([A-Za-z]{3})[a-z]*\.? (\d{1,2}),? (\d{4})", t)                  # Nov 18, 2026
    if m and m.group(1).lower() in MONTHS:
        return f"{int(m.group(3)):04d}-{MONTHS[m.group(1).lower()]:02d}-{int(m.group(2)):02d}"
    m = re.match(r"^(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{2,4})", t)
    if m:
        a, b, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        y = y + 2000 if y < 100 else y
        d, mo = (a, b) if order == "dm" else (b, a)
        try:
            return dt.date(y, mo, d).isoformat()
        except ValueError:
            return None
    return None


class Store:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.lock = threading.Lock()
        self.data = {"items": {}, "last_sync": None}
        if self.path.exists():
            try:
                self.data = json.loads(self.path.read_text(encoding="utf-8"))
            except ValueError:
                pass
        self.data.setdefault("items", {})

    def save(self):
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, indent=1), encoding="utf-8")
        os.replace(tmp, self.path)

    def upsert(self, rows, source="pivot", sync=False):
        """rows: [{doc, date(ISO), item, status, qty?, bom?}]. Keeps steps already loaded."""
        n = 0
        with self.lock:
            for r in rows:
                doc = (r.get("doc") or "").strip()
                if not doc:
                    continue
                old = self.data["items"].get(doc, {})
                new = dict(old)
                for k in ("date", "item", "status", "qty", "bom", "href", "batch"):
                    if r.get(k) not in (None, ""):
                        new[k] = r[k]
                new["doc"], new["source"] = doc, source
                if source == "bot":
                    new["by_bot"] = True            # stays set, even once the Pivot list shows it
                new["seen"] = time.strftime("%Y-%m-%d %H:%M")
                if old.get("status") != new.get("status"):
                    new.pop("step", None)           # status moved: the step we knew is stale
                    new.pop("ops", None)
                    new.pop("step_error", None)
                if r.get("step"):                   # the list's Stage column gives the step directly
                    new["step"] = r["step"]
                    new.pop("step_error", None)
                self._mark_since(old, new)
                self.data["items"][doc] = new
                n += 1
            if sync:
                self.data["last_sync"] = time.strftime("%Y-%m-%d %H:%M")
            self.save()
        return n

    @staticmethod
    def _mark_since(old, new):
        """Remember since when a work order is on its current step (for the 'stuck' warning)."""
        step_key = lambda it: (re.sub(r"\s*\(\d+/\d+\)\s*$", "", it.get("step") or ""), it.get("status") or "")
        if "since" not in old or step_key(old) != step_key(new):
            new["since"] = time.strftime("%Y-%m-%d %H:%M")

    def prune_missing(self, seen_docs, min_date=None, max_date=None):
        """After a COMPLETE sync: forget work orders Pivot's list no longer shows (voided - Pivot hides those - or
        deleted), and any marked Void/Cancelled. Missing ones only within the list's date range (the list may show one
        financial year only). Returns the removed docs."""
        seen = {d.strip() for d in seen_docs if d}
        gone = []
        with self.lock:
            for doc, it in list(self.data["items"].items()):
                d = it.get("date")
                voided = is_void(it.get("status"))
                missing = doc not in seen and d and not ((min_date and d < min_date) or (max_date and d > max_date))
                if not (voided or missing):
                    continue
                del self.data["items"][doc]
                gone.append(doc)
            if gone:
                self.save()
        return gone

    def set_details(self, doc, details: dict):
        with self.lock:
            it = self.data["items"].get(doc)
            if not it:
                return
            if details.get("error"):
                it["step_error"] = details["error"]
            else:
                before = dict(it)
                for k in ("ops", "step"):
                    if k in details:
                        it[k] = details[k]
                it.pop("step_error", None)
                self._mark_since(before, it)
            it["details_at"] = time.strftime("%Y-%m-%d %H:%M")
            self.save()

    def set_note(self, doc, note):
        with self.lock:
            it = self.data["items"].get(doc)
            if not it:
                return
            note = note.strip()[:500]
            if note:
                it["note"] = note
            else:
                it.pop("note", None)
            self.save()

    def clear(self):
        with self.lock:
            self.data = {"items": {}, "last_sync": None}
            self.save()

    def snapshot(self, stuck_days: float = 0):
        """All work orders. stuck = not complete, not void, and on the same step for more than stuck_days days."""
        now = time.time()
        with self.lock:
            items = []
            for v in self.data["items"].values():
                it = dict(v, complete=is_complete(v.get("status")), void=is_void(v.get("status")))
                days = 0.0
                try:
                    days = (now - time.mktime(time.strptime(v.get("since", ""), "%Y-%m-%d %H:%M"))) / 86400
                except (ValueError, TypeError):
                    pass
                it["days_on_step"] = round(days, 1)
                it["stuck"] = bool(stuck_days and not it["complete"] and not it["void"] and days > stuck_days
                                   and not re.search(r"draft", v.get("status") or "", re.I))
                items.append(it)
            return {"items": items, "last_sync": self.data.get("last_sync"), "stuck_days": stuck_days}
