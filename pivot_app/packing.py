"""Packing (Packing tab): a packing BOM for one pack size, then a work order for what was packed.

  1. Base BOM (default BOM-002-GCZ-100 bites to 100gm Box, made for 100gm) -> the new BOM's code and name are the base
     ones with the size swapped (100 -> 50, 100gm -> 50gm)
  2. CHECK FIRST: if Pivot already has a BOM with that code (or that name), it is used as it is: nothing is created
  3. otherwise the base BOM is duplicated (Pivot's Duplicate: the original is never changed) and on the copy
       * every item with the base size in its name gets the same item in the new size ("100gm Box" -> "50gm Box"),
         the production item too
       * every input WITHOUT a size in its name (the bites) is asked, suggesting base qty x new size / base size
       * Code, Name, Active; then Save and Update cost (same as the BOMs tab)
  4. asks how much was packed
  5. new work order: production item and BOM from step 2/3, that quantity, the date you gave;
     Save > Submit > Approve > Release. The packing operation itself is left to you.
"""
from __future__ import annotations

import datetime as dt
import re

from . import boms as B
from . import engine as E

DEFAULT_BASE = "BOM-002-GCZ-100 bites to 100gm Box"
DEFAULT_BASE_SIZE = "100gm"


class SizeError(ValueError):
    pass


# ----------------------------------------------------------------------------- sizes (pure, no browser)

def parse_size(text) -> tuple:
    """'50gm', '50 g', '50' -> ('50', 'gm');  '1kg' -> ('1', 'kg')."""
    m = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*(gms?|grams?|g|kgs?|kg)?\s*", str(text or ""), re.I)
    if not m:
        raise SizeError(f"pack size '{text}' not understood: type a number with gm, e.g. 50gm")
    num = m.group(1)
    num = num.rstrip("0").rstrip(".") if "." in num else str(int(num))
    unit = (m.group(2) or "gm").lower()
    return num, ("kg" if unit.startswith("kg") else "gm")


def nice_size(text) -> str:
    n, u = parse_size(text)
    return f"{n}{u}"


def _size_re(num: str, unit: str):
    units = r"(?:kgs?|kg)" if unit == "kg" else r"(?:gms?|grams?|g)"
    return re.compile(rf"(?<![\d.])({re.escape(num)})(\s*{units})(?![A-Za-z])", re.I)


def has_size(text: str, size: str) -> bool:
    return bool(_size_re(*parse_size(size)).search(text or ""))


def swap_size(text: str, old: str, new: str) -> str:
    """'Bites 100gm Box' -> 'Bites 50gm Box'; '100 GM' -> '50 GM' (spacing and capitals of the unit are kept)."""
    on, ou = parse_size(old)
    nn, nu = parse_size(new)
    if ou != nu:          # 1kg -> 500gm: write the new unit as typed
        return _size_re(on, ou).sub(lambda m: f"{nn}{nu}", text or "")
    return _size_re(on, ou).sub(lambda m: nn + m.group(2), text or "")


def swap_code(code: str, old: str, new: str) -> str:
    """New BOM code: the size swapped, also a bare number between dashes.
    'BOM-002-GCZ-100' + 50gm -> 'BOM-002-GCZ-50'; 'BOM-002-GCZ-100 bites to 100gm Box' -> '...-50 bites to 50gm Box'."""
    on, _ = parse_size(old)
    nn, _ = parse_size(new)
    out = swap_size(code, old, new)
    return re.sub(rf"(?<=-){re.escape(on)}(?=$|[-\s])", nn, out)


def suggest_qty(qty: str, old: str, new: str) -> str:
    """Base qty for the base size -> qty for the new size, by weight: 0.1 for 100gm -> 0.05 for 50gm."""
    q = B.to_number(qty)
    on, ou = parse_size(old)
    nn, nu = parse_size(new)
    grams = lambda n, u: float(n) * (1000 if u == "kg" else 1)
    if q is None or grams(on, ou) == 0:
        return ""
    return B.fmt_qty(round(q * grams(nn, nu) / grams(on, ou), 6))


