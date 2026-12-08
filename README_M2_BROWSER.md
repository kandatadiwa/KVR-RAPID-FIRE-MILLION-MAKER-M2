# KVR RAPID FIRE — M2 Browser Control Center

## Operating contract

- DEMO account only. Startup and every scan require MT5 to report DEMO mode.
- M1 is the primary entry timeframe: completed M1 candles determine direction and structural SL/TP, completed M5 EMA9/EMA21 confirms direction, and M15 remains observational context.
- The live trading scanner discovers Market Watch dynamically, then filters to Gold, the seven forex majors and Deriv synthetic indices; Boom is BUY-only and Crash is SELL-only.
- DEMO order entry is armed by default after MT5 confirms a DEMO account. REAL, CONTEST, and unknown account modes are always rejected.
- A fresh symbol setup opens exactly three broker-minimum-volume positions. Same-direction pyramid continuations add exactly one position per new qualifying M1 signal; there is no fixed pyramid-level cap.
- Each position is rejected if estimated stop risk exceeds $4. The account-wide combined open stop-risk ceiling remains $15, so new pyramid entries are blocked when the remaining risk budget is insufficient.
- KVR-owned positions are harvested at +$30 account-currency floating P/L. ATR trailing remains disabled unless explicitly enabled.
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

The dashboard refreshes status every three seconds. The backend scans the approved live trading universe every 20 seconds: Gold and forex majors first, then Boom, Crash and other Deriv synthetics. Use **Refresh scan** for an immediate scan. Export results with **Export CSV**.


## Historical M1 research backtest

After the dashboard reports **CONNECTED · DEMO ONLY**:

1. In **Historical M1 Research Backtest**, choose a symbol from the visible Market Watch universe.
2. Enter round-trip spread and commission assumptions in basis points.
3. Enter slippage per side in basis points. The model charges this once on entry and once on exit.
4. Select **Run historical backtest**.
5. Review gross mean return, estimated net mean return, net win rate, and the trade journal.
6. Select **Export journal CSV** to save all returned trades.

The default research configuration is EMA 9/21/50, a five-bar holding period, and up to 5,000 closed M1 bars. The final 30% of the available history is the test window; earlier bars are used only to warm the indicators. A signal is formed at a completed candle close, entry is at the next candle open, and exit is at the close after the holding period. Trades are non-overlapping.

The dashboard sends the supplied cost assumptions to `POST /api/research/backtest/{symbol}`. The endpoint rechecks DEMO mode and visible Market Watch membership before requesting history. It cannot place, modify, or close orders.

**Important:** This is simplified OHLC research, not a broker fill simulator. Costs are assumptions, not verified Deriv charges. Stops, take-profits, variable spreads, financing/swaps, market impact, latency, leverage, and position sizing are not modelled. Historical metrics are not a promise of future performance.

## Troubleshooting

- If the dashboard says MT5 is not connected, make sure the desktop MT5 terminal is open and logged into a DEMO account.
- If port 5173 or 8765 is already in use, close the earlier KVR process or another application using that port.
- If the Python or Node dependencies change, rerun `KVR_INSTALL.bat`.
- API health: `http://127.0.0.1:8765/api/health`
- API status: `http://127.0.0.1:8765/api/status`
- API safety contract: `http://127.0.0.1:8765/api/safety`

## Stop safely

Closing both command windows opened by `KVR_START.bat` stops the API polling loop,
the basket manager, and the Vite dashboard. **It does not close broker positions.**
Any open MT5 positions remain open at Deriv and will no longer receive KVR's
automated management after the service stops. Before stopping, inspect the MT5
terminal, confirm every KVR-owned position has an acceptable broker-side stop,
and manually manage or close positions if required. Never assume stopping the
dashboard closes trades.

## Important

M2 combines market intelligence, historical research, and an optional DEMO-only execution path. The opportunity score and pullback-breakout trigger are heuristic and are not validated probabilities or guarantees of profitability. Keep execution disabled while validating the strategy on broker DEMO data.


## Live trading asset restrictions

- Gold (XAUUSD / GOLD): BUY and SELL.
- Forex majors (EURUSD, GBPUSD, USDJPY, USDCHF, USDCAD, AUDUSD, NZDUSD): BUY and SELL.
- Deriv Boom indices: BUY only.
- Deriv Crash indices: SELL only.
- Other Deriv synthetic indices: BUY and SELL.
- Ambiguous mixed/flip products, crypto, forex crosses, unrelated CFDs and non-Deriv instruments are excluded.

