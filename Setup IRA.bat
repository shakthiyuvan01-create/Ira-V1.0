@echo off
setlocal
rem  One-time setup for IRA on a new Windows PC.
rem  Creates Runtime\.venv, installs everything IRA needs, then makes a desktop shortcut.
set "ROOT=%~dp0"
pushd "%ROOT%"
echo ============================================
echo   IRA setup  (takes 5-15 minutes, needs internet)
echo ============================================
echo.

where py >nul 2>nul
if errorlevel 1 (
  echo Python was not found.
  echo Install Python 3.11 from https://www.python.org/downloads/windows/
  echo and tick "Add python.exe to PATH" on the first screen. Then run this again.
  start "" "https://www.python.org/downloads/windows/"
  pause
  exit /b 1
)

if not exist "Runtime" mkdir "Runtime"
if not exist "Runtime\.venv\Scripts\python.exe" (
  echo [1/4] Creating IRA's private Python environment...
  py -3.11 -m venv Runtime\.venv 2>nul || py -3 -m venv Runtime\.venv
  if errorlevel 1 ( echo Could not create the environment. & pause & exit /b 1 )
) else (
  echo [1/4] Python environment already exists.
)

echo [2/4] Installing IRA's packages (this is the slow part)...
"Runtime\.venv\Scripts\python.exe" -m pip install --upgrade pip
"Runtime\.venv\Scripts\python.exe" -m pip install -r Application\requirements.txt
if errorlevel 1 ( echo. & echo Some packages failed. Scroll up to see which one, then run this again. & pause & exit /b 1 )

echo [3/4] Installing the browser IRA uses for web tasks...
"Runtime\.venv\Scripts\python.exe" -m playwright install chromium

echo [4/4] Creating the desktop shortcut...
call "%ROOT%Install IRA Shortcut.bat" <nul

echo.
echo ============================================
echo   Setup finished!
echo   Double-click "Launch IRA (debug).bat" the first time.
echo   IRA will ask for your API keys, Ollama, your name and personality.
echo ============================================
pause
popd
