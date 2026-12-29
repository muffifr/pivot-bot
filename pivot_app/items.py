"""Item templates and creating items in Pivot (Items page -> "Add item" dialog).

A template makes a set of items for one flavour, e.g. Frupia + "Mango" ->
  Dehydrated Leather - Mango - Frupia   (PCs)
  Leather Bites - Mango - Frupia        (KGs) ...
Only Type, Name, Category and Unit are filled in; everything else in the dialog is left as Pivot sets it.
Templates are saved in pivot_data/item_templates.json (kept by updates).
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from . import engine as E

DEFAULT_ITEMS_URL = "https://mcfoods.pivot-erp.com/items"

DEFAULT_TEMPLATES = [{
    "name": "Frupia",
    "type": "Semi-Finished Goods",
    "category": "Production Line",
    "name_format": "{item} - {flavour} - Frupia",
    "items": [
        {"item": "Dehydrated Leather", "unit": "PCs"},
        {"item": "Leather Bites", "unit": "KGs"},
        {"item": "Recipe Mix", "unit": "KGs"},
        {"item": "Tray Filling", "unit": "PCs"},
        {"item": "Wastage", "unit": "KGs"},
    ],
}]


class TemplateError(Exception):
    pass


# ----------------------------------------------------------------------------- templates (stored as JSON)

def templates_file(data_dir) -> Path:
    return Path(data_dir) / "item_templates.json"


def load_templates(data_dir) -> list:
    f = templates_file(data_dir)
    if f.exists():
        try:
            t = json.loads(f.read_text(encoding="utf-8"))
            if isinstance(t, list):
                return t
        except ValueError:
            pass
    return [dict(x, items=[dict(i) for i in x["items"]]) for x in DEFAULT_TEMPLATES]


def clean_template(t: dict) -> dict:
    name = str(t.get("name") or "").strip()
    if not name:
        raise TemplateError("The template needs a name.")
    fmt = str(t.get("name_format") or "").strip() or "{item} - {flavour}"
    if "{item}" not in fmt or "{flavour}" not in fmt:
        raise TemplateError("The name format must contain {item} and {flavour}, e.g.  {item} - {flavour} - Frupia")
    items = [{"item": str(i.get("item") or "").strip(), "unit": str(i.get("unit") or "").strip()}
             for i in (t.get("items") or [])]
    items = [i for i in items if i["item"]]
    if not items:
        raise TemplateError("The template needs at least one item.")
    missing = [i["item"] for i in items if not i["unit"]]
    if missing:
        raise TemplateError("Give a unit for: " + ", ".join(missing))
    return {"name": name, "type": str(t.get("type") or "").strip(), "category": str(t.get("category") or "").strip(),
            "name_format": fmt, "items": items}


def save_templates(data_dir, templates: list) -> list:
    clean = [clean_template(t) for t in templates]
    names = [t["name"].lower() for t in clean]
    dup = {n for n in names if names.count(n) > 1}
    if dup:
        raise TemplateError("Two templates have the same name: " + ", ".join(sorted(dup)))
    templates_file(data_dir).write_text(json.dumps(clean, indent=2), encoding="utf-8")
    return clean


def nice_flavour(text: str) -> str:
    """'mango  langra' -> 'Mango Langra' (each word capitalised, rest of the word kept: 'PLUM' stays 'PLUM')."""
    words = re.sub(r"\s+", " ", str(text or "")).strip().split(" ")
    return " ".join(w[:1].upper() + w[1:] for w in words if w)


def plan_items(template: dict, flavour: str) -> list:
    """-> [{name, unit, type, category}] for one flavour."""
    fl = nice_flavour(flavour)
    if not fl:
        raise TemplateError("Type the flavour first.")
    t = clean_template(template)
    return [{"name": t["name_format"].replace("{item}", i["item"]).replace("{flavour}", fl),
             "unit": i["unit"], "type": t["type"], "category": t["category"]} for i in t["items"]]


# ----------------------------------------------------------------------------- Pivot

def _visible(loc):
    try:
        return loc.count() > 0 and loc.first.is_visible()
    except Exception:
        return False


def add_button(page):
    return page.get_by_role("button", name=re.compile(r"^\W*(add|new)\s+items?\s*$", re.I)).first


def open_items_page(page, run, url):
    run.log(f"opening the Items page: {url}")
    page.goto(url)
    try:
        page.wait_for_load_state("networkidle", timeout=15000)
    except Exception:
        pass
    for attempt in range(3):
        if E.until(lambda: _visible(add_button(page)), 30):
            run.ok("items page open")
            return
        if attempt < 2:
            run.manual(page, "items_page", f"The 'Add item' button did not appear at {url}. If Pivot asks you to "
                       f"log in, log in, then continue.")
            page.goto(url)
    run.stopped = f"the Items page did not show an 'Add item' button ({url})"
    raise E.Quit()


def _search_box(page):
    for loc in (page.get_by_label(re.compile(r"^\s*search", re.I)), page.get_by_placeholder(re.compile(r"search", re.I))):
        try:
            for i in range(loc.count()):
                if loc.nth(i).is_visible():
                    return loc.nth(i)
        except Exception:
            pass
    return None


def _names_on_screen(page):
    """Values of the 'Name' column of the visible items table(s)."""
    out = []
    for t in page.evaluate(_TABLES_JS):
        hdr = [h.strip().lower() for h in t["headers"]]
        if "name" in hdr:
            i = hdr.index("name")
            out += [r[i] for r in t["rows"] if len(r) > i]
    return out


_TABLES_JS = """() => [...document.querySelectorAll('table')].filter(t => t.offsetParent !== null).map(t => ({
  headers: [...t.querySelectorAll('thead th')].map(h => h.innerText.trim()),
  rows: [...t.querySelectorAll('tbody tr')].map(r => [...r.querySelectorAll('td')].map(c => c.innerText.trim().replace(/\\s+/g, ' ')))
}))"""


def _search_for(page, run, box, name):
    """Search the Items list for the FULL name, and wait until the list shows only rows containing it (or none)."""
    if not E.type_full(box, name, delay=10) and run:
        run.log(f"NOTE: the Search box did not keep the whole name (it shows '{box.input_value()}')")
    E.nap(0.8)
    try:
        page.wait_for_load_state("networkidle", timeout=8000)
    except Exception:
        pass
    full = re.sub(r"\s+", " ", name).strip().lower()

    def settled():
        ns = [re.sub(r"\s+", " ", n).strip().lower() for n in _names_on_screen(page)]
        # the exact item is there, or every row contains the name, or nothing matches
        return full in ns or all(full in n for n in ns)
    E.until(settled, 6, every=0.3)
    E.nap(0.3)


def find_existing(page, run, name):
    """True if an item with exactly this name (any capitals) is in Pivot's Items list. None if it cannot tell."""
    box = _search_box(page)
    if box is None:
        run.log("NOTE: no Search box on the Items page: cannot check for duplicates")
        return None
    same = lambda n: re.sub(r"\s+", " ", n).strip().lower() == re.sub(r"\s+", " ", name).strip().lower()
    _search_for(page, run, box, name)
    hit = any(same(n) for n in _names_on_screen(page))
    box.fill("")
    E.nap(0.4)
    return hit


