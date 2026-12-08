# Independent Per-Symbol Basket Harvesting

## Behaviour

KVR M2 manages each open instrument basket independently. The harvest target is fixed at **+$2.00 net per symbol**.

For each open position, the live basket calculation is:

`floating profit + position swap + opening-deal commission`

The manager sums those values only for positions with the same symbol. A symbol reaching the target enters `HARVESTING`; the MT5 adapter then attempts to close every open position for that symbol. Other symbols continue through their own basket lifecycle.

The manager verifies that no positions remain, then reconciles the complete position identifiers against MT5 deal history. Actual realised P&L is recorded as the sum of broker deal profit, commission and swap. A basket is not counted as completed until deal-history reconciliation succeeds.

## Failure handling

- Broker close rejection or transport exceptions are recorded per ticket.
- Remaining positions are retried on the next one-second monitor cycle.
- A symbol with a closed position but unavailable deal history remains `CLOSED_PENDING_RECONCILIATION`.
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
- These are hard safety ceilings in the execution engine; configuration cannot raise either ceiling.
- The engine counts existing broker positions and successful new submissions during the same scan cycle, so a batch of candidate signals cannot overrun the account-wide limit.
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
- Maximum observed spread and time to the $2 target.
- Basket hold duration and symbol.

The dashboard exposes a CSV journal export and summary metrics including win rate, average profit/loss, expectancy, profit factor, realised drawdown, average spread/slippage cost, average time to target and harvests per hour.

The research milestone is **500 completed DEMO baskets**. Until that sample is collected and analysed, the strategy has not been empirically validated. CI passing verifies code quality and regression tests; it does not substitute for MT5 terminal testing or broker execution evidence.