The execution engine independently revalidates each instrument and direction before processing any order candidate.
## Full Market Watch research batch

The **Full Market Watch research** section runs the historical backtest for
every visible Market Watch symbol. Enter each instrument's own round-trip spread,
round-trip commission, and per-side slippage assumptions. The inputs are
intentionally blank until you provide them; symbols without all three values are
reported as skipped. One symbol's history failure does not interrupt the other
backtests. Review the consolidated gross/net metrics and per-symbol status table.


## Full Market Watch empirical validation

Use the **Full Market Watch empirical validation** panel to enter explicit
spread, commission, and slippage assumptions for every instrument you want to
include. Run the suite to receive per-symbol history audits, BUY/SELL-separated
baseline metrics, five-configuration EMA stability results, and walk-forward
folds where the trade sample permits. A missing assumption is a skipped symbol;
a history or research failure is isolated to that symbol. No costs are inferred
or copied from another asset. This feature is DEMO-only and READ-ONLY.


### M1 history depth

The empirical validation panel requests 50,000 closed M1 bars per symbol by
default (up to 100,000 via the API). Results show how many bars MT5 actually
returned and the elapsed history span. If fewer bars are returned, the report
warns that terminal history is shorter than requested. In MT5, check **Tools →
Options → Charts → Max bars in chart** and set it to at least 100,000; the broker
must also provide the historical candles.

## Optional DEMO automatic execution

The live trading scanner is restricted to Gold (BUY/SELL), the seven forex majors (BUY/SELL), Deriv Boom indices (BUY only), Deriv Crash indices (SELL only), and other Deriv synthetic indices (BUY/SELL). Ambiguous mixed/flip products, crypto, forex crosses, unrelated CFDs and non-Deriv instruments are excluded. The execution engine repeats the whitelist and direction checks immediately before order processing. When armed in local .env on a verified DEMO account, each completed scan cycle can submit orders only for an approved instrument with a confirmed setup. The setup requires EMA 9/21/50 alignment, a previous closed candle pulling back to EMA9/EMA21, and the latest completed candle breaking the previous candle high/low in the trend direction. Entries use current ask/bid, a recent five-bar structural stop plus ATR buffer, and a 2R target.

Execution auto-arms after MT5 positively confirms `trade_mode=DEMO`; `ACCOUNT_MODE=DEMO`, `TRADING_ENABLED=true`, and `EXECUTION_ARMED=true` are the defaults.

Fixed-dollar account-currency limits default to $4 maximum stop risk per position, $15 total open stop risk across the account, and a maximum of three concurrent positions per instrument. These are loss-at-stop ceilings, not rules to close a position after a small adverse move; the structurally justified stop remains in place. The broker minimum lot must fit the per-entry cap; otherwise the trade is rejected. All account positions are included in aggregate exposure checks, and any position without a verifiable stop blocks new entries. Orders are pre-checked with MT5 before submission. This is experimental DEMO automation, not evidence of a profitable edge; verify risk amounts and broker contract calculations in your DEMO terminal before arming.


## Raw DEMO M1 market-data export

The Historical M1 Research Backtest panel includes **Export raw DEMO M1
history**. It calls the read-only endpoint
`POST /api/research/market-data/{symbol}`, rechecks DEMO account mode and
visible Market Watch membership, and exports up to 100,000 closed M1 bars.
The CSV includes OHLC, tick volume, broker-reported per-bar spread points,
real volume, the selected symbol's contract metadata, the UTC history window,
and an OHLC/timestamp integrity audit.

The export excludes the currently forming candle. It does not invent
commission or slippage: those fields are explicitly marked as not captured.
The broker's bar spread points are not a tick-by-tick executable spread series.
Provide instrument-specific commission and slippage assumptions separately
before interpreting net performance. The export is local DEMO data and does
not submit, modify, or close broker orders.

The dashboard export can be independently checked before research ingestion. Preserve the original CSV and run:

```powershell
python scripts/audit_demo_market_data_export.py "C:\path\to\KVR_M2_DEMO_M1_XAUUSD.csv"
```

