@echo off
setlocal EnableExtensions DisableDelayedExpansion
cd /d "%~dp0" || exit /b 1
if "%~1"=="" (
    echo Usage: Build_Patch.bat "previous-package-folder" ["new-package-folder"]
    echo Default new package: dist\Dashboard. Run Build_EXE.bat separately first.
    exit /b 2
)
set "BASE=%~1"
set "NEW=%~2"
if not defined NEW set "NEW=dist\Dashboard"
set "PY=python"
if exist ".build-venv\Scripts\python.exe" set "PY=.build-venv\Scripts\python.exe"
if not exist "dist\patch" mkdir "dist\patch" || exit /b 1
"%PY%" packaging\patch_package.py "%BASE%" "%NEW%" "dist\patch\Dashboard-Patch.zip" || exit /b 1
copy /y "Apply_Patch.bat" "dist\patch\Apply_Patch.bat" >nul || exit /b 1
copy /y "packaging\apply_patch.ps1" "dist\patch\apply_patch.ps1" >nul || exit /b 1
echo.
echo Patch created in "%CD%\dist\patch". Copy all three files to the target PC.
echo No installer or EXE was built by this script.
exit /b 0
