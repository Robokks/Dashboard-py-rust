@echo off
setlocal EnableExtensions DisableDelayedExpansion
title Dashboard - Local build and install
cd /d "%~dp0" || goto failed

echo ============================================================
echo                Dashboard - Build and Install
echo ============================================================
echo Build from the current source checkout.
echo Close Dashboard and its separate viewer windows before installing.
echo.
if not exist "Build_EXE.bat" goto missing_builder

call "%~dp0Build_EXE.bat" installer
if errorlevel 1 goto failed

set "SETUP=%~dp0dist\installer\Dashboard-Setup.exe"
if not exist "%SETUP%" goto failed

echo.
echo Build completed. Opening the installation wizard...
echo Choose the destination folder in the wizard.
echo Your existing application data folder is not changed.
echo.
start "" /wait "%SETUP%"
if errorlevel 1 goto installer_failed

echo.
echo Installation completed.
pause
exit /b 0

:missing_builder
echo ERROR: Run this BAT from the Dashboard-py-rust repository root.
goto failed

:installer_failed
echo.
echo Installer returned an error or was cancelled.
pause
exit /b 1

:failed
echo.
echo Build or installer preparation failed. Review the messages above.
pause
exit /b 1