The command writes a companion `.audit.json` with the source SHA-256, independently recomputed OHLC/timestamp checks, a comparison against the exporter audit, elapsed gaps, and descriptive spread-point statistics. It never repairs, fills, deduplicates, or reorders bars. A `PASS_INTEGRITY_WITH_REVIEWABLE_TIME_GAPS` result still requires review of the timestamps; gaps are not automatically classified as missing market bars. Commission and slippage remain uncaptured.

## Causal M1 feature dataset export

In the Historical M1 Research Backtest panel, select a Market Watch instrument,
set the target horizon in M1 bars, and choose **Export causal feature dataset**.
The dashboard downloads a CSV containing causal predictors and future-return
labels for downstream research.

Predictors use only completed candles at or before the row timestamp. The
`forward_return` and `label_end_time` columns describe a future outcome and
must not be used as live predictors. The default warm-up is 50 bars and the
default target horizon is five bars. This export is read-only and requires a
connected DEMO account and a symbol visible in Market Watch.


## Predictive Intelligence baseline

The research dashboard provides **Train predictive baseline** for a selected
visible Market Watch instrument. It uses a deterministic, standardized logistic
regression classifier over the causal M1 feature dataset; it does not add a
third-party ML dependency.

The evaluation is strictly chronological:
1. Feature scaling and model fitting use the training partition only.
2. A fixed candidate set of confidence thresholds is compared using
   non-overlapping, cost-adjusted validation trades only.
3. The selected threshold is applied once to the untouched test partition.
4. Test classification metrics and gross/net non-overlapping trade metrics are
   reported separately.

The embargo must be at least the forward-label horizon. Explicit instrument
spread, commission, and slippage assumptions are required. The classifier
predicts whether the future close-to-close return is positive; SELL returns are
the inverse of the long-direction target. A `RESEARCH_CANDIDATE` status is only
a research gate requiring sufficient test trades, positive mean net return,
and balanced accuracy above 50%. It is not proof of a durable edge and never
authorizes order execution. The endpoint is DEMO-only and read-only:
`POST /api/research/model/{symbol}`.


## Full Market Watch predictive intelligence batch

The dashboard's **Run full Market Watch predictive batch** action calls
`POST /api/research/model-all`. It enumerates every currently visible MT5
Market Watch instrument and independently builds causal M1 features, fits a
standardized logistic baseline, selects a confidence threshold on that
instrument's validation partition, and evaluates the selected threshold on
its untouched chronological test partition.

Supply spread, commission, and slippage assumptions in the existing per-symbol
cost table. No assumptions are copied between instruments. Instruments without
all three explicit cost values are reported as `SKIPPED`; an instrument's
history or model failure is reported as `FAILED` without aborting the remaining
universe. The response includes universe, completed, research-candidate,
skipped, and failed counts plus per-symbol classification and cost-adjusted
trade metrics.

The batch is sequential against the local MT5 adapter to avoid concurrent
terminal history requests. It is DEMO-only and READ-ONLY; it does not place,
modify, or close orders. A research candidate is not a live trading signal or
proof of durable profitability.


## M2 cross-asset portfolio intelligence

The full Market Watch predictive batch adds a cross-asset intelligence report.
Instrument ranking is based only on per-instrument validation threshold results
(validation net mean return, with validation trade count as a tie-breaker).
Untouched test-period trades are excluded from ranking and threshold choice.

The redundancy diagnostic is calculated only after each instrument model and
threshold are frozen. It aligns net test trade returns on exact M1 signal
timestamps, uses zero when a symbol has no trade at a timestamp, and reports
pairwise Pearson correlation only when the aligned union reaches the minimum
observation count. Correlation is descriptive strategy-return overlap; it does
not establish causality or prove diversification.

The report does not calculate portfolio weights, recommend live allocation,
or authorize orders. It is research-only and inherits the DEMO-only, READ-ONLY
contract of `POST /api/research/model-all`.


## M2 synchronized held-out portfolio replay

The full Market Watch predictive batch now reports a portfolio replay alongside
the validation-only instrument ranking and held-out strategy-return redundancy
diagnostic. The replay intersects the completed instruments' chronological
test windows and includes only trades whose complete entry-to-label interval
falls inside that common period. If the test windows do not overlap, the API
reports that no synchronized portfolio result is available rather than mixing
different market regimes.