def _pick_in(page, run, dlg, label, target):
    """Choose `target` in the dropdown `label` inside the dialog (exact match, else the single option containing it)."""
    field = dlg.get_by_label(label, exact=True).first
    field.click()
    try:
        if field.is_editable(timeout=1000):  # autocomplete: filter by typing; read-only select: just use the list
            E.type_full(field, target)
    except Exception:
        pass
    E.until(lambda: E.options(page).count() > 0, 6)
    E.nap(0.4)
    opts = E.options(page)
    texts = [E.norm(opts.nth(i).inner_text()) for i in range(opts.count())]
    low = target.lower()
    exact = [i for i, t in enumerate(texts) if t.lower() == low]
    contains = [i for i, t in enumerate(texts) if low in t.lower()]
    idx = exact[0] if exact else (contains[0] if len(contains) == 1 else None)
    if idx is None:
        run.manual(page, f"pick_{label}", f"Could not choose '{target}' for '{label}'. Options seen: {texts[:15]}. "
                   f"Select it yourself, then continue.")
        return
    opts.nth(idx).click()
    E.nap(0.5)


def create_one(page, run, it):
    btn = add_button(page)
    btn.click()
    dlg = E.dialog(page)
    dlg.wait_for(state="visible", timeout=15000)
    E.until(lambda: dlg.get_by_label("Name", exact=True).count() > 0, 10)
    if it["type"]:
        _pick_in(page, run, dlg, "Type", it["type"])
    name_box = dlg.get_by_label("Name", exact=True).first
    name_box.fill(it["name"])
    if it["category"]:
        _pick_in(page, run, dlg, "Category", it["category"])
    _pick_in(page, run, dlg, "Unit", it["unit"])
    E.nap(0.3)
    if name_box.input_value().strip() != it["name"]:      # e.g. changing Type cleared the form
        name_box.fill(it["name"])
    run.log(f"filled: {it['name']}  |  type {it['type']}  |  category {it['category']}  |  unit {it['unit']}")
    if not run.confirm(f"Save item '{it['name']}' ({it['unit']})?"):
        dlg.get_by_role("button", name=re.compile(r"^\s*cancel\s*$", re.I)).first.click()
        run.stopped = f"you stopped before saving {it['name']}"
        raise E.Quit()
    dlg.get_by_role("button", name=re.compile(r"^\s*save\s*$", re.I)).first.click()
    closed = E.until(lambda: not dlg.is_visible(), 15)
    msg = E.toast(page)
    if msg:
        run.log(f"message after Save: {msg}")
    if not closed or re.search(r"error|fail|invalid|required|exists|duplicate|cannot", msg or "", re.I):
        run.manual(page, "item_save", f"Saving '{it['name']}' did not finish"
                   + (f" (Pivot says: '{msg}')" if msg else " (the dialog is still open)")
                   + ". Fix it and save it yourself (or cancel the dialog), then continue.")
        E.until(lambda: not dlg.is_visible(), 5)


