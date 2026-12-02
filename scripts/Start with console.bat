@echo off
rem Same app, but WITH a console window (useful if something does not start: you can read the messages).
cd /d "%~dp0.."
set PY=python
where py >nul 2>nul && set PY=py
if not exist .setup_done call Setup.bat
%PY% run_app.py
if errorlevel 1 pause
