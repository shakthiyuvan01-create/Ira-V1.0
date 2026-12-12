<#
  Build IRA.exe and IRA-Setup.exe on a Windows PC (the same steps CI runs).

  Run from the repository root in PowerShell:
      powershell -ExecutionPolicy Bypass -File packaging\windows\build.ps1

  Needs Python 3.11 (64-bit) and Inno Setup 6 (https://jrsoftware.org/isdl.php).
  Output:
      dist\IRA\IRA.exe               the app folder (portable)
      dist\installer\IRA-Setup.exe   the installer
#>
param(
    [string]$Version = "1.0.0",
    [switch]$SkipInstall,
    [switch]$SkipInstaller
)
$ErrorActionPreference = "Stop"
$Root = Resolve-Path (Join-Path $PSScriptRoot "..\..")
Set-Location $Root

$env:IRA_VERSION = $Version
$env:IRA_COMMIT = (git rev-parse HEAD 2>$null)
$env:PYTHONUTF8 = "1"

$Venv = Join-Path $Root "build\venv"
if (-not (Test-Path "$Venv\Scripts\python.exe")) {
    Write-Host "Creating build environment..."
    py -3.11 -m venv $Venv
}
$Py = "$Venv\Scripts\python.exe"

if (-not $SkipInstall) {
    & $Py -m pip install --upgrade pip wheel
    & $Py -m pip install -r Application\requirements.txt
    & $Py -m pip install -r packaging\windows\requirements-build.txt
}

& $Py packaging\windows\fetch_models.py
& $Py -m PyInstaller --noconfirm --clean --distpath dist --workpath build\pyinstaller packaging\windows\ira.spec
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed" }

Write-Host "Self-test..."
$p = Start-Process -FilePath "dist\IRA\IRA.exe" -ArgumentList "--selftest", "$Root\build\selftest.txt" -Wait -PassThru
Get-Content "$Root\build\selftest.txt"
if ($p.ExitCode -ne 0) { throw "Self-test failed" }

if (-not $SkipInstaller) {
    $Iscc = (Get-Command iscc.exe -ErrorAction SilentlyContinue).Source
    if (-not $Iscc) { $Iscc = "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe" }
    & $Iscc "/DAppVersion=$Version" packaging\windows\ira.iss
    if ($LASTEXITCODE -ne 0) { throw "Inno Setup failed" }
    Write-Host "Installer: dist\installer\IRA-Setup.exe"
}
