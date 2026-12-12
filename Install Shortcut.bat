@echo off
setlocal
rem  Puts an IRA icon on the Desktop and in the Start menu.
rem  Run it again if you moved the IRA folder or the icon stopped working.
rem
rem  Uses Python (signed by the Python Software Foundation) instead of PowerShell or
rem  VBScript, because Smart App Control can block both. The shortcut opens the
rem  signed pythonw.exe, so Smart App Control allows the icon too.
set "ROOT=%~dp0"
set "PYV=%ROOT%Runtime\.venv\Scripts\python.exe"
if exist "%PYV%" goto make
echo.
echo   IRA isn't set up on this PC yet.
echo   Double-click "Setup IRA" first. It makes the shortcut for you.
echo.
pause
exit /b 1
:make
echo Creating the IRA shortcuts...
"%PYV%" "%ROOT%Application\tools\make_shortcut.py"
if errorlevel 1 (
  echo.
  echo   The shortcut could not be created. The reason is printed above.
  echo   Running Setup IRA again usually fixes it.
  pause
  exit /b 1
)
"%PYV%" "%ROOT%Application\tools\tidy_folder.py" --hide-only >nul 2>nul
echo.
echo   Done! Your IRA icon is on the Desktop and in the Start menu.
echo.
pause