The $100 virtual research allocation is divided into equal, fixed per-symbol
sleeves across the entire visible Market Watch universe. Symbols skipped or
failed because of missing cost assumptions or history remain in cash. Each
symbol's non-overlapping, cost-adjusted test trades compound only that symbol's
sleeve. The report includes final virtual equity, net return, realized-event
maximum drawdown, trade count, win rate, profit factor, and maximum simultaneous
open positions.

This is an unlevered accounting experiment, not a broker execution or margin
simulator. It does not model MT5 contract sizing, stop-loss exposure, margin,
financing, variable spreads, fills, or slippage beyond the explicit cost
assumptions. It does not authorize execution or recommend live portfolio
weights. Correlation is calculated using the model's actual trade timestamp
field and only within the shared held-out test window.


## Predictive walk-forward validation

Use **Run predictive walk-forward across Market Watch** to evaluate the logistic
baseline over successive chronological periods for every visible DEMO instrument
with explicit cost assumptions. The default suite requests 50,000 closed M1 bars,
uses a 45% initial training window, 10% validation windows, 10% test windows, and
10% expanding-window steps.

Every fold refits feature scaling and model weights using only its expanding
training history. Its confidence threshold is selected using that fold's
validation trades only. The selected threshold is then evaluated on the next
held-out test window. Test windows do not overlap; trades whose label endpoint
would cross into the next test fold are excluded from the earlier fold.

The dashboard reports fold counts, the fraction of qualified folds with positive
net mean returns, pooled cost-adjusted held-out metrics, and per-fold diagnostics.
A positive result across several folds is stronger evidence than a single test
window, but it is still historical research, not proof of future profitability.
The endpoint is DEMO-only and READ-ONLY:
`POST /api/research/model-walk-forward-all`.

The causal feature dataset also records the signal-bar regime and its
EMA9/EMA50 separation in ATR14 units. The shared labels are TRENDING at or above
0.8 ATR, RANGING at or below 0.25 ATR, and TRANSITIONAL otherwise. The
walk-forward report includes held-out sample coverage and gross/net trade
metrics by regime for each fold and the pooled test window. Regime-specific
trade metrics are also included in each transaction-cost stress scenario.
The CSV feature export includes `regime` and `regime_separation_atr`.

These labels are diagnostic strata only; they are not model predictors, trading
filters, or statistically validated market-state boundaries. Empirical
regime conclusions still require actual DEMO history and instrument-specific
cost assumptions.



### Walk-forward transaction-cost stress

The predictive walk-forward report also evaluates each fold at 1.0x, 1.5x,
2.0x, and 3.0x the explicitly supplied transaction-cost assumptions. The model,
selected confidence threshold, and test trades are held fixed; only the
round-trip cost deduction is increased. Thresholds are not re-optimized using
test data or higher-cost test outcomes.

Review pooled net mean return, compounded return, qualified-fold positivity,
and the point at which the net mean turns negative. This is a cost-sensitivity
diagnostic, not a forecast of actual broker costs. It inherits the DEMO-only,
READ-ONLY restrictions of the walk-forward endpoint.


## DEMO execution research: 500 completed-trade study

The research sequence for the next phase is broker DEMO execution followed by journal-based forensic analysis. This is not a request to prove an edge from synthetic nulls before observing actual broker fills.

### Activation boundary

The application contains a DEMO-only order path in `DemoExecutionEngine` and the MT5 adapter. It is armed by default for DEMO. Before starting KVR, verify that the MT5 desktop terminal is logged into the intended Deriv DEMO account and that the visible Market Watch contains only instruments intended for this experiment. The installer sets these local defaults:

```dotenv
ACCOUNT_MODE=DEMO
TRADING_ENABLED=true
EXECUTION_ARMED=true
```

KVR checks MT5 account mode at startup and before order submission. If account mode is REAL, CONTEST, or UNKNOWN, execution fails closed. Do not store terminal passwords in `.env`.

The current execution defaults are a maximum $4 stop-risk estimate per position, $15 aggregate open stop risk, two positions per setup, and up to three positions per symbol. The broker minimum volume must fit the per-position cap or the candidate is rejected. Confirm contract-specific risk calculations during supervised DEMO testing. The independent one-second management loop evaluates the KVR-owned basket against the configured +$5 floating target and submits ticket-specific closes when reached; it reconciles the broker position list and keeps entries blocked while any close remains unresolved. ATR trailing is implemented but disabled by default (`TRAILING_ENABLED=false`); it only modifies stops when explicitly enabled and broker-side validation passes. The close target uses position profit plus swap, not guaranteed realized net P/L after commissions, fees, and slippage. Monitor the terminal and stop the application if protection or account state is uncertain.

