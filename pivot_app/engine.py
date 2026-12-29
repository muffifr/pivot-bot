#!/usr/bin/env python3
"""
Pivot work order entry bot (Playwright)                       version 1.0

Enters a production work order into Pivot ERP from data you type (a plain text file or
interactive prompts) - no photo needed. If you do have a photo of the sheet,
get the numbers out of it first (see README.md), then use them here.

  scripts/cli.bat --interactive              # answer questions in the terminal
  scripts/cli.bat --data work_order.txt       # data from a plain text file
  scripts/cli.bat --data work_order.txt --dry-run   # check the data/plan, no browser
  scripts/cli.bat --data work_order.txt --resume    # work order already released: continue operations
  scripts/cli.bat --probe                    # dump what is on screen (for troubleshooting)

Whenever a step does not work as expected the bot saves a debug bundle (screenshot,
html, list of controls) in runs/<timestamp>/ and asks you to do that step by hand,
then press Enter. It never guesses silently.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import sys
import threading
import time
from decimal import Decimal, InvalidOperation

from . import procconfig as PC
from pathlib import Path

VERSION = "pivot-entry v1.6"
DEFAULT_URL = "https://mcfoods.pivot-erp.com"
DEFAULT_WO_URL = DEFAULT_URL + "/production/workorder"
LOCATION = "MC Foods Factory"

# The process list and the rules are configurable (Processes / Rules tabs): see apply_config() below.
slug = PC.slug


def new_address(url: str) -> str:
    """Pivot's old address (pivot-erp.com is only its public website since Dec 2026) -> the new one. Others stay."""
    return re.sub(r"^https?://(www\.)?pivot-erp\.com(?=/|$)", DEFAULT_URL, url or "", flags=re.I)


PROCESSES: list = []          # [{key, name, optional, machine}] in sequence
KEYS: list = []
OPTIONAL_KEYS: list = []
UOM_HINT = {"decanting": "KGs", "mixing": "KGs", "filling": "PCs", "dehydration": "PCs"}
MACHINE_PREF: dict = {}       # key -> [machine type keyword]
OP_BY_NAME: dict = {}
RULES_CFG: dict = {}          # rule id -> {enabled, params}


def rule_on(rid: str) -> bool:
    c = RULES_CFG.get(rid)
    return True if c is None else bool(c["enabled"])


OCCUPIED_RE = re.compile(r"occupied|busy|in use|unavailable|running|reserved", re.I)
AFFIRM_RE = re.compile(r"^(confirm|yes|ok|okay|proceed|continue|save|submit|approve|release|start|apply|done|select)\b", re.I)


class DataError(Exception):
    pass


class Quit(Exception):
    pass


class Stopped(Quit):
    """The user pressed Stop."""


STOP = threading.Event()      # set by the UI/worker to stop the run at the next safe point
LIVE = {"auto": None}         # the app's Ask/Auto switch during a run (None = use the mode the run started with)


def check_stop():
    if STOP.is_set():
        raise Stopped()


def nap(seconds: float):
    """sleep that notices the Stop button"""
    end = time.time() + seconds
    while True:
        check_stop()
        left = end - time.time()
        if left <= 0:
            return
        time.sleep(min(0.2, left))


# --------------------------------------------------------------------------- data


def D(v, what):
    """Plain positive number -> Decimal. Anything ambiguous is rejected, never guessed."""
    if isinstance(v, bool):
        raise DataError(f"{what}: '{v}' is not a number")
    if isinstance(v, (int, float)):
        d = Decimal(str(v))
    else:
        t = str(v).strip().replace(",", "")
        if not re.fullmatch(r"\d+(\.\d+)?", t):
            raise DataError(f"{what}: '{v}' is not ONE plain number (a '+30' or note next to it? decide which "
                            f"number to use and type just that)")
        d = Decimal(t)
    if d <= 0:
        raise DataError(f"{what}: must be greater than 0")
    return d


def fmt(d: Decimal) -> str:
    s = format(d, "f")
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    return s


def parse_date(s) -> dt.date:
    s = str(s).strip()
    for f in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%d-%b-%Y", "%d %b %Y", "%d/%m/%y", "%d.%m.%Y"):
        try:
            return dt.datetime.strptime(s, f).date()
        except ValueError:
            pass
    raise DataError(f"date '{s}' not understood. Use YYYY-MM-DD, DD/MM/YYYY (day first) or 18-Nov-2026")


def bom_drums_from_name(name: str) -> int:
    """A BOM whose name contains '1 drum' is made for 1 drum; any other BOM is made for 2 drums."""
    return 1 if re.search(r"(?<!\d)1\s*drum", name or "", re.I) else 2


def drums_entered(sheet: dict):
    """Number of drums = number of weights of the MAIN (first listed) item. None when no weights were given."""
    hw = (sheet or {}).get("homogenizer_weights")
    if isinstance(hw, dict) and hw:
        return len(next(iter(hw.values())))
    if isinstance(hw, list) and hw:
        return len(hw)
    return None


def qty_note(qty, drums, bom):
    if qty:
        return "typed by you (the drum rule is not used)"
    if not rule_on("drum_quantity"):
        return "BOM default (the drum quantity rule is switched off)"
    if not drums:
        return "BOM default (no weights entered, so the drum count is unknown)"
    if bom:
        bd = bom_drums_from_name(bom)
        if bd == drums:
            return f"BOM default ({drums} drum{'s' if drums > 1 else ''} entered = the BOM is for {bd})"
        return f"BOM quantity / {bd} x {drums}  ({drums} drums entered, the BOM is for {bd})"
    return (f"{drums} drum{'s' if drums > 1 else ''} entered: scaled once the BOM is known "
            f"(name with '1 drum' = 1 drum, otherwise 2)")


def build_plan(d: dict) -> dict:
    """Apply the sheet rules. Returns {'header':..., 'ops':[...], 'notes':[...], 'warnings':[...]}"""
    notes, warnings = [], []
    resume = bool(d.get("_resume"))                  # resume: the work order is already in Pivot
    item = str(d.get("production_item", "")).strip()
    bom = str(d.get("bom") or "").strip()
    if not item and not resume:
        raise DataError("Production item is required (the BOM line may stay blank)")
    date = parse_date(d.get("date", "")) if (d.get("date") or not resume) else None
    qty = d.get("quantity")
    qty = D(qty, "quantity") if qty not in (None, "", "keep") else None

    sheet = d.get("sheet") or {}
    manual, by_item = {}, {}
    for k, v in (d.get("outputs") or {}).items():
        if v in (None, "", {}):
            continue
        if k not in KEYS:
            raise DataError(f"{k}: unknown operation. Valid: {', '.join(KEYS)}")
        label = f"{k.replace('_', ' ').title()} line"
        if isinstance(v, dict):      # several output items: Decanting: Strawberry Pulp=400, Apple Pulp=90
            by_item[k] = {norm(n).lower(): D(x, f"{label}, {n}") for n, x in v.items()}
            manual[k] = sum(by_item[k].values())
        else:
            manual[k] = D(v, label)
    run_opt = list(d.get("run_optional") or [])
    for k in run_opt:
        if k not in OPTIONAL_KEYS:
            raise DataError(f"Run optional: '{k}' is not an optional operation ({', '.join(OPTIONAL_KEYS)})")

    values, source, missing = {}, {}, {}
    diff_raw = str(sheet.get("difference", "")).strip()
    diff_no = diff_raw.lower() in ("no", "nil", "none")
    state = {}

    def hits(rid, proc):
        c = RULES_CFG.get(rid)
        return bool(c and c["enabled"] and slug(c["params"].get("process", "")) == proc["key"])

    def cutting_word(proc):
        c = RULES_CFG.get("cutting_bom")
        if c and c["enabled"] and slug(c["params"].get("process", "")) == proc["key"]:
            return (c["params"].get("keyword") or "").strip().lower()
        return ""

    def from_sheet(key, name, skey, label):
        if sheet.get(skey) not in (None, ""):
            values[key], source[key] = D(sheet[skey], label), f"sheet: {label}"
        else:
            missing[key] = f"no {label} line and no {name} line"

    def compute(proc):
        key, name = proc["key"], proc["name"]
        if key in state:
            return
        state[key] = "busy"
        if key in manual:
            values[key], source[key] = manual[key], "typed by you"
            return
        if hits("decanting_weights", proc):
            kw = cutting_word(proc)
            if kw and bom and kw in bom.lower():
                missing[key] = f"BOM name contains '{kw}': type the {name} line yourself"
                return
            per = D(RULES_CFG["decanting_weights"]["params"].get("per_drum_cap") or "200", "per-drum cap")
            hw = sheet.get("homogenizer_weights")
            if isinstance(hw, dict):
                parts, vals = [], {}
                for nm, wl in hw.items():
                    ws = [D(x, f"Homogenizer weights, {nm}") for x in wl]
                    n, total = len(ws), sum(ws)
                    cap = per * n
                    vals[norm(nm).lower()] = min(total, cap)
                    parts.append(f"{nm}: {' + '.join(fmt(w) for w in ws)} = {fmt(total)}"
                                 + (f", ABOVE {n} x {fmt(per)} = {fmt(cap)} so capped to {fmt(cap)}" if total > cap
                                    else f" (limit {n} x {fmt(per)} = {fmt(cap)})"))
                by_item[key] = vals
                values[key] = sum(vals.values())
                source[key] = "sum of weights per item: " + "; ".join(parts)
            elif hw:
                ws = [D(x, "Homogenizer weights") for x in hw]
                n, total = len(ws), sum(ws)
                cap = per * n
                source[key] = (f"sum {' + '.join(fmt(w) for w in ws)} = {fmt(total)}; "
                               + (f"ABOVE {n} x {fmt(per)} = {fmt(cap)}, so capped to {fmt(cap)}" if total > cap
                                  else f"not above {n} x {fmt(per)} = {fmt(cap)}, used as is"))
                values[key] = min(total, cap)
            else:
                missing[key] = f"no Homogenizer weights and no {name} line"
            return
        if hits("mixing_pury", proc):
            return from_sheet(key, name, "total_pury", "Total Pury")
        if hits("filling_trays", proc):
            return from_sheet(key, name, "total_trays", "Total Trays")
        if hits("dehydration_same", proc):
            src_name = RULES_CFG["dehydration_same"]["params"].get("source", "")
            src = next((p for p in PROCESSES if p["key"] == slug(src_name)), None)
            if src is None:
                missing[key] = f"the source process '{src_name}' of this rule is not in your process list"
            elif sheet.get("difference") in (None, ""):
                missing[key] = f"no Difference line and no {name} line"
            elif not diff_no:
                missing[key] = f"sheet Difference is '{diff_raw}', not 'No': type the {name} line yourself"
            else:
                compute(src)
                if src["key"] in values:
                    values[key], source[key] = values[src["key"]], f"same as {src['name']} (sheet Difference is 'No')"
                else:
                    missing[key] = f"{src['name']} value missing"
            return
        missing[key] = f"type the {name} line yourself"

    ops = []
    optional_rule = rule_on("optional_skipped")
    for i, proc in enumerate(PROCESSES):
        compute(proc)
        key, name, optional = proc["key"], proc["name"], proc["optional"]
        code = f"OP-{i:02d}"
        why = None
        if hits("skip_no_difference", proc) and diff_no:
            notes.append(f"Difference is 'No': {name} is skipped.")
            if key in run_opt:
                warnings.append(f"{name} is in the Run optional line although Difference is 'No' (you asked for it, so it will run)")
            else:
                why = "skipped: sheet Difference is 'No'"
        elif hits("skip_no_difference", proc) and diff_raw and optional and key not in run_opt:
            warnings.append(f"Difference is '{diff_raw}' (not 'No'): {name} will be SKIPPED unless you add it to the Run "
                            f"optional line (with an output line)")
        if why is None and optional and optional_rule and key not in run_opt:
            why = "optional: skipped by default"
        if why:
            ops.append(dict(key=key, code=code, name=name, optional=optional, action="skip", value=None, source=why))
        elif key in values:
            ops.append(dict(key=key, code=code, name=name, optional=optional, action="run", value=values[key],
                            source=source[key], by_item=by_item.get(key)))
        else:
            ops.append(dict(key=key, code=code, name=name, optional=optional, action="nodata", value=None,
                            source=missing.get(key, "no data")))
    machines = d.get("machines") or {}
    for o in ops:
        o["machine"] = machines.get(o["key"])
        # BOM left blank: the "cutting in the BOM name" rule is checked once the real BOM is known
        proc = next(p for p in PROCESSES if p["key"] == o["key"])
        o["bom_rule_pending"] = bool(not bom and o["action"] == "run" and o["source"].startswith("sum")
                                      and cutting_word(proc))
    drums = drums_entered(sheet)
    return dict(item=item, bom=bom, date=date, qty=qty, ops=ops, notes=notes, warnings=warnings, drums=drums,
                qty_note=qty_note(qty, drums, bom), batch=str(d.get("batch") or "").strip())


