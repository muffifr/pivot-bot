> Run these in the `scripts` folder: `cli.bat` (Windows) or `sh cli.sh` (Mac/Linux). `work_order.txt` and `last_data.txt` live here too.

# Pivot work order bot (free, Playwright)

Fills in a Pivot work order for you: header, Save > Submit > Approve > Release, then each operation
(machine, chained inputs, outputs). You can give it the data **by typing it - no photo needed**.

It is a fixed script, not an AI, so it is fast. When something does not look the way it expects, it does
**not** guess: it saves a debug bundle, tells you what to do by hand, and carries on when you press Enter.

## 1. One-time setup (Windows, Mac or Linux)

1. Install Python 3.10+ from python.org (tick "Add Python to PATH" on Windows).
2. Open a terminal in this folder and run:
   ```
   pip install -r requirements.txt
   playwright install chromium
   ```
3. First run only: the bot opens its own browser window. Log into Pivot in it. The login is remembered in the
   `pivot_profile` folder next to the script.

## 2. Giving it the data (pick one)

### A. Type it in the terminal (no files, no photo)
```
cli --interactive
```
It asks for the production item, BOM, date, quantity, the sheet numbers and any outputs you give yourself.

### B. A plain text file (easiest to edit)
Open `work_order.txt` in Notepad (or any text editor), type the values after each colon, save, then:
```
cli --data work_order.txt
```
The bot reads the text file itself, so there is nothing to convert. Copy the file for each new work order.

| Line | Meaning |
|---|---|
| `Production item:` | Code (`SFG037`) or the full name as in Pivot |
| `BOM:` | The BOM exactly as named in Pivot. **Leave it blank to keep Pivot's default.** If there is no default and Pivot offers several, the bot prints them with numbers and you type the number (auto mode stops and prints the list instead). The "no sheet-based Decanting when the BOM name contains cutting" rule is checked against the BOM that ends up selected |
| `Date:` | `18/11/2026` is day/month/year (`18-Nov-2026` and `2026-11-18` also work) |
| `Quantity:` | Blank keeps the BOM default. Only fill in to change it |
| `Homogenizer weights:` | The weights in the top-right Homogenizer box, pulp row, comma separated. **If the box has several ingredients, split them by item:** `Plum_Pulp=179.98, 180.23 Apple_Pulp=90` (an underscore or a space inside the name both work). Each item becomes its own Decanting output: the sum of its weights, capped at (its number of weights x 200). The item names must match the output rows of Decanting in Pivot. Ignore Drum Details |
| `Total pury:` | The number after "Total Pury". ONE plain number (if the sheet has "+30" or a note, you decide the number) |
| `Total trays:` | The number after "Total Trays" |
| `Difference:` | `No`, or the number written under "After Flipping Sheets Count" |
| `Cutting:` `Air drying:` | Outputs you give yourself. Add lines for other steps the same way |
| `Decanting:` `Mixing:` `Filling:` `Dehydration:` | Optional overrides. A value here always beats the sheet rules. **If a step produces several items** (e.g. Decanting makes both Strawberry Pulp and Apple Pulp) write them as `Decanting: Strawberry Pulp=400, Apple Pulp=90`. A single number is only accepted when the step has one output row; otherwise the bot tells you which items it needs |
| `Run optional:` | Optional steps you want RUN: `drying mesh, syrup cleaning, sheet cling` (give each an output line). All others are skipped |
| `Machine mixing:` | Optional. e.g. `Machine mixing: MC-02` (also `2` or `mixer 2`). Without it a free machine of the right type is used. Works for any operation: `Machine decanting:`, `Machine filling:`... |

Lines starting with `#` are ignored, blank values mean "not given". Typos are caught: an unknown label stops the bot
with the line number instead of being ignored.

You can skip the sheet lines entirely and just type every output (`Decanting: 600`, `Mixing: 700`, ...).
(Old `.json` data files still work.)

### C. From a photo of the sheet
Use any free chat AI (Gemini, ChatGPT...) with the photo and this prompt, **check the numbers against the paper**,
then paste the lines into your text file:

> Read this production sheet. Do NOT calculate anything. Reply with exactly these four lines, and nothing else
> except a "Notes:" line:
> Homogenizer weights: (the handwritten weights in the TOP-RIGHT Homogenizer box, row RMR - MP 0003, comma separated)
> Total pury: (number after "Total Pury")
> Total trays: (number after "Total Trays")
> Difference: (text under "After Flipping Sheets Count", Difference column, e.g. No)
> Leave a value empty if you cannot read it. In "Notes:" mention anything crossed out, smudged, or written next to a
> number (like "+30" or "30 kg water"). Ignore the Drum Details box.