# ----------------------------------------------------------------------------- Pivot

def find_existing(page, run, code: str, name: str):
    """The BOM list row with exactly this code, or else exactly this name. None if Pivot has neither."""
    for what, key in ((code, "code"), (name, "name")):
        if not what:
            continue
        box = (B._visible_first(page.get_by_placeholder(re.compile("search", re.I)))
               or B._visible_first(page.get_by_label(re.compile(r"^\s*search", re.I))))
        if box is None:
            run.warnings.append("no Search box on the BOM list: could not check whether the BOM exists")
            return None
        box.fill("")
        E.type_full(box, what, delay=10)
        B._settle(page, 1.0)
        E.until(lambda: all(what.lower() in (r["code"] + " " + r["name"] + " " + r["item"]).lower()
                            for r in B.list_rows(page)), 8)
        hit = [r for r in B.list_rows(page) if r[key].strip().lower() == what.strip().lower()]
        if hit:
            return hit[0]
    return None


def make_pack_bom(page, run, req):
    """Steps 1-3. Returns {code, name, item, created}."""
    size, base_size = req["size"], req["base_size"]
    B.open_boms(page, run, req.get("boms_url") or B.DEFAULT_BOMS_URL)
    base = B.find_base(page, run, req["base"])
    run.log(f"base BOM: {base['code']}  |  {base['name']}  |  {base['item']}")
    if not (has_size(base["code"], base_size) or has_size(base["name"], base_size)
            or swap_code(base["code"], base_size, size) != base["code"]):
        run.warnings.append(f"the base BOM's code and name do not show {base_size}: check the base size")

    code = (req.get("code") or "").strip() or swap_code(base["code"], base_size, size)
    name = swap_size(base["name"], base_size, size)
    if code.lower() == base["code"].lower():
        a = run.io.ask("text", f"The base code {base['code']} has no {base_size} in it, so I cannot make the new code.\n"
                       f"Type the code for the {size} packing BOM.", [("q", "Stop here")], allow_text=True,
                       placeholder="New BOM code")
        if a == "q":
            run.stopped = "you stopped at the new BOM code"
            raise E.Quit()
        code = a.strip()
    run.log(f"{size} packing BOM: code {code}, name {name}")

    hit = find_existing(page, run, code, name)
    if hit:
        run.ok("BOM already exists", f"{hit['code']} | {hit['name']} | {hit['item']}: not creating it again")
        return {"code": hit["code"], "name": hit["name"], "item": hit["item"], "created": False}

    run.log(f"no BOM {code} in Pivot yet: making it from {base['code']}")
    B.find_base(page, run, base["code"])
    B.duplicate(page, run, base)

    # ---- header
    code_box = page.get_by_label("Code", exact=True).first
    name_box = page.get_by_label("Name", exact=True).first
    item_box = page.get_by_label("Item", exact=True).first
    old_item = base["item"] or B.strip_label(item_box.input_value(), "Item")
    new_item = old_item
    if has_size(B.comp_name(old_item), base_size):
        want = swap_size(B.comp_name(old_item), base_size, size)
        got = B.choose_item(page, run, item_box, want, size, f"Production item ({B.comp_name(old_item)} -> {want})")
        new_item = got or old_item
        run.log(f"production item: {got or 'kept ' + old_item}")
    else:
        run.warnings.append(f"production item '{old_item}' has no {base_size} in its name: left as it is")
    code_box.fill(code)
    name_box.fill(name)
    active = page.get_by_label("Active", exact=True).first
    if not active.is_checked():
        active.check()
    run.ok("header", f"code {code}, name {name}, active")

    # ---- components: sized items swapped, unsized inputs (the bites) asked
    changed = []
    for s in B.scan(page):
        for r in s["rows"]:
            nm = B.comp_name(r["comp"])
            sized = has_size(nm, base_size)
            if not sized and not r["role"].lower().startswith("input"):
                continue
            row = B.row_locator(page, s["table"], r["line"])
            if sized:
                want = swap_size(nm, base_size, size)
                B.edit_button(row).click()
                dlg = E.dialog(page)
                dlg.wait_for(state="visible", timeout=10000)
                got = B.choose_item(page, run, dlg.get_by_label("Component", exact=True).first, want, size,
                                    f"{s['header']}, line {r['line']}: {nm} -> {want}")
                if got is None:
                    dlg.get_by_role("button", name=re.compile(r"^\s*cancel\s*$", re.I)).first.click()
                    E.until(lambda: not dlg.is_visible(), 5)
                    run.warnings.append(f"kept {r['comp']} ({s['header']} line {r['line']})")
                    continue
                B.dialog_apply(page, run, dlg, want)
                changed.append(f"{r['comp']} -> {got}")
                run.ok(f"swap line {r['line']}", f"{r['comp']} -> {got}")
                E.nap(0.5)
                continue
            sug = suggest_qty(r["qty"], base_size, size)
            q = run.io.ask("text", f"{s['header']}: quantity of {r['comp']} ({r['unit']}) in the {size} BOM?\n"
                           f"The {base_size} BOM uses {r['qty']}." + (f" By weight: {sug}." if sug else ""),
                           ([("sug", f"Use {sug}")] if sug and sug != r["qty"] else []) + [("keep", f"Keep {r['qty']}")],
                           allow_text=True, placeholder="Quantity", default="")
            q = sug if q == "sug" else None if q == "keep" else q
            if q is None or B.to_number(q) is None or B.to_number(q) == B.to_number(r["qty"]):
                if q is not None and B.to_number(q) is None:
                    run.warnings.append(f"'{q}' is not a number: kept {r['qty']} for {nm}")
                continue
            B.edit_button(row).click()
            dlg = E.dialog(page)
            dlg.wait_for(state="visible", timeout=10000)
            dlg.get_by_label(re.compile(r"^\s*(quantity|qty)\s*$", re.I)).first.fill(B.fmt_qty(B.to_number(q)))
            B.dialog_apply(page, run, dlg, f"quantity of {nm}")
            changed.append(f"{nm}: qty {r['qty']} -> {B.fmt_qty(B.to_number(q))}")
            run.ok(f"qty line {r['line']}", f"{nm}: {r['qty']} -> {q}")
            E.nap(0.5)

    # ---- save + update cost
    summary = (f"Code {code}\nName {name}\nItem {new_item}\nActive: yes\n"
               + ("Changed:\n  " + "\n  ".join(changed) if changed else "Nothing changed in the components"))
    if not run.confirm(f"Save the new {size} packing BOM?\n{summary}"):
        run.stopped = "you did not save the BOM (the copy is still open, unsaved)"
        raise E.Quit()
    E.click_btn(page, "Save")
    E.nap(1.5)
    msg = E.toast(page)
    if msg:
        run.log(f"message after Save: {msg}")
    if re.search(r"error|fail|invalid|required|exists|duplicate|cannot", msg or "", re.I):
        run.manual(page, "bom_save", f"Saving did not work (Pivot says: '{msg}'). Fix it and save it yourself, then continue.")
    run.ok("saved", f"BOM {code}")
    UPD = re.compile(r"^\s*update\s*costs?\s*$", re.I)
    if B.cost_popup(page, run, UPD, wait=8):
        run.ok("update cost", "(popup after Save)")
    else:
        top = lambda: B._visible_first(page.locator("button").filter(has_text=re.compile(r"update\s*cost", re.I)))
        if E.until(lambda: top(), 10):
            top().click()
            B.cost_popup(page, run, UPD, wait=5)
            run.ok("update cost", "(button next to Save)")
        else:
            run.warnings.append("Update cost button not found: update the BOM's cost yourself")
    return {"code": code, "name": name, "item": new_item, "created": True, "changed": changed}


