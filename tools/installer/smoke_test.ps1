# Tests dist\PivotBot-Setup.exe on a clean Windows machine (GitHub Actions): install, bring over old data, start,
# open the Pivot browser, install an update over it, start again, uninstall (pivot_data must stay).
$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"
$root = (Resolve-Path "$PSScriptRoot\..\..").Path
$dir = "C:\pbtest"
function Check($ok, $what) { if (-not $ok) { throw "FAILED: $what" } ; Write-Host "ok   $what" }
function WaitPing($what) {
  for ($i = 0; $i -lt 90; $i++) {
    try { $r = Invoke-RestMethod "http://127.0.0.1:8765/api/ping" -TimeoutSec 2; if ($r.app -eq "pivot-bot") { Check $true "$what (v$($r.version))"; return } } catch {}
    Start-Sleep 1
  }
  if (Test-Path "$dir\pivot_data\app.log") { Get-Content "$dir\pivot_data\app.log" -Tail 40 }
  Check $false $what
}
function StopApp { Get-Process python, pythonw -ErrorAction SilentlyContinue | Where-Object { $_.Path -like "$dir\*" } | Stop-Process -Force; Start-Sleep 2 }

# an "old folder version" with settings, as 4.6+ folder versions note it
New-Item -ItemType Directory -Force "C:\oldpb\pivot_data\runs", "$env:LOCALAPPDATA\PivotBot" | Out-Null
Set-Content "C:\oldpb\pivot_data\settings.json" '{"location": "SMOKE-TEST", "update_url": "https://github.com/x/y/releases/latest/download/version.json"}'
Set-Content "C:\oldpb\pivot_data\runs\keep.txt" "old run"
Set-Content "$env:LOCALAPPDATA\PivotBot\old_app.txt" "C:\oldpb\pivot_data"

$p = Start-Process "$root\dist\PivotBot-Setup.exe" -ArgumentList "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/DIR=$dir" -Wait -PassThru
Check ($p.ExitCode -eq 0) "installer exit code 0"
foreach ($f in "python\pythonw.exe", "python\python.exe", "run_app.py", "pivot_app\server.py", "PivotBot.ico", "unins000.exe") { Check (Test-Path "$dir\$f") "installed $f" }
Check (Test-Path "$dir\browsers") "browser folder installed"
Check (-not (Test-Path "$dir\Setup.bat")) "no Setup.bat in the installed app"
Check (Test-Path "$env:APPDATA\Microsoft\Windows\Start Menu\Programs\Pivot Bot.lnk") "Start menu icon"

# first start: brings the old data over
Start-Process "$dir\python\python.exe" -ArgumentList "`"$dir\run_app.py`"", "--no-browser" -WorkingDirectory $env:TEMP
WaitPing "app starts (from another working folder)"
Check ((Get-Content "$dir\pivot_data\settings.json" -Raw) -match "SMOKE-TEST") "old settings brought over"
Check (Test-Path "$dir\pivot_data\runs\keep.txt") "old history brought over"
Check (Test-Path "$dir\pivot_data\moved_from.txt") "moved_from noted"
Check (-not (Test-Path "C:\pbtest\pivot_data\pivot_data")) "no nested pivot_data"
StopApp

# the Pivot browser works from the bundled folder (headed and headless)
$env:PLAYWRIGHT_BROWSERS_PATH = "$dir\browsers"
$code = "from playwright.sync_api import sync_playwright`nwith sync_playwright() as p:`n  for hl in (True, False):`n    b = p.chromium.launch(headless=hl); pg = b.new_page(); pg.set_content('<h1>pivot ok</h1>'); print(pg.inner_text('h1')); b.close()"
$o = & "$dir\python\python.exe" -c $code
Check (($o -join " ") -match "pivot ok pivot ok") "Chromium opens (headless + window)"
Remove-Item Env:PLAYWRIGHT_BROWSERS_PATH

# an in-app update over the installed app (same zip as a release)
New-Item -ItemType Directory -Force "$env:TEMP\pz\pivot-app" | Out-Null
git -C $root archive HEAD --format=zip -o "$env:TEMP\pz\src.zip"
Expand-Archive "$env:TEMP\pz\src.zip" "$env:TEMP\pz\pivot-app"
Compress-Archive "$env:TEMP\pz\pivot-app" "$env:TEMP\pz\pivot-app.zip"
$code = "import sys; sys.path.insert(0, r'$dir'); from pathlib import Path; from pivot_app import updater; print(updater.install_zip(open(r'$env:TEMP\pz\pivot-app.zip','rb').read(), Path(r'$dir\pivot_data')))"
& "$dir\python\python.exe" -c $code
Check ($LASTEXITCODE -eq 0) "update installs over the installed app"
Check (-not (Test-Path "$dir\Start Pivot Bot.vbs")) "update did not add the .vbs starter"
Start-Process "$dir\python\pythonw.exe" -ArgumentList "`"$dir\run_app.py`"", "--no-browser" -WorkingDirectory $dir
WaitPing "app starts after the update (pythonw, like the Start menu icon)"
StopApp

# uninstall keeps the data
$p = Start-Process "$dir\unins000.exe" -ArgumentList "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART" -Wait -PassThru
Start-Sleep 3
Check (-not (Test-Path "$dir\python")) "uninstall removed the app"
Check (Test-Path "$dir\pivot_data\settings.json") "uninstall kept pivot_data"
Write-Host "ALL GOOD"
