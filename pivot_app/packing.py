"""Packing (Packing tab): a packing BOM for a flavour and pack size, then a work order for what was packed.

  1. Base BOM (default BOM-002-GCZ-100 bites to 100gm Box: Guava Chili Zing, 100gm). The new BOM's code and name are the
     base ones with the flavour and the size swapped:
     'BOM-002-GCZ-100 bites to 100gm Box' + Mango Chili, 50gm -> 'BOM-002-MC-50 bites to 50gm Box' (you confirm the code)
  2. CHECK FIRST: if Pivot already has a BOM with that code (or that name), it is used as it is: nothing is created
  3. otherwise the base BOM is duplicated (Pivot's Duplicate: the original is never changed) and on the copy every item
     name gets the new flavour and size ('Leather Bites - Guava chili zing' -> '... - Mango Chili',
     'Outer Box Guava Chili Zing 100gm - Khaso Aam' -> 'Outer Box Mango Chili 50gm - Khaso Aam', production item too).
     New size: the bites become the size + 3 g (50gm: 0.053 kg); the other inputs without a size in their name
     get: reel from REEL_G, glue the same as the base (owner: every size uses the same glue), anything else is asked,
     suggesting base qty x new size / base size. Then Code, Name, Active, Save, Update cost (same as the BOMs tab).
  4. asks how much was packed
  5. new work order: production item and BOM from step 2/3, that quantity, the date you gave (the day it was packed);
     Save > Submit > Approve > Release, then each step (Inner packaging, Box packaging) like the other work orders,
     with the packed quantity as its output.
"""
from __future__ import annotations

import datetime as dt
import re

from . import boms as B
from . import engine as E
from . import items as I

DEFAULT_BASE = "BOM-002-GCZ-100 bites to 100gm Box"
DEFAULT_BASE_SIZE = "100gm"
DEFAULT_BASE_BRAND = "Khaso Aam"
PACK_MACHINE = "MC-05"  # machine for the packing steps (owner: "it doesn't really matter", MC-05 for both)
REEL_G = {40: 3, 50: 3, 80: 4, 100: 5, 150: 7.5, 500: 20}   # owner: grams of packing reel per pouch, by pack size in grams
# owner: 500gm packs only go in a pouch (no outer box, no glue) with 20 g of Clear Reel 330mm - Plain each, so they
# are copied from their own base BOM (routing RT-008: Inner packaging only, the pouch is the finished good)
POUCH_BASE = {500: ("BOM-002-GCZ-500 bites to 500gm Pouch", "500gm")}
OVERFILL_G = 3          # bites per pack = pack size + 3 g (100gm box: 0.103 kg, 50gm box: 0.053 kg)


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


def is_reel(name: str, unit: str) -> bool:
    u = (unit or "").strip().lower()
    return bool(re.search(r"\breel\b", name or "", re.I)) and (u.startswith("kg") or u in ("g", "gm", "gms", "grams"))


def reel_qty(size: str, unit: str) -> str:
    """Reel in one pack from REEL_G (80gm, KGs -> '0.004'). '' for a size the owner gave no figure for."""
    n, u = parse_size(size)
    g = REEL_G.get(int(round(float(n) * (1000 if u == "kg" else 1))))
    if g is None:
        return ""
    return B.fmt_qty(round(g / 1000, 6) if (unit or "").strip().lower().startswith("kg") else g)


def bites_qty(size: str, unit: str) -> str:
    """Bites in one pack: the pack size + OVERFILL_G grams, in the row's unit. 50gm, KGs -> '0.053'; 50gm, gm -> '53'."""
    n, u = parse_size(size)
    grams = float(n) * (1000 if u == "kg" else 1) + OVERFILL_G
    return B.fmt_qty(round(grams / 1000, 6) if (unit or "").strip().lower().startswith("kg") else grams)


def size_g(size: str) -> int:
    n, u = parse_size(size)
    return int(round(float(n) * (1000 if u == "kg" else 1)))


def plain_reel(name: str) -> str:
    """Other brands (Frupia, Pulpito, ...) use the plain reel: 'Clear Reel 280mm - Printed' -> '... - Plain'."""
    return re.sub(r"\bprinted\b", "Plain", name or "", flags=re.I)


def is_bites(name: str, unit: str, old_fl: str) -> bool:
    """The bulk product being packed: weighed in kg/g and named bites/leather or after the flavour."""
    u = (unit or "").strip().lower()
    return (u.startswith("kg") or u in ("g", "gm", "gms", "grams")) and bool(
        re.search(r"bite|leather", name or "", re.I) or (old_fl and B.has_flavour(name, old_fl)))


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
        def done():                  # every row matches, or Pivot says 'No data available' (not just still loading)
            rows = B.list_rows(page)
            if rows:
                return all(what.lower() in (r["code"] + " " + r["name"] + " " + r["item"]).lower() for r in rows)
            return page.locator(".v-data-table-rows-no-data").count() > 0
        E.until(done, 15)
        E.nap(0.5)
        hit = [r for r in B.list_rows(page) if r[key].strip().lower() == what.strip().lower()]
        if hit:
            return hit[0]
    return None


