@echo off
setlocal
cd /d "%~dp0"
title KVR RAPID FIRE - Installer
echo.
echo ============================================================
echo   KVR RAPID FIRE MILLION MAKER - M2 INSTALLER
echo ============================================================
echo.

where py >nul 2>nul
if errorlevel 1 (
  echo ERROR: Python Launcher was not found. Install Python 3.13 first.
  pause
  exit /b 1
)
py -3.13 --version >nul 2>nul
if errorlevel 1 (
  echo ERROR: Python 3.13 is required. M2 needs 64-bit Python 3.13 for MT5.
  pause
  exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
  echo [1/4] Creating isolated Python 3.13 environment...
  py -3.13 -m venv --system-site-packages .venv
  if errorlevel 1 goto failed
) else (
  echo [1/4] Reusing existing M2 Python environment.
)

".venv\Scripts\python.exe" -c "import struct,sys; sys.exit(0 if struct.calcsize('P') == 8 else 1)"
if errorlevel 1 (
  echo ERROR: M2 requires 64-bit Python 3.13.
  pause
  exit /b 1
)

".venv\Scripts\python.exe" -c "import fastapi,pydantic_settings,uvicorn,MetaTrader5,kvr_rapid_fire" >nul 2>nul
if errorlevel 1 (
  echo [2/4] Required backend or MT5 components are missing. Installing only missing package requirements...
  ".venv\Scripts\python.exe" -m pip install -e ".[mt5]"
  if errorlevel 1 goto failed
) else (
  echo [2/4] Backend and MT5 bridge already installed - skipping pip.
)

".venv\Scripts\python.exe" -c "import MetaTrader5,kvr_rapid_fire; print('MT5 bridge ready:', MetaTrader5.__version__)"
if errorlevel 1 goto failed

if not exist ".env" (
  echo [3/4] Creating default DEMO-armed configuration...
  copy ".env.example" ".env" >nul
  if errorlevel 1 goto failed
) else (
  echo [3/4] Preserving existing .env settings and applying DEMO arming defaults...
  powershell -NoProfile -ExecutionPolicy Bypass -Command "$p='.env'; $lines=@(Get-Content $p); foreach($k in @('TRADING_ENABLED','EXECUTION_ARMED')) { $found=$false; for($i=0; $i -lt $lines.Count; $i++) { if($lines[$i] -match ('^\s*'+$k+'\s*=')) { $lines[$i]=$k+'=true'; $found=$true } }; if(-not $found) { $lines += ($k+'=true') } }; Set-Content -Path $p -Value $lines -Encoding ascii"
  if errorlevel 1 goto failed
)

where npm >nul 2>nul
if errorlevel 1 (
  echo ERROR: Node.js and npm are required for the browser dashboard.
  pause
  exit /b 1
)
if not exist "dashboard\node_modules\vite\bin\vite.js" (
  echo [4/4] Dashboard dependencies missing. Installing from lockfile...
  pushd dashboard
  if exist package-lock.json (
    call npm ci
  ) else (
    call npm install
  )
  if errorlevel 1 (
    popd
    goto failed
  )
  popd
) else (
  echo [4/4] Reusing dashboard dependencies - skipping npm install.
)

echo.
echo INSTALLATION CHECK COMPLETE.
echo Existing dependencies were reused wherever available.
echo Open MetaTrader 5 and log into DERIV DEMO, then run KVR_START.bat.
echo Entries auto-arm only after the backend positively confirms DEMO mode.
echo REAL, CONTEST, and unknown account modes are rejected.
pause
exit /b 0

:failed
echo.
echo INSTALLATION FAILED. Review the error above and rerun KVR_INSTALL.bat.
pause
exit /b 1
