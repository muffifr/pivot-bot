@echo off
rem OPTIONAL and UNTESTED: builds dist\PivotBot\PivotBot.exe (a window, no console, no Python needed to run it).
rem Run it once on a Windows PC that has Python. The Chromium browser still has to be installed once:
rem   py -m playwright install chromium
cd /d "%~dp0.."
py -m pip install -r requirements.txt pyinstaller || goto fail
py -m PyInstaller --noconfirm --onedir --noconsole --name PivotBot --icon "pivot_app\web\icon.ico" ^
  --add-data "pivot_app\web;pivot_app\web" --add-data "pivot_app\plugins;pivot_app\plugins" ^
  --collect-all playwright run_app.py || goto fail
echo Built: dist\PivotBot\PivotBot.exe
pause
goto end
:fail
echo Build failed.
pause
:end