def _case_like(word: str, sample: str) -> str:
    return word.upper() if sample.isupper() else word.lower() if sample.islower() else word


def add_brand(text: str, flavour: str, base_brand: str, brand: str) -> str:
    """The brand's version of an item name.
    Base brand in the name: swapped ('Peach 100gm - Khaso Aam' -> 'Peach 100gm - Frupia').
    No brand in the name: the brand goes right after the flavour, the way the Frupia items are named:
      'Leather Bites - Peach' -> 'Leather Bites - Peach - Frupia',
      'INNER POUCH - PEACH 100GM' -> 'INNER POUCH - PEACH - FRUPIA - 100GM'."""
    t = text or ""
    if not brand or (base_brand and brand.lower() == base_brand.lower()):
        return t
    if base_brand and B.has_flavour(t, base_brand):
        return B.swap(t, base_brand, brand)
    if not flavour or not B.has_flavour(t, flavour) or B.has_flavour(t, brand):
        return t
    m = B._flav_re(flavour).search(t)
    fl = m.group(0)
    tail = t[m.end():]
    ins = f" - {_case_like(brand, fl)}"
    if re.match(r"\s+\d", tail):                     # a size right after the flavour: '... - FRUPIA - 100GM'
        ins += " - "
        tail = tail.lstrip()
    return t[:m.end()] + ins + tail


def renamer(old_fl, new_fl, base_size, size, base_brand="", brand=""):
    """Item/BOM name for the new flavour, size and brand: flavour first, then size, then brand.
    'INNER POUCH - GUAVA CHILI ZING 100GM' -> 'INNER POUCH - MANGO CHILI 50GM'."""
    def f(text):
        t = text or ""
        if old_fl and new_fl and old_fl.lower() != new_fl.lower():
            t = B.swap(t, old_fl, new_fl)
        t = swap_size(t, base_size, size) if size != base_size else t
        return add_brand(t, new_fl or old_fl, base_brand, brand)
    return f


def suggest_pack_code(base_code, old_fl, new_fl, base_size, size, base_brand="", brand="") -> str:
    """'BOM-002-GCZ-100 bites to 100gm Box' + Mango Chili, 50gm -> 'BOM-002-MC-50 bites to 50gm Box';
    + Peach, 100gm, Frupia -> 'BOM-002-P-100 bites to 100gm Box - Frupia'."""
    code = base_code
    if old_fl and new_fl and old_fl.lower() != new_fl.lower():
        code = B.suggest_code(base_code, old_fl, new_fl) or ""
        if not code:
            return ""
    code = swap_code(code, base_size, size) if size != base_size else code
    if brand and brand.lower() != (base_brand or "").lower() and brand.lower() not in code.lower():
        code = f"{code} - {brand}"
    return code


def ask_old_flavour(run, base, new_fl):
    old_fl = B.guess_flavour(base["name"], base["item"])
    a = run.io.ask("text", f"Base BOM '{base['code']}' ({base['name']}, item {base['item']}).\n"
                   f"Which flavour does it use (the one to replace with {new_fl})?",
                   ([("ok", f"{old_fl}  (my guess)")] if old_fl else []) + [("q", "Stop here")], allow_text=True,
                   placeholder="Old flavour, e.g. Guava Chili Zing")
    if a == "q":
        run.stopped = "you stopped at the old flavour"
        raise E.Quit()
    return old_fl if a == "ok" else a.strip()


def ask_code(run, sug, typed=""):
    if typed.strip():
        return typed.strip()
    a = run.io.ask("text", "New packing BOM code?" + (f"\nSuggested: {sug}" if sug else ""),
                   ([("ok", f"Use {sug}")] if sug else []) + [("q", "Stop here")], allow_text=True,
                   placeholder="e.g. " + (sug or "BOM-002-MC-50 bites to 50gm Box"), default="")
    if a == "q":
        run.stopped = "you stopped at the new BOM code"
        raise E.Quit()
    return sug if a == "ok" else a.strip()


def planned_swaps(page, base, rename, req, old_fl):
    """[(old item, new item, unit)] that the copied BOM will need: the production item and every component whose name
    changes (flavour, size, brand, or the bites item given). Read from the open copy form."""
    out, seen = [], set()

    def add(old, new, unit):
        if new and new.lower() != old.lower() and new.lower() not in seen:
            seen.add(new.lower())
            out.append((old, new, unit))
    item = B.comp_name(base["item"] or "")
    add(item, rename(item), "")
    for sec in B.scan(page):
        for r in sec["rows"]:
            nm = B.comp_name(r["comp"])
            want = B.comp_name(req["bites"]) if req.get("bites") and is_bites(nm, r["unit"], old_fl) else rename(nm)
            add(nm, want, r["unit"])
    return out


