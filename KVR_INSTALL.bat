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
  echo ERROR: Python 3.13 is required. Install Python 3.13 and rerun.
  pause
  exit /b 1
)
if not exist ".venv\Scripts\python.exe" (
  echo [1/5] Creating Python 3.13 virtual environment...
  py -3.13 -m venv .venv
  if errorlevel 1 goto failed
) else (
  echo [1/5] Python environment already exists.
)
".venv\Scripts\python.exe" -c "import struct,sys; sys.exit(0 if struct.calcsize('P') == 8 else 1)"
if errorlevel 1 (
  echo ERROR: KVR requires 64-bit Python 3.13 for the MetaTrader 5 bridge.
  pause
  exit /b 1
)
echo [2/5] Updating pip...
".venv\Scripts\python.exe" -m pip install --upgrade pip
if errorlevel 1 goto failed
echo [3/5] Installing KVR backend, MT5 bridge and test tools...
".venv\Scripts\python.exe" -m pip install -e ".[dev,mt5]"
if errorlevel 1 goto failed
".venv\Scripts\python.exe" -c "import MetaTrader5; print('MetaTrader5 bridge:', MetaTrader5.__version__)"
if errorlevel 1 goto failed
if not exist ".env" (
  echo [4/5] Creating local configuration...
  copy ".env.example" ".env" >nul
) else (
  echo [4/5] Existing .env preserved.
)
echo [5/5] Installing browser dashboard dependencies...
where npm >nul 2>nul
if errorlevel 1 (
  echo ERROR: Node.js and npm are required for the browser dashboard.
  echo Install Node.js LTS, then rerun KVR_INSTALL.bat.
  pause
  exit /b 1
)
cd dashboard
call npm install
if errorlevel 1 goto failed
call npm run build
if errorlevel 1 goto failed
cd ..
echo.
echo INSTALLATION COMPLETE.
echo Next: open MetaTrader 5, log into your DERIV DEMO account, then run KVR_START.bat.
echo This build is DEMO-only. Orders remain disabled by default. DEMO market orders are available only when TRADING_ENABLED=true and EXECUTION_ARMED=true are explicitly set in .env.
pause
exit /b 0
:failed
echo.
echo INSTALLATION FAILED. Review the error above and rerun KVR_INSTALL.bat.
pause
exit /b 1
