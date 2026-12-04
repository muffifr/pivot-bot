# Builds dist\PivotBot-Setup.exe on Windows: a Python of its own (embeddable), the packages, the Pivot browser and
# the app files, wrapped by Inno Setup. Used by the release workflow; also works by hand:
#   powershell -ExecutionPolicy Bypass -File tools\installer\build.ps1
param([string]$PyVer = "3.12.8")
$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"
function Run { & $args[0] $args[1..($args.Count - 1)]; if ($LASTEXITCODE) { throw "Failed ($LASTEXITCODE): $args" } }

$root = (Resolve-Path "$PSScriptRoot\..\..").Path
$out = Join-Path $root "build\PivotBot"
$tmp = Join-Path $root "build\tmp"
if (Test-Path "$root\build") { Remove-Item -Recurse -Force "$root\build" }
New-Item -ItemType Directory -Force $out, $tmp | Out-Null
$ver = [regex]::Match((Get-Content "$root\pivot_app\__init__.py" -Raw), '__version__\s*=\s*"([^"]+)"').Groups[1].Value
Write-Host "Pivot Bot $ver, Python $PyVer"

# 1. Python of its own
Invoke-WebRequest "https://www.python.org/ftp/python/$PyVer/python-$PyVer-embed-amd64.zip" -OutFile "$tmp\py.zip"
Expand-Archive "$tmp\py.zip" "$out\python"
$pth = (Get-ChildItem "$out\python\python*._pth")[0].FullName
$lines = (Get-Content $pth) -replace '^#\s*import site', 'import site'
Set-Content $pth ($lines + '..')                # .. = the app folder, so "import pivot_app" works
Invoke-WebRequest "https://bootstrap.pypa.io/get-pip.py" -OutFile "$tmp\get-pip.py"
Run "$out\python\python.exe" "$tmp\get-pip.py" --no-warn-script-location -q
Run "$out\python\python.exe" -m pip install --no-warn-script-location -q -r "$root\requirements.txt"

# 2. the Pivot browser (Playwright's Chromium), kept inside the app folder
$env:PLAYWRIGHT_BROWSERS_PATH = "$out\browsers"
Run "$out\python\python.exe" -m playwright install chromium

# 3. the app files (what is committed, like the update zip)
Run git -C $root archive HEAD --format=zip -o "$tmp\src.zip"
Expand-Archive "$tmp\src.zip" "$tmp\src"
foreach ($p in "pivot_app", "scripts", "run_app.py", "requirements.txt", "README.md") { Copy-Item -Recurse "$tmp\src\$p" $out }
Copy-Item "$root\pivot_app\web\icon.ico" "$out\PivotBot.ico"

# 4. the installer
$iscc = @("${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe", "$env:ProgramFiles\Inno Setup 6\ISCC.exe") | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $iscc) { Run choco install innosetup -y --no-progress; $iscc = "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe" }
Run $iscc /Q "/DMyVersion=$ver" "/DSrc=$out" "$root\tools\installer\PivotBot.iss"
Get-Item "$root\dist\PivotBot-Setup.exe" | Format-List Name, Length