def ensure_items(page, run, req, pairs, old_fl, new_fl):
    """Items the new BOM needs that Pivot does not have yet (e.g. 'Peach 100gm - Frupia', 'INNER POUCH - PEACH - FRUPIA -
    100GM', 'Outer Box Peach 100gm - Frupia'): made by copying the Type, Category and Unit of the item each replaces
    (a category named after the old flavour gets the new one). You confirm first."""
    I.open_items_page(page, run, req.get("items_url") or I.DEFAULT_ITEMS_URL)
    missing = []
    for old, new, unit in pairs:
        E.check_stop()
        if I.find_existing(page, run, new) is False:
            missing.append((old, new, unit))
        else:
            run.ok("item exists", new)
    if not missing:
        return
    a = run.io.ask("choice", "Pivot does not have these items yet:\n" + "\n".join(f"  {n}   (copy of {o})" for o, n, _ in missing)
                   + "\nCreate them now, with the type, category and unit of the item each replaces?",
                   [("make", f"Create the {len(missing)} item(s)"), ("skip", "Do not create: I pick the items myself"),
                    ("q", "Stop here")])
    if a == "q":
        run.stopped = "you stopped at the missing items"
        raise E.Quit()
    if a == "skip":
        run.warnings.append("missing items not created: " + ", ".join(n for _, n, _ in missing))
        return
    fix = (lambda c: B.swap(c, old_fl, new_fl) if old_fl and new_fl and B.has_flavour(c, old_fl) else c)
    for old, new, unit in missing:
        E.check_stop()
        d = I.copy_item(page, run, old, new, fix, unit)
        run.ok("item created", f"{new}  |  {d['type']}  |  {d['category']}  |  {d['unit']}")


