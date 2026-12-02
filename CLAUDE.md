
## File layout (keep it tidy)
- Root: only what the user clicks (`Start Pivot Bot.vbs`, `Setup.bat`, `Create Desktop Shortcut.vbs`), `README.md`,
  `run_app.py` and `requirements.txt`. Never move `run_app.py` or `requirements.txt`: older updaters find the package by
  `run_app.py` and install from `requirements.txt`.
- One name per feature: `pivot_app/<feature>.py` + `pivot_app/web/<feature>.js` (boms, items, calendar_*, phone_alerts).
- Extras in `scripts/`, publishing tools in `tools/` (not shipped). Moved/removed files go in `updater.OBSOLETE_FILES`.
- Run tests with their own data folder (PIVOT_APP_DATA in the scratchpad) so no `runs/` lands in the repo.
