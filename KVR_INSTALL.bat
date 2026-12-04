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
  echo [2/4] Missing M2 Python components. Installing into .venv...
  ".venv\Scripts\python.exe" -m pip install -e ".[mt5]"
  if errorlevel 1 goto failed
) else (
  echo [2/4] Backend and MT5 bridge already installed - skipping pip.
)
".venv\Scripts\python.exe" -c "import MetaTrader5; print('MT5 bridge ready:', MetaTrader5.__version__)"
if errorlevel 1 goto failed
if not exist ".env" (
  echo [3/4] Creating default DEMO-armed configuration...
  copy ".env.example" ".env" >nul
) else (
  echo [3/4] Preserving existing .env settings and applying DEMO auto-arming defaults.
  powershell -NoProfile -ExecutionPolicy Bypass -Command "$p='.env'; $s=Get-Content -Raw $p; foreach($k in @('TRADING_ENABLED','EXECUTION_ARMED')) { if($s -match '(?m)^'+$k+'=') { $s=[regex]::Replace($s,'(?m)^'+$k+'=.*
where npm >nul 2>nul
if errorlevel 1 (
  echo ERROR: Node.js and npm are required for the browser dashboard.
  pause
  exit /b 1
)
if not exist "dashboard\node_modules\vite\bin\vite.js" (
  echo [4/4] Dashboard dependencies missing. Installing from lockfile...
  cd dashboard
  if exist package-lock.json (
    call npm ci
) else (
    call npm install
)
  if errorlevel 1 goto failed
  cd ..
) else (
  echo [4/4] Reusing dashboard dependencies - skipping npm install.
)
echo.
echo INSTALLATION CHECK COMPLETE.
echo Existing dependencies were reused wherever available.
echo Open MetaTrader 5 and log into DERIV DEMO, then run KVR_START.bat.
echo Default execution is armed for DEMO only after the terminal confirms DEMO mode.
echo REAL and CONTEST accounts are rejected by the backend.
pause
exit /b 0
:failed
echo.
echo INSTALLATION FAILED. Review the error above and rerun KVR_INSTALL.bat.
pause
exit /b 1
,$k+'=true') } else { $s += [Environment]::NewLine+$k+'=true' } }; Set-Content -Path $p -Value $s -Encoding ascii"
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
  cd dashboard
  if exist package-lock.json (
    call npm ci
) else (
    call npm install
)
  if errorlevel 1 goto failed
  cd ..
) else (
  echo [4/4] Reusing dashboard dependencies - skipping npm install.
)
echo.
echo INSTALLATION CHECK COMPLETE.
echo Existing dependencies were reused wherever available.
echo Open MetaTrader 5 and log into DERIV DEMO, then run KVR_START.bat.
echo Default execution is armed for DEMO only after the terminal confirms DEMO mode.
echo REAL and CONTEST accounts are rejected by the backend.
pause
exit /b 0
:failed
echo.
echo INSTALLATION FAILED. Review the error above and rerun KVR_INSTALL.bat.
pause
exit /b 1