def item_details(page, run, name):
    """{type, category, unit} of the item named exactly `name`, read from the Items list (search first). Values the list
    does not show are ''. None if the item is not there."""
    box = _search_box(page)
    if box is not None:
        _search_for(page, run, box, name)
    want = re.sub(r"\s+", " ", name).strip().lower()
    got = None
    for t in page.evaluate(_TABLES_JS):
        hdr = [h.strip().lower() for h in t["headers"]]
        if "name" not in hdr:
            continue
        ni = hdr.index("name")
        col = lambda rx: next((i for i, h in enumerate(hdr) if re.search(rx, h)), None)
        ti, ci, ui = col(r"^(item\s*)?type"), col(r"categ"), col(r"^(unit|uom)")
        for r in t["rows"]:
            if len(r) > ni and re.sub(r"\s+", " ", r[ni]).strip().lower() == want:
                cell = lambda i: r[i].strip() if i is not None and i < len(r) else ""
                got = {"type": cell(ti), "category": cell(ci), "unit": cell(ui)}
                break
        if got:
            break
    if box is not None:
        box.fill("")
        E.nap(0.4)
    return got


def copy_item(page, run, sibling, new_name, fix_category=None, unit=""):
    """Create `new_name` with the Type, Category and Unit of the existing item `sibling` (the one it replaces in a
    copied BOM). fix_category(category) may change the category (e.g. the old flavour -> the new one). Missing values
    are asked."""
    d = item_details(page, run, sibling) or {"type": "", "category": "", "unit": ""}
    if not d["unit"]:
        d["unit"] = unit
    if fix_category and d["category"]:
        d["category"] = fix_category(d["category"])
    for key, what in (("type", "Type (e.g. Semi-Finished Goods)"), ("category", "Category"), ("unit", "Unit (e.g. PCs, KGs)")):
        if not d[key]:
            a = run.io.ask("text", f"New item '{new_name}': the Items list does not show the {key} of '{sibling}'. {what}?",
                           [("q", "Stop here")], allow_text=True, placeholder=what, default="")
            if a == "q":
                run.stopped = f"you stopped at the {key} of {new_name}"
                raise E.Quit()
            d[key] = a.strip()
    create_one(page, run, {"name": new_name, **d})
    return d