### Observation target and counting rules

The dashboard now provides **DOWNLOAD RECONCILED TRADES**. It calls `GET /api/journal/reconciled.csv?days=365`, filters broker history to the KVR magic number, and groups deals by MT5 position identifier. Each row includes position status (OPEN, PARTIALLY_CLOSED, CLOSED, or REVIEW_REQUIRED), weighted entry/exit prices, requested and closed volume, deal tickets, realized profit, commission, swap, fees, and realized net P/L. Reversals and unclassified entry types are explicitly marked for review. The export relies on deal history returned by the connected broker terminal and is not yet an immutable local archive of every broker event.

The first review batch targets at least 500 **closed broker positions**, not 500 signal evaluations. Rejected signals and rejected orders are retained as diagnostics but do not count toward 500. Multiple positions opened by one signal count as separate broker positions for execution statistics and must also be grouped under one signal/campaign identifier for setup-level analysis. Partial fills and partial closes must be reconciled by position identifier and deal ticket; do not count each partial close as a new independent trade.

### Required journal fields

Preserve immutable raw broker history and an application event log. Reconcile them using account server, symbol, magic number, order ticket, deal ticket, position identifier, and timestamps. Capture signal bar time, direction, setup snapshot, bid/ask at decision, requested and filled volume, requested and filled price, SL/TP, order-check result, retcode/comment, actual deal price, commission, swap, fee, realized profit, and close reason where available. Record blocked/rejected candidates and the exact rejection reason. Never synthesize missing commissions, slippage, or fills; mark them unavailable.

### Analysis protocol

After at least 500 closed positions and a reconciliation audit, export the journal CSV and companion metadata. Report position-level and campaign-level results separately. Analyse expectancy, profit factor, win rate, average win/loss, drawdown, consecutive losses, MAE/MFE where tick data exists, realized spread/slippage/commission, rejection rate, and results by symbol, session, direction, setup and regime. Show sample sizes and uncertainty; do not infer robust edge from a single aggregate win rate.

Do not change strategy parameters during the first baseline batch. Preserve the exact code commit, .env settings with secrets redacted, terminal/broker identity, symbol universe, and journal hash. After the baseline review, propose one isolated change at a time, retain the original baseline, and evaluate the changed version on a fresh subsequent batch. No live-account execution is authorized by this research protocol.

## Current implementation status

The durable DEMO broker journal is now implemented in M2:

- On startup, KVR backfills up to 365 days of MT5 deal history into an append-only
  JSONL archive. The archive filename uses a non-identifying hash of the DEMO
  login/server identity so different DEMO accounts cannot share a journal.
- The archive polls a rolling seven-day history window every 15 seconds, retries
  a full backfill after sync failures, deduplicates broker deal tickets, and
  retains only deals carrying the KVR magic number.
- The MT5 adapter binds the running session to the startup DEMO login/server.
  Switching to another DEMO account fails closed. The API latches execution into
  READ_ONLY, clears stale basket status, and the dashboard reports the account
  identity fault until the service is restarted.
- `GET /api/journal/archive.csv` exports raw broker deal records.
- `GET /api/journal/campaigns.csv` exports broker positions linked to
  `ORDER_SUBMITTED` records by MT5 order ticket, including signal time, original
  reference price, stop/target, trigger, ATR, score, regime, spread and requested
  volume. Unmatched, partial, multiple-campaign and conflicting-context records
  are explicitly classified.
- `GET /api/journal/progress` reports unique broker position counts toward the
  500 closed-position target, campaign-link and signal-context quality, and
  realized total net P/L across all KVR positions (including booked partial-exit P/L and costs, excluding floating P/L), verified fully-closed net P/L, and descriptive closed-position performance by symbol, direction and signal
  regime. The dashboard refreshes this evidence panel every 15 seconds.

The 500-trade target counts unique, fully closed MT5 position identifiers.
Individual deal rows and partial exits do not count as separate trades. Positions
requiring reconciliation review are excluded from the completed count. Campaign
linkage is reported separately so broker-confirmed closed positions are not
silently discarded when local event metadata is incomplete.

