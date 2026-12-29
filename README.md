# Pivot Bot app

A control panel for the Pivot work order bot. You fill in a form (or import your text file), check the plan, and press
Start. The bot works in its own Chromium window. Everything runs on your computer; nothing is sent anywhere.

## Start it
- **Windows, easiest:** download **`PivotBot-Setup.exe`** from the latest GitHub release and run it (no admin needed, no
  Python needed: it brings its own Python and Pivot browser). It adds Pivot Bot to the Start menu (and the Desktop if you
  tick it) and to "Installed apps", from where it can be uninstalled. It installs to `%LOCALAPPDATA%\Programs\Pivot Bot`.
  - Updates work the same as in the folder version (Updates tab, pivot-app.zip).
  - Moving from the folder version: update the folder version to 4.6 or newer and start it once, close it, then install.
    The first start of the installed app copies its settings, templates, calendar, history and Pivot login. Or paste
    the old folder in Updates > "Bring over settings from the old Pivot Bot folder". The old folder is not changed.
  - Uninstall keeps `pivot_data` (your data) in the install folder.
- **Windows, folder version:** double-click **`Start Pivot Bot.vbs`**. No black window appears; the app opens in its own window. The very
  first time a setup window shows for a few minutes (it installs what the app needs). Needs Python 3.10+ from python.org
  with "Add python.exe to PATH" ticked.
- Optional: double-click **`Create Desktop Shortcut.vbs`** once to get a "Pivot Bot" icon on your Desktop.
- **Closing the window quits the app** (a few seconds later), including the Pivot browser. If a run is in progress the app
  keeps running in the background until it ends; start Pivot Bot again to get its window back. Starting it again while it is
  running just opens another window on the same app.
- The window is Microsoft Edge (or Chrome) in "app mode", with no tabs or address bar. If neither is found it opens a normal
  browser tab instead.
- If something does not start: double-click `scripts\Start with console.bat` (same app, with a console window you can read), and look at
  `pivot_data\app.log`.
- **Mac/Linux:** `sh scripts/start.sh`
- The old command-line version still works: `scripts\cli.bat` (see `scripts/README.md`).

## Resume, and steps without a number (4.6.11)
- **Resume** works on any step and does not need the form: open the work order in Pivot, click Resume. Steps that are
  done are passed over; a step that is half done (setup or run started) is carried on from where it is.
- A step with no number (not on the sheet, e.g. Cutting) no longer stops the run: the bot asks you to type it
  (`120`, or `Strawberry Pulp=400, Apple Pulp=90` for several outputs), or you skip the step or stop. In Auto mode it
  asks too (and the phone gets the "needs you" alert). The Plan shows these steps as ASKS YOU.
- A step the plan skips but Pivot does not let you skip in that work order (no Skip button, e.g. Drying (Mesh)):
  with Difference 'No' it gets the same output as Dehydration; otherwise the bot asks you for the number.
- Numbers you did fill in the form are used for the steps that are not done yet, so clear the form when resuming a
  different work order.

## The quantity rule
**Batch number**: every new work order gets it in **Remarks** (New work order and Packing tabs; blank = the bot asks).

If **Planned quantity** is blank the bot scales the BOM's own quantity by the drums you entered:
- Drums entered = the number of weights of the **first** item in the homogenizer weights.
- A BOM with "1 drum" in its name is made for 1 drum; any other BOM is made for 2 drums.
- New quantity = BOM quantity / BOM drums x drums entered (for example 2 weights on a 1-drum BOM doubles it; 3 weights
  on a 2-drum BOM is divided by 2 and multiplied by 3). It is kept exactly as calculated, no rounding.
- BOMs with "cutting" in the name follow the same rule. No weights entered means the drum count is unknown, so the BOM
  quantity is kept and the report says so. A quantity you type always wins.

## Calendar
The **Calendar** tab shows a month view of your work orders, read from Pivot's **Work Orders** list.
- **Sync from Pivot** (needs the Pivot browser open) goes straight to the Work Orders page (address in Settings, default
  `https://mcfoods.pivot-erp.com/production/workorder`) and reads the whole list in a separate browser tab, so the page you are
  working on is not disturbed. It only reads; nothing is changed in Pivot.
