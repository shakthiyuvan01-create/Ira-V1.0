@echo off
setlocal
rem  Starts IRA with a window that shows every message and error.
rem  Use it when IRA won't open: copy the last lines of the window and send them.
for %%I in ("%~dp0..\..") do set "ROOT=%%~fI"
pushd "%ROOT%\Application"
echo ============================================
echo   Starting IRA in DEBUG mode
echo   (leave this window open; errors show here)
echo ============================================
echo.
set PYTHONUTF8=1
"%ROOT%\Runtime\.venv\Scripts\python.exe" core\main.py
echo.
echo --------------------------------------------
echo   IRA has exited.
echo   If there is an error above, copy it and send it.
echo --------------------------------------------
pause
popd