def ask_packed(run, size, given=""):
    """How much was packed. Uses the number typed on the Packing tab, else asks."""
    q = B.to_number(given) if str(given or "").strip() else None
    while q is None or q <= 0:
        a = run.io.ask("text", f"How much was packed ({size})? This is the work order's Planned qty.",
                       [("q", "Stop here")], allow_text=True, placeholder="e.g. 240", default="")
        if a == "q":
            run.stopped = "you stopped at the packed quantity"
            raise E.Quit()
        q = B.to_number(a)
        if q is None or q <= 0:
            run.log(f"'{a}' is not a quantity: asking again")
    return E.D(B.fmt_qty(q), "packed quantity")


def make_work_order(page, run, args, bom, qty, date):
    """Step 5: header (item, BOM, qty, date, locations), then Save > Submit > Approve > Release."""
    plan = dict(item=(bom["item"] or "").strip(), bom=bom["code"], qty=qty, date=date, ops=[], drums=None)
    if not plan["item"]:
        run.manual(page, "pack_item", f"I do not know the production item of BOM {bom['code']}. Continue to stop.")
        raise E.Quit()
    E.open_new_form(page, run, args)
    E.fill_header(page, run, plan)
    shown = E.header_summary(page, plan)
    run.log("Header as it is on screen: " + "; ".join(f"{k} = {v}" for k, v in shown.items()))
    run.ok("work order header")
    if not run.confirm(f"Work order header correct?\nItem {plan['item']}\nBOM {bom['code']}\nPlanned qty {E.fmt(qty)}\n"
                       f"Date {date.isoformat()}\nNext: Save > Submit > Approve > Release."):
        run.stopped = "you did not approve the work order header (it is not saved)"
        raise E.Quit()
    E.lifecycle(page, run)
    return plan