- A date is **green** when every work order on it is complete, **amber** when at least one is not, and plain when there is
  none. Void/cancelled work orders are ignored. The number of work orders is shown in the date.
- **Click a date** to see its work orders: number, item, status, BOM and quantity. **Load steps for this day** opens each of
  those work orders (read-only) to show the current step, for example "Mixing - In setup", and a chip per step.
- Work orders the app enters itself are added to the calendar automatically. The data is cached in
  `pivot_data/workorders.json`, so the calendar opens instantly; sync again to refresh it.
- If Sync cannot read the page it says so and saves a snapshot in the run folder: send that to Claude to adjust the reader.

## Processes and rules
- **Processes tab:** the list of steps the bot works through, in order. Type the **name** (must match the step name in Pivot,
  not case sensitive), set its **sequence** (type a number or use the arrows), tick **Optional**, and optionally a **machine
  type** (e.g. MIXER). **Import from the open work order** reads the step names and order from the work order that is open in
  the Pivot browser. A **flow chart** at the top shows the current flow and, under each step, where its output comes from.
  Click **Save processes** to keep changes.
- **Outputs for any process:** on the New work order tab, "Outputs you give yourself" lists YOUR processes, so a new process
  gets typed outputs (a number, or `Item=number` pairs) exactly like the built-in ones. In text files use `Process name: value`.
- **Rules tab:** every rule has an on/off switch and says which process name it applies to (a green tick shows when the name
  is found in your list). A rule is used only when its process name matches a process. Rules: decanting weights (with the
  per-drum cap), "BOM name contains a word" (e.g. cutting), Output = Total Pury, Output = Total Trays, Dehydration = Filling when
  Difference is No, skip when Difference is No, optional steps skipped by default, next input = previous actual output, and the
  drum quantity rule. Rename a process and update its rules' process name to match. Switch a rule off and you type that output.
- Before a run the bot compares your list with the steps on the work order in Pivot and warns about steps that are not in your
  list (they will not be run) or a different order. Changes are saved in `pivot_data/config.json` and kept by updates.

## What is in the folder
| | |
|---|---|
| `Start Pivot Bot.vbs` | starts the app (the desktop shortcut points here) |
| `Setup.bat` | first-time setup (runs by itself the first time) |
| `Create Desktop Shortcut.vbs` | puts a Pivot Bot icon on your Desktop |
| `run_app.py`, `requirements.txt` | used by the above; do not move |
| `pivot_app/` | the app itself (Python + the panel in `pivot_app/web/`) |
| `pivot_data/` | **your data**: settings, templates, runs, calendar, Pivot login. Never touched by updates |
| `scripts/` | extras: start with a console window, the old command-line version (`cli.bat`, `work_order.txt`) |
| `tools/` | only in the GitHub copy: publishing releases, building an .exe |

## Updates
Updates reach the app from a link **you** host, so nothing is installed from anywhere else.

**Publishing with GitHub (recommended).** This folder is a git repository with a GitHub Action
(`.github/workflows/release.yml`). It lives at https://github.com/muffifr/pivot-bot (must be **public** so the apps can download without logging in):
- Publish an update: `python tools/release.py 2.3.3 "What changed"` (or `tools\release.bat 2.3.3 "What changed"`).
  It sets the version, commits and pushes; GitHub tags `v2.3.3` and builds `pivot-app.zip` + `version.json` into a Release.
- Update link to paste in each app (once): `https://github.com/YOU/REPO/releases/latest/download/version.json`
- The version number must go up every time, or the apps will not offer it.

Doing it by hand instead:
1. Host the new `pivot-app.zip` you get from Claude:
   - **GitHub:** create a repository, make a Release, upload `pivot-app.zip`. The link
     `https://github.com/YOU/REPO/releases/latest/download/pivot-app.zip` always points to the newest release.
   - **Google Drive:** upload the zip, share it as "Anyone with the link", paste the share link. To publish a new version,
     replace the file's content (Manage versions) so the link stays the same.
