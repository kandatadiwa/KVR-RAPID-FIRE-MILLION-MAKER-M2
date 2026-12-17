# Independent Per-Symbol Basket Harvesting

## Behaviour

KVR M2 uses two nested profit-harvest layers:

- **Per-symbol target: +$2.00 net.** Each symbol basket is independently closed when its own net floating P&L reaches the target.
- **Global portfolio target: +$5.00 net.** The global target monitors only the current combined floating net P&L across all currently open KVR positions. When that open-position net total reaches +$5.00, KVR closes every remaining KVR position across all symbols. Previously realised per-symbol harvests do not count toward this trigger.

The global target takes priority whenever it is reached. A global harvest does not wait for each individual symbol to reach $2.00. After all positions are confirmed closed and broker deal history is reconciled, the global cycle resets to zero and a new cycle begins. Actual broker-reconciled realised P&L is journalled; a close that slips below the target is recorded as such rather than reported as a $5.00 realised win.

For each open position, the live basket calculation is:

`floating profit + position swap + opening-deal commission`

For each symbol, the manager sums those values only for positions belonging to that symbol. Separately, the portfolio manager sums open-position net P&L across all currently open KVR positions; previously realised per-symbol profits are excluded. A symbol reaching the individual target enters `HARVESTING`; the MT5 adapter then attempts to close every open position for that symbol. Other symbols continue through their own basket lifecycle.

For a symbol harvest, the manager verifies that no positions remain for that symbol, then reconciles its position identifiers against MT5 deal history. For a global harvest, it verifies that no open positions remain across the account and reconciles all affected position identifiers against MT5 deal history. Actual realised P&L is recorded as the sum of broker deal profit, commission and swap. A basket is not counted as completed until deal-history reconciliation succeeds.

## Failure handling

- Broker close rejection or transport exceptions are recorded per ticket.
- Remaining positions are retried on the next one-second monitor cycle.
- A symbol with a closed position but unavailable deal history remains `CLOSED_PENDING_RECONCILIATION`.
- A global close with any rejected/remaining position stays in `CLOSE_PARTIAL_FAILURE`; remaining positions are retried.
- A fully closed global basket with unavailable deal history stays in `CLOSED_PENDING_RECONCILIATION`; no new global cycle starts until reconciliation succeeds.
- The global $5.00 trigger uses only current floating net P&L across open KVR positions. Realised profits from already-closed per-symbol baskets are excluded. Global harvest state resets only after successful close and broker reconciliation.
- New entries for that symbol are blocked until reconciliation succeeds.
- Close failures for one symbol do not abort close attempts for other symbols.
- The account is checked as DEMO before any basket management; REAL accounts are rejected.

## Direction and universe

- XAUUSD: BUY and SELL.
- Forex majors: EURUSD, GBPUSD, USDJPY, USDCHF, USDCAD, AUDUSD and NZDUSD, including broker suffixes.
- Boom instruments: BUY only.
- Crash instruments: SELL only.
- Other symbols are not eligible for automated entries.
- Opposite-direction positions on the same symbol block new entries.

## Execution switches

The sample environment keeps the arm enabled but leaves the master trading switch off:

```env
ACCOUNT_MODE=DEMO
TRADING_ENABLED=false
EXECUTION_ARMED=true
```

To start automated DEMO execution, explicitly set `TRADING_ENABLED=true` while keeping `ACCOUNT_MODE=DEMO` and `EXECUTION_ARMED=true`. The existing position sizing, risk caps, spread gate, SL and TP controls are unchanged. Never change the account mode to REAL.

The basket manager polls every second by default. The existing M1 signal scan interval is unchanged.

## Position-count limits

- Maximum simultaneous open positions across the entire account: **6**.
- Maximum simultaneous open positions per symbol: **2**.
- Per-symbol harvest target: **+$2.00 net**.
- Global portfolio harvest target: **+$5.00 net per global cycle**, including realised individual basket harvests plus current floating net P&L.
- These are hard safety ceilings in the execution engine; configuration cannot raise either ceiling.
- The engine reserves two position slots and the combined stop-risk for each setup before submitting either leg. It counts existing broker positions and successful new submissions during the same scan cycle, so a batch of candidate signals cannot overrun the account-wide limit. If the two-leg setup cannot fit within both position and risk caps, it is rejected.
- If the account already has 6 open positions, all additional entries are blocked. If a symbol already has 2, only that symbol is blocked; other eligible symbols can still be considered until the global cap is reached.

## Execution journal and research

The append-only journal is written to `data/execution_journal.jsonl` by default. It is ignored by Git and survives application restarts on the local machine.

Entry records capture:
- Signal age and signal timestamp.
- BUY/SELL direction, requested quote and actual fill.
- EMA 9/21/50 values and entry distance from EMA 9 and EMA 21 in ATR units.
- ATR, regime, score and signal close.
- Spread price, estimated spread cost and estimated slippage cost.

Completed basket records capture:
- Actual broker-reconciled realised net P&L.
- Maximum favourable and adverse basket excursion (MFE/MAE).
- Maximum observed spread and time to the $2 per-symbol target.
- Global portfolio harvest events, cycle net P&L at trigger and actual realised net P&L after all-symbol closure.
- Basket hold duration and symbol.

The dashboard exposes a CSV journal export and summary metrics including win rate, average profit/loss, expectancy, profit factor, realised drawdown, average spread/slippage cost, average time to target and harvests per hour.

The research milestone is **500 completed DEMO baskets**. Until that sample is collected and analysed, the strategy has not been empirically validated. CI passing verifies code quality and regression tests; it does not substitute for MT5 terminal testing or broker execution evidence.