The descriptive win rate, profit factor and expectancy-related metrics are
observational summaries only. They do not establish a durable edge, authorize
strategy changes, or justify live execution. Keep the baseline strategy and
risk settings unchanged during the first 500-position DEMO collection.

### Remaining operational validation

The repository and CI checks do not prove that a Windows desktop terminal is
connected or that Deriv DEMO has executed trades. The archive must be verified
on the user's Windows MT5 terminal. Confirm the archive file appears under the
configured data directory, check that its deal count increases from real broker
history, download both CSV exports, and reconcile the first completed positions
against MT5 History. Do not claim the 500-position collection has started or
that any trades exist until broker records confirm them.



## Live EMA interaction and reaction telemetry

The scanner preserves EMA 9, EMA 21 and EMA 50 as completed-M1-candle reference levels. It seeds each symbol from the current MT5 bid/ask quote, then requests ordered broker tick history with MT5 `copy_ticks_from(..., COPY_TICKS_ALL)` on each scanner cycle. The millisecond cursor is retained; the inclusive boundary tick is deduplicated by timestamp and quote signature. Each new tick is processed chronologically and labels each EMA interaction as APPROACH, TOUCH, CROSS_UP, CROSS_DOWN, or CLEAR. Touch distance is scaled to the instrument's ATR and broker tick size. See the [official MT5 Python tick-history reference](https://www.mql5.com/en/docs/python_metatrader5/mt5copyticksfrom_py).

After a touch/cross, the monitor tracks a reaction episode and requires consecutive observations before labelling REJECTION_CONFIRMED, PENETRATION_CONFIRMED, or RECLAIM_CONFIRMED. It also counts distinct returns to the touch band. A single quote cannot confirm a reaction. The dashboard exposes tick records received/processed, batch-limit status, and history fallback errors.

Tick-history requests are made on the configured scanner cycle (one second by default), and therefore are not a push subscription or a claim of zero-latency processing. If a batch reaches the 5,000-tick cap, the dashboard marks it as potentially truncated. EMA levels are refreshed from completed M1 bars, so this telemetry does not claim intrabar EMA recalculation. Broker tick volume and tick flags are not a full order book or proof of aggressor-side absorption: absorption remains explicitly unavailable and is not inferred. EMA interaction telemetry does not authorize or trigger orders; the current entry rules remain unchanged pending separate replay, out-of-sample validation and explicit approval.




### EMA reaction forward-outcome replay

`POST /api/research/ema-reaction-outcomes` is a DEMO-gated, read-only replay of confirmed EMA rejection, penetration and reclaim episodes against future closed M1 candles. It evaluates EMA9, EMA21 and EMA50 separately at 1, 2, 3 and 5 M1-bar horizons. Only confirmed directional reaction states are included; unconfirmed approaches and touches are counted as skipped rather than treated as entries.

The evaluator combines per-scan scenario snapshots with individual EMA tick-journal rows. Tick rows carry the source completed-M1 bar time, tick timestamp and observed quote midpoint; the replay keeps the latest confirmed observation per symbol/source-M1-bar/EMA/reaction signature. It excludes any M1 candle that opened at or before the observation timestamp and accepts non-overlapping forward windows per symbol/EMA/horizon. Explicit per-symbol round-trip spread, commission and slippage assumptions are required. The dashboard reports positive net follow-through, mean/median net return, favourable/adverse excursion, sample count and skipped/incomplete-window diagnostics, and can export row-level outcomes.

This is not a broker fill simulation, executable trade record, calibrated probability, or profitability claim. Results across different EMAs and horizons remain dependent, and a captured midpoint is not a fill price. The evidence is for research only and does not alter order-entry conditions, lot sizing, stops, targets, basket management or execution permissions.


### Short-horizon quote dynamics

The EMA tick monitor also maintains a bounded rolling quote-midpoint window per instrument (30 seconds / 2,000 samples by default). It reports net midpoint movement and high-low range in basis points, mean/maximum absolute tick move, midpoint velocity (bps/second), midpoint acceleration (bps/second squared), observed tick rate, and current spread versus the window median. The dashboard labels each instrument WARMING_UP until at least three samples span one second; only then is the summary READY.

These are descriptive quote-derived measurements. They do not reveal aggressor-side buying/selling, resting liquidity, order-book depth, hidden orders or institutional intent. Tick rate is observed quote updates per second, not trade count. Spread expansion is a cost/liquidity warning, not a directional signal. The monitor is observational only and does not alter opportunity ranking, entry eligibility, order sizing, stops, targets or execution permissions. Rolling sample count is capped to bound memory.

