@echo off
setlocal
set "ROOT=%~dp0"
pushd "%ROOT%Application"
echo ============================================
echo   Starting IRA in DEBUG mode
echo   (leave this window open; errors show here)
echo ============================================
echo.
"%ROOT%Runtime\.venv\Scripts\python.exe" core\main.py
echo.
echo --------------------------------------------
echo   IRA has exited.
echo   If there is an error above, copy it and send it.
echo --------------------------------------------
pause
popd