def create_items(page, args, items, auto, io=None):
    """Create the given items one by one. Returns the Run (results: [{name, result}])."""
    run = E.Run(args, auto, io)
    url = getattr(args, "items_url", "") or DEFAULT_ITEMS_URL
    run.log(f"Creating {len(items)} item(s): " + ", ".join(i["name"] for i in items))
    try:
        open_items_page(page, run, url)
        for n, it in enumerate(items, 1):
            E.check_stop()
            run.log(f"--- item {n}/{len(items)}: {it['name']}")
            exists = find_existing(page, run, it["name"])
            if exists:
                a = run.io.ask("choice", f"'{it['name']}' already exists in Pivot. What should I do?",
                               [("skip", "Skip it"), ("create", "Create it anyway"), ("q", "Stop here")])
                if a == "q":
                    run.stopped = f"you stopped at {it['name']} (already exists)"
                    raise E.Quit()
                if a == "skip":
                    run.results.append({"name": it["name"], "result": "skipped (already exists)"})
                    run.ok(f"item:{it['name']}", "skipped: already exists")
                    continue
            create_one(page, run, it)
            run.results.append({"name": it["name"], "result": "created"})
            run.ok(f"item:{it['name']}", "created")
        made = sum(r["result"] == "created" for r in run.results)
        run.stopped = f"finished: {made} created, {len(run.results) - made} skipped"
    except E.Quit as e:
        if isinstance(e, E.Stopped) and not run.stopped:
            run.stopped = "stopped by you (Stop button)"
    except Exception as e:
        try:
            run.debug(page, "items_error")
        except Exception:
            pass
        run.stopped = f"unexpected error: {type(e).__name__}: {e}"
    run.log(f"Stopped because: {run.stopped}")
    return run


# ----------------------------------------------------------------------------- undo: delete what a run created

def _row_of(page, name):
    """The Items list row whose Name is exactly `name` (any capitals), after searching for it. None if not there."""
    box = _search_box(page)
    if box is not None:
        _search_for(page, None, box, name)
    want = re.sub(r"\s+", " ", name).strip().lower()
    i = page.evaluate("""w => { for (const t of document.querySelectorAll('table')) { if (t.offsetParent === null) continue;
        const hdr = [...t.querySelectorAll('thead th')].map(h => h.innerText.trim().toLowerCase()), ni = hdr.indexOf('name');
        if (ni < 0) continue; const rows = [...t.querySelectorAll('tbody tr')];
        for (let k = 0; k < rows.length; k++) { const c = rows[k].querySelectorAll('td')[ni];
          if (c && c.innerText.trim().replace(/\\s+/g, ' ').toLowerCase() === w) return k; } } return -1; }""", want)
    if i < 0:
        return None
    return page.locator("table:visible tbody tr").nth(i)


