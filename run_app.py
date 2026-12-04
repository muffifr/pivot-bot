"""Starts the Pivot Bot app.   python run_app.py     (--worker is for internal use only)"""
import os
import sys
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))      # the installed app's Python does not add it by itself
from pivot_app import installed                                # noqa: E402  (standard library only)

installed.setup_env()                                          # installed app: its own data folder and browser


def _data_dir():
    d = os.environ.get("PIVOT_APP_DATA")
    p = Path(d) if d else (Path(sys.executable).parent if getattr(sys, "frozen", False) else Path.cwd()) / "pivot_data"
    p.mkdir(parents=True, exist_ok=True)
    return p


def _message(title, text):
    if sys.platform.startswith("win"):
        try:
            import ctypes
            ctypes.windll.user32.MessageBoxW(0, text, title, 0x10)
        except Exception:
            pass


if __name__ == "__main__":
    worker = "--worker" in sys.argv
    if not worker and (sys.stdout is None or sys.stderr is None or sys.executable.lower().endswith("pythonw.exe")
                       or getattr(sys, "frozen", False)):
        # started without a console window: keep a log file instead of printing
        log = open(_data_dir() / "app.log", "a", encoding="utf-8", buffering=1)
        sys.stdout = sys.stderr = log
    if not worker:
        try:
            moved = installed.first_start(_data_dir())
            if moved:
                print("Brought over the data of the old Pivot Bot folder:", moved, flush=True)
            installed.note_location(_data_dir())
        except Exception:
            traceback.print_exc()
    try:
        if worker:
            from pivot_app.worker import main
        else:
            from pivot_app.server import main
        main()
    except SystemExit:
        raise
    except Exception:
        err = traceback.format_exc()
        try:
            with open(_data_dir() / "app.log", "a", encoding="utf-8") as f:
                f.write(err + "\n")
        except Exception:
            pass
        if not worker:
            _message("Pivot Bot could not start", err[-900:] + "\n\nDetails are in pivot_data\\app.log")
        raise
