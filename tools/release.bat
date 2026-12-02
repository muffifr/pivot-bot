@echo off
rem Publish an update.  Usage:  tools\release.bat 2.3.3 "What changed"
cd /d "%~dp0.."
python tools\release.py %*
pause
