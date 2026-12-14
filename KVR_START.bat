@echo off
setlocal
cd /d "%~dp0"
title KVR RAPID FIRE - Browser Control Center
if not exist ".venv\Scripts\python.exe" (
  echo Run KVR_INSTALL.bat first.
  pause
  exit /b 1
)
if not exist "dashboard\node_modules" (
  echo Dashboard dependencies missing. Run KVR_INSTALL.bat first.
  pause
  exit /b 1
)
 echo Starting KVR RAPID FIRE M2...
 echo.
echo Confirm MetaTrader 5 is open and logged into a DEMO account.
echo M2 will refuse to scan or execute on REAL or CONTEST accounts.
echo KVR scans exactly XAUUSD, EURUSD and GBPUSD on M1.
echo A/B/C entry engines are research-only; new strategy orders are disabled in this build.
echo EXECUTION_ARMED=true does not override the A/B/C research-only execution gate.
echo.
start "KVR M2 API - DEMO ONLY" /D "%~dp0" cmd /k ".venv\Scripts\python.exe -m kvr_rapid_fire.web"
timeout /t 3 /nobreak >nul
start "KVR M2 Browser Dashboard" /D "%~dp0dashboard" cmd /k "npm run dev -- --open"
echo Dashboard: http://127.0.0.1:5173
echo API health: http://127.0.0.1:8765/api/health
echo Close the two KVR command windows to stop the application.
