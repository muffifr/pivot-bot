"""Processes (names, sequence) and rules (on/off, which process they apply to): defaults and validation."""
from __future__ import annotations

import re


class ConfigError(Exception):
    pass


def slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", (name or "").lower()).strip("_")


DEFAULT_PROCESSES = [
    {"name": "Decanting", "optional": False, "machine": ""},
    {"name": "Mixing", "optional": False, "machine": "MIXER"},
    {"name": "Filling", "optional": False, "machine": "FILLING MACHINE"},
    {"name": "Dehydration", "optional": False, "machine": "DRYER"},
    {"name": "Drying (Mesh)", "optional": True, "machine": "DRYER"},
    {"name": "Syrup Cleaning", "optional": True, "machine": ""},
    {"name": "Sheet Cling", "optional": True, "machine": ""},
    {"name": "Cutting", "optional": False, "machine": ""},
    {"name": "Air Drying", "optional": False, "machine": "DRYER"},
]

# scope "process": applies to the process whose name matches params.process (not case sensitive)
RULES = [
    {"id": "decanting_weights", "scope": "process", "title": "Output from the homogenizer weights",
     "desc": "The process's output is the sum of the homogenizer weights (per item when you split them), capped at "
             "(cap x number of drums): with a cap of 200, 3 drums can never give more than 600.",
     "params": {"process": "Decanting", "per_drum_cap": "200"}},
    {"id": "cutting_bom", "scope": "process", "title": "BOM name contains a word: the output comes from you",
     "desc": "If the BOM's name contains this word, the sheet is not used for the process above and you type its output yourself.",
     "params": {"process": "Decanting", "keyword": "cutting"}},
    {"id": "mixing_pury", "scope": "process", "title": "Output = Total Pury",
     "desc": "The process's output is the number written after \"Total Pury\" on the sheet.",
     "params": {"process": "Mixing"}},
    {"id": "filling_trays", "scope": "process", "title": "Output = Total Trays",
     "desc": "The process's output is the number written after \"Total Trays\" on the sheet.",
     "params": {"process": "Filling"}},
    {"id": "dehydration_same", "scope": "process", "title": "Output = another process's output when Difference is No",
     "desc": "When the sheet's Difference is \"No\", the process's output is the same as the source process's output.",
     "params": {"process": "Dehydration", "source": "Filling"}},
    {"id": "skip_no_difference", "scope": "process", "title": "Skip the process when Difference is No",
     "desc": "When the sheet's Difference is \"No\" the process is skipped (unless you tick it to run).",
     "params": {"process": "Drying (Mesh)"}},
    {"id": "optional_skipped", "scope": "global", "title": "Optional processes are skipped unless you tick them",
     "desc": "Processes marked optional are skipped by default. Switch off to run them whenever you give them an output.",
     "params": {}},
    {"id": "chain_output", "scope": "global", "title": "Next process's input = previous process's actual output",
     "desc": "Each process's input that matches the previous process's output is set to the quantity actually recorded.",
     "params": {}},
    {"id": "drum_quantity", "scope": "global", "title": "Blank planned quantity is scaled by the drums entered",
     "desc": "With the quantity left blank, the BOM's quantity is scaled by (drums entered / drums the BOM is made for).",
     "params": {}},
]


def merged(cfg: dict | None) -> dict:
    """Fill defaults and validate. Returns {'processes': [...], 'rules': {id: {'enabled', 'params'}}}."""
    cfg = cfg or {}
    procs = cfg.get("processes")
    if not procs:
        procs = DEFAULT_PROCESSES
    out, seen = [], {}
    for i, p in enumerate(procs, 1):
        name = re.sub(r"\s+", " ", str(p.get("name", "")).strip())
        if not name:
            raise ConfigError(f"Process {i} has no name.")
        k = slug(name)
        if not k:
            raise ConfigError(f"'{name}' needs at least one letter or number.")
        if k in seen:
            raise ConfigError(f"'{name}' appears twice in the process list (names must be different).")
        seen[k] = True
        out.append({"key": k, "name": name, "optional": bool(p.get("optional")), "machine": str(p.get("machine") or "").strip()})
    if len(out) > 40:
        raise ConfigError("Too many processes (40 at most).")
    rules = {}
    saved = cfg.get("rules") or {}
    for r in RULES:
        s = saved.get(r["id"], {})
        params = dict(r["params"])
        params.update({k: str(v).strip() for k, v in (s.get("params") or {}).items() if k in r["params"]})
        rules[r["id"]] = {"enabled": bool(s.get("enabled", True)), "params": params}
    cap = rules["decanting_weights"]["params"]["per_drum_cap"]
    if not re.fullmatch(r"\d+(\.\d+)?", cap or "") or float(cap) <= 0:
        raise ConfigError("The per-drum cap must be a positive number.")
    return {"processes": out, "rules": rules}
