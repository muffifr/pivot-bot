"""Command line front end (the original `pivot` console). The web app uses engine.py directly."""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

from .engine import *          # noqa: F401,F403
from .engine import _k, sheet_driven_keys, VERSION, Run, execute, launch, live_page, load_plan, show_plan, build_plan, data_to_text  # noqa


def interactive_data() -> dict:
    print("Type the values. Press Enter to leave something blank.\n")
    ask = lambda q: input(q).strip()
    d = {"production_item": ask("Production item (code or full name, e.g. SFG037): "),
         "bom": ask("BOM exactly as in Pivot (e.g. BOM-001-MC-Bites v1 drum): "),
         "date": ask("Document date (18/11/2026 means day/month/year): "),
         "quantity": ask("Planned quantity (blank = keep BOM default): ") or None}
    sheet, outputs = {}, {}
    w = ask("Homogenizer weights for the pulp row, comma separated (blank to give decanting directly): ")
    if w:
        sheet["homogenizer_weights"] = parse_weights(w)
    for k, q in (("total_pury", "Total Pury: "), ("total_trays", "Total Trays: "),
                 ("difference", "Difference under 'After Flipping Sheets Count' (No / a number): ")):
        v = ask(q)
        if v:
            sheet[k] = v
    d["sheet"] = sheet
    print("\nOutputs you give yourself (blank = not yet / use the sheet rule):")
    for k in KEYS:
        if k in sheet_driven_keys():
            continue
        v = ask(f"  {k}: ")
        if v:
            outputs[k] = v
    d["outputs"] = outputs
    m = ask("Machines you want to force, e.g. mixing=MC-02, filling=MC-05 (blank = automatic): ")
    d["machines"] = {}
    for part in [x for x in m.split(",") if x.strip()]:
        k, _, v = part.partition("=")
        if _k(k) in OP_BY_NAME and v.strip():
            d["machines"][OP_BY_NAME[_k(k)]] = v.strip()
    r = ask("Optional steps to RUN (comma separated keys, e.g. syrup_cleaning; blank = skip all): ")
    d["run_optional"] = [x.strip() for x in r.split(",") if x.strip()]
    Path("last_data.txt").write_text(data_to_text(d), encoding="utf-8")
    print("(saved as last_data.txt - edit it and reuse it with --data last_data.txt --resume)")
    return d



def open_in_editor(path):
    import os
    import subprocess
    try:
        if sys.platform.startswith("win"):
            os.startfile(path)   # noqa
        elif sys.platform == "darwin":
            subprocess.Popen(["open", path])
        else:
            subprocess.Popen(["xdg-open", path])
    except Exception as e:
        print("Could not open an editor:", e, "- open the file yourself:", path)


HELP = """
COMMANDS  (type one and press Enter)
  new          enter a NEW work order: fills the blank form, Save > Submit > Approve > Release, then the operations
               (first create a new work order in the browser and leave the blank form open)
  resume       continue the operations of the released work order that is open in the browser
  plan         show what the bot would do with your data file (nothing is entered)
  data FILE    choose the data file (default work_order.txt)        edit   open it in Notepad
  type         type the data here instead of using a file
  mode ask     ask me before the important steps (default)
  mode auto    run without asking; the bot stops cleanly if it needs you
  go URL       open a web address in the browser (go alone = Pivot home)
  probe        save a snapshot of the screen that is open (for troubleshooting)
  status       show the mode, the data file and the open page
  help         show this list            quit   close the browser and leave
"""