## M1 entry, M5 EMA confirmation and M15/M5 market context

The scanner uses closed M1 bars for entry direction and structural SL/TP, and requests closed M5 and M15 bars for confirmation and observation. M5 and M15 histories are cached per symbol (5-second and 15-second refresh windows respectively) so the one-second M1 scan does not issue three full history requests for every instrument on every cycle.

Completed M1 EMA9/EMA21 determines the entry direction and completed M5 EMA9/EMA21 must agree before a setup is eligible. M15 EMA 9/21/50 and M5 structure remain observational context; M15 does not block an otherwise valid M1/M5 setup. The M5 snapshot identifies confirmed swing highs/lows using left/right confirmation bars, structural sequence bias, closed-candle BOS/MSS candidates, wick-through-and-close-back liquidity sweeps, approximate equal-high/equal-low pools, and displacement candles. Dashboard rows display M1 direction, M5 EMA confirmation, M15 context and M5 structure events; unavailable history is reported separately.

All pivots use right-side closed bars before being considered confirmed. BOS/MSS and sweep events use the latest completed candle only. This is structural telemetry, not a forecast probability or a separate entry trigger. It does not override the M1/M5 EMA entry alignment or the confirmed-M1-swing protective-stop requirement. Multi-timeframe snapshots still require replay and empirical validation before any use in automated entry decisions.


## Short-term scenario hypotheses (observation only)

For every symbol with valid M15/M5/M1 context, the scanner compares five competing short-term hypotheses: bullish continuation, bearish continuation, bullish reversal, bearish reversal, and range/rotation. Evidence includes M15 EMA context, M5 confirmed structure, closed-candle BOS/MSS, liquidity sweeps, displacement and confirmed M1 EMA reactions. Each scenario lists supporting evidence, opposing evidence, its next confirmation requirement and an invalidation condition.

The ranking uses explicit, hand-authored ordinal evidence points. These points are not probabilities, calibrated confidence, expected returns, or a prediction guarantee. The engine labels itself NOT_CALIBRATED and returns NO_CLEAR_EDGE unless a candidate has a material evidence lead. The dashboard displays the favoured hypothesis and leading alternatives for research.

This layer is strictly observational: it does not modify `setup`, `direction`, stop/target, lot sizing, execution permissions or basket management. Before any hypothesis can influence entries, its timestamped forecasts and invalidations must be replayed against historical data, labelled against fixed horizons, evaluated out of sample, calibrated and assessed after actual spread, commission, slippage and financing costs. Until then, it must not be treated as a trade signal.


### Scenario hypothesis evidence archive

The scanner writes deduplicated, append-only scenario snapshots to `data/scenario_hypotheses.jsonl`. A new record is captured when a new completed M1/M5/M15 source bar arrives or the scenario/EMA-reaction evidence changes. Each record preserves the source bar timestamps, MTF context, five competing hypotheses, supporting/opposing evidence, next confirmation, invalidation and quote-sampled EMA reactions. The dashboard button downloads a flattened CSV from `GET /api/journal/scenarios.csv`.

This archive is the observation log needed for subsequent forecast-outcome labelling and calibration. It does not itself calculate forecast accuracy. A later replay process must compare each hypothesis with future broker/history prices over explicit horizons and include spreads, commissions, slippage and swaps before any performance claim. Scenario evidence points remain uncalibrated and cannot authorize order entry.


### Forward scenario outcome replay

`POST /api/research/scenario-outcomes` is a DEMO-gated, read-only replay of saved scenario hypotheses against up to 100,000 closed M1 bars per journaled instrument. It requires an explicit per-symbol round-trip cost assumption in basis points. The dashboard derives this as round-trip spread + round-trip commission + two times the per-side slippage entered in the Market Watch cost table.

For every symbol and completed M1 source bar, the evaluator selects the latest timestamped scenario snapshot. It uses the stored quote midpoint as the reference price and only evaluates M1 candles whose open timestamps are strictly later than the snapshot's observed-at timestamp; a candle already forming at observation time is excluded entirely. It reports descriptive directional follow-through after costs, mean/median net return in basis points, and favourable/adverse excursion over 3, 5 and 10 future closed M1 bars. Bullish and bearish hypotheses are evaluated separately; neutral range hypotheses are not treated as directional trades.