def delete_items(page, args, names, auto, io=None):
    """Delete exactly these items (by exact name) from Pivot's Items list. Returns the Run (results: name/result)."""
    run = E.Run(args, auto, io)
    url = getattr(args, "items_url", "") or DEFAULT_ITEMS_URL
    run.log(f"Undo: deleting {len(names)} item(s): " + ", ".join(names))
    try:
        open_items_page(page, run, url)
        for n, name in enumerate(names, 1):
            E.check_stop()
            row = _row_of(page, name)
            if row is None:
                run.results.append({"name": name, "result": "not found"})
                run.log(f"{name}: not in Pivot's list (already deleted?)")
                continue
            if not run.confirm(f"Delete item '{name}' from Pivot?"):
                run.stopped = f"you stopped before deleting {name}"
                raise E.Quit()
            b = row.get_by_role("button", name=re.compile(r"delete|remove", re.I))
            (b.first if b.count() else row.locator("button").last).click()
            dlg = E.dialog(page)
            try:
                dlg.wait_for(state="visible", timeout=4000)
                ok = dlg.get_by_role("button", name=re.compile(r"^\s*(delete|remove|yes|confirm|ok)\b", re.I))
                if ok.count():
                    ok.first.click()
                E.until(lambda: not dlg.is_visible(), 8)
            except Exception:
                pass
            E.nap(1.0)
            if _row_of(page, name) is not None:
                run.manual(page, "item_delete", f"'{name}' is still in the list after Delete. Delete it yourself, then continue.")
            run.results.append({"name": name, "result": "deleted"})
            run.ok(f"deleted:{name}")
        gone = sum(r["result"] == "deleted" for r in run.results)
        run.stopped = f"finished: {gone} deleted" + (f", {len(run.results) - gone} not found" if len(run.results) > gone else "")
    except E.Quit as e:
        if isinstance(e, E.Stopped) and not run.stopped:
            run.stopped = "stopped by you (Stop button)"
    except Exception as e:
        try:
            run.debug(page, "undo_error")
        except Exception:
            pass
        run.stopped = f"unexpected error: {type(e).__name__}: {e}"
    run.log(f"Stopped because: {run.stopped}")
    return run


# ----------------------------------------------------------------------------- rename items

def rename_plan(from_t: dict, flavour: str, to_t: dict | None = None, new_flavour: str = "") -> list:
    """Old -> new names for a template's items. Change the flavour, the template (e.g. a copy with another name
    format), or both. Items are matched by their item name; items only in the old template are left alone.
    -> [{old, new}] (only the ones that really change)"""
    to_t = to_t or from_t
    old = {i["item"].strip().lower(): n for i, n in zip(clean_template(from_t)["items"], plan_items(from_t, flavour))}
    new = {i["item"].strip().lower(): n for i, n in zip(clean_template(to_t)["items"], plan_items(to_t, new_flavour or flavour))}
    pairs = [{"old": old[k]["name"], "new": new[k]["name"]} for k in old if k in new]
    return [p for p in pairs if p["old"] != p["new"]]


def clean_pairs(pairs: list) -> list:
    out, seen = [], set()
    for p in pairs or []:
        o, n = re.sub(r"\s+", " ", str(p.get("old") or "")).strip(), re.sub(r"\s+", " ", str(p.get("new") or "")).strip()
        if not o or not n or o == n or o.lower() in seen:
            continue
        seen.add(o.lower())
        out.append({"old": o, "new": n})
    return out


def _open_edit(page, row):
    """Open the item's edit form from its row: the Edit/pencil button, else the row itself. -> the form (dialog or page)."""
    b = row.get_by_role("button", name=re.compile(r"edit|pencil|modify", re.I))
    if not b.count():
        b = row.get_by_role("link", name=re.compile(r"edit", re.I))
    target = b.first if b.count() else row.locator("td").nth(1)
    target.click()
    dlg = E.dialog(page)
    try:
        dlg.wait_for(state="visible", timeout=6000)
        if E.until(lambda: dlg.get_by_label("Name", exact=True).count() > 0, 6):
            return dlg
    except Exception:
        pass
    # some screens open the item as its own page
    if E.until(lambda: page.get_by_label("Name", exact=True).count() > 0, 6):
        return page
    return None