def show_plan(plan: dict):
    print("\n================ PLAN ================")
    print(f"Production item : {plan['item'] or '(the work order open in Pivot)'}")
    print(f"BOM             : {plan['bom'] or 'not given: you pick from a numbered list if Pivot has several (auto mode asks too)'}")
    if plan["date"]:
        print(f"Document date   : {plan['date'].strftime('%d %b %Y')}   (typed into the form as {plan['date'].isoformat()})")
    print(f"Planned qty     : {fmt(plan['qty']) if plan['qty'] else plan['qty_note']}")
    print(f"Locations       : {LOCATION} (receipt and floor)")
    print("Operations:")
    for o in plan["ops"]:
        if o["action"] == "run":
            uom = UOM_HINT.get(o["key"], "")
            if o.get("bom_rule_pending"):
                print(f"  (Decanting rule 'not used if the BOM name contains cutting' is checked once the BOM is known)")
            mach = o.get("machine") or "automatic (free machine)"
            outtxt = (", ".join(f"{n.title()}={fmt(v)}" for n, v in o["by_item"].items()) if o.get("by_item")
                      else f"{fmt(o['value'])} {uom}")
            print(f"  {o['code']} {o['name']:<15} RUN   output {outtxt}   [{o['source']}]")
            print(f"  {'':<21}machine: {mach}")
        elif o["action"] == "skip":
            print(f"  {o['code']} {o['name']:<15} SKIP  [{o['source']}]")
        else:
            print(f"  {o['code']} {o['name']:<15} STOP  no data: {o['source']}")
    print("(The bot works down the list and stops at the first STOP line.)")
    for n in plan["notes"]:
        print("Note   :", n)
    for w in plan["warnings"]:
        print("WARNING:", w)
    print("======================================\n")



# ------------------------------------------------------------- plain text data file

def _k(s: str) -> str:
    return re.sub(r"[\s_\-()]+", " ", s.lower()).strip()


OP_BY_NAME = {}


def apply_config(cfg=None):
    """Set the process list (names, sequence) and the rules. Raises PC.ConfigError when something is invalid."""
    c = PC.merged(cfg)
    PROCESSES[:] = c["processes"]
    KEYS[:] = [p["key"] for p in PROCESSES]
    OPTIONAL_KEYS[:] = [p["key"] for p in PROCESSES if p["optional"]]
    MACHINE_PREF.clear()
    MACHINE_PREF.update({p["key"]: ([p["machine"]] if p["machine"] else []) for p in PROCESSES})
    OP_BY_NAME.clear()
    OP_BY_NAME.update({_k(p["name"]): p["key"] for p in PROCESSES})
    RULES_CFG.clear()
    RULES_CFG.update(c["rules"])


def sheet_driven_keys():
    """Processes whose output normally comes from the sheet (so they need no typed line)."""
    return {slug(RULES_CFG[r]["params"].get("process", "")) for r in ("mixing_pury", "filling_trays") if RULES_CFG[r]["enabled"]}


apply_config({})
FIELD_ALIASES = {
    "production_item": {"production item", "item"},
    "bom": {"bom"},
    "date": {"date", "document date"},
    "quantity": {"quantity", "qty", "planned qty", "planned quantity"},
    "batch": {"batch", "batch no", "batch number", "batch #"},
    "homogenizer_weights": {"homogenizer weights", "homogenizer", "weights", "decanting weights"},
    "total_pury": {"total pury", "total pulp", "total puree"},
    "total_trays": {"total trays"},
    "difference": {"difference"},
    "run_optional": {"run optional", "optional", "run optional steps"},
}
ALIAS_TO_FIELD = {a: f for f, al in FIELD_ALIASES.items() for a in al}


def parse_output_value(val: str, lineno: int = 0):
    """'500' stays '500'.  'Strawberry Pulp=400, Apple Pulp=90' becomes {'Strawberry Pulp': '400', ...}."""
    val = (val or "").strip()
    if "=" not in val:
        return val
    where = f"line {lineno}: " if lineno else ""
    pairs = {}
    for part in re.split(r"[;,]", val):
        if not part.strip():
            continue
        nm, eq, x = part.partition("=")
        if not eq or not nm.strip() or not x.strip():
            raise DataError(f"{where}'{part.strip()}' should look like  Item name=number")
        pairs[nm.strip()] = x.strip()
    return pairs


def parse_weights(val: str, lineno: int = 0):
    """'202.4, 198.8, 201.5'  ->  [..]   (one output)
       'Plum_Pulp=179.98, 180.23 Apple_Pulp=90'  ->  {'Plum Pulp': [..], 'Apple Pulp': [..]}  (one group per output item)"""
    where = f"line {lineno}: " if lineno else ""
    groups, plain, pending, cur = {}, [], [], None
    for t in [t for t in re.split(r"[,;\s]+", val or "") if t]:
        if "=" in t:
            nm, _, first = t.partition("=")
            name = " ".join(pending + [nm]).replace("_", " ").strip()
            pending = []
            if not name:
                raise DataError(f"{where}a weight group needs an item name before the '=' (e.g. Plum_Pulp=179.98)")
            if name.lower() in [g.lower() for g in groups]:
                raise DataError(f"{where}'{name}' is written twice in the weights")
            groups[name] = [first] if first else []
            cur = name
        elif re.fullmatch(r"\d+(\.\d+)?", t):
            (groups[cur] if cur else plain).append(t)
        else:
            pending.append(t)
    if pending:
        raise DataError(f"{where}'{' '.join(pending)}' in the weights is neither a number nor an  Item=number  group")
    if groups and plain:
        raise DataError(f"{where}there are weights before the first item name. When you split by item, write every "
                        f"weight after its item, e.g.  Plum_Pulp=179.98, 180.23 Apple_Pulp=90")
    for g, ws in groups.items():
        if not ws:
            raise DataError(f"{where}'{g}' has no weights")
    return groups if groups else plain


def parse_text(path) -> dict:
    """Read the plain text data file ("Label: value" lines) into the same dict build_plan() uses."""
    return parse_text_content(Path(path).read_text(encoding="utf-8-sig"))


def parse_text_content(text: str) -> dict:
    d = {"sheet": {}, "outputs": {}, "machines": {}}
    seen = set()
    for n, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if ":" not in line:
            raise DataError(f"line {n}: '{line}' has no colon. Write it as  Label: value")
        label, value = line.split(":", 1)
        lab, val = _k(label), value.strip()
        if lab in seen:
            raise DataError(f"line {n}: '{label.strip()}' is written twice")
        seen.add(lab)
        if lab in ALIAS_TO_FIELD:
            f = ALIAS_TO_FIELD[lab]
            if f in ("production_item", "bom", "date", "quantity", "batch"):
                d[f] = val or None
            elif f == "homogenizer_weights":
                d["sheet"][f] = parse_weights(val, n)
            elif f in ("total_pury", "total_trays", "difference"):
                d["sheet"][f] = val or None
            elif f == "run_optional":
                ks = []
                for part in [p.strip() for p in val.split(",") if p.strip()]:
                    k = OP_BY_NAME.get(_k(part))
                    if k not in OPTIONAL_KEYS:
                        raise DataError(f"line {n}: '{part}' is not an optional step "
                                        f"({', '.join(k2.replace('_', ' ') for k2 in OPTIONAL_KEYS)})")
                    ks.append(k)
                d["run_optional"] = ks
        elif lab.startswith("machine"):
            opname = _k(re.sub(r"^machine\s*(for)?", "", lab))
            if opname not in OP_BY_NAME:
                raise DataError(f"line {n}: '{label.strip()}': which operation? e.g.  Machine mixing: MC-02")
            if val:
                d["machines"][OP_BY_NAME[opname]] = val
        else:
            opname = lab[:-7].strip() if lab.endswith(" output") else lab
            if opname in OP_BY_NAME:
                if val:
                    d["outputs"][OP_BY_NAME[opname]] = parse_output_value(val, n)

            else:
                known = ["Production item", "BOM", "Date", "Quantity", "Homogenizer weights", "Total pury",
                         "Total trays", "Difference", "Run optional"] + [k.replace("_", " ").title() for k in KEYS]
                raise DataError(f"line {n}: unknown label '{label.strip()}'. Known labels: {', '.join(known)}")
    return d


