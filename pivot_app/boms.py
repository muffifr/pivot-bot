"""Make a new BOM for another flavour by duplicating an existing one (BOMs tab).

Bills of material list -> search the base BOM -> Duplicate. Pivot opens an UNSAVED "New BOM" form
(code "<code>-COPY", name "<name> (copy)"), so the original BOM is never changed. On that copy:
  * every component whose name contains the old flavour is swapped for the same item with the new flavour
    ("Apple Pulp" -> "Mango Pulp"); the production item too
  * you give the quantity of every Input in the MIXING step, and can add extra inputs there
  * Code = what you type, Name = old name with the flavour swapped, Active ticked
  * NOT touched: version, base qty, unit, routing, effective from/to, Default
then Save, then Update cost.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from . import engine as E

DEFAULT_BOMS_URL = "https://mcfoods.pivot-erp.com/production/boms"
GENERIC = {"leather", "bites", "bite", "bar", "copy", "ka", "drum", "filling", "tray", "gm", "kg", "pulpito", "frupia"}
MIX_RE = re.compile(r"mix", re.I)

# Each component table + the section (step) it belongs to. Sections are tagged data-pb-sec=<n> so we can find
# their "Add component" button again.
SECTIONS_JS = r"""() => {
  const out = [];
  const tables = [...document.querySelectorAll('table')];
  tables.forEach((t, ti) => {
    if (t.offsetParent === null) return;
    let sec = t.parentElement, header = '';
    while (sec && sec !== document.body) {
      if (sec.querySelectorAll('table').length > 1) { sec = null; break; }
      const m = (sec.innerText || '').match(/\d+\s*[—–-]\s*OP-\d+\s*[—–-]\s*[^\n]+/);
      if (m) { header = m[0].replace(/\s*\d+\s+components?.*$/i, '').trim(); break; }
      sec = sec.parentElement;
    }
    if (!header) return;
    sec.setAttribute('data-pb-sec', String(out.length));
    const hdr = [...t.querySelectorAll('thead th')].map(h => h.innerText.trim().toLowerCase());
    const col = n => hdr.findIndex(h => h === n || h.startsWith(n));
    const rows = [...t.querySelectorAll('tbody tr')].map(r => {
      const c = [...r.querySelectorAll('td')].map(x => x.innerText.trim().replace(/\s+/g, ' '));
      return { line: c[col('line')] || '', role: c[col('role')] || '', comp: c[col('component')] || '', qty: c[col('qty')] || '', unit: c[col('unit')] || '' };
    }).filter(r => r.comp);
    out.push({ sec: out.length, table: ti, header, rows });
  });
  return out;
}"""


class BomError(Exception):
    pass


# ----------------------------------------------------------------------------- names and flavours

def strip_label(text: str, label: str) -> str:
    """Box text 'Item SFG134 — Leather Bites - Apple' or '... Apple Item' -> without the label word."""
    t = E.norm(text)
    t = re.sub(rf"^{re.escape(label)}\b\s*", "", t, flags=re.I)
    return re.sub(rf"\s*\b{re.escape(label)}$", "", t, flags=re.I).strip()


def comp_name(text: str) -> str:
    """'SFG120 — Apple Pulp' -> 'Apple Pulp'."""
    parts = re.split(r"\s+[—–]\s+", text or "", maxsplit=1)
    return (parts[1] if len(parts) == 2 else text or "").strip()


def _flav_re(old: str):
    words = [re.escape(w) for w in old.split()]
    return re.compile(r"(?<![A-Za-z0-9])" + r"\s+".join(words) + r"(?![A-Za-z0-9])", re.I)


def has_flavour(text: str, old: str) -> bool:
    return bool(old.strip()) and bool(_flav_re(old).search(text or ""))


def swap(text: str, old: str, new: str) -> str:
    """Replace the old flavour by the new one, keeping the style: 'APPLE BITES' -> 'MANGO BITES'."""
    def rep(m):
        s = m.group(0)
        if s.isupper():
            return new.upper()
        if s.islower():
            return new.lower()
        return new
    return _flav_re(old).sub(rep, text or "")


# ----------------------------------------------------------------------------- flavour item rules
# Some flavours use a different item than the usual one, with another quantity, e.g. Peach comes in 100 kg drums:
# "Peach Pulp 100kg - Drum" instead of "Peach Pulp - Drum", and 2 of them = 1 normal (200 kg) drum.
DEFAULT_RULES = [{"flavour": "Peach", "normal": "{flavour} Pulp - Drum", "special": "Peach Pulp 100kg - Drum", "factor": 2}]


def rules_file(data_dir) -> Path:
    return Path(data_dir) / "bom_rules.json"


def load_rules(data_dir) -> list:
    try:
        r = json.loads(rules_file(data_dir).read_text(encoding="utf-8"))
        if isinstance(r, list):
            return r
    except (OSError, ValueError):
        pass
    return [dict(x) for x in DEFAULT_RULES]


def clean_rules(rules: list) -> list:
    out = []
    for r in rules or []:
        fl, normal, special = (str(r.get(k) or "").strip() for k in ("flavour", "normal", "special"))
        if not (fl or normal or special):
            continue
        if not (fl and normal and special):
            raise ValueError("Each rule needs the flavour, the usual item and the item to use instead.")
        if "{flavour}" not in normal:
            raise ValueError(f"The usual item must contain {{flavour}}, e.g. {{flavour}} Pulp - Drum ({normal})")
        try:
            f = float(str(r.get("factor") or 1).replace(",", "."))
        except ValueError:
            raise ValueError(f"Quantity factor must be a number ({r.get('factor')})")
        if f <= 0:
            raise ValueError("Quantity factor must be more than 0")
        out.append({"flavour": fl, "normal": normal, "special": special, "factor": f})
    return out


def save_rules(data_dir, rules: list) -> list:
    clean = clean_rules(rules)
    rules_file(data_dir).write_text(json.dumps(clean, indent=2), encoding="utf-8")
    return clean


def map_item(name: str, old_fl: str, new_fl: str, rules: list):
    """The new flavour's item for `name` and the quantity factor. Uses the rules both ways:
    Strawberry Pulp - Drum -> Peach Pulp 100kg - Drum (x2), Peach Pulp 100kg - Drum -> Mango Pulp - Drum (/2)."""
    low = lambda s: re.sub(r"\s+", " ", s or "").strip().lower()
    generic, factor = name, 1.0
    for r in rules or []:
        if low(r["flavour"]) == low(old_fl) and low(r["special"]) == low(name):
            generic, factor = r["normal"].replace("{flavour}", old_fl), factor / float(r["factor"])
            break
    want = swap(generic, old_fl, new_fl)
    for r in rules or []:
        if low(r["flavour"]) == low(new_fl) and low(r["normal"].replace("{flavour}", new_fl)) == low(want):
            want, factor = r["special"], factor * float(r["factor"])
            break
    return want, factor


def fmt_qty(x: float) -> str:
    return str(int(x)) if float(x).is_integer() else f"{x:.4f}".rstrip("0").rstrip(".")


def guess_flavour(bom_name: str, item: str) -> str:
    """Old flavour guessed from the BOM name and its production item, e.g. 'APPLE BITES' + 'Leather Bites - Apple'."""
    name_words = [w.lower() for w in re.findall(r"[A-Za-z0-9]+", re.sub(r"\(copy\)", "", bom_name or "", flags=re.I))]
    item_words = re.findall(r"[A-Za-z0-9]+", comp_name(item))
    best = []
    for i in range(len(item_words)):
        for j in range(i + 1, len(item_words) + 1):
            seq = item_words[i:j]
            low = [w.lower() for w in seq]
            if all(w in GENERIC or any(ch.isdigit() for ch in w) for w in low):
                continue
            n = len(low)
            if any(name_words[k:k + n] == low for k in range(len(name_words) - n + 1)) and n > len(best):
                best = seq
    junk = lambda w: w.lower() in GENERIC or any(ch.isdigit() for ch in w)
    while best and junk(best[0]):
        best = best[1:]
    while best and junk(best[-1]):
        best = best[:-1]
    if best:
        return " ".join(best)
    tail = comp_name(item).split(" - ")[-1].strip()
    return tail if tail.lower() not in GENERIC else ""


def to_number(text):
    try:
        return float(str(text).replace(",", "").strip())
    except ValueError:
        return None


# ----------------------------------------------------------------------------- Pivot helpers

def _visible_first(loc):
    try:
        for i in range(loc.count()):
            if loc.nth(i).is_visible():
                return loc.nth(i)
    except Exception:
        pass
    return None


def _settle(page, secs=0.8):
    try:
        page.wait_for_load_state("networkidle", timeout=8000)
    except Exception:
        pass
    E.nap(secs)


def _options_text(page):
    opts = E.options(page)
    try:
        return opts, [E.norm(t) for t in opts.all_inner_texts()]       # one round trip, not one per option
    except Exception:
        return opts, [E.norm(opts.nth(i).inner_text()) for i in range(opts.count())]


def _type_in(page, field, text):
    try:
        field.click(timeout=3000)
    except Exception:                    # an open dropdown list can cover the box: focus it without clicking
        try:
            field.focus()
        except Exception:
            pass
    try:
        if field.is_editable(timeout=1000):
            E.type_full(field, text)
    except Exception:
        pass
    E.until(lambda: E.options(page).count() > 0, 3)
    E.nap(0.5)


def choose_item(page, run, field, wanted: str, flavour: str, why: str):
    """In an item dropdown, pick the item named `wanted` (any capitals). Not found or unclear: ask the user,
    showing what Pivot offers for the flavour. Returns the option text chosen, or None to keep the old one."""
    def exact_now():
        o, t = _options_text(page)
        return o, t, [i for i, x in enumerate(t) if comp_name(x).lower() == wanted.lower() or x.lower() == wanted.lower()]

    # search the FULL item name; Pivot filters on its server, so wait for the list to catch up (twice if needed)
    found = lambda: len(exact_now()[2]) > 0
    for attempt in range(2):
        _type_in(page, field, wanted)
        opts, texts, exact = exact_now()
        if not exact:                     # the list may still be the one from before the search: give it a moment
            E.until(found, 3, every=0.3)
            opts, texts, exact = exact_now()
        if not exact:                     # Pivot sometimes does not search after the first typing: nudge it
            try:
                field.press("End")
                field.press("Space")
                E.nap(0.2)
                field.press("Backspace")
            except Exception:
                pass
            E.until(found, 3, every=0.3)
            opts, texts, exact = exact_now()
        if len(exact) == 1:
            opts.nth(exact[0]).click()
            E.nap(0.5)
            return texts[exact[0]]
        if exact:
            break
        run.log(f"'{wanted}' not in the list (try {attempt + 1}); Pivot shows: {texts[:6]}")
        try:                              # retype only when the box did not keep the whole name
            if E.norm(field.input_value()) == E.norm(wanted):
                break
        except Exception:
            pass
    search = flavour
    while True:
        _type_in(page, field, search)
        opts, texts = _options_text(page)
        shown = texts[:15]
        choices = [(str(n), t) for n, t in enumerate(shown, 1)] + [("keep", "Keep the old item"), ("q", "Stop here")]
        a = run.io.ask("choice", f"{why}\nI looked for '{wanted}' but did not find exactly that item.\n"
                       + (f"Pivot shows these for '{search}':" if shown else f"Pivot shows nothing for '{search}'.")
                       + "\nPick one, or type other words to search for.", choices, allow_text=True,
                       placeholder="Search, e.g. mango pulp")
        if a == "q":
            page.keyboard.press("Escape")
            run.stopped = f"you stopped at: {why}"
            raise E.Quit()
        if a == "keep":
            page.keyboard.press("Escape")
            return None
        if a.isdigit() and 1 <= int(a) <= len(shown):
            opts.nth(int(a) - 1).click()
            E.nap(0.5)
            return shown[int(a) - 1]
        search = a


def scan(page):
    return page.evaluate(SECTIONS_JS)


def row_locator(page, table_index, line):
    t = page.locator("table").nth(table_index)
    rows = t.locator("tbody tr")
    for i in range(rows.count()):
        cells = rows.nth(i).locator("td")
        if cells.count() and E.norm(cells.nth(0).inner_text()) == str(line):
            return rows.nth(i)
    raise BomError(f"line {line} not found in its table")


def edit_button(row):
    b = row.get_by_role("button", name=re.compile(r"edit", re.I))
    if b.count():
        return b.first
    return row.locator("button").first        # pencil comes before the delete icon


def delete_button(row):
    b = row.get_by_role("button", name=re.compile(r"delete|remove", re.I))
    if b.count():
        return b.first
    return row.locator("button").last         # bin icon comes after the pencil


def confirm_delete(page):
    """If Pivot asks 'are you sure?', press its Delete / Yes button."""
    dlg = E.dialog(page)
    try:
        dlg.wait_for(state="visible", timeout=3000)
    except Exception:
        return
    b = dlg.get_by_role("button", name=re.compile(r"^\s*(delete|remove|yes|confirm|ok)\b", re.I))
    if b.count():
        b.first.click()
        E.until(lambda: not dlg.is_visible(), 5)


def cost_popup(page, run, pattern, wait=8.0) -> bool:
    """If the 'Update costs?' popup is open (or opens within `wait` s), press its Update cost button."""
    dlg = E.dialog(page)
    try:
        dlg.wait_for(state="visible", timeout=int(wait * 1000))
    except Exception:
        return False
    b = dlg.get_by_role("button", name=pattern)
    if not b.count():
        return False
    b.first.click()
    E.until(lambda: not dlg.is_visible(), 10)
    E.nap(1.0)
    m = E.toast(page)
    if m:
        run.log(f"message after Update cost: {m}")
    return True


def ask_qty(run, text, old):
    while True:
        a = run.io.ask("text", text, [("keep", f"Keep {old}")] if old not in ("", None) else [], allow_text=True,
                       placeholder="Quantity, e.g. 400", default="")
        if a == "keep":
            return None
        if to_number(a) is not None:
            return str(to_number(a)).rstrip("0").rstrip(".") if "." in str(to_number(a)) else str(int(to_number(a)))
        run.log(f"'{a}' is not a number: asking again")


def dialog_apply(page, run, dlg, what):
    dlg.get_by_role("button", name=re.compile(r"^\s*(apply|save|ok|add)\s*$", re.I)).first.click()
    if not E.until(lambda: not dlg.is_visible(), 10):
        run.manual(page, "component_dialog", f"The component dialog did not close after Apply ({what}). "
                   f"Fix it in the dialog and press Apply (or Cancel), then continue.")


# ----------------------------------------------------------------------------- the job

def open_boms(page, run, url):
    run.log(f"opening Bills of material: {url}")
    page.goto(url)
    _settle(page)
    for attempt in range(3):
        if E.until(lambda: _visible_first(page.get_by_placeholder(re.compile("search", re.I))) or
                   _visible_first(page.get_by_label(re.compile(r"^\s*search", re.I))), 30):
            run.ok("BOM list open")
            return
        if attempt < 2:
            run.manual(page, "boms_page", f"The Bills of material list did not appear at {url}. "
                       f"If Pivot asks you to log in, log in, then continue.")
            page.goto(url)
            _settle(page)
    run.stopped = f"the Bills of material list did not appear at {url}"
    raise E.Quit()


def list_rows(page):
    return page.evaluate("""() => { const out = [];
      for (const t of document.querySelectorAll('table')) { if (t.offsetParent === null) continue;
        const hdr = [...t.querySelectorAll('thead th')].map(h => h.innerText.trim().toLowerCase());
        const ci = hdr.indexOf('code'), ni = hdr.indexOf('name'), ii = hdr.indexOf('item');
        if (ci < 0) continue;
        [...t.querySelectorAll('tbody tr')].forEach((r, k) => { const c = [...r.querySelectorAll('td')].map(x => x.innerText.trim().replace(/\\s+/g, ' '));
          if (c.length > Math.max(ci, ni, ii) && c.length > 1)   // a 'no data' row has one cell: not a BOM
            out.push({ k, code: c[ci] || '', name: ni >= 0 ? c[ni] || '' : '', item: ii >= 0 ? c[ii] || '' : '' }); }); }
      return out; }""")


def find_base(page, run, base):
    box = (_visible_first(page.get_by_placeholder(re.compile("search", re.I)))
           or _visible_first(page.get_by_label(re.compile(r"^\s*search", re.I))))
    box.fill("")
    E.type_full(box, base)
    _settle(page, 1.0)
    E.until(lambda: list_rows(page) and all(base.lower() in (r["code"] + " " + r["name"] + " " + r["item"]).lower()
                                            for r in list_rows(page)), 10)
    rows = list_rows(page)
    hits = [r for r in rows if r["code"].lower() == base.lower()] or [r for r in rows if r["name"].lower() == base.lower()]
    if len(hits) != 1:
        hits = rows if len(rows) == 1 else []
    if not hits:
        if not rows:
            run.stopped = f"no BOM found for '{base}'"
            raise E.Quit()
        a = run.io.ask("choice", f"Which BOM is the base? Pivot shows these for '{base}':",
                       [(str(n), f"{r['code']}  -  {r['name']}  -  {r['item']}") for n, r in enumerate(rows[:15], 1)]
                       + [("q", "Stop here")])
        if a == "q":
            run.stopped = "you stopped at choosing the base BOM"
            raise E.Quit()
        hits = [rows[int(a) - 1]]
    return hits[0]


def duplicate(page, run, base_row):
    row = page.locator("table tbody tr").filter(has=page.locator("td", has_text=base_row["code"]))
    row = row.first
    btn = row.get_by_role("button", name=re.compile(r"duplicate|copy", re.I))
    btn = btn.first if btn.count() else row.locator("button").first
    btn.click()
    code_box = page.get_by_label("Code", exact=True).first
    if not E.until(lambda: code_box.is_visible() and code_box.input_value().strip().upper().endswith("-COPY"), 30):
        run.debug(page, "duplicate")
        run.stopped = ("after Duplicate the form did not show a code ending in -COPY: stopped so the original BOM "
                       "is not changed")
        raise E.Quit()
    _settle(page, 1.0)
    run.ok("duplicated", f"(copy form open, code {code_box.input_value()})")


def initials(flavour: str) -> str:
    """'Mango Chaunsa' -> 'MC', 'Falsa Peri Punch' -> 'FPP'."""
    return "".join(w[0] for w in re.findall(r"[A-Za-z0-9]+", flavour or "")).upper()


def suggest_code(base_code: str, old_fl: str, new_fl: str) -> str:
    """New BOM code from the base one: the old flavour's letters become the new one's.
    BOM-001-A-Bites (Apple) + Mango -> BOM-001-M-Bites;  BOM-001-MC-Bites (Mango Chaunsa) + Guava -> BOM-001-G-Bites.
    Also works when the code spells the flavour out. '' if the code shows neither."""
    old_i, new_i = initials(old_fl), initials(new_fl)
    parts = (base_code or "").split("-")
    hits = [n for n, p in enumerate(parts) if old_i and p.upper() == old_i]
    if len(hits) == 1:
        p = parts[hits[0]]
        parts[hits[0]] = new_i if p.isupper() else new_i.lower() if p.islower() else new_i
        return "-".join(parts)
    if has_flavour(base_code, old_fl):
        return swap(base_code, old_fl, new_fl).replace(" ", "-")
    return ""


def code_exists(page, code: str) -> bool:
    """Is there a BOM with exactly this code in Pivot's list? (uses the list's Search box)"""
    box = (_visible_first(page.get_by_placeholder(re.compile("search", re.I)))
           or _visible_first(page.get_by_label(re.compile(r"^\s*search", re.I))))
    if box is None:
        return False
    box.fill("")
    E.type_full(box, code, delay=10)
    _settle(page, 1.0)
    E.until(lambda: all(code.lower() in (r["code"] + " " + r["name"]).lower() for r in list_rows(page)), 8)
    return any(r["code"].lower() == code.lower() for r in list_rows(page))


def choose_code(page, run, base_code, old_fl, new_fl, typed=""):
    """The code you typed, or a suggested one you confirm. Never one that already exists in Pivot."""
    code = typed.strip()
    sug = suggest_code(base_code, old_fl, new_fl)
    while True:
        if not code:
            a = run.io.ask("text", f"New BOM code? Base is {base_code}." + (f"\nSuggested: {sug}" if sug else ""),
                           ([("ok", f"Use {sug}")] if sug else []) + [("q", "Stop here")], allow_text=True,
                           placeholder="e.g. " + (sug or "BOM-001-M-Bites"), default="")
            if a == "q":
                run.stopped = "you stopped at the new BOM code"
                raise E.Quit()
            code = sug if a == "ok" else a.strip()
        if code_exists(page, code):
            run.log(f"BOM code {code} already exists in Pivot: asking for another")
            sug = "" if sug == code else sug
            a = run.io.ask("text", f"A BOM with code {code} already exists in Pivot. Type another code.",
                           [("q", "Stop here")], allow_text=True, placeholder="New BOM code")
            if a == "q":
                run.stopped = f"BOM code {code} already exists"
                raise E.Quit()
            code = a.strip()
            continue
        run.log(f"new BOM code: {code}")
        return code


def make_bom(page, args, req, auto, io=None):
    """req: {base, flavour, code}. Returns the Run."""
    run = E.Run(args, auto, io)
    url = getattr(args, "boms_url", "") or DEFAULT_BOMS_URL
    new_fl = re.sub(r"\s+", " ", req.get("flavour", "")).strip()
    new_fl = " ".join(w[:1].upper() + w[1:] for w in new_fl.split(" "))
    new_code = (req.get("code") or "").strip()
    run.log(f"New BOM for {new_fl} from base '{req.get('base')}', code {new_code}")
    try:
        open_boms(page, run, url)
        base = find_base(page, run, req["base"].strip())
        run.log(f"base BOM: {base['code']}  |  {base['name']}  |  {base['item']}")

        old_fl = guess_flavour(base["name"], base["item"])
        a = run.io.ask("text", f"Base BOM '{base['code']}' ({base['name']}, item {base['item']}).\n"
                       f"Which flavour does it use (the one to replace with {new_fl})?",
                       ([("ok", f"{old_fl}  (my guess)")] if old_fl else []) + [("q", "Stop here")], allow_text=True,
                       placeholder="Old flavour, e.g. Apple")
        if a == "q":
            run.stopped = "you stopped at the old flavour"
            raise E.Quit()
        old_fl = old_fl if a == "ok" else a.strip()
        if old_fl.lower() == new_fl.lower():
            run.stopped = "the old and new flavour are the same"
            raise E.Quit()
        run.log(f"replacing flavour '{old_fl}' with '{new_fl}'")

        new_code = choose_code(page, run, base["code"], old_fl, new_fl, new_code)
        find_base(page, run, base["code"])                      # back to the base row (the code check searched)
        duplicate(page, run, base)

        # ---- header
        code_box = page.get_by_label("Code", exact=True).first
        name_box = page.get_by_label("Name", exact=True).first
        old_name = re.sub(r"\s*\(copy\)\s*$", "", name_box.input_value(), flags=re.I).strip()
        new_name = swap(old_name, old_fl, new_fl)
        item_box = page.get_by_label("Item", exact=True).first
        # the BOM list's Item column is clean; the form box text also holds its label "Item"
        old_item = base["item"] or strip_label(item_box.input_value() or E.norm(
            item_box.locator("xpath=ancestor::div[contains(@class,'v-input')][1]").inner_text()), "Item")
        rules = req.get("rules") or []
        want_item = map_item(comp_name(old_item), old_fl, new_fl, rules)[0]
        if comp_name(old_item).lower() != want_item.lower():
            got = choose_item(page, run, item_box, want_item, new_fl, f"Production item ({comp_name(old_item)} -> {want_item})")
            run.log(f"production item: {got or 'kept ' + old_item}")
        else:
            run.warnings.append(f"production item '{old_item}' does not contain '{old_fl}': left as it is")
        code_box.fill(new_code)
        name_box.fill(new_name)
        active = page.get_by_label("Active", exact=True).first
        if not active.is_checked():
            active.check()
        run.ok("header", f"code {new_code}, name {new_name}, active")

        # ---- components: swap flavour items everywhere
        changed = []
        for s in scan(page):
            for r in s["rows"]:
                if not has_flavour(comp_name(r["comp"]), old_fl):
                    continue
                want, factor = map_item(comp_name(r["comp"]), old_fl, new_fl, rules)
                row = row_locator(page, s["table"], r["line"])
                edit_button(row).click()
                dlg = E.dialog(page)
                dlg.wait_for(state="visible", timeout=10000)
                field = dlg.get_by_label("Component", exact=True).first
                got = choose_item(page, run, field, want, new_fl, f"{s['header']}, line {r['line']}: {comp_name(r['comp'])} -> {want}")
                if got is None:
                    dlg.get_by_role("button", name=re.compile(r"^\s*cancel\s*$", re.I)).first.click()
                    E.until(lambda: not dlg.is_visible(), 5)
                    run.warnings.append(f"kept {r['comp']} ({s['header']} line {r['line']})")
                    continue
                qty_note = ""
                if factor != 1 and to_number(r["qty"]) is not None:
                    new_q = fmt_qty(to_number(r["qty"]) * factor)
                    try:
                        dlg.get_by_label(re.compile(r"^\s*(quantity|qty)\s*$", re.I)).first.fill(new_q)
                        qty_note = f", qty {r['qty']} -> {new_q} (rule: x{fmt_qty(factor)})"
                        run.warnings.append(f"{comp_name(got)}: quantity {r['qty']} -> {new_q} by the {new_fl if factor > 1 else old_fl} rule")
                    except Exception as e:
                        run.warnings.append(f"could not set the quantity of {comp_name(got)} to {new_q}: {e}")
                dialog_apply(page, run, dlg, want)
                changed.append(f"{r['comp']} -> {got}{qty_note}")
                run.ok(f"swap line {r['line']}", f"{r['comp']} -> {got}{qty_note}")
                E.nap(0.5)

        # ---- mixing inputs: quantities, then extra inputs
        mix = [s for s in scan(page) if MIX_RE.search(s["header"])]
        if not mix:
            run.warnings.append("no MIXING step found: no quantities asked")
        for s in mix[:1]:
            for r in [x for x in s["rows"] if x["role"].lower().startswith("input")]:
                q = ask_qty(run, f"{s['header']}: quantity of {r['comp']} ({r['unit']})?  Now: {r['qty']}\n"
                            f"(0 = remove it from the BOM)", r["qty"])
                if q is None or to_number(q) == to_number(r["qty"]):
                    continue
                row = row_locator(page, s["table"], r["line"])
                if to_number(q) == 0:                  # 0 = take this input out of the BOM
                    delete_button(row).click()
                    confirm_delete(page)
                    if not E.until(lambda: not any(str(x["line"]) == str(r["line"]) for sec in scan(page)
                                                   if sec["sec"] == s["sec"] for x in sec["rows"]), 8):
                        run.manual(page, "delete_line", f"Line {r['line']} ({r['comp']}) is still there after Delete. "
                                   f"Delete it yourself, then continue.")
                    changed.append(f"removed {r['comp']}")
                    run.ok(f"removed line {r['line']}", r["comp"])
                    E.nap(0.5)
                    continue
                edit_button(row).click()
                dlg = E.dialog(page)
                dlg.wait_for(state="visible", timeout=10000)
                dlg.get_by_label("Quantity", exact=True).first.fill(q)
                dialog_apply(page, run, dlg, f"quantity of {r['comp']}")
                run.ok(f"qty line {r['line']}", f"{r['comp']}: {r['qty']} -> {q}")
                E.nap(0.5)
            while True:
                a = run.io.ask("choice", f"Add another input to {s['header']}?", [("no", "No, that's all"), ("yes", "Yes, add an input")])
                if a != "yes":
                    break
                what = run.io.ask("text", "Which item? Type its name or code.", [], allow_text=True, placeholder="e.g. Sugar or RM079")
                sec = page.locator(f'[data-pb-sec="{s["sec"]}"]')
                scan(page)          # re-tag sections
                sec.get_by_role("button", name=re.compile(r"add component", re.I)).first.click()
                dlg = E.dialog(page)
                dlg.wait_for(state="visible", timeout=10000)
                got = choose_item(page, run, dlg.get_by_label("Component", exact=True).first, what, what, f"New input for {s['header']}")
                if got is None:
                    dlg.get_by_role("button", name=re.compile(r"^\s*cancel\s*$", re.I)).first.click()
                    continue
                q = ask_qty(run, f"Quantity of {got}?", "")
                if q:
                    dlg.get_by_label("Quantity", exact=True).first.fill(q)
                dialog_apply(page, run, dlg, f"new input {got}")
                run.ok("added input", f"{got} qty {q}")
                E.nap(0.5)

        # ---- save
        summary = (f"Code {new_code}\nName {new_name}\nItem {want_item}\nActive: yes\n"
                   + ("Swapped:\n  " + "\n  ".join(changed) if changed else "No components swapped"))
        if not run.confirm(f"Save the new BOM?\n{summary}"):
            run.stopped = "you did not save (the copy is still open, unsaved)"
            raise E.Quit()
        E.click_btn(page, "Save")
        E.nap(1.5)
        msg = E.toast(page)
        if msg:
            run.log(f"message after Save: {msg}")
        if re.search(r"error|fail|invalid|required|exists|duplicate|cannot", msg or "", re.I):
            run.manual(page, "bom_save", f"Saving did not work (Pivot says: '{msg}'). Fix it and save it yourself, then continue.")
        run.ok("saved", f"BOM {new_code}")

        # ---- update cost: Pivot pops "Update costs?" after Save -> Update cost there; then the button next to
        # Save once more (it does not always work the first time), confirming its popup again
        UPD = re.compile(r"^\s*update\s*costs?\s*$", re.I)
        if cost_popup(page, run, UPD, wait=8):
            run.ok("update cost", "(popup after Save)")
        top = lambda: _visible_first(page.locator("button").filter(has_text=re.compile(r"update\s*cost", re.I)))
        if E.until(lambda: not E.dialog(page).is_visible() and top(), 20):
            top().click()
            if cost_popup(page, run, UPD, wait=5):
                run.ok("update cost", "(again, button next to Save)")
            else:
                E.nap(1.5)
                run.ok("update cost", "(again, button next to Save, no popup)")
        else:
            run.manual(page, "update_cost", "I could not find the 'Update cost' button next to Save. Click it yourself "
                       "(and Update cost in its popup), then continue.")
        run.results.append({"code": new_code, "name": new_name, "swapped": changed})
        run.stopped = f"finished: BOM {new_code} saved"
    except E.Quit as e:
        if isinstance(e, E.Stopped) and not run.stopped:
            run.stopped = "stopped by you (Stop button)"
    except Exception as e:
        try:
            run.debug(page, "bom_error")
        except Exception:
            pass
        run.stopped = f"unexpected error: {type(e).__name__}: {e}"
    run.log(f"Stopped because: {run.stopped}")
    return run