def console(args):
    from playwright.sync_api import sync_playwright
    st = {"data": args.data or "work_order.txt", "auto": bool(args.auto)}
    with sync_playwright() as p:
        ctx, page = launch(p, args)
        page.goto(args.url)
        print(f"\n=== PIVOT BOT ({VERSION}) ===")
        print("The browser is open. Log into Pivot there if asked (it remembers you).")
        print(HELP)
        print(f"Mode: {'AUTO' if st['auto'] else 'ASK'}   Data file: {st['data']}")
        while True:
            try:
                line = input("\npivot> ").strip()
            except (EOFError, KeyboardInterrupt):
                break
            if not line:
                continue
            cmd, _, rest = line.partition(" ")
            cmd, rest = cmd.lower(), rest.strip()
            try:
                if cmd in ("quit", "exit", "q"):
                    break
                elif cmd in ("help", "?", "commands"):
                    print(HELP)
                elif cmd == "status":
                    pg = live_page(ctx)
                    print(f"Mode: {'AUTO (unattended)' if st['auto'] else 'ASK (supervised)'}\nData file: {st['data']}\nPage: {pg.url}")
                elif cmd == "data":
                    if rest:
                        st["data"] = rest.strip('"')
                    print("Data file:", st["data"])
                elif cmd == "edit":
                    open_in_editor(st["data"])
                    print("Opened. Save it, then type  plan  to check it.")
                elif cmd == "type":
                    interactive_data()
                    st["data"] = "last_data.txt"
                    print("Data file is now last_data.txt (type  edit  to change it).")
                elif cmd == "mode":
                    if rest.lower() in ("ask", "auto"):
                        st["auto"] = rest.lower() == "auto"
                    print("Mode:", "AUTO: no questions; stops cleanly if it needs you" if st["auto"]
                          else "ASK: asks before the important steps")
                elif cmd == "plan":
                    show_plan(load_plan(st["data"]))
                elif cmd in ("new", "resume"):
                    plan = load_plan(st["data"])
                    show_plan(plan)
                    if not st["auto"] and input("Start? Type yes: ").strip().lower() != "yes":
                        print("Cancelled. Nothing was entered.")
                        continue
                    execute(live_page(ctx), args, plan, resume=(cmd == "resume"), auto=st["auto"])
                elif cmd == "go":
                    live_page(ctx).goto(rest or args.url)
                elif cmd == "probe":
                    r = Run(args, False)
                    r.debug(live_page(ctx), "probe")
                    print(f"Saved in {r.dir}. Send me the *_controls.txt, .png and .html files.")
                else:
                    print(f"Unknown command '{cmd}'. Type  help")
            except DataError as e:
                print("DATA PROBLEM:", e)
            except RuntimeError as e:
                print(e)
                break
            except Exception as e:
                print(f"ERROR: {type(e).__name__}: {str(e)[:300]}")
        try:
            ctx.close()
        except Exception:
            pass


def main():
    ap = argparse.ArgumentParser(description="Pivot work order entry bot (no arguments = console with commands)")
    ap.add_argument("--data", help="data file (plain text, see work_order.txt)")
    ap.add_argument("--interactive", action="store_true", help="type the data in the terminal")
    ap.add_argument("--dry-run", action="store_true", help="check data and show the plan only")
    ap.add_argument("--resume", action="store_true", help="work order already released: only run the operations")
    ap.add_argument("--probe", action="store_true", help="dump the controls on the current screen to a file")
    ap.add_argument("--yes", action="store_true", help="skip the 'are you sure' questions")
    ap.add_argument("--auto", action="store_true", help="unattended: no questions, waits for materials, stops cleanly if it needs you")
    ap.add_argument("--wait-minutes", type=float, default=1440, help="auto mode: how long to wait for materials approval")
    ap.add_argument("--poll-seconds", type=float, default=60, help="auto mode: how often to re-check materials")
    ap.add_argument("--url", default=DEFAULT_URL)
    ap.add_argument("--profile", default="pivot_profile", help="browser profile folder (keeps your login)")
    ap.add_argument("--channel", default=None, help="e.g. chrome or msedge to use an installed browser")
    ap.add_argument("--slow", type=int, default=0, help="slow motion in ms (debugging)")
    ap.add_argument("--headless", action="store_true", help="no visible browser (for testing only)")
    args = ap.parse_args()

    if not (args.data or args.interactive or args.probe):
        return console(args)

    plan = None
    if not args.probe:
        try:
            if args.interactive:
                plan = build_plan(interactive_data())
            else:
                plan = load_plan(args.data)
        except DataError as e:
            sys.exit(f"DATA PROBLEM: {e}")
        show_plan(plan)
        if args.dry_run:
            return
        if not (args.yes or args.auto) and input("Is this plan correct? Type yes to start: ").strip().lower() != "yes":
            sys.exit("Stopped. Nothing was entered.")

    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        ctx, page = launch(p, args)
        try:
            page.goto(args.url)
            if args.probe:
                input("Open the screen you want to capture, then press Enter...")
                r = Run(args, False)
                r.debug(page, "probe")
                print(f"Saved in {r.dir}. Send me the *_controls.txt, .png and .html files.")
                return
            input("Log in if needed and OPEN THE " + ("RELEASED WORK ORDER" if args.resume else "BLANK NEW WORK ORDER form")
                  + ", then press Enter...")
            execute(page, args, plan, resume=args.resume, auto=args.auto)
        finally:
            if not args.auto:
                input("Press Enter to close the browser...")
            ctx.close()


if __name__ == "__main__":
    main()