def data_to_text(d: dict) -> str:
    sh, out = d.get("sheet") or {}, d.get("outputs") or {}
    g = lambda v: "" if v in (None, []) else str(v)
    lines = ["# Pivot work order data. Lines starting with # are ignored.", "",
             f"Production item: {g(d.get('production_item'))}", f"BOM: {g(d.get('bom'))}",
             f"Date: {g(d.get('date'))}", f"Quantity: {g(d.get('quantity'))}", f"Batch: {g(d.get('batch'))}", "",
             "Homogenizer weights: " + (
                 " ".join(f"{k.replace(' ', '_')}=" + ", ".join(str(x) for x in v)
                          for k, v in sh["homogenizer_weights"].items())
                 if isinstance(sh.get("homogenizer_weights"), dict)
                 else ", ".join(str(x) for x in sh.get("homogenizer_weights") or [])),
             f"Total pury: {g(sh.get('total_pury'))}", f"Total trays: {g(sh.get('total_trays'))}",
             f"Difference: {g(sh.get('difference'))}", ""]
    for k in KEYS:
        if k in sheet_driven_keys():
            continue
        ov = out.get(k)
        ov = ", ".join(f"{a}={b}" for a, b in ov.items()) if isinstance(ov, dict) else g(ov)
        lines.append(f"{k.replace('_', ' ').title()}: {ov}")
    lines += ["", f"Run optional: {', '.join(x.replace('_', ' ') for x in d.get('run_optional') or [])}"]
    for k, v in (d.get("machines") or {}).items():
        lines.append(f"Machine {k.replace('_', ' ')}: {v}")
    return "\n".join(lines) + "\n"



# ----------------------------------------------------------------------- browser

INVENTORY_JS = """() => {
 const vis = e => { const r=e.getBoundingClientRect(); const s=getComputedStyle(e);
   return r.width>0 && r.height>0 && s.visibility!=='hidden' && s.display!=='none'; };
 const out=[];
 document.querySelectorAll('button,[role=button],input,textarea,select,[role=combobox],[role=option],[role=dialog],th,.v-chip,.v-snackbar').forEach(e=>{
   if(!vis(e)) return;
   const label=(e.labels&&e.labels[0]?e.labels[0].innerText:'')||e.getAttribute('aria-label')||e.placeholder||'';
   out.push([e.tagName.toLowerCase(), e.getAttribute('role')||e.type||'', (e.innerText||'').trim().replace(/\\s+/g,' ').slice(0,70),
             label.trim().slice(0,40), e.type==='password'?'(hidden)':(e.value!==undefined&&e.tagName!=='BUTTON')?String(e.value).slice(0,40):'', e.disabled?'DISABLED':'']);
 });
 return out; }"""

TABLES_JS = """(card) => [...card.querySelectorAll('table')].map(t => ({
  headers:[...t.querySelectorAll('thead th')].map(h=>h.innerText.trim()),
  rows:[...t.querySelectorAll('tbody tr')].map(r=>[...r.querySelectorAll('td')].map(c=>{
      const i=c.querySelector('input'); return i ? ('INPUT:'+i.value) : c.innerText.trim(); }))
}))"""

norm = lambda s: re.sub(r"\s+", " ", (s or "")).strip()


def options(page):
    """Only the VISIBLE options inside an open dropdown list (the sidebar menu items also carry role=option,
    and closed lists can linger in the page)."""
    return page.locator("[role=listbox] [role=option]:visible")


def until(fn, timeout=15.0, every=0.4):
    end = time.time() + timeout
    while time.time() < end:
        check_stop()
        try:
            r = fn()
            if r:
                return r
        except Exception:
            pass
        nap(every)
    return None


class ConsoleIO:
    """Asks the human on the terminal. The web app uses its own IO (see worker.py)."""

    def alert(self, kind, text=""):
        print("\a", end="", flush=True)          # terminal bell

    def ask(self, kind, text, choices=None, allow_text=False, placeholder="", default=None):
        print("\n>>> " + text)
        for v, label in (choices or []):
            print(f"      [{v}]  {label}")
        vals = [v for v, _ in (choices or [])]
        while True:
            a = input("> ").strip()
            low = a.lower()
            if not choices:
                return a
            if a in vals:
                return a
            m = {"y": "yes", "n": "no"}.get(low, low)
            if m in vals:
                return m
            if a == "" and kind == "manual":
                return vals[0]
            if allow_text and a:
                return a
            print("Please type one of:", ", ".join(vals))


class Run:
    def __init__(self, args, auto=False, io=None):
        self.io = io or ConsoleIO()
        self._auto = bool(auto)
        self._yes = bool(getattr(args, "yes", False))
        self.warnings = []
        self.dir = Path("runs") / dt.datetime.now().strftime("%Y%m%d_%H%M%S")
        self.dir.mkdir(parents=True, exist_ok=True)
        self.logf = open(self.dir / "run.log", "a", encoding="utf-8")
        self.args = args
        self.docno = "not yet assigned"
        self.results = []   # per operation
        self.stopped = ""
        self.last_ok = ""
        self.n_debug = 0

    @property
    def auto(self):
        """Unattended: never wait for a human. Can be switched while the run goes on (app / phone)."""
        return self._auto if LIVE["auto"] is None else bool(LIVE["auto"])

    @property
    def yes(self):
        """Skip the "are you sure" questions (auto mode, or --yes on the command line)."""
        return self.auto or self._yes

    def log(self, msg):
        line = f"[{dt.datetime.now().strftime('%H:%M:%S')}] {msg}"
        print(line)
        self.logf.write(line + "\n")
        self.logf.flush()

    def ok(self, step, msg=""):
        self.last_ok = step
        self.log(f"OK   {step} {msg}".rstrip())

    def debug(self, page, tag):
        self.n_debug += 1
        base = self.dir / f"debug{self.n_debug:02d}_{re.sub(r'[^A-Za-z0-9]+', '_', tag)[:40]}"
        try:
            page.screenshot(path=str(base) + ".png", full_page=True)
        except Exception:
            pass
        try:
            (Path(str(base) + ".html")).write_text(page.content(), encoding="utf-8")
        except Exception:
            pass
        try:
            inv = page.evaluate(INVENTORY_JS)
            lines = ["tag | role/type | text | label | value | state"] + [" | ".join(map(str, r)) for r in inv]
            Path(str(base) + "_controls.txt").write_text("\n".join(lines), encoding="utf-8")
        except Exception:
            pass
        self.log(f"debug bundle saved: {base}*")

    def alert(self, kind, text=""):
        """Make a sound in the app (e.g. on every materials check). Never fails the run."""
        try:
            fn = getattr(self.io, "alert", None)
            if fn:
                fn(kind, text)
        except Exception:
            pass

    def confirm(self, question) -> bool:
        if self.yes:
            self.log(f"(auto-confirmed) {question}")
            return True
        return self.io.ask("confirm", question, [("yes", "Yes, continue"), ("no", "No, stop")]) == "yes"

    def manual(self, page, tag, message):
        """Ask the human to do the step, then continue. In auto mode: stop cleanly instead (nobody is there)."""
        self.debug(page, tag)
        print("\n>>> MANUAL STEP NEEDED <<<")
        print(message)
        if self.auto:
            self.stopped = f"needs you (auto mode stops here): {message}"
            raise Quit()
        ans = self.io.ask("manual", message, [("done", "Done, continue"), ("q", "Stop here")])
        if ans == "q":
            self.stopped = f"you stopped at: {tag}"
            raise Quit()
        self.log(f"manual step done by user: {tag}")


# ---- generic page helpers


def field_container(page, label):
    return page.get_by_label(label, exact=True).first.locator("xpath=ancestor::div[contains(@class,'v-input')][1]")


def read_field(page, label) -> str:
    try:
        c = field_container(page, label)
        txt = norm(c.inner_text())
        try:
            v = page.get_by_label(label, exact=True).first.input_value()
        except Exception:
            v = ""
        return norm(f"{txt} {v}")
    except Exception:
        return ""


def type_full(field, text, delay=15):
    """Type `text` into a search/filter box and make sure ALL of it is there. Pivot redraws while you type (it searches
    after each key), which can drop the end of the text; then set the whole value at once and check again."""
    from playwright.sync_api import TimeoutError as PWTimeout
    field.fill("")
    try:
        field.press_sequentially(text, delay=delay)
    except PWTimeout:           # a slow page redraw can time out the typing: the fill below sets the whole value
        pass
    for _ in range(3):
        nap(0.3)
        try:
            if norm(field.input_value()) == norm(text):
                return True
        except Exception:
            return False
        field.fill(text)
    try:
        return norm(field.input_value()) == norm(text)
    except Exception:
        return False


def pick(page, run, label, target, search=None):
    """Open a dropdown, filter by typing, click the one exact (or single) match."""
    field = page.get_by_label(label, exact=True).first
    field.click()
    try:
        type_full(field, search or target)
    except Exception:
        pass   # read-only select: just use the opened list
    until(lambda: options(page).count() > 0, 6)
    nap(0.4)
    opts = options(page)
    texts = [norm(opts.nth(i).inner_text()) for i in range(opts.count())]
    low = target.lower()
    exact = [i for i, t in enumerate(texts) if t.lower() == low]
    contains = [i for i, t in enumerate(texts) if low in t.lower()]
    idx = exact[0] if len(exact) == 1 else (contains[0] if not exact and len(contains) == 1 else None)
    if idx is None:
        run.manual(page, f"pick_{label}", f"Could not choose a single '{target}' for '{label}'. "
                   f"Options seen: {texts[:12]}. Select it yourself.")
        return
    opts.nth(idx).click()
    nap(0.5)


def click_btn(page, name, timeout=15.0):
    pat = re.compile(rf"^\s*{name}\s*$", re.I)
    b = page.get_by_role("button", name=pat).first
    b.wait_for(state="visible", timeout=int(timeout * 1000))
    until(lambda: b.is_enabled(), timeout)
    b.click()


def dialog(page):
    return page.locator("[role=dialog]:visible, .v-dialog.v-overlay--active .v-overlay__content:visible").last


def confirm_dialog(page, run, tag, wait=5.0, close_wait=8.0) -> bool:
    dlg = dialog(page)
    try:
        dlg.wait_for(state="visible", timeout=int(wait * 1000))
    except Exception:
        return False
    btns = dlg.get_by_role("button")
    names = [norm(btns.nth(i).inner_text()) for i in range(btns.count())]
    hits = [i for i, n in enumerate(names) if AFFIRM_RE.search(n)]
    if len(hits) != 1:
        run.manual(page, f"dialog_{tag}", f"A dialog appeared but I can't tell which button confirms. Buttons: {names}. "
                   f"Confirm it yourself.")
        return True
    btns.nth(hits[0]).click()
    until(lambda: dialog(page).count() == 0 or not dialog(page).is_visible(), close_wait)
    nap(0.4)
    return True


