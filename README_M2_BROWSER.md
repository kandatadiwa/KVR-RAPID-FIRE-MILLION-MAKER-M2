# KVR RAPID FIRE — M2 Browser Control Center

## Operating contract

- DEMO account only. Startup and every scan require MT5 to report DEMO mode.
- M1 is the primary entry-analysis timeframe; only completed M1 candles are analysed.
- All visible Market Watch instruments are discovered dynamically.
- Read-only: no order submission, modification, or position-closing functionality exists.
- The $100 virtual allocation is a research allocation, separate from the broker's balance. It is not a funded MT5 account.

## One-time installation

1. Install Python 3.13 (64-bit), Node.js LTS, and MetaTrader 5.
2. Extract this project folder.
3. Double-click `KVR_INSTALL.bat` and allow it to complete.
4. Open MetaTrader 5 and sign in to the Deriv DEMO account.

The installer creates `.venv`, installs the Python package and MetaTrader5 bridge, creates `.env` if missing, installs dashboard dependencies, and builds the dashboard.

## Daily launch

Double-click `KVR_START.bat`. It starts the local FastAPI service and opens the browser dashboard at:

`http://127.0.0.1:5173`

The dashboard refreshes status every three seconds. The backend scans the full visible Market Watch universe every 20 seconds. Use **Refresh scan** for an immediate scan. Export results with **Export CSV**.

## Troubleshooting

- If the dashboard says MT5 is not connected, make sure the desktop MT5 terminal is open and logged into a DEMO account.
- If port 5173 or 8765 is already in use, close the earlier KVR process or another application using that port.
- If the Python or Node dependencies change, rerun `KVR_INSTALL.bat`.
- API health: `http://127.0.0.1:8765/api/health`
- API status: `http://127.0.0.1:8765/api/status`
- API safety contract: `http://127.0.0.1:8765/api/safety`

## Stop

Close both command windows opened by `KVR_START.bat`. This stops the API polling loop and the Vite dashboard. No broker orders are active or managed by this application.

## Important

M2 is a market-intelligence and research build, not an automated trading bot. Scores are heuristic research rankings, not validated probabilities or guarantees of profitability. Live MT5 validation and strategy research remain necessary.
