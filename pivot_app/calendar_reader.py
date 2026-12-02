"""Reads work orders out of the Pivot web app (the Work Orders list and each work order's steps).

It works in its OWN browser tab so it never disturbs the page you are using. Nothing is changed in Pivot:
it only reads. If the page does not look like expected, a debug snapshot is saved and a clear error is raised.
"""
from __future__ import annotations

import re

from . import calendar_store as calstore
from . import engine as E

TABLES_JS = """() => [...document.querySelectorAll('table')].filter(t => t.offsetParent !== null).map(t => ({
  headers: [...t.querySelectorAll('thead th')].map(h => h.innerText.trim()),
  rows: [...t.querySelectorAll('tbody tr')].map(r => [...r.querySelectorAll('td')].map(c => c.innerText.trim().replace(/\\s+/g, ' '))),
  links: [...t.querySelectorAll('tbody tr')].map(r => { const a = r.querySelector('a[href]'); return a ? a.href : ''; })
}))"""

COLS = {
    "doc": re.compile(r"document\s*(no|number|#)|^(wo|work order)\s*(no|number|#)?$|^number$|^doc", re.I),
    "date": re.compile(r"document\s*date|^date$|order\s*date|^start", re.I),
    "item": re.compile(r"production\s*item|^item\b|product", re.I),
    "status": re.compile(r"^status$", re.I),
    "qty": re.compile(r"planned\s*qty|^qty|quantity", re.I),
    "bom": re.compile(r"^bom", re.I),
    "stage": re.compile(r"^(stage|current\s*(step|operation))$", re.I),
    "progress": re.compile(r"^progress$", re.I),
}
STATE_WORDS = ["completed", "skipped", "on hold", "in setup", "in progress", "running", "pending"]


class ReaderError(Exception):
    pass


LOAD_DELAY = 5.0          # seconds to wait for Pivot pages to load; set from Settings by the worker


def set_delay(seconds):
    global LOAD_DELAY
    try:
        LOAD_DELAY = max(0.0, float(seconds))
    except (TypeError, ValueError):
        LOAD_DELAY = 5.0


def settle(page, extra=1.0):
    """Give a freshly loaded / changed page time to finish loading (network quiet, then the fixed delay)."""
    try:
        page.wait_for_load_state("networkidle", timeout=int(max(LOAD_DELAY, 1) * 1000) + 5000)
    except Exception:
        pass
    E.nap(LOAD_DELAY * extra)


def map_columns(headers):
    m = {}
    for i, h in enumerate(headers):
        for k, rx in COLS.items():
            if k not in m and rx.search(h or ""):
                m[k] = i
    return m


def find_list_table(page):
    best = None
    for t in page.evaluate(TABLES_JS):
        cols = map_columns(t["headers"])
        if "doc" in cols and "date" in cols and (best is None or len(t["rows"]) >= len(best[0]["rows"])):
            best = (t, cols)
    return best


def open_work_orders(page, wo_url, log):
    """Open the Work Orders page directly by its address (no clicking through the sidebar)."""
    page.goto(wo_url)
    settle(page)
    if not E.until(lambda: find_list_table(page), 12):
        page.reload()                      # e.g. we were already on this address, deeper inside a work order
        settle(page)
    if not E.until(lambda: find_list_table(page), 40):
        raise ReaderError(f"The page {wo_url} did not show a Work Orders table. If Pivot asked you to log in, log in "
                          f"in the Pivot browser first. Otherwise check the address in Settings.")
    log("Work Orders list is open")


def next_button(page):
    for name in (re.compile(r"next page|go to next|next", re.I),):
        b = page.get_by_role("button", name=name)
        for i in range(b.count()):
            if b.nth(i).is_visible():
                return b.nth(i)
    return None


def total_count(page):
    """The 'of 81' number under the table ('1-25 of 81'), else None."""
    try:
        m = re.search(r"\d+\s*[-–]\s*\d+\s+of\s+(\d+)", page.inner_text("body"))
        return int(m.group(1)) if m else None
    except Exception:
        return None


def show_all_rows(page, log):
    """Set 'Items per page' to All so the whole list is on one page. Returns True if it worked."""
    try:
        box = page.get_by_role("combobox", name=re.compile(r"items per page", re.I)).first
        if not box.count() or not box.is_visible():
            return False
        before = len((find_list_table(page) or ({"rows": []},))[0]["rows"])
        box.click()
        opt = page.locator("[role=listbox] [role=option]:visible").filter(has_text=re.compile(r"^\s*All\s*$", re.I))
        if not E.until(lambda: opt.count() > 0, 5):
            page.keyboard.press("Escape")
            return False
        opt.first.click()
        total = total_count(page)
        E.until(lambda: len((find_list_table(page) or ({"rows": []},))[0]["rows"]) > before
                or (total is not None and before >= total), max(LOAD_DELAY, 1) + 25)
        settle(page, 0.3)
        log("showing all rows on one page")
        return True
    except Exception:
        return False