def toast(page) -> str:
    try:
        t = page.locator(".v-snackbar:visible")
        return norm(t.last.inner_text()) if t.count() else ""
    except Exception:
        return ""


def page_error(page) -> str:
    """Pivot's red error banner ('Production item is required.'). It stays up until closed, so it can be an old one."""
    try:
        a = page.locator(".v-alert.text-error:visible")
        return norm(a.last.inner_text()) if a.count() else ""
    except Exception:
        return ""


# ---- header and document statuses


def bom_text(page) -> str:
    # the field's label 'BOM' (not the 'BOM' that starts a code like 'BOM-002-MC-100 ...')
    return re.sub(r"^\s*BOM(?![-\w])\s*|\s*(?<![-\w])BOM\s*$", "", read_field(page, "BOM"), flags=re.I).strip()


def choose_default_bom(page, run):
    """BOM line left blank. Look at what Pivot offers:
       one BOM            -> use it
       several BOMs       -> ask mode: you choose from a numbered list (Pivot's default is marked);
                             auto mode: keep Pivot's default if it set one, otherwise stop and list them."""
    current = bom_text(page) if until(lambda: bom_text(page), 3) else ""
    field = page.get_by_label("BOM", exact=True).first
    field.click()
    until(lambda: options(page).count() > 0, 6)
    nap(0.4)
    opts = options(page)
    names = [norm(opts.nth(i).inner_text()) for i in range(opts.count())]

    def close_list():
        try:
            page.keyboard.press("Escape")
        except Exception:
            pass
        nap(0.3)

    same = lambda a, b: norm(a).lower() == norm(b).lower()
    if not names:
        close_list()
        if current:
            run.log(f"BOM left as Pivot's default: {current}")
            return
        run.manual(page, "bom_none", "Pivot offers no BOM for this item. Check the item, then continue.")
        return
    if len(names) == 1:
        if not current:
            opts.nth(0).click()
        else:
            close_list()
        run.log(f"only one BOM exists, using: {names[0]}")
        nap(0.5)
        return
    mark = lambda t: t + ("   (Pivot default)" if current and same(t, current) else "")
    listing = "\n".join(f"  {n}) {mark(t)}" for n, t in enumerate(names, 1))
    # several BOMs: always ask, in auto mode too (the BOM decides quantities and rules)
    if isinstance(run.io, ConsoleIO) and run.auto and not sys.stdin.isatty():
        run.manual(page, "bom_choice", f"The BOM line is empty and Pivot has {len(names)} BOMs:\n{listing}\n"
                   f"Put the BOM you want on the BOM line of your data file.")
    run.log(f"BOM line is blank and Pivot has {len(names)} BOMs: asking you")
    a = run.io.ask("choice", f"Which BOM? Pivot has {len(names)} options for this item.",
                   [(str(n), mark(t)) for n, t in enumerate(names, 1)] + [("q", "Stop here")])
    if a == "q":
        close_list()
        run.stopped = "you stopped at the BOM choice"
        raise Quit()
    idx = int(a) - 1
    opts.nth(idx).click()
    run.log(f"BOM chosen from the list: {names[idx]}")
    nap(0.5)


def adjust_qty_for_drums(page, run, plan):
    """Quantity left blank: scale the BOM's own planned quantity by (drums entered / drums the BOM is made for)."""
    drums = plan.get("drums")
    if not drums:
        msg = "no weights were entered, so the drum count is unknown: Planned qty left at the BOM default"
        run.warnings.append(msg)
        run.log("NOTE: " + msg)
        return
    name = bom_text(page) or plan["bom"]
    bd = bom_drums_from_name(name)
    field = page.get_by_label("Planned qty", exact=True).first
    base = to_dec(field.input_value())
    if base is None or base <= 0:
        run.manual(page, "qty_unreadable", f"Could not read the BOM's planned quantity (field shows "
                   f"'{field.input_value()}'). It should be scaled for {drums} drum(s) (BOM '{name}' is for {bd}). "
                   f"Set the right Planned qty in Pivot, then continue.")
        return
    if drums == bd:
        run.log(f"{drums} drum(s) entered = BOM is for {bd}: Planned qty stays {fmt(base)}")
        return
    new = base * drums / bd                      # bd is 1 or 2, so this is always exact
    field.fill(fmt(new))
    field.press("Tab")
    nap(0.3)
    if to_dec(field.input_value()) != new:
        run.manual(page, "qty_adjust", f"Planned qty shows {field.input_value()} but should be {fmt(new)}. Fix it.")
    msg = (f"Planned qty {fmt(base)} (BOM '{name}' is for {bd} drum{'s' if bd > 1 else ''}) x {drums} / {bd} "
           f"= {fmt(new)} for {drums} drum{'s' if drums > 1 else ''} entered")
    run.warnings.append(msg)
    run.log("QTY: " + msg)


def apply_bom_name(run, plan, name):
    """Now that the real BOM name is known, apply the 'BOM name contains <word>' rule to the process it targets."""
    if name:
        plan["bom"] = name
    cb = RULES_CFG.get("cutting_bom") or {}
    kw = (cb.get("params", {}).get("keyword") or "").strip().lower()
    for o in plan["ops"]:
        if o.get("bom_rule_pending"):
            o["bom_rule_pending"] = False
            if name and kw and kw in name.lower():
                o.update(action="nodata", value=None,
                         source=f"BOM name contains '{kw}': type the {o['name']} line yourself")
                run.log(f"NOTE: BOM '{name}' contains '{kw}', so {o['name']} needs your own value")


def fill_header(page, run, plan):
    item = plan["item"]
    code = item.split("—")[0].split(" - ")[0].strip() if re.match(r"^[A-Za-z]{2,}\d+", item) else item
    pick(page, run, "Production item", item, search=code)
    if plan["bom"]:
        pick(page, run, "BOM", plan["bom"], search=plan["bom"])
    else:
        choose_default_bom(page, run)
    ok = until(lambda: len(read_field(page, "Routing")) > len("Routing") + 2, 20)
    if not ok:
        run.manual(page, "routing_empty", "Routing did not auto-fill after choosing the BOM. Check the BOM/Routing.")
    if plan["qty"]:
        q = page.get_by_label("Planned qty", exact=True).first
        q.fill(fmt(plan["qty"]))
    elif rule_on("drum_quantity"):
        adjust_qty_for_drums(page, run, plan)
    loc = getattr(run.args, "location", None) or LOCATION
    pick(page, run, "Receipt location", loc)
    pick(page, run, "Floor location", loc)
    dinp = page.get_by_label("Document date", exact=True).first
    dinp.fill(plan["date"].isoformat())
    nap(0.3)
    fill_batch(page, run, plan)


def ask_batch(run, plan):
    """Every new work order carries its batch number in Remarks (owner's rule). Asked when not given."""
    b = str(plan.get("batch") or "").strip()
    while not b:
        a = run.io.ask("text", "Batch number for this work order? (it goes in Remarks)", [("q", "Stop here")],
                       allow_text=True, placeholder="Batch number", default="")
        if a == "q":
            run.stopped = "you stopped at the batch number"
            raise Quit()
        b = str(a or "").strip()
    plan["batch"] = b
    return b


def fill_batch(page, run, plan):
    b = ask_batch(run, plan)
    box = page.get_by_label("Remarks", exact=True).first
    try:
        box.fill(b, timeout=5000)
        nap(0.2)
        ok = norm(box.input_value()) == norm(b)
    except Exception:
        ok = False
    if ok:
        run.ok("batch", f"Remarks: {b}")
    else:
        run.manual(page, "batch", f"Type the batch number {b} in Remarks yourself, then continue.")


def header_summary(page, plan):
    rows = {lab: read_field(page, lab) for lab in
            ("Production item", "Output unit", "Planned qty", "BOM", "Routing", "Receipt location",
             "Floor location", "Document date", "Remarks", "Status")}
    return rows


def lifecycle(page, run):
    steps = ["Save", "Submit", "Approve", "Release"]
    for i, step in enumerate(steps):
        try:
            click_btn(page, step)
        except Exception:
            run.manual(page, f"btn_{step}", f"The '{step}' button was not found/clickable. Click {step} yourself "
                       f"(and confirm).")
            continue
        confirm_dialog(page, run, step)
        nap(1.0)
        t = toast(page)
        if t:
            run.log(f"message after {step}: {t}")
            if re.search(r"error|fail|invalid|required|cannot|denied", t, re.I):
                run.manual(page, f"error_{step}", f"After {step} the page says: '{t}'. Fix it, then continue.")
        nxt = steps[i + 1] if i + 1 < len(steps) else None
        if nxt:
            button = lambda name: page.get_by_role("button", name=re.compile(rf"^\s*{name}\s*$", re.I)).first
            seen = until(lambda: button(nxt).is_visible(), 25)
            if not seen and i and button(step).is_visible():
                # pressed while Pivot was still reloading the saved form ('Production item is required.'). Never Save again:
                # that could make a second work order.
                run.log(f"{step} did not go through ({page_error(page) or 'no change on screen'}): pressing it once more")
                button(step).click()
                confirm_dialog(page, run, step)
                seen = until(lambda: button(nxt).is_visible(), 25)
            if not seen:
                err = page_error(page)
                run.manual(page, f"after_{step}", f"After {step}, the '{nxt}' button did not appear"
                           + (f" (Pivot says: '{err}')" if err else "") + ". Check the status.")
        else:
            seen = until(lambda: page.get_by_role("button", name=re.compile(r"OP-\d+")).count() > 0, 25)
            if not seen:
                run.manual(page, "after_Release", "After Release, no operations appeared. Check the status.")
        m = re.search(r"WO-\d{4}-\d+", page.inner_text("body") + " " + read_field(page, "Document number"))
        if m:
            run.docno = m.group(0)
            if getattr(run.io, "docno", None):       # forms: remembered at once, even if the run is killed later
                run.io.docno(run.docno)
        run.ok(f"lifecycle:{step}", f"(status now: {read_field(page, 'Status')})")


# ---- operations


def op_card(page, op):
    name = r"\s+".join(re.escape(w) for w in op["name"].split())
    # the status text can stick to the name with no space ("DECANTINGPending"), so allow a status word right after it
    end = r"(?:(?![A-Za-z0-9])|(?=Pending|Completed|Skipped|Optional|In setup|In progress|On hold|Running))"
    pat = re.compile(rf"OP-\d+\s*[—–-]\s*{name}{end}", re.I)
    hdr = page.get_by_role("button", name=pat).first
    card = hdr.locator("xpath=ancestor::div[contains(@class,'v-expansion-panel')][1]")
    return hdr, card