2. In the app: **Updates** tab, paste the link, **Save link**.
3. Then **Check for updates** (or let it check when the app starts: a bar appears at the top when a newer version exists).
   **Install** downloads it, makes a backup, replaces the app's code, and restarts the app. Your data, settings, templates,
   calendar cache and Pivot login are never touched. The Pivot browser closes on restart, so open it again.
4. **Roll back** (Updates tab, Backups) restores the previous version if something is wrong.
- Optional: `python tools/make_version_json.py pivot-app.zip <zip link> "notes"` writes a `version.json` (changelog and
  checksum). Host it next to the zip and use ITS link instead.
- **Update from a file** installs a zip you downloaded, with no hosting.
- Not possible for the packaged `.exe` build (the code is inside the exe): use the Python version for updates.

## Creating items (Items tab)
Makes items on Pivot's Items page (`/items`, set in Settings) with **Add item**, from an **item template**.
1. Open the Pivot browser, go to the **Items** tab, pick a template (e.g. **Frupia**) and type the flavour (e.g. `Mango`).
2. The list shows the names it will make, e.g. `Leather Bites - Mango - Frupia (KGs)`. Press **Start**.
3. For each item it fills only **Type, Name, Category and Unit**; everything else stays as Pivot sets it.
   If an item with that name already exists, it asks you: skip, create anyway, or stop. Ask mode also asks before each Save.
- Templates (name format, type, category, items and their units) are edited on the same tab and saved in
  `pivot_data/item_templates.json` (kept by updates).