def read_list(page, log, max_pages=300):
    """All rows of the Work Orders list. Returns (rows, cols, total) - total is Pivot's own count or None."""
    total = total_count(page)
    if total and total > len(find_list_table(page)[0]["rows"]):
        show_all_rows(page, log)
    rows, seen_sig, cols = [], set(), None
    for pageno in range(1, max_pages + 1):
        E.check_stop()
        found = find_list_table(page)
        if not found:
            raise ReaderError("The Work Orders table disappeared while reading.")
        t, cols = found
        sig = tuple(tuple(r) for r in t["rows"][:3])
        if sig in seen_sig:
            break
        seen_sig.add(sig)
        links = t.get("links") or []
        for n, r in enumerate(t["rows"]):
            if len(r) > max(cols.values()):
                rows.append(dict({k: r[i] for k, i in cols.items()}, href=links[n] if n < len(links) else ""))
        log(f"read page {pageno}: {len(t['rows'])} rows (total {len(rows)}{f' of {total}' if total else ''})")
        if total and len(rows) >= total:
            break
        nb = next_button(page)
        if nb is None or not nb.is_enabled() or nb.get_attribute("disabled") is not None:
            break
        nb.click()
        # wait for the NEXT page to really arrive (Pivot loads it from the server; a fixed pause was too short)
        changed = lambda: (lambda f: f and tuple(tuple(r) for r in f[0]["rows"][:3]) != sig)(find_list_table(page))
        if not E.until(changed, max(LOAD_DELAY, 1) + 30):
            raise ReaderError(f"Page {pageno + 1} of the Work Orders list did not load (read {len(rows)} rows so far).")
        settle(page, 0.2)
    return rows, cols, total


def to_records(raw_rows):
    """Raw table rows -> clean records (ISO dates, void ones dropped)."""
    order = calstore.infer_order([r.get("date", "") for r in raw_rows])
    out, undated = [], 0
    for r in raw_rows:
        iso = calstore.norm_date(r.get("date", ""), order)
        if not iso:
            undated += 1
        out.append({"doc": r.get("doc", "").strip(), "date": iso, "item": r.get("item", ""), "status": r.get("status", ""),
                    "qty": r.get("qty", ""), "bom": r.get("bom", ""), "step": stage_step(r.get("stage", ""), r.get("progress", "")),
                    "href": r.get("href", "")})
    return out, undated, order


def stage_step(stage, progress=""):
    """List's Stage cell 'OP-07 — CUTTING Pending' + Progress '7 / 9' -> 'Cutting - Pending (7/9)'."""
    o = parse_op(stage)
    if not o:
        return ""
    p = re.sub(r"\s+", "", progress or "")
    return f"{o['name']} - {o['status'].capitalize()}" + (f" ({p})" if re.fullmatch(r"\d+/\d+", p) else "")


def parse_op(text):
    t = re.sub(r"\s+", " ", text or "").strip()
    m = re.search(r"(OP-\d+)\s*[—–-]\s*(.+)$", t)
    if not m:
        return None
    rest = m.group(2)
    state = "pending"
    for w in STATE_WORDS:
        if rest.lower().endswith(w):
            state, rest = w, rest[: -len(w)].strip()
            break
    rest = re.sub(r"\bOptional\b", "", rest).strip()
    return {"code": m.group(1), "name": rest.title(), "status": state}


def current_step(ops):
    for o in ops:
        if o["status"] not in ("completed", "skipped"):
            return f"{o['name']} - {o['status'].capitalize()}"
    return "All steps done" if ops else ""


def locate_row(page, doc, log, max_pages=80):
    for _ in range(max_pages):
        E.check_stop()
        # a cell must equal the number exactly: "WO-2026-1" must not pick the row of "WO-2026-12"
        i = page.evaluate("""d => [...document.querySelectorAll('tbody tr')].findIndex(r => r.offsetParent !== null &&
            [...r.querySelectorAll('td')].some(c => c.innerText.trim() === d))""", doc)
        if i >= 0:
            return page.locator("tbody tr").nth(i)
        nb = next_button(page)
        if nb is None or not nb.is_enabled() or nb.get_attribute("disabled") is not None:
            return None
        nb.click()
        E.nap(max(0.6, LOAD_DELAY * 0.4))
    return None


def read_details(page, doc, wo_url, log):
    """Open one work order from the list (searching through the pages) and read its steps. Read-only."""
    open_work_orders(page, wo_url, log)
    row = locate_row(page, doc, log)
    if row is None:
        raise ReaderError(f"{doc} was not found in the Work Orders list.")
    row_text = row.inner_text()
    link = row.locator("a", has_text=doc)
    (link.first if link.count() else row).click()
    settle(page, 0.5)
    if not E.until(lambda: page.get_by_role("button", name=re.compile(r"OP-\d+")).count() > 0, 20):
        if re.search(r"\bdraft\b", row_text, re.I) or re.search(r"\bdraft\b", E.read_field(page, "Status"), re.I):
            return {"ops": [], "step": "No steps yet (Draft)"}
        raise ReaderError(f"its steps (OP-01, OP-02 ...) did not appear after opening it")
    ops = []
    btns = page.get_by_role("button", name=re.compile(r"OP-\d+"))
    for i in range(btns.count()):
        o = parse_op(btns.nth(i).inner_text())
        if o:
            ops.append(o)
    return {"ops": ops, "step": current_step(ops)}
