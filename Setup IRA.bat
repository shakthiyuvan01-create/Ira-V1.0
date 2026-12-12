@echo off
setlocal
title IRA setup
rem  One-time setup for IRA on a new Windows PC. Safe to run again at any time.
rem  Installs Python if needed, creates Runtime\.venv, installs IRA's packages
rem  and offline voice,
rem  makes the Desktop and Start menu shortcuts, and tidies the folder so only
rem  "Setup IRA", "Launch IRA" and "Install Shortcut" are left in view.
rem
rem  Nothing here uses PowerShell or VBScript: Smart App Control can block both.
set "ROOT=%~dp0"
set "PYV=%ROOT%Runtime\.venv\Scripts\python.exe"
pushd "%ROOT%"
echo ============================================
echo   IRA setup  (takes 5-15 minutes, needs internet)
echo ============================================
echo.

if exist "%PYV%" goto have_venv

echo [1/6] Looking for Python 3.11 or 3.12...
call :find_python
if defined PY goto make_venv
where winget >nul 2>nul
if errorlevel 1 goto no_python
echo       Not found. Installing Python 3.11 for this user with winget...
winget install --id Python.Python.3.11 --exact --scope user --silent --accept-package-agreements --accept-source-agreements
call :find_python
if defined PY goto make_venv

:no_python
echo.
echo   Python was not found and could not be installed automatically.
echo   Install Python 3.11 from the page that is opening now, tick
echo   "Add python.exe to PATH" on the first screen, then run Setup IRA again.
start "" "https://www.python.org/downloads/release/python-3119/"
pause
popd
exit /b 1

:make_venv
echo [2/6] Creating IRA's private Python environment...
if not exist "Runtime" mkdir "Runtime"
"%PY%" %PYARGS% -m venv "Runtime\.venv"
if not exist "%PYV%" (
  echo   Could not create the environment in Runtime\.venv.
  pause
  popd
  exit /b 1
)
goto install

:have_venv
echo [1/6] Python is ready.
echo [2/6] IRA's Python environment already exists.

:install
echo [3/6] Installing IRA's packages. This is the slow part...
"%PYV%" -m pip install --upgrade pip --disable-pip-version-check -q
"%PYV%" -m pip install -r "Application\requirements.txt" --disable-pip-version-check
if errorlevel 1 (
  echo.
  echo   Some packages failed. Scroll up to see which one, then run Setup IRA again.
  pause
  popd
  exit /b 1
)

echo [4/6] Installing the browser IRA uses for web tasks...
"%PYV%" -m playwright install chromium

echo [5/6] Downloading IRA's offline voice (Kokoro, about 330 MB)...
"%PYV%" "Application\core\kokoro_setup.py"
if errorlevel 1 (
  echo   The voice download did not finish. IRA still works with its online voice,
  echo   and will finish the download during first-run setup.
)

echo [6/6] Making the IRA shortcuts and tidying this folder...
"%PYV%" "Application\tools\make_shortcut.py"
"%PYV%" "Application\tools\tidy_folder.py"

echo.
echo ============================================
echo   Setup finished!
echo   Start IRA from the IRA icon on your Desktop or Start menu,
echo   or double-click "Launch IRA" in this folder.
echo   The first time, IRA asks for your API keys, your name and its personality.
echo ============================================
echo.
choice /c YN /n /m "Start IRA now? [Y/N] "
if not errorlevel 2 start "" "%ROOT%Runtime\.venv\Scripts\pythonw.exe" "%ROOT%Application\launch_ira.pyw"
popd
exit /b 0

rem ---------------------------------------------------------------------------
rem  Sets PY and PYARGS to a Python 3.11 or 3.12 (IRA's voice needs one of them).
:find_python
set "PY="
set "PYARGS="
set "LAUNCHER="
where py >nul 2>nul && set "LAUNCHER=py"
if not defined LAUNCHER if exist "%LOCALAPPDATA%\Programs\Python\Launcher\py.exe" set "LAUNCHER=%LOCALAPPDATA%\Programs\Python\Launcher\py.exe"
if not defined LAUNCHER if exist "%SystemRoot%\py.exe" set "LAUNCHER=%SystemRoot%\py.exe"
if defined LAUNCHER (
  "%LAUNCHER%" -3.11 -c "" >nul 2>nul && ( set "PY=%LAUNCHER%" & set "PYARGS=-3.11" & goto :eof )
  "%LAUNCHER%" -3.12 -c "" >nul 2>nul && ( set "PY=%LAUNCHER%" & set "PYARGS=-3.12" & goto :eof )
)
if exist "%LOCALAPPDATA%\Programs\Python\Python311\python.exe" set "PY=%LOCALAPPDATA%\Programs\Python\Python311\python.exe" & goto :eof
if exist "%LOCALAPPDATA%\Programs\Python\Python312\python.exe" set "PY=%LOCALAPPDATA%\Programs\Python\Python312\python.exe" & goto :eof
goto :eof