The bot applies your rules itself: decanting = sum of the weights, capped at (number of weights x 200), and not
used if the BOM name contains "cutting"; mixing = Total Pury; filling = Total Trays; dehydration = filling when
the Difference is "No"; Drying (Mesh) and all other optional steps skipped.

## 3. Running it

### The easy way: the `pivot` command
Open a terminal in this folder (type `cmd` in the folder's address bar) and type:
```
pivot
```
(Typing `start` would not work: Windows already has a built-in command called `start`, so the launcher is named
`cli`. You can rename `cli.bat` to anything else you like.)

The Playwright browser opens and the bot shows its commands. Log into Pivot in that browser (it remembers you), then:

| Command | What it does |
|---|---|
| `new` | Enter a NEW work order from your data file. Create a new work order in the browser first and leave the blank form open |
| `resume` | Continue the operations of the released work order that is open in the browser |
| `plan` | Show what the bot would do with your data file. Nothing is entered |
| `data FILE` / `edit` | Choose the data file (default `work_order.txt`) / open it in Notepad |
| `type` | Type the data in the terminal instead of using a file |
| `mode ask` | **Ask mode** (default): asks before the important steps |
| `mode auto` | **Auto mode**: runs without asking (see below) |
| `go URL` | Open a web address in the browser |
| `probe` | Save a snapshot of the open screen for troubleshooting |
| `status`, `help`, `quit` | Show the mode and page / list the commands / close everything |

The browser stays open between commands, so you only log in once and can run one work order after another.

### Ask mode and Auto mode
- **Ask mode:** it shows the plan and waits for `yes`, shows the header before saving, asks you if a machine is refused,
  and waits for you to press Enter when materials are approved.
- **Auto mode:** no questions. It starts at once, waits for materials approval by itself (checks every 60 seconds for up
  to 60 minutes: `--poll-seconds` and `--wait-minutes` change that) and tries other machines if yours is refused (with a
  WARNING in the report). Anything that needs a human (an unreadable screen, a machine name that does not exist, a value
  that does not match) **stops the run cleanly** with a report instead of guessing. Start it again later with `resume`.

You can also set the mode when starting: `pivot --auto`.

### Single commands (without the console)
```
cli --data work_order.txt --dry-run     # shows the plan only, no browser
cli --data work_order.txt               # the real run (asks questions)
cli --data work_order.txt --auto        # the real run, unattended
cli --data work_order.txt --resume      # work order already released: just do the operations
```

### What a run does
1. It shows the plan (including the machine for each step) and waits for `yes` (ask mode).
2. It checks that the open page really is a blank Draft work order form, fills the header and shows it to you.
3. Save, Submit, Approve, Release, each with its confirm dialog.
4. Operations run in order. Each next input is set to the **actual output recorded** by the previous step (read back from
   the page, for every output item). If Pivot has already filled or locked that quantity (for example after a material
   requisition) the bot only checks it matches the actual output, and asks you (auto mode: stops) if it does not. Optional steps are skipped.
   **Machines:** for each operation it uses the machine on your `Machine ...:` line (written as `MC-05`, `5`, `mc5` or
   part of the name such as `mixer 2`). If you gave none, or in auto mode if yours is refused, it tries a free machine
   of the right type and then the others (`MC-01` to `MC-14` only), one after another, until Pivot accepts one. A machine
   name that is not in Pivot's list is never replaced silently: ask mode asks you, auto mode stops.
5. **Materials:** it clicks Request materials and waits for approval (ask mode: press Enter when approved, or `q` to
   stop and `resume` later; auto mode: it waits by itself).
6. It stops when the data runs out (e.g. no cutting output yet) and prints a run report. Add the missing lines to your
   text file and use `resume`.

## 4. If something goes wrong

Each run writes a folder `runs/<date_time>/` with `run.log` and, for every problem, a screenshot, the page html and
a `_controls.txt` listing the buttons and fields on screen. The final **PIVOT RUN REPORT** is printed in the terminal.
Send me the report plus that run folder and I can fix the script.

To show me a screen I have not seen (for example what appears after "Start run"), open that screen and run:
```
cli --probe
```

## 5. Honest limits

- Tested against a local imitation of the Pivot screens and against your saved work order page (finding the
  operation cards, reading the status and the recorded outputs). Not yet against your live site, and I have not seen the
  screens after "Start run", so those steps have manual fallbacks.
- It never clicks Hold, Void or Delete, and it does not type your password.
- Use `--slow 300` to slow the browser down so you can watch it.
