@echo off
title Pivot Bot - first-time setup
cd /d "%~dp0"
echo Setting up Pivot Bot. This happens once and takes a few minutes.
echo Please keep this window open until it closes by itself.
echo.
set PY=python
where py >nul 2>nul && set PY=py
%PY% -m pip install -q -r requirements.txt || goto fail
%PY% -m playwright install chromium || goto fail
%PY% -c "import sys,os;print(os.path.join(os.path.dirname(sys.executable),'pythonw.exe'))" > .pythonw || goto fail
echo done> .setup_done
echo.
echo Setup finished. Starting Pivot Bot...
timeout /t 3 >nul
exit /b 0
:fail
echo.
echo Setup failed. Make sure Python 3.10 or newer is installed from python.org
echo with "Add python.exe to PATH" ticked, then try again.
pause
exit /b 1