def make_pack_bom(page, run, req):
    """Steps 1-3. Returns {code, name, item, created}."""
    size, base_size = req["size"], req["base_size"]
    new_fl = req.get("flavour") or ""
    B.open_boms(page, run, req.get("boms_url") or B.DEFAULT_BOMS_URL)
    base = B.find_base(page, run, req["base"])
    run.log(f"base BOM: {base['code']}  |  {base['name']}  |  {base['item']}")
    old_fl = ""
    if new_fl:
        old_fl = ask_old_flavour(run, base, new_fl)
        if old_fl.lower() == new_fl.lower():
            new_fl = old_fl = ""                     # same flavour: only the size changes
        else:
            run.log(f"replacing flavour '{old_fl}' with '{new_fl}'")
    if not new_fl and size == base_size and not (req.get("brand") or "").strip():
        run.ok("same flavour and size as the base BOM", f"using {base['code']} itself")
        return {"code": base["code"], "name": base["name"], "item": base["item"], "created": False}
    brand, base_brand = (req.get("brand") or "").strip(), (req.get("base_brand") or DEFAULT_BASE_BRAND).strip()
    rename = renamer(old_fl, new_fl, base_size, size, base_brand, brand)
    what = " ".join(x for x in (new_fl, brand, size) if x)

    code = ask_code(run, suggest_pack_code(base["code"], old_fl, new_fl, base_size, size, base_brand, brand), req.get("code") or "")
    name = rename(base["name"])
    if code.lower() == base["code"].lower():
        run.stopped = f"the new code is the base code {base['code']}: give a new code"
        raise E.Quit()
    run.log(f"{what} packing BOM: code {code}, name {name}")

    want_item = rename(B.comp_name(base["item"] or ""))

    def other_product(h):            # same short code, other flavour (Mango Chili / Mango Chaunsa are both MC)
        return bool(h and base["item"] and B.comp_name(h["item"] or "").lower() != want_item.lower())

    hit = find_existing(page, run, code, name)
    if other_product(hit):
        run.log(f"{hit['code']} is already used for {hit['item']}, not {want_item}")
        code = f"{code} - {' '.join(x for x in (new_fl, brand) if x) or size}"
        run.log(f"{what} packing BOM code instead: {code}")
        hit = find_existing(page, run, code, name)
        if other_product(hit):
            run.stopped = f"BOM {hit['code']} is for {hit['item']}, not {want_item}: give this BOM a new code"
            raise E.Quit()
    if hit:
        run.ok("BOM already exists", f"{hit['code']} | {hit['name']} | {hit['item']}: not creating it again")
        return {"code": hit["code"], "name": hit["name"], "item": hit["item"], "created": False}

    run.log(f"no BOM {code} in Pivot yet: making it from {base['code']}")
    B.find_base(page, run, base["code"])
    B.duplicate(page, run, base)
    pairs = planned_swaps(page, base, rename, req, old_fl)
    if pairs:                         # make the items it needs first (leaving the unsaved copy), then copy the BOM again
        run.log("items the new BOM needs: " + "; ".join(f"{o} -> {n}" for o, n, _ in pairs))
        ensure_items(page, run, req, pairs, old_fl, new_fl)
        B.open_boms(page, run, req.get("boms_url") or B.DEFAULT_BOMS_URL)
        B.find_base(page, run, base["code"])
        B.duplicate(page, run, base)

    # ---- header
    code_box = page.get_by_label("Code", exact=True).first
    name_box = page.get_by_label("Name", exact=True).first
    item_box = page.get_by_label("Item", exact=True).first
    old_item = base["item"] or B.strip_label(item_box.input_value(), "Item")
    new_item = old_item
    want = rename(B.comp_name(old_item))
    if want.lower() != B.comp_name(old_item).lower():
        got = B.choose_item(page, run, item_box, want, new_fl or size, f"Production item ({B.comp_name(old_item)} -> {want})")
        new_item = got or old_item
        run.log(f"production item: {got or 'kept ' + old_item}")
    else:
        run.warnings.append(f"production item '{old_item}' shows neither the flavour nor {base_size}: left as it is")
    code_box.fill(code)
    name_box.fill(name)
    try:                                   # packing BOMs are for 1 pack: the work order's Planned qty = packs made
        bq = page.get_by_label("Base qty", exact=True).first
        if B.to_number(bq.input_value()) != 1:
            bq.fill("1")
            run.log("Base qty set to 1")
    except Exception as e:
        run.warnings.append(f"could not check the Base qty (should be 1): {e}")
    active = page.get_by_label("Active", exact=True).first
    if not active.is_checked():
        active.check()
    run.ok("header", f"code {code}, name {name}, active")

    # ---- components: flavour + size in the item names; quantity of unsized inputs (bites, reel, glue) by weight
    changed = []
    for s in B.scan(page):
        for r in s["rows"]:
            nm = B.comp_name(r["comp"])
            want = rename(nm)
            if req.get("bites") and is_bites(nm, r["unit"], old_fl):     # e.g. the Frupia bites instead of the usual
                want = B.comp_name(req["bites"])
            if is_reel(nm, r["unit"]) and brand and brand.lower() != base_brand.lower():
                want = plain_reel(want)                   # owner: only Khaso Aam packs use the printed reel
            swap_it = want.lower() != nm.lower()
            ask_q = size != base_size and r["role"].lower().startswith("input") and not has_size(nm, base_size)
            rq = reel_qty(size, r["unit"]) if is_reel(nm, r["unit"]) and r["role"].lower().startswith("input") else ""
            reel_fix = bool(rq) and B.to_number(rq) != B.to_number(r["qty"])   # reel per pack from REEL_G, any base
            if not (swap_it or ask_q or reel_fix):
                continue
            q = None
            if reel_fix and not ask_q:
                q = rq
                run.log(f"{nm}: {size} uses {q} {r['unit']} of reel per pack (base: {r['qty']})")
            elif ask_q and is_bites(nm, r["unit"], old_fl):
                q = bites_qty(size, r["unit"])
                if B.to_number(q) == B.to_number(r["qty"]):
                    q = None
                run.log(f"{nm}: {size} + {OVERFILL_G} g = {bites_qty(size, r['unit'])} {r['unit']} (base: {r['qty']})")
            elif ask_q and is_reel(nm, r["unit"]) and reel_qty(size, r["unit"]):
                q = reel_qty(size, r["unit"])
                run.log(f"{nm}: {size} uses {q} {r['unit']} of reel per pack (base: {r['qty']})")
                if B.to_number(q) == B.to_number(r["qty"]):
                    q = None
            elif ask_q and re.search(r"glue", nm, re.I):
                run.log(f"{nm}: same glue for every pack size (owner): kept {r['qty']} {r['unit']}")
            elif ask_q:
                sug = suggest_qty(r["qty"], base_size, size)
                a = run.io.ask("text", f"{s['header']}: quantity of {want if swap_it else nm} ({r['unit']}) in the {size} BOM?\n"
                               f"The {base_size} BOM uses {r['qty']}." + (f" By weight: {sug}." if sug else ""),
                               ([("sug", f"Use {sug}")] if sug and sug != r["qty"] else []) + [("keep", f"Keep {r['qty']}")],
                               allow_text=True, placeholder="Quantity", default="")
                a = sug if a == "sug" else None if a == "keep" else a
                if a is not None and B.to_number(a) is None:
                    run.warnings.append(f"'{a}' is not a number: kept {r['qty']} for {nm}")
                elif a is not None and B.to_number(a) != B.to_number(r["qty"]):
                    q = B.fmt_qty(B.to_number(a))
            if not swap_it and q is None:
                continue
            row = B.row_locator(page, s["table"], r["line"])
            B.edit_button(row).click()
            dlg = E.dialog(page)
            dlg.wait_for(state="visible", timeout=10000)
            note = []
            if swap_it:
                got = B.choose_item(page, run, dlg.get_by_label("Component", exact=True).first, want, new_fl or size,
                                    f"{s['header']}, line {r['line']}: {nm} -> {want}")
                if got is None:
                    run.warnings.append(f"kept {r['comp']} ({s['header']} line {r['line']})")
                else:
                    note.append(f"{r['comp']} -> {got}")
            if q is not None:
                dlg.get_by_label(re.compile(r"^\s*(quantity|qty)\s*$", re.I)).first.fill(q)
                note.append(f"{nm}: qty {r['qty']} -> {q}")
            if not note:
                dlg.get_by_role("button", name=re.compile(r"^\s*cancel\s*$", re.I)).first.click()
                E.until(lambda: not dlg.is_visible(), 5)
                continue
            B.dialog_apply(page, run, dlg, want)
            changed += note
            run.ok(f"line {r['line']}", "; ".join(note))
            E.nap(0.5)

    # ---- save + update cost
    summary = (f"Code {code}\nName {name}\nItem {new_item}\nActive: yes\n"
               + ("Changed:\n  " + "\n  ".join(changed) if changed else "Nothing changed in the components"))
    if not run.confirm(f"Save the new {what} packing BOM?\n{summary}"):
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


