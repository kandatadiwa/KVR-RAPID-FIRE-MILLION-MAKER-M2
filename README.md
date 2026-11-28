# KVR RAPID FIRE — MILLION MAKER (M2 Market Intelligence)

Python 3.13 + MetaTrader 5 read-only market intelligence, with a React/TypeScript dashboard shell.

## M1 safety boundary (retained)
- DEMO account required; REAL, CONTEST, and unknown account modes are rejected.
- `TRADING_ENABLED=false` is mandatory.
- No order submission, modification, or closure functions exist in the adapter.
- The $100 virtual allocation is independent of the broker's actual account balance.

## M2 scope
- Dynamically discovers every visible Market Watch symbol.
- Retrieves closed M1 candles (the currently forming candle is excluded).
- Reads contract/tick/volume specifications and current bid/ask.
- Rejects disabled/close-only symbols, invalid specifications, missing data, insufficient history, and excessive spread relative to ATR.
- Calculates EMA 9/21/50, ATR(14), directional alignment, a simple market-regime classification, and a transparent 0–100 opportunity score.
- Ranks all assessed symbols; eligibility is separate from ranking.
- Continues scanning if an individual symbol returns an error.

## Important interpretation
M2 is an intelligence and research layer, not a signal guarantee. The initial spread/ATR threshold (15%) is a configurable research filter, not a proven optimum. The EMA/ATR scoring model requires historical validation and must not be interpreted as evidence of profitability. All instruments are scanned, but only symbols passing data, specification, spread, trend, and regime checks are marked eligible.

## Setup (PowerShell)
```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -e ".[dev,mt5]"
Copy-Item .env.example .env
```

Edit `.env` only for local settings such as MT5 terminal path. Log in through the MT5 desktop terminal; do not store passwords in `.env`.

## Run M2 scanner
```powershell
python -m kvr_rapid_fire
```

## Run tests
```powershell
pytest
```

## M2 settings
- `ACCOUNT_MODE=DEMO` (mandatory)
- `TRADING_ENABLED=false` (mandatory)
- `VIRTUAL_CAPITAL_USD=100.00` (displayed allocation only; not broker balance)
- `M1_BARS=300` (closed M1 bars requested per symbol)
- `MAX_SPREAD_ATR_FRACTION=0.15` (configurable initial filter)
- `MIN_TICK_AGE_SECONDS=120` (reject ticks older than this threshold)

## M2 limitations / next hardening
- The first scoring model is deliberately transparent and rule-based; it is not statistically validated.
- Broker-specific session calendars, tick-value currency conversion, margin estimates, and volume-aware hypothetical risk sizing require further work before virtual trade sizing is enabled.
- The dashboard is still a static shell and is not yet connected to the scanner API.
- The application is read-only and must remain so throughout M2.


## M2 Browser Control Center

See `README_M2_BROWSER.md`. Run `KVR_INSTALL.bat` once, then open MetaTrader 5 on a DEMO account and double-click `KVR_START.bat` to launch the browser dashboard. The service remains read-only.