def run_packing(page, args, req, auto, io=None):
    """req: {size, base, base_size, code, qty, date}. Returns the Run."""
    run = E.Run(args, auto, io)
    try:
        size = nice_size(req.get("size"))
        base_size = nice_size(req.get("base_size") or DEFAULT_BASE_SIZE)
        date = E.parse_date(req.get("date")) if str(req.get("date") or "").strip() else dt.date.today()
    except (SizeError, E.DataError) as e:
        run.stopped = f"data problem: {e}"
        run.log(f"Stopped because: {run.stopped}")
        return run
    base = (req.get("base") or "").strip() or DEFAULT_BASE
    run.log(f"Packing: {size} from base '{base}' ({base_size}), work order date {date.isoformat()}")
    try:
        bom = make_pack_bom(page, run, dict(req, size=size, base_size=base_size, base=base,
                                            boms_url=getattr(args, "boms_url", "")))
        run.results.append({"bom": bom["code"], "name": bom["name"], "item": bom["item"], "created": bom["created"]})
        qty = ask_packed(run, size, req.get("qty"))
        run.log(f"packed: {E.fmt(qty)}")
        plan = make_work_order(page, run, args, bom, qty, date)
        run.results.append({"wo": run.docno, "qty": E.fmt(qty), "date": date.isoformat()})
        run.plan = plan
        run.stopped = (f"finished: {'made' if bom['created'] else 'used existing'} BOM {bom['code']}, work order "
                       f"{run.docno} released for {E.fmt(qty)} on {date.isoformat()} (do the packing operation in Pivot)")
    except E.Quit as e:
        if isinstance(e, E.Stopped) and not run.stopped:
            run.stopped = "stopped by you (Stop button)"
    except Exception as e:
        try:
            run.debug(page, "packing_error")
        except Exception:
            pass
        run.stopped = f"unexpected error: {type(e).__name__}: {e}"
    run.log(f"Stopped because: {run.stopped}")
    return run
