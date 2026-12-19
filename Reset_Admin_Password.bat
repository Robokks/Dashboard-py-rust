@echo off
setlocal EnableExtensions DisableDelayedExpansion
cd /d "%~dp0" || goto failed
title Dashboard - Offline Admin Password Recovery
if not exist "desktop\security\reset_admin.py" (
    echo Place this BAT in the updated Dashboard-py-rust source folder.
    goto failed
)
if exist ".build-venv\Scripts\python.exe" (
    ".build-venv\Scripts\python.exe" -m desktop.security.reset_admin
) else if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" -m desktop.security.reset_admin
) else (
    py -3.12 -m desktop.security.reset_admin
)
set "RESULT=%ERRORLEVEL%"
echo.
pause
exit /b %RESULT%
:failed
pause
exit /b 1