def op_state(hdr) -> str:
    t = norm(hdr.inner_text()).lower()
    for key, words in (("completed", ["completed", "complete", "done"]), ("skipped", ["skipped"]),
                       ("hold", ["on hold", "hold"]), ("in setup", ["in setup"]),
                       ("running", ["in progress", "running", "in run"]), ("pending", ["pending"])):
        if any(w in t for w in words):
            return key
    return "unknown"


def ensure_open(hdr):
    if hdr.get_attribute("aria-expanded") != "true":
        hdr.click()
        until(lambda: hdr.get_attribute("aria-expanded") == "true", 4, 0.2)   # never click it shut again by mistake
        nap(0.6)


def tables(card):
    return card.evaluate(TABLES_JS)


def to_dec(s):
    s = re.sub(r"^INPUT:", "", s or "").replace(",", "").strip()
    try:
        return Decimal(s)
    except InvalidOperation:
        return None


def read_outputs(card):
    """[(item, actual)] for EVERY row of the output table of a completed card."""
    for t in tables(card):
        hs = [h.lower() for h in t["headers"]]
        if any("output" in h for h in hs) and t["rows"]:
            ai = next((i for i, h in enumerate(hs) if "actual" in h or "output" in h), len(hs) - 1)
            return [(norm(r[0]), to_dec(r[ai] if ai < len(r) else r[-1])) for r in t["rows"]]
    return []


def fmt_outs(outs):
    return ", ".join(f"{i}={fmt(a) if a is not None else '?'}" for i, a in outs)


def read_machines(page, dlg):
    """Open the machine list (if closed) and return [(index, text, looks_occupied)] for real machines only."""
    if options(page).count() == 0:
        dlg.get_by_role("combobox").first.click()
    until(lambda: options(page).count() > 0, 6)
    nap(0.3)
    opts = options(page)
    cands = []
    for i in range(opts.count()):
        o = opts.nth(i)
        t = norm(o.inner_text())
        if not re.match(r"^MC-\d+", t):      # machines only (not trays or work centres)
            continue
        dis = (o.get_attribute("aria-disabled") == "true") or bool(OCCUPIED_RE.search(t))
        cands.append((i, t, dis))
    return cands


def _mc_number(s):
    m = re.fullmatch(r"(?i)\s*(?:mc[\s\-_\u2014\u2013]*)?0*(\d+)\s*", s or "")
    return int(m.group(1)) if m else None


def machine_matches(want, text) -> bool:
    """'MC-5', 'mc05', '5', 'mixer 2', 'MC-02 - MIXER 02' all find the right line of the machine list."""
    n = _mc_number(want)
    if n is not None:
        m = re.match(r"MC-0*(\d+)", text or "", re.I)
        return bool(m and int(m.group(1)) == n)
    toks = lambda x: [(t.lstrip("0") or "0") if t.isdigit() else t for t in re.findall(r"[a-z]+|\d+", (x or "").lower())]
    tw, tt = toks(want), toks(text)
    return bool(tw) and all(t in tt for t in tw)


def _machines_file():
    from . import packing as P
    return P._list_record_file().with_name("machines.json")


def machine_record() -> dict:
    """Which machines are free: 'MC-05' -> {name, state, wo, why, at}. state: 'free', 'ours' (set up by the bot for work
    order `wo`, not completed yet) or 'refused' (Pivot did not accept it). Kept between runs."""
    try:
        rec = json.loads(_machines_file().read_text(encoding="utf-8"))
        return rec if isinstance(rec, dict) else {}
    except (OSError, ValueError):
        return {}


def save_machine(run, name, state, why=""):
    m = re.match(r"MC-\d+", name or "")
    if not m:
        return
    rec = machine_record()
    rec[m.group()] = {"name": name, "state": state, "wo": run.docno, "why": why,
                      "at": dt.datetime.now().isoformat(timespec="seconds")}
    try:
        _machines_file().write_text(json.dumps(rec, indent=1, ensure_ascii=False), encoding="utf-8")
    except OSError as e:
        run.log(f"could not save the machine record: {e}")


def machine_in_use(rec, text) -> int:
    """0 = free or not known, 1 = set up by the bot and not completed, 2 = refused in the last day (then tried again)."""
    m = re.match(r"MC-\d+", text or "")
    r = rec.get(m.group(), {}) if m else {}
    if r.get("state") == "refused":
        return 2 if r.get("at", "") > (dt.datetime.now() - dt.timedelta(days=1)).isoformat() else 0
    return 1 if r.get("state") == "ours" else 0


def card_machine(card) -> str:
    m = re.search(r"Selected machine:\s*(MC-\d+[^\n]*)", card.inner_text())
    return norm(m.group(1)) if m else ""


def machine_order(cands, op, requested=None, rec=None):
    """Your machine first, then preferred type (free), any free one, then ones in use by the record or the list."""
    used = {t: machine_in_use(rec or {}, t) for _, t, _ in cands}
    free = [(i, t) for i, t, dis in cands if not dis and not used[t]]
    busy = sorted([(i, t) for i, t, dis in cands if dis or used[t]], key=lambda x: used[x[1]])
    order = []

    def add(lst):
        for i, t in lst:
            if t not in [x[1] for x in order]:
                order.append((i, t))

    prefs = MACHINE_PREF.get(op["key"], [])
    if requested:
        add([(i, t) for i, t in free + busy if machine_matches(requested, t)])
    for kw in prefs:
        add([(i, t) for i, t in free if kw.lower() in t.lower()])
    add(free)
    add(busy)
    return order


def ask_machine(run, why):
    a = run.io.ask("text", why + "\nType another machine (e.g. MC-06) or choose an option.",
                   [("next", "Let the bot pick automatically"), ("q", "Stop here")], allow_text=True).strip()
    if a.lower() == "q":
        run.stopped = "you stopped at the machine choice"
        raise Quit()
    return None if a.lower() in ("", "next") else a


def setup_with_retry(page, run, op, card, hdr):
    """Start setup using the machine you asked for; if none is asked for (or it is refused in auto mode),
    keep trying machines one after another until Pivot accepts one."""
    tried, requested, why_not = [], op.get("machine"), ""
    fallback_ok = (not requested) or run.auto
    rec = machine_record()
    used = sorted(k for k in rec if machine_in_use(rec, k))
    if used:
        run.log(f"machine record: in use {', '.join(used)}; free {', '.join(sorted(set(rec) - set(used))) or 'none known'}")
    for attempt in range(1, 40):
        dlg = dialog(page)
        if not (dlg.count() and dlg.is_visible()):
            click_btn_in(card, "Start setup", hdr)
            dlg = dialog(page)
            dlg.wait_for(state="visible", timeout=10000)
        cands = read_machines(page, dlg)
        if requested and not any(machine_matches(requested, t) for _, t, _ in cands):
            why = f"No machine in Pivot's list matches '{requested}'. Machines: {[t for _, t, _ in cands]}"
            if run.auto:
                run.debug(page, f"machine_notfound_{op['key']}")
                run.stopped = f"{op['code']} {op['name']}: {why}"
                raise Quit()
            requested = ask_machine(run, why)
            fallback_ok = requested is None
            continue
        order = [(i, t) for i, t in machine_order(cands, op, requested, rec) if t not in tried]
        if not order:
            break
        if requested and not fallback_ok and not machine_matches(requested, order[0][1]):
            requested = ask_machine(run, f"'{requested}' was refused (tried: {tried}).")
            fallback_ok = requested is None
            continue
        i, name = order[0]
        tried.append(name)
        run.log(f"{op['code']}: trying machine {name}" + (f" (you asked for {requested})" if requested else ""))
        options(page).nth(i).click()
        nap(0.4)
        confirm_dialog(page, run, f"machine_{op['key']}", wait=8, close_wait=2)
        seen = {"msg": ""}

        def outcome():
            if op_state(hdr) != "pending":
                return "ok"
            seen["msg"] = toast(page) or seen["msg"]
            return "msg" if seen["msg"] else None

        res = until(outcome, 6, every=0.25)
        if res == "msg":                      # a message popped up: it may be a success note, give the status a moment
            res = "ok" if until(lambda: op_state(hdr) != "pending", 2.5) else None
        if res == "ok":
            save_machine(run, name, "ours")
            if requested and not machine_matches(requested, name):
                run.warnings.append(f"{op['code']} {op['name']}: you asked for {requested} but {name} was used")
                run.log("WARNING: " + run.warnings[-1])
            return name
        why_not = seen["msg"] or page_error(page) or why_not
        save_machine(run, name, "refused", why_not)
        run.log(f"machine {name} was not accepted ({why_not or 'no change on screen'}); trying the next machine")
    run.manual(page, f"machine_{op['key']}", f"None of the machines worked. Tried: {tried}. "
               f"Pick one yourself and confirm the dialog.")
    return "chosen manually"


def set_chained_inputs(page, run, card, prev, op):
    """prev = [(item, actual)] of the last completed operation. Every input row of this operation whose item is one
    of those outputs must carry the ACTUAL quantity. Boxes you can type in are filled; locked cells (e.g. after a
    material requisition) are only checked."""
    prevmap = {norm(i).lower(): (i, a) for i, a in prev if a is not None}
    matched = 0
    for ti, t in enumerate(tables(card)):
        hs = [h.lower() for h in t["headers"]]
        qi = next((i for i, h in enumerate(hs) if h in ("qty", "quantity")), None)
        if qi is None:
            continue
        for ri, row in enumerate(t["rows"]):
            key = norm(row[0]).lower()
            if key not in prevmap or qi >= len(row):
                continue
            item, actual = prevmap[key]
            matched += 1
            cur = to_dec(row[qi])
            editable = str(row[qi]).startswith("INPUT:")
            if cur == actual:
                run.ok(f"{op['code']}:chain", f"input '{item}' is already {fmt(actual)} (= previous ACTUAL output)")
                continue
            if not editable:
                run.manual(page, f"chain_{op['key']}", f"'{item}' shows {fmt(cur) if cur is not None else '?'} but the "
                           f"previous operation's ACTUAL output is {fmt(actual)}, and the field is locked (a material "
                           f"requisition probably exists). Fix it in Pivot, then continue.")
                continue
            inp = card.locator("table").nth(ti).locator("tbody tr").nth(ri).locator("td").nth(qi).locator("input").first
            try:
                inp.fill(fmt(actual), timeout=5000)
                inp.press("Tab")
                nap(0.3)
                back = to_dec(inp.input_value())
            except Exception:
                back = None
            if back != actual:
                run.manual(page, f"chain_{op['key']}", f"Input '{item}' shows {back}, should be {fmt(actual)}. Fix it.")
            else:
                run.ok(f"{op['code']}:chain", f"input '{item}' set to ACTUAL previous output {fmt(actual)}")
    if not matched:
        run.manual(page, f"chain_{op['key']}", f"No input of {op['name']} matches an output of the previous operation "
                   f"({fmt_outs(prev)}). If one should be changed, change it now.")


