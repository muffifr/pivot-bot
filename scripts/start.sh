#!/bin/sh
# Mac/Linux: start the app.  sh scripts/start.sh
cd "$(dirname "$0")/.."
if [ ! -f .setup_done ]; then
  python3 -m pip install -q -r requirements.txt && python3 -m playwright install chromium && echo done > .setup_done || exit 1
fi
python3 run_app.py
