# Install IRA on Windows in one step, without tripping Smart App Control.
#
# Paste this into PowerShell (no admin needed):
#
#     irm https://raw.githubusercontent.com/shakthiyuvan01-create/Ira-V1.0/main/Install-IRA.ps1 | iex
#
# Why this works when double-clicking "Setup IRA.bat" doesn't:
#   Files downloaded with a browser carry the "Mark of the Web". Smart App Control
#   refuses to open .bat / .vbs / .ps1 / .lnk files that carry it, and its dialog has
#   no "Run anyway" button. This script downloads IRA itself (so nothing gets the
#   mark), runs Unblock-File over the folder anyway, and starts setup from here.
#
# Options (set before the one-liner, e.g.  $env:IRA_DIR = "D:\IRA"):
#   IRA_DIR     where to install (default: %USERPROFILE%\IRA)
#   IRA_BRANCH  which branch to download (default: main)
#
# Written to run in PowerShell's Constrained Language mode too, which Windows may
# force on when Smart App Control or App Control is on: no COM, no Add-Type, no .NET calls.

$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'   # makes Invoke-WebRequest much faster on PS 5.1

$Repo   = 'shakthiyuvan01-create/Ira-V1.0'
$Branch = if ($env:IRA_BRANCH) { $env:IRA_BRANCH } else { 'main' }
$Target = if ($env:IRA_DIR) { $env:IRA_DIR } else { Join-Path $env:USERPROFILE 'IRA' }

function Say($text, $color = 'Gray') { Write-Host $text -ForegroundColor $color }

Say ''
Say '============================================' Cyan
Say '  IRA installer' Cyan
Say "  Installing to: $Target" Cyan
Say '============================================' Cyan
Say ''

# ---- 1. Python ---------------------------------------------------------------
Say '[1/4] Checking for Python...'
$hasPy = [bool](Get-Command py -ErrorAction SilentlyContinue)
if (-not $hasPy) {
    $userLauncher = Join-Path $env:LOCALAPPDATA 'Programs\Python\Launcher'
    if (Test-Path (Join-Path $userLauncher 'py.exe')) {
        $env:Path = "$userLauncher;$env:Path"
        $hasPy = $true
    }
}
if (-not $hasPy) {
    if (Get-Command winget -ErrorAction SilentlyContinue) {
        Say '      Python not found. Installing Python 3.11 with winget (signed by Python, allowed by Smart App Control)...' Yellow
        winget install --id Python.Python.3.11 --exact --scope user --silent --accept-package-agreements --accept-source-agreements
        $userLauncher = Join-Path $env:LOCALAPPDATA 'Programs\Python\Launcher'
        $userPy311 = Join-Path $env:LOCALAPPDATA 'Programs\Python\Python311'
        $env:Path = "$userLauncher;$userPy311;$userPy311\Scripts;$env:Path"
        $hasPy = [bool](Get-Command py -ErrorAction SilentlyContinue)
    }
}
if (-not $hasPy) {
    Say ''
    Say 'Python 3.11 is needed and could not be installed automatically.' Red
    Say 'Install it from https://www.python.org/downloads/windows/ and tick "Add python.exe to PATH",' Red
    Say 'then close this window, open a new PowerShell and run the install line again.' Red
    Start-Process 'https://www.python.org/downloads/windows/'
    return
}
Say '      Python is ready.' Green

# ---- 2. Download IRA -------------------------------------------------------------
if (Test-Path (Join-Path $Target 'Application\core\main.py')) {
    Say "[2/4] IRA is already in $Target. Keeping your files and re-running setup." Yellow
} else {
    Say "[2/4] Downloading IRA ($Branch)..."
    $zip  = Join-Path $env:TEMP "ira-$Branch.zip"
    $work = Join-Path $env:TEMP "ira-extract-$PID"
    if (Test-Path $work) { Remove-Item $work -Recurse -Force }
    Invoke-WebRequest -UseBasicParsing -Uri "https://github.com/$Repo/archive/refs/heads/$Branch.zip" -OutFile $zip
    New-Item -ItemType Directory -Path $work | Out-Null
    # tar.exe ships with Windows 10/11 and is signed by Microsoft. Expand-Archive can fail
    # under Constrained Language mode, so it is only the fallback.
    if (Get-Command tar -ErrorAction SilentlyContinue) {
        & tar -xf $zip -C $work
        if ($LASTEXITCODE -ne 0) { throw 'Could not unpack the download. Run the install line again.' }
    } else {
        Expand-Archive -Path $zip -DestinationPath $work -Force
    }
    $inner = Get-ChildItem $work -Directory | Select-Object -First 1
    if (-not $inner) { throw 'The download was empty. Check your internet and run the install line again.' }
    if (Test-Path $Target) {
        # Folder exists but has no IRA in it (for example an empty folder): fill it.
        Get-ChildItem $inner.FullName -Force | Move-Item -Destination $Target -Force
    } else {
        $parent = Split-Path $Target -Parent
        if ($parent -and -not (Test-Path $parent)) { New-Item -ItemType Directory -Path $parent | Out-Null }
        Move-Item $inner.FullName $Target
    }
    Remove-Item $zip -Force -ErrorAction SilentlyContinue
    Remove-Item $work -Recurse -Force -ErrorAction SilentlyContinue
    Say '      Downloaded.' Green
}

# ---- 3. Unblock ------------------------------------------------------------------
Say '[3/4] Removing the "downloaded from the internet" mark from IRA''s files...'
Get-ChildItem $Target -Recurse -File -Force -ErrorAction SilentlyContinue | Unblock-File -ErrorAction SilentlyContinue
Say '      Done.' Green

# ---- 4. Setup --------------------------------------------------------------------
Say '[4/4] Running IRA setup (5-15 minutes)...'
Say ''
$setup = Join-Path $Target 'Setup IRA.bat'
& cmd.exe /c "`"$setup`""

Say ''
Say "IRA is installed in $Target" Green
Say 'Start it from the IRA icon on your Desktop.' Green
Say 'If Windows still blocks something, see "Smart App Control" in the README troubleshooting.' Gray
