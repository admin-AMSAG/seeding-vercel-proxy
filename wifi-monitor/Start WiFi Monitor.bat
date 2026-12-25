@echo off
title WiFi drop-out monitor
cd /d "%~dp0"
py -3 -c "import sys" >nul 2>&1
if not errorlevel 1 (
  py -3 wifi_monitor.py %*
  goto end
)
python -c "import sys; sys.exit(sys.version_info[0] != 3)" >nul 2>&1
if not errorlevel 1 (
  python wifi_monitor.py %*
  goto end
)
echo This needs Python, which is free and isn't installed yet.
echo Install it from https://www.python.org/downloads/
echo then double-click this file again.
:end
echo.
pause