def set_actual_inputs(page, run, card, op):
    """op["inputs"](item, unit) -> the quantity actually used, or None to leave the row. Filled BEFORE Request
    materials, because the requisition locks the Qty cells (e.g. packing: the kg of bites really used)."""
    pick, done = op["inputs"], 0
    for ti, t in enumerate(tables(card)):
        hs = [h.lower() for h in t["headers"]]
        qi = next((i for i, h in enumerate(hs) if h in ("qty", "quantity")), None)
        ui = next((i for i, h in enumerate(hs) if h in ("uom", "unit")), None)
        if qi is None or any("output" in h for h in hs):
            continue
        for ri, row in enumerate(t["rows"]):
            if qi >= len(row):
                continue
            item = norm(row[0])
            want = pick(item, norm(row[ui]) if ui is not None and ui < len(row) else "")
            if want is None:
                continue
            done += 1
            cur = to_dec(row[qi])
            if cur == want:
                run.ok(f"{op['code']}:inputs", f"input '{item}' is already {fmt(want)}")
                continue
            if not str(row[qi]).startswith("INPUT:"):
                run.manual(page, f"inputs_{op['key']}", f"'{item}' shows {fmt(cur) if cur is not None else '?'} but "
                           f"{fmt(want)} was used, and the field is locked (a material requisition probably exists). "
                           f"Fix it in Pivot, then continue.")
                continue
            inp = card.locator("table").nth(ti).locator("tbody tr").nth(ri).locator("td").nth(qi).locator("input").first
            try:
                inp.fill(fmt(want), timeout=5000)
                inp.press("Tab")
                nap(0.3)
                back = to_dec(inp.input_value())
            except Exception:
                back = None
            if back != want:
                run.manual(page, f"inputs_{op['key']}", f"Input '{item}' shows {back}, should be {fmt(want)}. Fix it.")
            else:
                run.ok(f"{op['code']}:inputs", f"input '{item}' set to {fmt(want)} (actually used)")
    if not done:
        run.manual(page, f"inputs_{op['key']}", f"I found no input row of {op['name']} to set to the amount actually "
                   f"used. Set it yourself before Request materials, then continue.")


def click_complete(page, run, button, op) -> str:
    """Press Complete (and its confirm dialog). Returns Pivot's error message if it refused, else ''."""
    try:
        with page.expect_response(lambda r: "/complete" in r.url and r.request.method == "POST", timeout=20000) as ri:
            button.click()
            confirm_dialog(page, run, f"complete_{op['key']}", wait=4)
        r = ri.value
        if r.status < 400:
            return ""
        try:
            return str((r.json() or {}).get("message") or f"error {r.status}")
        except Exception:
            return f"error {r.status}"
    except Exception:
        return ""                      # no request seen: the Completed check below decides


def shortfall_box(card):
    """Pivot's empty 'Yield shortfall reason' box (shown when the output is under its minimum), or None."""
    box = card.get_by_label(re.compile(r"shortfall reason", re.I)).first
    return box if box.count() and box.is_visible() and not box.input_value().strip() else None


def shortfall_reason(run, card, op) -> bool:
    """Pivot completes a low output only with a reason: ask for it, in auto mode too (never made up). -> True if filled."""
    box = shortfall_box(card)
    if box is None:
        return False
    m = re.search(r"Expected ideal[^\n]*", card.inner_text())
    while not op.get("shortfall"):               # asked once per step
        a = str(run.io.ask("text", f"{run.docno} {op['code']} {op['name']}: the output is under Pivot's minimum. "
                           f"{norm(m.group()) if m else ''}\nWhy is it short? Pivot needs a reason to complete this step.",
                           [("q", "Stop here (resume later)")], allow_text=True,
                           placeholder="Reason, e.g. drums weighed less than 200 kg") or "").strip()
        if a.lower() == "q":
            run.stopped = f"you stopped at {op['code']} {op['name']} (no reason for the low output): resume later"
            raise Quit()
        op["shortfall"] = a
    box.fill(op["shortfall"], timeout=5000)
    box.press("Tab")
    run.ok(f"{op['code']}:shortfall_reason", op["shortfall"])
    return True


def yield_approval(page, run, hdr, card, op):
    """A low output blocks the next step until someone approves it in Pivot. The bot never submits or approves it."""
    blocked = lambda: re.search(r"blocked until approved", card.inner_text(), re.I)
    while until(blocked, 5 if op.get("shortfall") else 0.1):
        a = run.io.ask("manual", f"{run.docno} {op['code']} {op['name']}: Pivot blocks the next step until the low output is "
                       f"approved. In Pivot press 'Submit yield override for approval', get it approved, then continue.",
                       [("done", "Approved, continue"), ("q", "Stop here (resume later)")])
        if a == "q":
            run.stopped = f"the low output of {op['code']} {op['name']} is not approved in Pivot yet: resume once it is"
            raise Quit()
        reload_card(page, run, hdr)


def update_bom_cost(page, run):
    """The owner's fix for 'has no cost price': open the work order's BOM, press Update cost (and its popup), then go
    back to the work order."""
    from . import boms as B
    wo_url, code = page.url, bom_text(page)
    if not code:
        run.manual(page, "bom_cost", "Pivot wants a cost price, but I can't read the work order's BOM. Open the BOM, "
                   "press Update cost, come back to this work order, then continue.")
        return
    code = re.split(r"\s+[—–]\s+", code)[0].strip()
    code = re.sub(r"\s+v\d+\s*$", "", code)          # the work order shows the version: 'BOM-002-... v1'
    run.log(f"no cost price: pressing Update cost on BOM {code}")
    B.open_boms(page, run, getattr(run.args, "boms_url", "") or B.DEFAULT_BOMS_URL)
    row = B.find_base(page, run, code)
    tr = page.locator("table tbody tr").filter(has=page.locator("td", has_text=row["code"])).first
    tr.locator("td").nth(1).click()
    top0 = lambda: B._visible_first(page.locator("button").filter(has_text=re.compile(r"update\s*cost", re.I)))
    if not until(lambda: top0(), 8):
        try:
            B.edit_button(tr).click()
        except Exception:
            pass
    UPD = re.compile(r"^\s*update\s*costs?\s*$", re.I)
    top = lambda: B._visible_first(page.locator("button").filter(has_text=re.compile(r"update\s*cost", re.I)))
    if until(lambda: top(), 20):
        top().click()
        B.cost_popup(page, run, UPD, wait=5)
        nap(1.0)
        run.ok("update cost", f"BOM {row['code']}")
    else:
        run.manual(page, "bom_cost", f"I could not find Update cost on BOM {row['code']}. Press it yourself, then continue.")
    page.goto(wo_url)
    try:
        page.wait_for_load_state("networkidle", timeout=15000)
    except Exception:
        pass
    until(lambda: page.get_by_role("button", name=re.compile(r"OP-\d+")).count() > 0, 20)


def reload_card(page, run, hdr):
    """Waiting for materials on a frozen page (spinning buttons, internet gone): load the work order again. A failed
    reload is only logged, the wait goes on and tries again."""
    from playwright.sync_api import Error as PWError
    if page.url.rstrip("/").endswith("/new"):        # reloading that address would show a blank form
        return
    try:
        page.reload()
        until(lambda: hdr.is_visible(), 20)
        ensure_open(hdr)
    except PWError as e:
        if page.is_closed():
            raise
        run.log(f"could not reload the work order ({str(e).splitlines()[0]}); still waiting")


def find_requisition(text) -> str:
    m = re.findall(r"MR-\d{4}-\d+", text or "")
    return m[-1] if m else ""


def materials_details(page, mr) -> str:
    """' (MR-2026-120021, batch 7860671M, dated 22/12/2026)': what the store needs to find it. Whatever is known."""
    def value(label):
        try:
            return norm(page.get_by_label(label, exact=True).first.input_value(timeout=1000))
        except Exception:
            return ""
    batch, date = value("Remarks"), value("Document date")
    try:
        date = parse_date(date).strftime("%d/%m/%Y")
    except DataError:
        date = ""
    known = [x for x in (mr, batch and f"batch {batch}", date and f"dated {date}") if x]
    return f" ({', '.join(known)})" if known else ""


