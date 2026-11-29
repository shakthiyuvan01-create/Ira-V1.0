@echo off
setlocal
set "ROOT=%~dp0"
pushd "%ROOT%Application"
echo ============================================
echo   Starting IRA
echo ============================================
echo.
"%ROOT%Runtime\.venv\Scripts\python.exe" core\main.py
echo.
echo --------------------------------------------
echo   IRA has exited.
echo --------------------------------------------
pause
popd