def ask_bites_used(run, qty, size, given=""):
    """The kg of bites ACTUALLY used for the inner packaging (weighed), not the BOM's packs x (size + 3 g): it goes in
    the bites input before Request materials, because the requisition locks that field."""
    try:
        by_bom = E.D(B.fmt_qty(round(float(qty) * float(bites_qty(size, "KGs")), 3)), "by the BOM")
    except Exception:
        by_bom = None
    q = B.to_number(given) if str(given or "").strip() else None
    while q is None or q <= 0:
        a = run.io.ask("text", f"How many kg of bites were ACTUALLY used for these {E.fmt(qty)} packs?"
                       + (f" (by the BOM it would be {E.fmt(by_bom)} kg)" if by_bom else ""),
                       [("q", "Stop here")], allow_text=True, placeholder="e.g. 147", default="")
        if a == "q":
            run.stopped = "you stopped at the bites used"
            raise E.Quit()
        q = B.to_number(a)
        if q is None or q <= 0:
            run.log(f"'{a}' is not a quantity: asking again")
    return E.D(B.fmt_qty(q), "bites used (kg)")


def bites_input(kg):
    """For the engine: the bites row (weighed, named bites/leather) gets the kg actually used, the rest stays."""
    return (lambda item, unit: kg if is_bites(item, unit or "kg", "") else None) if kg else None


def packing_ops(page, qty, steps="all", machine=PACK_MACHINE, bites_kg=None):
    """The steps Pivot shows on the released work order (Inner packaging, Box packaging), each with the packed
    quantity as its output: one pouch per box, so every step makes as many as were packed."""
    ops = []
    btns = page.get_by_role("button", name=re.compile(r"OP-\d+"))
    codes = [re.search(r"OP-\d+", E.norm(btns.nth(i).inner_text())) for i in range(btns.count())]
    for n, (name, optional) in enumerate(E.page_process_names(page)):
        code = codes[n].group(0) if n < len(codes) and codes[n] else f"OP-{n:02d}"
        ops.append(dict(key=E.slug(name), code=code, name=name, optional=optional, action="run", value=qty,
                        source="packed quantity", by_item=None, machine=machine or None,
                        inputs=bites_input(bites_kg) if re.search(r"inner", name, re.I) else None))
    if steps == "inner":                    # outer packing not done yet: only the inner packaging step(s)
        ops = [o for o in ops if re.search(r"inner", o["name"], re.I)]
    return ops


def run_steps(page, run, plan, steps):
    plan["ops"] = packing_ops(page, plan["qty"], steps, bites_kg=plan.get("bites_kg"))
    if not plan["ops"]:
        run.manual(page, "pack_no_ops", "The work order shows no packing steps to run. Do them yourself.")
        return
    run.log("steps: " + ", ".join(f"{o['code']} {o['name']} = {E.fmt(plan['qty'])}" for o in plan["ops"])
            + ("  (inner packaging only: the box packaging stays Pending)" if steps == "inner" else ""))
    E.operations(page, run, plan)


