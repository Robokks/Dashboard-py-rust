@echo off
setlocal EnableExtensions DisableDelayedExpansion
set "PATCH=%~1"
if not defined PATCH set "PATCH=%~dp0Dashboard-Patch.zip"
set "TARGET=%~2"
if not defined TARGET set "TARGET=%LOCALAPPDATA%\Programs\Dynaspede\DashboardSimulator"
set "SCRIPT=%~dp0apply_patch.ps1"
if not exist "%SCRIPT%" set "SCRIPT=%~dp0packaging\apply_patch.ps1"
if not exist "%PATCH%" (
    echo ERROR: Patch ZIP missing: "%PATCH%"
    exit /b 1
)
if not exist "%SCRIPT%" (
    echo ERROR: apply_patch.ps1 is missing.
    exit /b 1
)
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%SCRIPT%" -Patch "%PATCH%" -Target "%TARGET%"
exit /b %errorlevel%
