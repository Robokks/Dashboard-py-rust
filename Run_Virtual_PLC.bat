@echo off
cd /d "%~dp0"
python -m virtual_plc %*
if errorlevel 1 pause