This replay is not a broker fill simulation or a profitability/edge claim. Its reference price is a captured midpoint, costs are explicit assumptions, and MFE/MAE are bar-based. Observations may still be temporally dependent. The positive follow-through fraction is a descriptive sample statistic, not a calibrated forecast probability. Review sample counts, missing costs, incomplete horizons and history warnings before drawing conclusions. No replay result changes order entry or risk controls.


### Non-overlapping replay samples

The outcome replay processes scenario snapshots chronologically and, separately for each symbol and horizon, only accepts disjoint forward M1 windows. The competing bullish/bearish scenario alternatives recorded at one observation share the same future window. A later observation is skipped for that horizon when its future window overlaps an already accepted sample. The replay reports `overlapping_snapshot_horizon_skip_count`; positive follow-through rates therefore use non-overlapping windows per symbol/horizon rather than counting every adjacent M1 observation as an independent sample. Samples across different horizons remain separate, and different scenario alternatives at one timestamp remain paired comparisons, not independent trades.


### Row-level scenario outcome ledger

The scenario outcome replay also returns the accepted observation-level rows, not only summary metrics. Each row preserves the observed-at timestamp, M1/M5/M15 source-bar timestamps, scenario name and candidate/watch class, support/opposition points, confirmation/invalidation text, quote-midpoint reference, accepted future-window start/end, exit close, gross and net directional returns, explicit round-trip cost assumption, MFE/MAE and an after-cost outcome label. The dashboard can download these rows as a CSV for chronological model research and later probability-calibration work.

Rows are produced only for accepted non-overlapping windows. Bullish and bearish alternatives from one timestamp share the same future window and therefore form paired scenario comparisons; they are not independent trades. Outcome labels refer to directional follow-through from a quote midpoint, not verified MT5 position P/L or actual fills. The data remains NOT_CALIBRATED until a separate chronological train/calibration/held-out-test evaluation demonstrates calibration and out-of-sample reliability.


### Tick-time M1 reference integrity

Historical MT5 ticks are evaluated against the EMA 9/21/50 and ATR values of the latest M1 candle whose close timestamp is less than or equal to that tick's broker timestamp. Indicator contexts are precomputed from the same completed M1 history used by the scanner; the forming candle is never used. Each EMA journal row stores the matched M1 source-bar timestamp and that bar's ATR. Ticks that predate the available history, fall into an unrepresented gap, or have no valid closed-bar context are skipped and counted in `ticks_skipped_no_m1_context`; they are not silently evaluated using the latest scan-wide EMA/ATR.

At an M1 boundary, a material EMA reference-level change greater than half a broker tick is labelled `EMA_LEVEL_UPDATE`. That sample resets the previous reaction episode and does not count as a price cross, touch or confirmation. Subsequent ticks are evaluated against the stable new reference. This prevents an EMA moving across an unchanged quote from being misclassified as a price crossing.

Scenario snapshots are separately guarded: the broker quote timestamp must be at or after the close time of the M1, M5 and M15 candles used to construct the hypothesis. If any source candle had not yet closed at quote time, the snapshot is not journaled. This preserves point-in-time causality across the multi-timeframe evidence record.

These are safeguards for research telemetry only; they do not change order-entry or risk-management rules.


### EMA journal restart/idempotency contract

The EMA interaction JSONL journal restores a compact last-tick index for each symbol/EMA pair at startup. A repeated broker observation is identified by symbol, EMA, broker millisecond timestamp, M1 source-bar time, midpoint, EMA level and ATR; the source label is deliberately excluded so a history/catch-up replay of the same quote does not create a duplicate. Distinct quote prices or distinct EMAs at the same millisecond remain separate records. Older timestamps than the last persisted sample for that symbol/EMA are rejected. The index retains only signatures at the latest timestamp per symbol/EMA, so memory usage does not grow with the full journal history.


The scenario replay panel provides two separate exports: a compact aggregate summary CSV (one row per symbol/scenario/status/horizon) and a row-level outcome CSV preserving each observation's source bars, evidence, future window, reference midpoint, cost assumption, return, excursions and outcome label. The non-overlapping sampling rule is reported with the summary and each row; skipped overlapping snapshot/horizon windows are counted in diagnostics.