def make_work_order(page, run, args, bom, qty, date, steps="all", bites_kg=None, batch=""):
    """Step 5: header (item, BOM, qty, date, locations), Save > Submit > Approve > Release, then every step on the
    work order (Inner packaging, Box packaging) like the other work orders, with the packed quantity as output."""
    plan = dict(item=(bom["item"] or "").strip(), bom=bom["code"], qty=qty, date=date, ops=[], drums=None,
                notes=[], warnings=[], qty_note="", bites_kg=bites_kg, batch=batch)
    run.plan = plan                                    # for the calendar, also when the run stops half way
    if not plan["item"]:
        run.manual(page, "pack_item", f"I do not know the production item of BOM {bom['code']}. Continue to stop.")
        raise E.Quit()
    E.open_new_form(page, run, args)
    E.fill_header(page, run, plan)
    shown = E.header_summary(page, plan)
    run.log("Header as it is on screen: " + "; ".join(f"{k} = {v}" for k, v in shown.items()))
    run.ok("work order header")
    if not run.confirm(f"Work order header correct?\nItem {plan['item']}\nBOM {bom['code']}\nPlanned qty {E.fmt(qty)}\n"
                       f"Date {date.isoformat()}\nBatch (Remarks) {plan.get('batch')}\n"
                       + (f"Bites used {E.fmt(bites_kg)} kg\n" if bites_kg else "") + f"Next: Save > Submit > Approve > Release, then the packing steps."):
        run.stopped = "you did not approve the work order header (it is not saved)"
        raise E.Quit()
    E.lifecycle(page, run)
    run_steps(page, run, plan, steps)
    return plan


def run_packing(page, args, req, auto, io=None):
    """req: {flavour, size, base, base_size, code, qty, date}. Returns the Run."""
    run = E.Run(args, auto, io)
    try:
        base_size = nice_size(req.get("base_size") or DEFAULT_BASE_SIZE)
        size = nice_size(req.get("size") or base_size)
        if (req.get("base") or "").strip().lower() in ("", DEFAULT_BASE.lower()) and size_g(size) in POUCH_BASE:
            # pouch-only sizes have their own base (also when the form still shows the usual 100gm box base)
            req = dict(req, base=POUCH_BASE[size_g(size)][0])
            base_size = nice_size(POUCH_BASE[size_g(size)][1])
        flavour = " ".join(w[:1].upper() + w[1:] for w in str(req.get("flavour") or "").split())
        date = E.parse_date(req.get("date")) if str(req.get("date") or "").strip() else dt.date.today()
    except (SizeError, E.DataError) as e:
        run.stopped = f"data problem: {e}"
        run.log(f"Stopped because: {run.stopped}")
        return run
    base = (req.get("base") or "").strip() or DEFAULT_BASE
    run.log(f"Packing: {flavour or 'same flavour'} {size} from base '{base}' ({base_size}), work order date {date.isoformat()}")
    try:
        bom = make_pack_bom(page, run, dict(req, size=size, base_size=base_size, base=base, flavour=flavour,
                                            boms_url=getattr(args, "boms_url", ""),
                                            items_url=getattr(args, "items_url", "")))
        qty = ask_packed(run, " ".join(x for x in (flavour, size) if x), req.get("qty"))
        run.log(f"packed: {E.fmt(qty)}")
        steps = "inner" if req.get("steps") == "inner" else "all"
        kg = ask_bites_used(run, qty, size, req.get("bites_kg"))
        run.log(f"bites used: {E.fmt(kg)} kg")
        make_work_order(page, run, args, bom, qty, date, steps, kg, req.get("batch") or "")
        if not run.stopped:
            run.stopped = (f"finished: {'made' if bom['created'] else 'used existing'} BOM {bom['code']}, work order "
                           f"{run.docno} for {E.fmt(qty)} on {date.isoformat()}"
                           + (" (box packaging left Pending: finish it later on the Packing tab)" if steps == "inner" else ""))
    except E.Quit as e:
        if isinstance(e, E.Stopped) and not run.stopped:
            run.stopped = "stopped by you (Stop button)"
    except Exception as e:
        try:
            run.debug(page, "packing_error")
        except Exception:
            pass
        run.stopped = f"unexpected error: {type(e).__name__}: {e}"
    if getattr(run, "plan", None):
        E.report(run, run.plan)
    run.log(f"Stopped because: {run.stopped}")
    return run


def open_wo(page, run, args, docno):
    """Open work order `docno` from the work order list (search, then its link)."""
    url = (getattr(args, "work_orders_url", "") or E.DEFAULT_WO_URL).rstrip("/")
    page.goto(url)
    try:
        page.wait_for_load_state("networkidle", timeout=15000)
    except Exception:
        pass
    box = E.until(lambda: B._visible_first(page.get_by_label(re.compile(r"^\s*search", re.I)))
                  or B._visible_first(page.get_by_placeholder(re.compile("search", re.I))), 20)
    if not box:
        run.stopped = f"no Search box on the work order list: open {docno} yourself and press Finish open work order"
        raise E.Quit()
    E.type_full(box, docno)
    link = page.locator("table tbody tr a").filter(has_text=re.compile(rf"^\s*{re.escape(docno)}\s*$"))
    if not E.until(lambda: link.count() > 0 and link.first.is_visible(), 20):
        run.stopped = f"work order {docno} not found in Pivot's work order list"
        raise E.Quit()
    link.first.click()
    if not E.until(lambda: page.get_by_role("button", name=re.compile(r"OP-\d+")).count() > 0, 30):
        run.stopped = f"{docno} shows no steps: is it Released?"
        raise E.Quit()
    run.ok("work order open", docno)