## New BOM for another flavour (BOMs tab)
1. Type the base BOM (code or name), the new flavour and the new BOM code, then **Start**.
2. The bot searches Bills of material, clicks **Duplicate** (an unsaved copy: the original never changes; it stops if the
   copy's code does not end in `-COPY`), and asks you to confirm the old flavour (it guesses from the BOM name).
3. Every component (and the production item) with the old flavour becomes the same item with the new flavour
   (`Apple Pulp` -> `Mango Pulp`). Not found exactly? It shows what Pivot has and you pick.
4. It asks the quantity of each **Mixing** input and lets you add more inputs there.
5. Code = yours, Name = old name with the flavour swapped, **Active** ticked. Version, base qty, unit, routing, dates and
   **Default** are not touched. Then **Save** and **Update cost**.

### Flavour item rules (BOMs tab)
- Some flavours use another item than the usual one, e.g. Peach uses **Peach Pulp 100kg - Drum** instead of
  "Peach Pulp - Drum", and 2 of those drums = 1 normal drum. Rule: flavour Peach, usual item `{flavour} Pulp - Drum`,
  use instead `Peach Pulp 100kg - Drum`, qty x 2 (this one is there by default).
- New BOM for Peach: the pulp line gets the 100kg item and twice the quantity. A BOM copied from Peach to another flavour
  gets the usual item back and half the quantity. Each change is listed in the run's notes.

## Packing (Packing tab)
1. Type the **flavour** (e.g. `Mango Chili`), the **pack size** (e.g. `50gm`, blank = 100gm) and the **date it was packed**
   (today by default). Optional: how much was packed and the new BOM code. The base BOM is
   **BOM-002-GCZ-100 bites to 100gm Box** (Guava Chili Zing, 100gm); you can change it.
2. The bot confirms the base flavour, then suggests the new code with the flavour letters and size swapped
   (`BOM-002-GCZ-100 bites to 100gm Box` -> `BOM-002-MC-50 bites to 50gm Box`); you confirm or type another.
   It **checks Pivot first**: if a BOM with that code or name exists, it is used and nothing new is made.
3. Otherwise it duplicates the base BOM and puts the new flavour and size in every item name (bites, inner pouch, outer
   box, production item). Items Pivot does not have yet are made first (you confirm): each is a copy of the item it
   replaces (same Type, Category, Unit; a category named after the old flavour gets the new one). New size: the bites become size + 3 g (50gm: 0.053 kg), the
   reel per pack (40gm 3 g, 50gm 3 g, 80gm 4 g, 100gm 5 g; other sizes asked), and asks the glue (suggested by weight). Code, Name, **Active**, **Save**, **Update cost**.
4. It asks how much was packed (unless you typed it) and **how many kg of bites were actually used** (unless you typed
   it), makes the work order for that BOM, quantity and date (Planned qty = packs; the BOM is for 1 pack), Save,
   Submit, Approve, Release, then runs **Inner packaging** and **Box packaging** on **MC-05** like any work order, with
   the packed quantity as the output of each. The bites used go in the bites input BEFORE Request materials (the
   requisition locks it), so the work order uses what was really weighed, not packs x (size + 3 g).
   If Pivot has not issued the materials yet, the bot waits (Start run only shows once the store has issued them).
   **Brand** (optional, e.g. `Frupia`): its name goes in every item and the BOM code (`Peach 100gm - Frupia`,
   `INNER POUCH - PEACH - FRUPIA - 100GM`, `BOM-002-P-100 bites to 100gm Box - Frupia`).
5. **Bites item** (optional): when the bites are not the flavour's usual item, e.g. `Leather Bites - Peach - Frupia`.
6. **Steps to run now**: "Only inner packaging" leaves Box packaging Pending. When the outer packing is done, open that
   work order in the Pivot browser and press **Finish open work order**: it runs the steps not done yet with the Planned
   qty as output (you confirm the number).

## WhatsApp forms (Forms tab)
Claude reads the production forms sent on WhatsApp and asks you. After your yes it writes one text file per batch in
`pivot_data/forms/`; the bot makes that work order, runs it up to the first step without a number (normally Cutting) and
goes on when the numbers are added. Same lines as the New work order text import, plus:
- `Approved: 29/12/2026 16:00`: when you said yes. The bot starts a form by itself only with this line, once per value; a
  new yes needs a new time. Without it the form is only listed (you can still press Start).
- `Cutting complete: yes`: without it the Cutting and Air drying numbers are not used.
- `Work order: WO-2026-120008`: the batch is already made, go on with that order.
- `Hold: reason`: listed, never started.

One form runs at a time. If the store has not issued the materials after 20 minutes the bot goes on with the next form
and looks again every 10 minutes. A batch that has a work order never gets a second one; when a run was cut off around
Save the form shows **check in Pivot** and waits until you type the order number or say there is none. Before it goes on
with an order the bot checks that its Remarks have the same batch number. `pivot_data/forms_status.json` has the status
and step of every batch, without quantities. The switch on the tab turns starting by itself off.

`pivot_data/materials_waiting.json` lists every requisition the bot is waiting for, in the words of the phone alert
(order, step, requisition, batch, date; no quantities), and when it was approved. Claude sends each new one once to the
store's WhatsApp chat.

## The Pivot browser (own window, or inside the app)
By default **Open Pivot browser** opens a normal, maximized browser window, like any program.
Experimental: **Pivot** tab → **Try showing it here** reopens it inside the app's Pivot tab (a live picture; your clicks,
typing and pasting go to it). **Own window** reopens it normally again. Your Pivot login is kept either way. If the
Pivot tab cannot reach the browser within 15 seconds, it reopens as its own window by itself.

## Phone alerts (ntfy)
**Settings → Phone alerts.** Install the free **ntfy** app on your phone, tap **+**, type the channel name shown in
Settings (long and random: keep it secret), Subscribe. Tick what you want: the bot needs you, waiting for materials
(reminder every 15 min, changeable), stopped with an error, finished OK. **Save and send a test alert** checks it.
Alerts go from this PC through the ntfy server to your phone.

## Home, shortcuts, History search
- **Home** (first tab): big buttons for the usual jobs (New work order, New flavour, Make items, Sync calendar), the
  browser and bot status, today's work orders (from the last calendar sync), the last run, and an update notice.
