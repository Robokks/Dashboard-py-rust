@echo off
setlocal
cd /d "%~dp0"
git branch --show-current | findstr /x /c:"development/v2" >nul
if errorlevel 1 (
  echo This launcher must run from the development/v2 branch.
  pause
  exit /b 1
)
set "DASHBOARD_V2_DEV=1"
set "DASHBOARD_DATA=%LOCALAPPDATA%\Dynaspede\DashboardV2Development\data"
set "DASHBOARD_DATA_LAYOUT=auto"
set "DASHBOARD_PROFILE=seal-press-demo"
set "DASHBOARD_PROFILE_DIR="
set "DASHBOARD_DB_BACKEND=sqlite"
set "DASHBOARD_DATABASE_URL="
set "DASHBOARD_REPORT_DATABASE_URL="
set "DASHBOARD_VIRTUAL_PLC=0"
set "DASHBOARD_CORE="
python -m desktop.launch
if errorlevel 1 pause
endlocal