def rename_one(page, run, old, new):
    row = _row_of(page, old)
    if row is None:
        return "not found"
    form = _open_edit(page, row)
    if form is None:
        run.manual(page, "item_rename", f"Could not open '{old}' for editing. Rename it to '{new}' yourself "
                   f"(Name field), save, then continue.")
        return "renamed by you"
    box = form.get_by_label("Name", exact=True).first
    box.fill(new)
    E.nap(0.3)
    if not run.confirm(f"Rename '{old}'  ->  '{new}'?"):
        c = form.get_by_role("button", name=re.compile(r"^\s*cancel\s*$", re.I))
        if c.count():
            c.first.click()
        run.stopped = f"you stopped before renaming {old}"
        raise E.Quit()
    form.get_by_role("button", name=re.compile(r"^\s*(save|update)\s*$", re.I)).first.click()
    if form is not page:
        closed = E.until(lambda: not form.is_visible(), 15)
    else:
        closed = True
        E.nap(1.5)
    msg = E.toast(page)
    if msg:
        run.log(f"message after Save: {msg}")
    if not closed or re.search(r"error|fail|invalid|required|exists|duplicate|cannot", msg or "", re.I):
        run.manual(page, "item_rename_save", f"Renaming '{old}' did not finish"
                   + (f" (Pivot says: '{msg}')" if msg else " (the form is still open)")
                   + ". Fix it and save it yourself (or cancel), then continue.")
    return "renamed"


def rename_items(page, args, pairs, auto, io=None):
    """Rename items in Pivot: [{old, new}] by exact old name. Returns the Run (results: old/name/result)."""
    run = E.Run(args, auto, io)
    url = getattr(args, "items_url", "") or DEFAULT_ITEMS_URL
    pairs = clean_pairs(pairs)
    run.log(f"Renaming {len(pairs)} item(s): " + "; ".join(f"{p['old']} -> {p['new']}" for p in pairs))
    try:
        open_items_page(page, run, url)
        for n, p in enumerate(pairs, 1):
            E.check_stop()
            run.log(f"--- {n}/{len(pairs)}: {p['old']}  ->  {p['new']}")
            if find_existing(page, run, p["new"]):
                a = run.io.ask("choice", f"An item called '{p['new']}' already exists in Pivot. Rename '{p['old']}' anyway?",
                               [("skip", "Skip it"), ("go", "Rename anyway"), ("q", "Stop here")])
                if a == "q":
                    run.stopped = f"you stopped at {p['old']} (new name already exists)"
                    raise E.Quit()
                if a == "skip":
                    run.results.append({"old": p["old"], "name": p["new"], "result": "skipped (new name exists)"})
                    continue
            if page.url.split("#")[0].rstrip("/") != url.split("#")[0].rstrip("/"):   # an edit page: back to the list
                open_items_page(page, run, url)
            r = rename_one(page, run, p["old"], p["new"])
            run.results.append({"old": p["old"], "name": p["new"], "result": r})
            if r == "not found":
                run.log(f"{p['old']}: not in Pivot's list (already renamed?)")
            else:
                run.ok(f"renamed:{p['old']}", p["new"])
        done = sum(r["result"].startswith("renamed") for r in run.results)
        rest = len(run.results) - done
        run.stopped = f"finished: {done} renamed" + (f", {rest} skipped or not found" if rest else "")
    except E.Quit as e:
        if isinstance(e, E.Stopped) and not run.stopped:
            run.stopped = "stopped by you (Stop button)"
    except Exception as e:
        try:
            run.debug(page, "rename_error")
        except Exception:
            pass
        run.stopped = f"unexpected error: {type(e).__name__}: {e}"
    run.log(f"Stopped because: {run.stopped}")
    return run