- **Keys:** Ctrl+Enter = Start (New work order, Items, BOMs; Sync on Calendar), Esc = Stop (asks first),
  Alt+1-9 = tabs in sidebar order, Ctrl+/ = the list. In the Pivot tab your keys go to Pivot.
- **History:** the search box looks inside every run's log (work order number, item, BOM, flavour, error text) and
  shows the matching line.

## Switch Ask / Auto during a run (4.6.1)
- Click **Ask me / Auto** in the top bar, or the **Ask ⇄ / Auto ⇄** button on the run bar, while a run goes on: the run
  switches at once, no need to stop it. From the phone, send `auto` or `ask` (and `mode` to see which one is on).
- Phone command `update`: installs the newest version (same as the Updates tab) and restarts the app; the phone
  gets a message before and when it is back. Not while a run, question or sync is going on.
- Phone command `restart`: restarts the app (e.g. when it got stuck), with a message when it is back.
- A question that is already open still needs an answer.

## Lighter (4.6.1)
- The app window runs without the browser's own background work (updates, sync, translate, shopping).
- The Pivot tab stops its picture while the app window is minimized.
- Settings > General: close the Pivot browser when idle for N minutes (0 = never). Login is kept.
- At start, the app keeps only the 5 newest update backups and removes debug screenshots older than 60 days (run logs stay).
- Items tab: **Copy** next to a template makes a new template from it.

## Rename items (Items tab, 4.6.1)
- **By template:** pick the template and the flavour the items have now, then a new flavour and/or another template
  (e.g. a copy with a new name format). The preview shows old -> new for each item; items are matched by item name.
- **Type a list:** one per line, `old name => new name` (or `->`, or a Tab when pasted from Excel).
- The bot searches each item, opens it (Edit), changes only the Name and saves. Not found -> skipped. If the new name
  already exists, it asks. Ask mode asks before each Save. The "Last Items run" (Undo) list follows the new names.

## Share this app (Settings)
**Settings → Share this app** makes a ready-to-send zip in your Downloads folder (the folder opens with it selected).
Tick what of your data goes in: settings + update link, process list and rules, templates, item templates, remembered
values are ticked; calendar, notes, run history, backups, your phone alert channel and your Pivot login are not.
Never included: the files that point to this PC's Python, logs. The other person unzips it and double-clicks
`Start Pivot Bot.vbs` (a `HOW TO START.txt` is inside).

## Calendar extras (4.4)
- **Sync by itself:** Settings → Calendar → every N minutes (default 30, 0 = off), only while the Pivot browser is open
  and the bot is idle.
- **Stuck work orders:** on the same step for more than N days (default 3, 0 = off) → red on Home and in the Calendar
  (red dot on the day). Optional phone alert (Settings → Phone alerts), once a day per work order.
- **Repeat:** on a calendar card, fills New work order with that one's item, BOM and quantity.

## Phone commands, daily summary, notes, week view, undo (4.5)
- **Ask from your phone:** in the ntfy app, send to your alert channel: `today`, `stuck`, `waiting`, `status`,
  `wo 110050`, `find mango`, `sync`, `help`. The app answers on the same channel within ~30 s while it runs. Only
  questions: nothing can be started or stopped from the phone. Other messages are ignored.
- **Daily summary:** Settings → Phone alerts → once a day at the time you set.
- **Materials approved:** when the bot had to wait and then goes on, your phone gets told (on by default).
- **Notes:** a note box on each work order card in the Calendar; shown on Home, searchable, in phone replies.
- **Week view:** Calendar → Week: the days as rows with each work order's item, step, stuck flag and note.
- **Undo items:** Items tab → "Last Items run" → deletes exactly the items that run created (after a confirm).

## Screen basics (4.4)
- Top bar: Ask me / Auto, 🔔 sound, the Pivot chip (grey = closed: click to open; green = open). **Stop** only shows
  while something runs; **▾** next to it has Force stop.
- The bar under it shows what is running on every tab; orange **The bot needs you** = a question is waiting
  (**Answer** opens it). In a question: 1-9 picks a numbered answer, Enter the first one, Esc = later.
