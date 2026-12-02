@echo off
rem The old command-line version (see README.md in this folder). In this folder, open cmd and type:  cli
cd /d "%~dp0"
set PYTHONPATH=%~dp0..
where py >nul 2>nul
if %errorlevel%==0 (
  py -m pivot_app.cli %*
) else (
  python -m pivot_app.cli %*
)
if errorlevel 1 pause