def _list_record_file():
    import os, sys
    from pathlib import Path
    d = os.environ.get("PIVOT_APP_DATA")
    p = Path(d) if d else (Path(sys.executable).parent if getattr(sys, "frozen", False) else Path.cwd()) / "pivot_data"
    p.mkdir(parents=True, exist_ok=True)
    return p / "packing_list_wos.json"


def list_record() -> dict:
    """Packing list rows already started: 'date|batch|flavour|size' -> {wo, done}. A rerun finishes that work order
    (or skips the row when done) instead of making a second work order."""
    import json
    try:
        return json.loads(_list_record_file().read_text(encoding="utf-8"))
    except Exception:
        return {}


def save_list_record(rec: dict):
    import json
    try:
        _list_record_file().write_text(json.dumps(rec, indent=1), encoding="utf-8")
    except Exception:
        pass


def row_key(r) -> str:
    return f"{r['date']}|{r['batch']}|{r['flavour'].lower()}|{r['size']}"


def finish_open(page, args, req, auto, io=None):
    """'Finish the open packing work order': the work order open in the Pivot browser (released, e.g. inner packaging
    done earlier); runs every step that is not Completed yet with the packed quantity as output."""
    run = E.Run(args, auto, io)
    run.log("Packing: finishing " + (f"work order {req['wo']}" if req.get("wo") else "the open work order"))
    try:
        if req.get("wo"):
            open_wo(page, run, args, req["wo"])
        if not E.until(lambda: page.get_by_role("button", name=re.compile(r"OP-\d+")).count() > 0, 8):
            run.stopped = "no steps on this page: open the RELEASED packing work order in the Pivot browser first"
            raise E.Quit()
        m = re.search(r"WO-\d{4}-\d+", page.inner_text("body"))
        run.docno = m.group(0) if m else run.docno
        qty = None
        try:
            qty = E.to_dec(page.get_by_label("Planned qty", exact=True).first.input_value(timeout=3000))
        except Exception:
            pass
        given = str(req.get("qty") or "").strip()
        if given or not qty:
            qty = ask_packed(run, "the remaining steps", given)
        kg = B.to_number(str(req.get("bites_kg") or "").strip() or "x")
        plan = dict(item="", bom=E.bom_text(page), qty=qty, date=None, ops=[], drums=None, notes=[], warnings=[], qty_note="",
                    bites_kg=E.D(B.fmt_qty(kg), "bites used (kg)") if kg else None)
        run.plan = plan
        run.log(f"{run.docno}: output for each step {E.fmt(qty)}")
        if not given and not run.confirm(f"{run.docno}: enter {E.fmt(qty)} (the Planned qty) as the output of every step "
                                         f"that is not done yet?"):
            qty = ask_packed(run, "the remaining steps")
            plan["qty"] = qty
        run_steps(page, run, plan, "all")
        if not run.stopped:
            run.stopped = f"finished: work order {run.docno} packing steps done ({E.fmt(qty)})"
    except E.Quit as e:
        if isinstance(e, E.Stopped) and not run.stopped:
            run.stopped = "stopped by you (Stop button)"
    except Exception as e:
        try:
            run.debug(page, "packing_finish_error")
        except Exception:
            pass
        run.stopped = f"unexpected error: {type(e).__name__}: {e}"
    if getattr(run, "plan", None):
        E.report(run, run.plan)
    run.log(f"Stopped because: {run.stopped}")
    return run


# ----------------------------------------------------------------------------- packing list (many jobs, one after another)

LIST_COLS = ("date", "batch", "flavour", "size", "qty", "bites_kg", "brand", "wo")   # wo: optional, an existing work order to finish
LIST_WAIT_MINUTES = 24 * 60     # in a list the store issues materials as the bot goes: wait up to a day per work order


PRESET_DIR = __import__("pathlib").Path(__file__).resolve().parent / "packing_lists"


def presets() -> list:
    """Packing lists shipped with an update (pivot_app/packing_lists/*.txt): [{id, title, text}], oldest name first.
    A line '# title: ...' names the list; other lines starting with # are skipped."""
    out = []
    for f in sorted(PRESET_DIR.glob("*.txt")) if PRESET_DIR.is_dir() else []:
        lines = f.read_text(encoding="utf-8").splitlines()
        title = next((ln.split(":", 1)[1].strip() for ln in lines if ln.lower().startswith("# title:")), f.stem)
        out.append({"id": f.stem, "title": title, "text": "\n".join(ln for ln in lines if not ln.startswith("#"))})
    return out