- A greyed-out Start says why under it. Settings are split into sections (General, Pivot addresses, Calendar, Phone
  alerts, Share, Advanced).

## Using it
1. Click **Open Pivot browser** (top right), log into Pivot there (it remembers you).
2. New: nothing to prepare, the bot opens Pivot's new work order page (/production/workorder/new) itself. Resume: open the released work order first.
3. Fill in the form on **New work order**. The **Plan** on the right updates as you type and shows exactly what the bot will
   do, including warnings. Start stays disabled until the plan is valid and the browser is open.
4. Pick **Ask me** or **Auto** (top bar), then **Start new work order** or **Resume open work order**.
5. Watch **Live run**: step chips, the live log, and a banner with the result.

### Ask me / Auto
- **Ask me:** you confirm the plan, the header before saving, materials approval (a dialog with a "Materials approved"
  button), machine problems and BOM choices.
- **Auto:** no questions. It waits for materials approval by itself (Settings: how long and how often) and stops cleanly if
  it needs a human.

### Stop and FORCE STOP (always in the top bar, even while a question is open)
- **Stop:** finishes the click it is on (a few seconds), then stops. Safe. Use **Resume** later.
- **FORCE STOP:** kills the bot and its browser immediately. A work order may be left half-entered. Open it and use Resume.
  Click **Open Pivot browser** again afterwards.

### Other tabs
- **Templates:** save the form (e.g. one per product) and load it later.
- **History:** every run's log and debug files. **Live run > Copy report** copies the report to paste to Claude if
  something goes wrong; "Snapshot screen" saves what the browser shows for troubleshooting.
- **Settings:** Pivot address, location name, browser, auto-mode waiting, slow motion.
- Form extras: import/export your `work_order.txt`.

## Adding features later
The app is built in small parts so features can be added without touching the rest:

| To add... | Edit / add |
|---|---|
| a new rule (how outputs are computed, new sheet fields) | `pivot_app/engine.py` (`build_plan`, `parse_text_content`) |
| a new thing the bot can do in Pivot | `pivot_app/engine.py` (Playwright steps) + a `@command("name")` in `pivot_app/worker.py` |
| a new API endpoint | `@route("POST", "/api/...")` in `pivot_app/server.py` |
| something read from Pivot for the calendar | `pivot_app/calendar_reader.py` (cache: `calendar_store.py`, tab: `web/calendar.js`) |
| creating items / item templates | `pivot_app/items.py`, `web/items.js` |
| new BOM for another flavour | `pivot_app/boms.py`, `web/boms.js` |
| packing BOM + work order | `pivot_app/packing.py`, `web/packing.js` |
| phone alerts (ntfy) | `pivot_app/phone_alerts.py`, `web/phone_alerts.js` |
| the Pivot browser inside the app (Pivot tab) | `web/browser_view.js` (+ `launch` in `engine.py`) |
| how updates work | `pivot_app/updater.py` |
| the process list and rules (defaults, options) | `pivot_app/procconfig.py`, `pivot_app/web/processes.js` |
| a new tab in the panel | `App.addTab({...})` in `pivot_app/web/app.js` |
| a self-contained extra (own tab + own endpoints) | a folder in `pivot_app/plugins/` (see `plugins/README.md`, example: `plugins/notes`) |

Architecture: browser page <-> `server.py` (stdlib HTTP + live events) <-> `worker.py` (separate process that owns the
Pivot browser; it can be killed instantly) <-> `engine.py` (the automation). The engine asks questions through an `io`
object, so the same engine runs from the terminal or from the panel.

## Limits
- Tested here against an imitation of the Pivot screens, with automated checks of the panel (form, plan, dialogs, Stop,
  Force stop). Not yet used on your live Pivot beyond what we saw in your reports.
- The Windows-specific parts (killing the process tree with taskkill, opening folders) and `tools/build_exe.bat` could not be tested
  from here.
- The panel listens on 127.0.0.1 only and uses a random token, so other websites and other computers cannot control it.