def run_operation(page, run, op, prev):
    hdr, card = op_card(page, op)
    ensure_open(hdr)
    st = op_state(hdr)
    machine = ""
    if st == "hold":
        run.manual(page, f"hold_{op['key']}", f"{op['name']} is on Hold. Resume it, then continue.")
        st = op_state(hdr)

    if st == "pending":
        machine = setup_with_retry(page, run, op, card, hdr)
        until(lambda: op_state(hdr) != "pending", 10)
        run.ok(f"{op['code']}:setup", f"machine: {machine}")

    start_run = lambda: card.get_by_role("button", name=re.compile(r"^\s*Start run\s*$", re.I)).first
    req = lambda: card.get_by_role("button", name=re.compile(r"^\s*Request materials\s*$", re.I)).first
    until(lambda: start_run().is_visible() or req().is_visible() or op_state(hdr) == "running", 10)

    if start_run().is_visible() or req().is_visible():
        if prev and rule_on("chain_output"):
            set_chained_inputs(page, run, card, prev, op)
        if op.get("inputs"):
            set_actual_inputs(page, run, card, op)
        from playwright.sync_api import TimeoutError as PWTimeout
        t0 = time.time()
        waited = requested = False
        mr = ""
        while not start_run().is_visible():
            if req().is_visible():
                # pressed again on every check on purpose: that is what makes Pivot show Start run once they are issued
                try:
                    req().click()
                    confirm_dialog(page, run, f"request_{op['key']}", wait=3)
                    run.ok(f"{op['code']}:materials", "requested")
                    mr = find_requisition(toast(page)) or mr
                    requested = True
                except PWTimeout:
                    run.log(f"{op['code']}: Request materials did not react")
                    if requested:                # before the first request a reload would lose the quantities typed in
                        reload_card(page, run, hdr)
                if until(lambda: start_run().is_visible(), 3, 0.5):    # approved already: no need to wait
                    break
            elif requested:
                reload_card(page, run, hdr)
                if start_run().is_visible():
                    break
            mr = find_requisition(card.inner_text()) or mr
            run.alert("materials", f"{run.docno} {op['code']} {op['name']}: materials not approved/issued yet"
                      + materials_details(page, mr))
            waited = True
            if run.auto:
                limit = float(getattr(run.args, "wait_minutes", 1440)) * 60
                every = float(getattr(run.args, "poll_seconds", 60))
                if time.time() - t0 > limit:
                    run.stopped = (f"materials for {op['code']} {op['name']} not approved after "
                                   f"{limit / 60:.0f} minutes. Use resume once they are.")
                    raise Quit()
                run.log(f"{run.docno} {op['code']} {op['name']}: waiting for materials to be approved and issued "
                        f"({int((time.time() - t0) / 60)} min so far; checking again in {every:.0f}s)")
                until(lambda: start_run().is_visible(), every, 1.0)
                continue
            ans = run.io.ask("manual", f"{run.docno} {op['code']} {op['name']}: WAITING FOR MATERIALS TO BE APPROVED AND ISSUED "
                             f"(Start run shows only once the store has issued every input). Continue once they are.",
                             [("done", "Materials issued, continue"), ("q", "Stop here (resume later)")])
            if ans == "q":
                run.stopped = f"waiting for materials approval at {op['code']} {op['name']}"
                raise Quit()
            nap(0.5)
            until(lambda: start_run().is_visible(), 4)
        if waited:                                    # it had to wait: say that it goes on now
            run.alert("materials_ok", f"{run.docno} {op['code']} {op['name']}: materials approved after "
                      f"{max(1, int((time.time() - t0) / 60))} min, running again")
        start_run().click()
        confirm_dialog(page, run, f"startrun_{op['key']}", wait=3)
        until(lambda: not start_run().is_visible(), 10)
        run.ok(f"{op['code']}:start_run")

    # output
    expected = (", ".join(f"{n.title()}={fmt(v)}" for n, v in op["by_item"].items()) if op.get("by_item") else fmt(op["value"]))
    entered = False
    problem = ""
    try:
        for ti, t in enumerate(tables(card)):
            if not any("output" in h.lower() for h in t["headers"]):
                continue
            rows, targets = t["rows"], []
            if op.get("by_item"):
                for ri, row in enumerate(rows):
                    it = norm(row[0]).lower()
                    key = next((k for k in op["by_item"] if k == it), None) or \
                        next((k for k in op["by_item"] if k in it or it in k), None)
                    if key is None:
                        problem = f"the output row '{norm(row[0])}' has no value in your line (you gave: {list(op['by_item'])})"
                        break
                    targets.append((ri, op["by_item"][key]))
                if not problem and len(targets) != len(op["by_item"]):
                    problem = f"your line has items that are not output rows here (rows: {[norm(r[0]) for r in rows]})"
            else:
                if len(rows) == 1:
                    targets = [(0, op["value"])]
                else:
                    problem = (f"{op['name']} has {len(rows)} output rows ({[norm(r[0]) for r in rows]}) but you gave one "
                               f"number. Write the line like  {op['name'].title()}: "
                               + ", ".join(f"{norm(r[0])}=number" for r in rows))
            if problem:
                break
            ok_all = True
            for ri, val in targets:
                inp = card.locator("table").nth(ti).locator("tbody tr").nth(ri).locator("input").first
                if not (inp.count() and inp.is_visible()):
                    ok_all = False
                    break
                inp.fill(fmt(val), timeout=5000)
                inp.press("Tab")
                nap(0.3)
                ok_all = ok_all and to_dec(inp.input_value()) == val
            entered = ok_all and bool(targets)
            break
    except Exception as e:
        run.log(f"could not auto-enter output: {e}")
    if not entered:
        run.manual(page, f"output_{op['key']}", (problem + ". " if problem else "") +
                   f"Enter the actual OUTPUT ({expected}) for {op['name']} in the browser "
                   f"(do NOT click complete yet if there is a separate button; I will try to).")
    run.ok(f"{op['code']}:output_entered", expected)

    skip_names = re.compile(r"hold|request materials|start setup|start run|skip|cancel", re.I)
    comp = re.compile(r"complete|finish|done|end run|stop run|close|post", re.I)
    cands = []
    bs = card.get_by_role("button")
    for i in range(bs.count()):
        b = bs.nth(i)
        n = norm(b.inner_text())
        if b.is_visible() and n and comp.search(n) and not skip_names.search(n) and "OP-" not in n:
            cands.append(b)
    if len(cands) == 1:
        shortfall_reason(run, card, op)
        err = click_complete(page, run, cands[0], op)
        until(lambda: op_state(hdr) == "completed" or shortfall_box(card), 3 if err else 10)
        if op_state(hdr) != "completed" and shortfall_reason(run, card, op):     # the box came up only after Complete
            err = click_complete(page, run, cands[0], op)
        if re.search(r"cost price", err, re.I):
            # Pivot: "Item 'SFG156' has no cost price ...": press Update cost on the BOM in use, then try again
            run.log(f"Pivot did not complete {op['name']}: {err}")
            update_bom_cost(page, run)
            hdr, card = op_card(page, op)
            ensure_open(hdr)
            shortfall_reason(run, card, op)
            b = next((card.get_by_role("button", name=re.compile(r"^\s*complete\s*$", re.I)).nth(i)
                      for i in range(card.get_by_role("button", name=re.compile(r"^\s*complete\s*$", re.I)).count())), None)
            err = click_complete(page, run, b, op) if b is not None and b.is_visible() else "no Complete button after Update cost"
        if err:
            run.manual(page, f"complete_err_{op['key']}", f"Pivot did not complete {op['name']}: {err}. Fix it, complete "
                       f"the operation yourself, then continue.")
    else:
        run.manual(page, f"complete_{op['key']}", f"I can't tell which button completes {op['name']} "
                   f"({len(cands)} candidates). Complete the operation yourself.")
    if not until(lambda: op_state(hdr) == "completed", 30):
        run.manual(page, f"notdone_{op['key']}", f"{op['name']} does not show Completed. Check/complete it.")
    ensure_open(hdr)
    save_machine(run, card_machine(card) or machine, "free")

    def matches(outs):
        if not outs or any(a is None for _, a in outs):
            return False
        if op.get("by_item"):
            got = {norm(i).lower(): a for i, a in outs}
            return all(got.get(k) == v for k, v in op["by_item"].items())
        return len(outs) == 1 and outs[0][1] == op["value"]

    outs = read_outputs(card)
    if not matches(outs):
        run.manual(page, f"mismatch_{op['key']}", f"The card records [{fmt_outs(outs)}] but I entered [{expected}]. "
                   f"Fix it in Pivot, or type q to stop.")
        outs = read_outputs(card)
    t = toast(page)
    run.ok(f"{op['code']}:completed", f"actual output recorded: {fmt_outs(outs)} {t}")
    run.results.append((op["code"], op["name"], "RAN", machine, expected, fmt_outs(outs)))
    return outs


def click_btn_in(card, name, hdr=None, timeout=30.0):
    """Click a button inside an operation's card. Pivot can be slow to fill a card that was just opened: wait up to
    `timeout` s, and open the card again if it closed meanwhile."""
    b = card.get_by_role("button", name=re.compile(rf"^\s*{name}\s*$", re.I)).first

    def ready():
        if hdr is not None:
            try:
                if hdr.get_attribute("aria-expanded") != "true":
                    hdr.click()
                    nap(1.0)
            except Exception:
                pass
        return b.is_visible()
    if not until(ready, timeout, 0.5):
        raise TimeoutError(f"the '{name}' button did not appear within {timeout:.0f} s")
    b.click()


STATE_WORDS = ["on hold", "in setup", "in progress", "completed", "skipped", "running", "pending"]


def page_process_names(page):
    """[(name, optional)] of the steps on the open work order, in the order Pivot shows them."""
    out = []
    btns = page.get_by_role("button", name=re.compile(r"OP-\d+"))
    for i in range(btns.count()):
        t = norm(btns.nth(i).inner_text())
        m = re.search(r"OP-\d+\s*[—–-]\s*(.+)$", t)
        if not m:
            continue
        rest = m.group(1)
        for w in STATE_WORDS:
            if rest.lower().endswith(w):
                rest = rest[: -len(w)].strip()
                break
        opt = bool(re.search(r"\bOptional$", rest, re.I))
        out.append((re.sub(r"\s*Optional$", "", rest, flags=re.I).strip().title(), opt))
    return out


def check_page_processes(page, run, plan):
    """Warn when the work order in Pivot does not match your Processes list."""
    try:
        found = page_process_names(page)
    except Exception:
        return
    cfg = [o["key"] for o in plan["ops"]]
    unknown = [n for n, _ in found if slug(n) not in cfg]
    if unknown:
        run.warnings.append("Pivot's work order has steps that are NOT in your Processes list and will not be run: " + ", ".join(unknown))
        run.log("WARNING: " + run.warnings[-1])
    on_page = [slug(n) for n, _ in found if slug(n) in cfg]
    if on_page != [k for k in cfg if k in on_page]:
        run.warnings.append("Pivot shows the steps in a different order than your Processes list; the bot follows your list.")
        run.log("WARNING: " + run.warnings[-1])


def ask_missing(run, op):
    """A step has no number (not on the sheet / not typed): ask for it instead of stopping.
    -> 'run' (op now has its value), 'skip' or 'q'."""
    note = ""
    while True:
        a = run.io.ask("text", f"{run.docno} {op['code']} {op['name']}: there is no number for this step "
                       f"({op['source']}).{note}\nType the output, e.g. 120  (several outputs: Strawberry Pulp=400, Apple Pulp=90).",
                       [("skip", "Skip this step"), ("q", "Stop here (resume later)")], allow_text=True,
                       placeholder="Output, e.g. 120")
        a = str(a or "").strip()
        if a in ("q", "skip"):
            return a
        try:
            if "=" in a:
                by = {}
                for part in a.split(","):
                    if not part.strip():
                        continue
                    n, _, v = part.partition("=")
                    if not n.strip():
                        raise DataError(f"'{part.strip()}' has no item name")
                    by[norm(n).lower()] = D(v, f"{op['name']}, {n.strip()}")
                if not by:
                    raise DataError("nothing typed")
                op.update(action="run", by_item=by, value=sum(by.values()), source="typed by you during the run")
            else:
                op.update(action="run", by_item=None, value=D(a, op["name"]), source="typed by you during the run")
            run.log(f"{op['code']} {op['name']}: you typed {a}")
            return "run"
        except DataError as e:
            note = f"\n'{a}' was not understood: {e}"