def parse_list(text: str) -> list:
    """Rows pasted from Excel (tab separated) or typed (comma separated), in the order
    Date, Batch, Flavour, Pack size, Packed, Bites kg, Brand. A header row and blank rows are skipped.
    Raises E.DataError naming the line for anything that is not understood."""
    rows = []
    for n, line in enumerate(str(text or "").splitlines(), 1):
        if not line.strip():
            continue
        cells = [c.strip() for c in (line.split("\t") if "\t" in line else line.split(","))]
        cells += [""] * (len(LIST_COLS) - len(cells))
        r = dict(zip(LIST_COLS, cells[:len(LIST_COLS)]))
        if not rows and re.match(r"^\s*(date|wo date)", r["date"], re.I):
            continue                                         # header row
        try:
            d = E.parse_date(r["date"])
        except E.DataError as e:
            raise E.DataError(f"line {n}: {e}")
        if not r["flavour"]:
            raise E.DataError(f"line {n}: no flavour")
        try:
            r["size"] = nice_size(r["size"] or DEFAULT_BASE_SIZE)
        except SizeError as e:
            raise E.DataError(f"line {n}: pack size '{r['size']}' not understood ({e})")
        for k, what in (("qty", "packed quantity"), ("bites_kg", "bites used (kg)")):
            if (B.to_number(r[k]) or 0) <= 0:
                raise E.DataError(f"line {n}: {what} '{r[k]}' is not a number above 0")
        if not r["batch"]:
            raise E.DataError(f"line {n}: no batch number")
        if r["wo"] and not re.fullmatch(r"WO-\d{4}-\d+", r["wo"].strip().upper()):
            raise E.DataError(f"line {n}: work order '{r['wo']}' is not like WO-2026-080001")
        r["wo"] = r["wo"].strip().upper()
        r["date"] = d.isoformat()
        r["line"] = n
        rows.append(r)
    if not rows:
        raise E.DataError("the list is empty")
    return rows


class ListIO:
    """The run's io for one row of a list: answers the two questions whose answer is always the bot's own suggestion
    (the base BOM's flavour, the new BOM code), puts 'row i/n, WO date' in front of every alert, and passes the rest
    (a quantity for a new BOM, problems) to the person."""

    def __init__(self, io, tag):
        self.io, self.tag = io, tag

    def alert(self, kind, text=""):
        fn = getattr(self.io, "alert", None)
        if fn:
            fn(kind, f"{self.tag}: {text}")

    def ask(self, kind, text, choices=None, allow_text=False, placeholder="", default=""):
        vals = [v for v, _ in (choices or [])]
        if "ok" in vals and re.match(r"\s*(Base BOM '|New packing BOM code\?)", text or ""):
            return "ok"
        return self.io.ask(kind, f"[{self.tag}] {text}", choices, allow_text=allow_text, placeholder=placeholder,
                           default=default)


def run_list(page_fn, args, rows, auto, io, start=1, on_row=None):
    """Packing list: one packing BOM (made only if missing) + work order per row, in order, from row `start` (1-based).
    Stops at the first row that does not finish, so it can be resumed from that row. on_row(i, row, run) after each.
    Returns a short summary line."""
    args.wait_minutes = max(float(getattr(args, "wait_minutes", 60) or 60), LIST_WAIT_MINUTES)
    total, done = len(rows), 0
    for i in range(max(1, start), total + 1):
        if E.STOP.is_set():
            return f"stopped by you before row {i} of {total} ({done} done): start again from row {i}"
        r = rows[i - 1]
        tag = f"row {i}/{total}, {r['flavour']} {r['size']}, WO date {r['date']}, batch {r['batch']}"
        req = dict(flavour=r["flavour"], size=r["size"], qty=r["qty"], bites_kg=r["bites_kg"], brand=r.get("brand", ""),
                   batch=r["batch"], date=r["date"], steps="all")
        rec = list_record()
        seen = rec.get(row_key(r)) or {}
        if seen.get("done"):
            print(f"=== Packing list row {i}/{total}: already done ({seen.get('wo')}), skipped", flush=True)
            done += 1
            continue
        wo = r.get("wo") or seen.get("wo") or ""
        if wo:                                   # started before: finish that work order, never make a second one
            print(f"=== Packing list row {i}/{total}: finishing {wo} (started earlier)", flush=True)
            run = finish_open(page_fn(), args, dict(req, wo=wo), auto, io=ListIO(io, tag))
            run.docno = wo if not str(run.docno).startswith("WO-") else run.docno
        else:
            run = run_packing(page_fn(), args, req, auto, io=ListIO(io, tag))
        if str(run.docno).startswith("WO-"):
            rec = list_record()
            rec[row_key(r)] = {"wo": run.docno, "done": str(run.stopped).startswith("finished")}
            save_list_record(rec)
        if on_row:
            on_row(i, r, run)
        if not str(run.stopped).startswith("finished"):
            return f"stopped at row {i} of {total} ({done} done): {run.stopped}. Fix it, then start again from row {i}"
        done += 1
    return f"finished: {done} rows ({total} in the list)"
