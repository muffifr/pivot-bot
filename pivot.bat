@echo off
rem Pivot bot launcher. In this folder, open cmd and type:  pivot
cd /d "%~dp0"
where py >nul 2>nul
if %errorlevel%==0 (
  py pivot_entry.py %*
) else (
  python pivot_entry.py %*
)
if errorlevel 1 pause