def cannot_skip(page, run, op, card, hdr, outs_by_key, prev):
    """The plan skips this step but Pivot shows no Skip button for it (e.g. Drying (Mesh) is not optional in this work
    order). Difference 'No': enter the same output as Dehydration. Otherwise ask for the number.
    -> 'run' (op now has a value), 'manual' (you did it yourself) or 'q'."""
    src = op.get("source", "")
    dehy = outs_by_key.get("dehydration") or prev
    if "difference is 'no'" in src.lower() and dehy and all(a is not None for _, a in dehy):
        total = sum(a for _, a in dehy)
        op.update(action="run", value=total, by_item=None,
                  source=f"cannot be skipped in Pivot; Difference is 'No': same output as Dehydration ({fmt(total)})")
        run.log(f"{op['code']} {op['name']} cannot be skipped in this work order: Difference is 'No', so it gets the same "
                f"output as Dehydration: {fmt(total)}")
        run.warnings.append(f"{op['name']} could not be skipped: entered {fmt(total)} (same as Dehydration)")
        return "run"
    op.update(action="nodata", source=f"Pivot does not let it be skipped in this work order ({src})")
    a = ask_missing(run, op)
    if a == "skip":
        run.manual(page, f"noskip_{op['key']}", f"Pivot has no Skip button for {op['name']} here. Do this step yourself "
                   f"in Pivot (or skip it there if you can), then continue.")
        return "manual"
    return a


def operations(page, run, plan):
    prev = None
    outs_by_key = {}
    check_page_processes(page, run, plan)
    for op in plan["ops"]:
        hdr, card = op_card(page, op)
        if not until(lambda: hdr.is_visible(), 20):
            names = [slug(n) for n, _ in page_process_names(page)]
            if op["action"] == "skip" and names and op["key"] not in names:       # e.g. Pulpito bars: no Syrup Cleaning
                run.log(f"{op['name']} is not in this work order: nothing to skip")
                run.results.append((op["code"], op["name"], "NOT IN THIS ORDER", "", "", ""))
                continue
            run.manual(page, f"nocard_{op['key']}", f"Cannot find the {op['code']} {op['name']} card.")
        ensure_open(hdr)
        st = op_state(hdr)
        if st == "completed":
            outs = read_outputs(card)
            run.log(f"{op['code']} {op['name']} already completed (actual output: {fmt_outs(outs)})")
            run.results.append((op["code"], op["name"], "ALREADY DONE", "", "", fmt_outs(outs)))
            if outs:
                prev = outs
                outs_by_key[op["key"]] = outs
            m = card_machine(card)
            r = machine_record().get(m[:5], {})
            if r.get("state") == "ours" and r.get("wo") == run.docno:     # completed by hand since the bot set it up
                save_machine(run, m, "free")
            if op is not plan["ops"][-1]:
                yield_approval(page, run, hdr, card, op)
            continue
        if st == "skipped":
            run.results.append((op["code"], op["name"], "ALREADY SKIPPED", "", "", ""))
            continue
        if op["action"] == "nodata" and plan.get("stop_no_number"):      # forms: normal, e.g. not cut yet
            run.stopped = f"waiting for the {op['name']} number"
            run.log("STOP: " + run.stopped)
            return
        if op["action"] == "nodata":                  # no number for this step: ask for it (any step, any mode)
            a = ask_missing(run, op)
            if a == "q":
                run.stopped = f"you stopped at {op['code']} {op['name']} (no number for it): resume later"
                run.log("STOP: " + run.stopped)
                return
            if a == "skip":
                op["action"] = "skip"
        if op["action"] == "skip":
            skip_b = card.get_by_role("button", name=re.compile(r"^\s*Skip\s*$", re.I)).first
            setup_b = card.get_by_role("button", name=re.compile(r"^\s*Start setup\s*$", re.I)).first
            until(lambda: (ensure_open(hdr) or True) and (skip_b.is_visible() or setup_b.is_visible()), 30, 0.5)
            if not skip_b.is_visible():               # Pivot does not allow skipping this step here
                a = cannot_skip(page, run, op, card, hdr, outs_by_key, prev)
                if a == "q":
                    run.stopped = f"you stopped at {op['code']} {op['name']} (Pivot does not let it be skipped)"
                    run.log("STOP: " + run.stopped)
                    return
                if a == "manual":
                    run.results.append((op["code"], op["name"], "DONE BY YOU", "", "", ""))
                    continue
        if op["action"] == "skip":
            click_btn_in(card, "Skip", hdr)
            confirm_dialog(page, run, f"skip_{op['key']}", wait=4)
            if not until(lambda: op_state(hdr) != "pending", 10):
                run.manual(page, f"skip_{op['key']}", f"Skip {op['name']} yourself.")
            run.ok(f"{op['code']}:skipped")
            run.results.append((op["code"], op["name"], "SKIPPED", "", "", ""))
            continue
        res = run_operation(page, run, op, prev)
        if res:
            prev = res
            outs_by_key[op["key"]] = res
        if op is not plan["ops"][-1]:
            yield_approval(page, run, hdr, card, op)


def report(run, plan, extra=""):
    print("\n=== PIVOT RUN REPORT ===")
    print(f"Bot version: {VERSION}   Mode: {'AUTO (unattended)' if run.auto else 'ASK (supervised)'}")
    print(f"Work order: {run.docno}")
    print(f"Last step OK: {run.last_ok or '-'}")
    print(f"Stopped because: {run.stopped or 'finished (or no more data)'}")
    print("Operations: code | name | result | machine | entered | actual recorded")
    for r in run.results:
        print("  " + " | ".join(r))
    for w in run.warnings:
        print("WARNING:", w)
    if extra:
        print(extra)
    print(f"Run folder (send me this if something broke): {run.dir}")
    print("=== END REPORT ===")


def load_plan(path):
    p = Path(path.strip().strip('"'))
    if not p.exists():
        raise DataError(f"data file '{p}' not found (it must be in this folder, or give the full path)")
    data = json.loads(p.read_text(encoding="utf-8")) if p.suffix.lower() == ".json" else parse_text(p)
    return build_plan(data)


def is_blank_form(page) -> bool:
    status = read_field(page, "Status").lower()
    item = re.sub(re.escape("Production item"), "", read_field(page, "Production item"), flags=re.I).strip()
    return "draft" in status and not item


def new_form_url(args) -> str:
    return (getattr(args, "work_orders_url", "") or DEFAULT_WO_URL).rstrip("/") + "/new"


def open_new_form(page, run, args):
    """Go straight to Pivot's 'new work order' page and wait for the blank Draft form."""
    url = new_form_url(args)
    for attempt in range(3):
        run.log(f"opening a new work order: {url}")
        page.goto(url)
        try:
            page.wait_for_load_state("networkidle", timeout=15000)
        except Exception:
            pass
        if until(lambda: is_blank_form(page), 30):
            run.ok("new work order form open")
            return
        if attempt < 2:
            run.manual(page, "new_form", f"The blank work order form did not appear at {url}. If Pivot asks you to "
                       f"log in, log in, then continue (the bot opens the page again).")
    run.stopped = f"the blank work order form did not appear at {url}"
    raise Quit()


def execute(page, args, plan, resume, auto, io=None):
    """One full job on the page that is open. Returns the Run."""
    run = Run(args, auto, io)
    try:
        if resume:
            if not until(lambda: page.get_by_role("button", name=re.compile(r"OP-\d+")).count() > 0, 8):
                run.stopped = "no operations on this page: open the RELEASED work order first"
                raise Quit()
            m = re.search(r"WO-\d{4}-\d+", page.inner_text("body"))
            run.docno = m.group(0) if m else run.docno
            apply_bom_name(run, plan, bom_text(page))
        else:
            open_new_form(page, run, args)
            fill_header(page, run, plan)
            print("\nHeader as it is on screen:")
            for k, v in header_summary(page, plan).items():
                print(f"  {k:<17}: {v}")
            run.ok("header")
            apply_bom_name(run, plan, bom_text(page))
            if not run.confirm(f"Header correct? Batch (Remarks): {plan.get('batch')}. Next: Save > Submit > Approve > Release."):
                run.stopped = "you did not approve the header"
                raise Quit()
            lifecycle(page, run)
        operations(page, run, plan)
    except Quit as e:
        if isinstance(e, Stopped) and not run.stopped:
            run.stopped = "stopped by you (Stop button)"
    except Exception as e:
        run.stopped = f"unexpected error: {type(e).__name__}: {str(e)[:300]}"
        run.log(run.stopped)
        try:
            run.debug(page, "crash")
        except Exception:
            pass
    report(run, plan)
    return run


OFFSCREEN = -10000          # where the window waits while it is shown inside the app


def launch(p, args):
    # visible browser: page follows the real window size (a fixed viewport cut pages off / left gaps)
    extra = []
    embedded = bool(getattr(args, "embedded", False)) and not args.headless
    port = getattr(args, "debug_port", 0) if embedded else 0
    # "own window" (the default) is a plain maximized browser: no debugging link, no extra flags, never moved
    if port and not os.environ.get("PIVOT_TEST_NO_VIEWLINK"):     # env: tests only (simulates a blocked link)
        # the app's "Pivot" tab shows this browser through Chrome's own debugging connection (local only)
        extra += [f"--remote-debugging-port={port}", f"--remote-allow-origins={getattr(args, 'app_origin', '')}",
                  # keep drawing while the window is off-screen / covered, or the picture in the app freezes
                  "--disable-features=CalculateNativeWinOcclusion", "--disable-backgrounding-occluded-windows",
                  "--disable-renderer-backgrounding"]
    if args.headless:
        size = {"viewport": {"width": 1400, "height": 900}}
    elif embedded:
        size = {"no_viewport": True}
        # start ON screen (so it picks up the screen's scaling, e.g. 125%), the worker parks it off-screen right after;
        # starting off-screen gave a wrong scale and clicks landed off once the window came back on screen
        extra += ["--window-position=40,40", "--window-size=1400,900"]
    else:
        size = {"no_viewport": True}
        extra += ["--start-maximized"]
    ctx = p.chromium.launch_persistent_context(args.profile, headless=args.headless, slow_mo=args.slow,
                                               channel=args.channel, args=extra, timeout=45000, **size)
    ctx.set_default_timeout(15000)
    page = ctx.pages[0] if ctx.pages else ctx.new_page()
    return ctx, page


def live_page(ctx):
    pages = [pg for pg in ctx.pages if not pg.is_closed()]
    if not pages:
        raise RuntimeError("the browser window was closed")
    return pages[-1]


