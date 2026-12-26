@echo off
setlocal EnableExtensions DisableDelayedExpansion
cd /d "%~dp0" || exit /b 1
set "WITH_INSTALLER=0"
if /i "%~1"=="installer" set "WITH_INSTALLER=1"
if not "%~1"=="" if /i not "%~1"=="installer" (
    echo Usage: Build_EXE.bat [installer]
    exit /b 2
)
if not exist "desktop\launch.py" goto failed
if not exist "core\Cargo.toml" goto failed
if exist "config\demo-license-public.pem" (
    echo ERROR: Demo licence public key is present. Use a clean production checkout.
    exit /b 1
)
where cargo >nul 2>&1
if errorlevel 1 (
    echo ERROR: Install Rust with the x64 Windows MSVC toolchain and reopen Command Prompt.
    exit /b 1
)
if not exist ".build-venv\Scripts\python.exe" (
    echo Creating isolated Python build environment...
    where py >nul 2>&1
    if errorlevel 1 (
        python -m venv ".build-venv" || goto failed
    ) else (
        py -3.12 -m venv ".build-venv" || goto failed
    )
)
set "PY=%CD%\.build-venv\Scripts\python.exe"
"%PY%" -c "import struct,sys; assert sys.version_info[:2]==(3,12) and struct.calcsize('P')==8, 'Python 3.12 x64 required'" || goto failed
for %%I in (dashboard report_viewer data_viewer user_manager setup backup) do (
    if not exist "frontend\icons\%%I.ico" (
        echo ERROR: Missing icon %%I.ico. Update the source checkout.
        exit /b 1
    )
)
echo Installing build dependencies...
"%PY%" -m pip install -r desktop/requirements.txt pyinstaller || goto failed
echo Building bundled Rust core...
cargo build --release --locked --manifest-path core/Cargo.toml || goto failed
if not exist "core\target\release\dashboard-core.exe" goto failed

set "COMMON=--noconfirm --onedir --windowed --paths . --hidden-import sqlalchemy.dialects.mysql.pymysql --hidden-import sqlalchemy.dialects.mssql.pyodbc --hidden-import pymysql --hidden-import pyodbc --hidden-import uvicorn.logging --hidden-import uvicorn.loops.auto --hidden-import uvicorn.protocols.http.auto --hidden-import uvicorn.protocols.websockets.auto --hidden-import uvicorn.lifespan.on"
echo Building Dashboard...
"%PY%" -m PyInstaller %COMMON% --name Dashboard --icon "frontend\icons\dashboard.ico" --version-file "packaging\version_info.txt" --add-data "frontend;frontend" --add-data "config;config" --add-binary "core\target\release\dashboard-core.exe;bin" --hidden-import uvicorn.protocols.websockets.wsproto_impl --collect-submodules wsproto --collect-submodules grpc --collect-submodules google.protobuf "desktop\launch.py" || goto failed
call :viewer ReportViewer report_viewer || goto failed
call :viewer DataViewer data_viewer || goto failed
call :viewer UserManager user_manager || goto failed
echo Building independent Software Updater...
"%PY%" -m PyInstaller --noconfirm --onedir --windowed --paths . --icon "frontend\icons\setup.ico" --name SoftwareUpdater --distpath "dist\Dashboard" --add-data "frontend/icons;frontend/icons" --add-data "config;config" "desktop\software_updater.py" || goto failed
for %%F in ("dist\Dashboard\Dashboard.exe" "dist\Dashboard\ReportViewer\ReportViewer.exe" "dist\Dashboard\DataViewer\DataViewer.exe" "dist\Dashboard\UserManager\UserManager.exe" "dist\Dashboard\SoftwareUpdater\SoftwareUpdater.exe") do (
    if not exist %%F goto failed
)
if not exist "dist\Dashboard\icons" mkdir "dist\Dashboard\icons" || goto failed
copy /y "frontend\icons\backup.ico" "dist\Dashboard\icons\backup.ico" >nul || goto failed
if "%WITH_INSTALLER%"=="1" (
    call :installer || goto failed
)
echo.
echo Build completed: "%CD%\dist\Dashboard"
if "%WITH_INSTALLER%"=="1" echo Installer: "%CD%\dist\installer\Dashboard-Setup.exe"
echo Keep the complete one-directory package; do not copy only the EXE.
echo Local builds are not release-qualified. No GitHub release was changed.
exit /b 0

:viewer
echo Building %~1...
"%PY%" -m PyInstaller %COMMON% --name "%~1" --icon "frontend\icons\%~2.ico" --distpath "dist\Dashboard" --add-data "frontend;frontend" --add-data "config;config" "applications\%~2\__main__.py"
exit /b %errorlevel%

:installer
set "ISCC=%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"
if not exist "%ISCC%" set "ISCC=%ProgramFiles%\Inno Setup 6\ISCC.exe"
if not exist "%ISCC%" set "ISCC=%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe"
if exist "%ISCC%" goto compile_installer
where ISCC.exe >nul 2>&1
if errorlevel 1 (
    echo ERROR: Install Inno Setup 6 or omit the installer argument.
    exit /b 1
)
set "ISCC=ISCC.exe"
:compile_installer
echo Building installer...
"%ISCC%" "packaging\dashboard.iss" || exit /b 1
if not exist "dist\installer\Dashboard-Setup.exe" exit /b 1
exit /b 0

:failed
echo.
echo ERROR: Build failed. Review the messages above.
exit /b 1
