# KVR RAPID FIRE — MILLION MAKER (M2 Market Intelligence)

Python 3.13 + MetaTrader 5 full Market Watch intelligence and opt-in DEMO execution, with a React/TypeScript dashboard shell.


## Current DEMO entry configuration (5 Dec 2026)

The live scanner evaluates completed **M1** candles for EMA9/EMA21 entry direction and requires the completed **M5** EMA9/EMA21 bias to agree. **M15 and M5 market structure are observational context only**; M15 does not gate an otherwise valid M1/M5 setup. Structural SL/TP are calculated from confirmed M1 swings with a 0.10 ATR buffer, using the opposing confirmed swing as the target or a 2R fallback when that target is not ahead of price. If a confirmed protective M1 swing is unavailable, the entry is blocked. The first qualifying setup opens three broker-minimum-volume positions; each later same-direction M1 pyramid signal adds exactly one position. There is no fixed pyramid-level cap: the $4 per-position and $15 account-wide stop-risk ceilings govern additions. Opposite-direction KVR positions on the same symbol are blocked until the existing side is closed. Setup identifiers are recorded in MT5 order comments so initial-batch completion survives an application restart.

This current entry configuration supersedes older strategy descriptions later in this README that refer to M1 entry, three-timeframe trend filters, structural stop placement, dollar-risk sizing, or opposite-direction blocking. KVR stop-loss and dollar-risk gates remain disabled as explicitly approved; broker take-profit remains enabled. DEMO account verification remains mandatory.

## M1 safety boundary (retained)
- DEMO account required; REAL, CONTEST, and unknown account modes are rejected.
- DEMO execution is armed by default after MT5 confirms a DEMO account; REAL, CONTEST, and unknown account modes are rejected.
- Order entry, stop modification, and basket closure are DEMO-only and guarded. ATR trailing is opt-in. The independent one-second monitor closes all positions owned by this bot version when combined floating P/L reaches +$30 or -$20 (profit + swap; foreign/manual magic numbers are excluded). Failed or uncertain closes remain latched and block new entries until broker reconciliation.
- The $100 virtual allocation is independent of the broker's actual account balance.

## Approved automated trading universe (8 Dec 2026)

The live scanner and order-execution boundary are restricted to:
- **Gold:** XAUUSD / GOLD; BUY and SELL.
- **Forex majors:** EURUSD, GBPUSD, USDJPY, USDCHF, USDCAD, AUDUSD and NZDUSD; BUY and SELL.
- **Deriv Boom indices:** BUY only.
- **Deriv Crash indices:** SELL only.
- **Other Deriv synthetic indices:** BUY and SELL, subject to valid signals and broker metadata identifying the instrument as a Deriv synthetic.

Mixed/flip products whose direction cannot be classified unambiguously are excluded. Crypto, forex crosses, unrelated CFDs and non-Deriv instruments are excluded. The scanner lists Gold and forex majors first, then Boom, Crash and other Deriv synthetics. The execution engine independently rechecks each symbol and direction immediately before order processing. Historical research endpoints may enumerate additional visible symbols but do not expand the live execution whitelist.
## M2 scope
- Dynamically discovers visible Market Watch symbols, then filters the live trading universe to Gold, the seven forex majors and Deriv synthetic indices with Boom/Crash direction restrictions.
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
- `TRADING_ENABLED=true` and `EXECUTION_ARMED=true` by default for DEMO-only automatic execution.
- `VIRTUAL_CAPITAL_USD=100.00` (displayed allocation only; not broker balance)
- `MAX_BASKET_LOSS_USD=20.00` (aggregate floating-loss close threshold for this version's KVR-owned positions)
- `BASKET_PROFIT_TARGET_USD=30.00` (aggregate floating-profit harvest threshold)
- `M1_BARS=300` (closed M1 bars requested per symbol)
- `MAX_SPREAD_ATR_FRACTION=0.15` (configurable initial filter)
- `MIN_TICK_AGE_SECONDS=120` (reject ticks older than this threshold)


## Historical M1 research backtesting

The browser dashboard includes a **Historical M1 Research Backtest** panel. With MT5 open on a DEMO account:

1. Select a symbol from the visible Market Watch list.
2. Enter explicit transaction-cost assumptions:
   - Spread in round-trip basis points.
   - Commission in round-trip basis points.
   - Slippage in basis points per side (charged for entry and exit).
3. Run the historical backtest and inspect gross versus estimated net metrics.
4. Export the complete returned trade journal as CSV.

The API retrieves up to 5,000 closed M1 bars by default (the terminal may return fewer). Earlier bars warm the EMA calculations; only the final 30% is used as the reported test window. The baseline uses EMA 9/21/50, enters at the next bar open after a completed-bar signal, and exits at the close after five full bars. Trades do not overlap.

The endpoint is:

`POST /api/research/backtest/{symbol}`

Required query parameters: `spread_bps_round_trip`, `commission_bps_round_trip`, and `slippage_bps_per_side`. Optional parameters include `fast_period`, `medium_period`, `slow_period`, `holding_bars`, `bars_count`, and `test_start_fraction`.

The backtest is a simplified OHLC research model, not tick-level broker fill simulation. It excludes stops, take-profits, variable bid/ask paths, financing/swaps, market impact, latency, leverage, and position sizing. Basis-point costs are user-supplied assumptions, not broker-verified charges. A positive historical result is not evidence of future profitability.

Additional research utilities provide chronological out-of-sample evaluation, expanding-window walk-forward splits, EMA parameter sensitivity, and historical OHLC quality audits. Parameter sensitivity does not automatically select a winning configuration.

## M2 limitations / next hardening
- The first scoring model is deliberately transparent and rule-based; it is not statistically validated.
- Broker-specific session calendars, tick-value currency conversion, margin estimates, and volume-aware hypothetical risk sizing require further work before virtual trade sizing is enabled.
- The scanner and historical research endpoints are read-only. A separate, opt-in DEMO execution subsystem can submit risk-capped market orders, tighten KVR-owned stops when ATR trailing is enabled, and close KVR-owned positions through basket harvesting or the dashboard.


## M2 Browser Control Center

See `README_M2_BROWSER.md`. Run `KVR_INSTALL.bat` once, then open MetaTrader 5 on a DEMO account and double-click `KVR_START.bat` to launch the browser dashboard. New order entry remains disabled until both local DEMO execution gates are explicitly enabled.


## Multi-asset historical research

The API and browser dashboard support a full-universe research run through
`POST /api/research/backtest-all`. The service enumerates every visible Market
Watch symbol and evaluates each independently using the same EMA 9/21/50,
five-bar, next-bar-open methodology and chronological 70% warm-up / final 30%
test window.

**Transaction costs must be supplied separately for each symbol** as
`spread_bps_round_trip`, `commission_bps_round_trip`, and
`slippage_bps_per_side`. The dashboard deliberately leaves these fields blank:
do not copy Gold assumptions to FX, crypto, indices, or other instruments.
Symbols without complete cost assumptions are skipped. A history or validation
failure for one symbol is isolated and does not stop the remaining batch.

The consolidated response reports completed, skipped, and failed counts plus
per-symbol gross/net metrics and the exact cost assumptions used. Results remain
simplified OHLC research, not broker fill simulation. The batch endpoint remains
DEMO-only and READ-ONLY.


## Multi-asset empirical validation suite

Use `POST /api/research/validate-all` after connecting the local terminal to a
DEMO account. The endpoint enumerates every visible Market Watch instrument and
requires explicit, independent spread, commission, and slippage assumptions for
each symbol. It does not copy costs between instruments.

For each configured symbol, the suite:
- Audits the retrieved closed M1 OHLC history, including invalid bars, duplicate
  and out-of-order timestamps, and elapsed-time gaps.
- Runs the baseline EMA 9/21/50 next-bar-open, fixed-horizon, non-overlapping
  backtest and reports gross/net results.
- Separates BUY and SELL trade counts and gross/net metrics.
- Compares five predeclared EMA parameter configurations on a shared
  chronological test window; it reports the fraction of sufficiently sampled
  configurations with positive net mean return, without selecting a winner.
- Runs expanding-window walk-forward folds on the baseline trade sequence when
  at least ten baseline trades exist. Gross and estimated-net folds are separate.

Insufficient history, missing assumptions, and per-symbol failures are surfaced
rather than silently omitted. Time gaps are observations and are not automatically
called missing candles because market sessions and broker schedules differ.
Estimated transaction costs are not verified fills. The endpoint remains
DEMO-only and READ-ONLY; it does not place, modify, or close orders.


### Historical M1 coverage

Research endpoints request 50,000 closed M1 bars per instrument by default and
accept up to 100,000. Actual history returned by MT5 is reported separately from
the requested count, with first/last candle timestamps and elapsed span in days.
If MT5 returns fewer bars than requested, the validation report raises a warning;
it does not pretend the requested history was received.

For deeper tests, configure MetaTrader 5 under **Tools → Options → Charts →
Max bars in chart** to at least 100,000, then ensure the broker has loaded the
required symbol history. The broker's available history and terminal settings
still determine how many bars are actually returned. A 50,000-bar M1 sample is
a starting research window, not a substitute for multi-month or multi-regime
validation.


## Synthetic bootstrap calibration experiment

A reproducible command-line runner writes both machine-readable JSON (including
the exact configuration and environment) and a flat CSV of scenario results:

```powershell
python scripts/run_bootstrap_calibration.py
```

The automated workflow defaults to a confirmatory synthetic run with 1,000
null simulations and 999 bootstrap replicates per simulation for sample sizes
50 and 100, Gaussian and standardized Student-t(5) innovations, and AR(1)
coefficients 0.0 and 0.5. The initial 100-simulation / 199-resample screening
run is retained as an exploratory baseline; it is not confirmatory evidence.

For a larger predeclared run, explicitly increase the simulation and bootstrap
counts and widen the grid. For example:

```powershell
python scripts/run_bootstrap_calibration.py --simulations 1000 --bootstrap-replicates 999 --sample-sizes 100,250 --autocorrelations 0,0.5,0.7 --distributions GAUSSIAN,STUDENT_T5 --seed 161803
```

Optional `--block-lengths` and `--hac-lags` arguments run the parameter
sensitivity grid. Each additional combination multiplies runtime. Results are
written to `artifacts/bootstrap-calibration/bootstrap_calibration.json` and
`bootstrap_calibration.csv`. Preserve these files with the exact command
parameters when reporting results. The runner also writes
`bootstrap_calibration_paired.csv`, which compares raw-mean and HAC-studentized
rejection decisions on the same simulated datasets. It reports concordant and
discordant rejection counts, the difference in rejection rates, and a two-sided
exact McNemar/binomial p-value for the paired discordant outcomes. This paired
test compares rejection frequencies under the specified synthetic null; it does
not establish that either method is correctly calibrated. The Wilson intervals
quantify Monte Carlo uncertainty in synthetic Type-I error; they are not
confidence intervals for trading returns. Do not choose a block length or HAC bandwidth because it
produces the most favorable rejection rate. The repository also provides the **KVR Synthetic Bootstrap Calibration**
GitHub Actions workflow. A small screening run is launched when the runner or
calibration implementation is merged to `main`. For a custom run, open
**Actions → KVR Synthetic Bootstrap Calibration → Run workflow**, set the
simulation/bootstrap counts and parameter grid, and download the generated
JSON/CSV artifact. Large sensitivity grids multiply runtime quickly; keep
confirmatory runs predeclared and record the workflow run ID with the report.


### Predeclared autocorrelation sensitivity run

A separate GitHub Actions workflow, **KVR Predeclared Block and HAC Sensitivity**,
runs a fixed sensitivity grid after changes to the calibration runner or
implementation reach `main`. It tests AR(1) nulls with rho=0.5 for Gaussian and
standardized Student-t(5) innovations, sample sizes 50 and 100, circular block
lengths 2, 4, and 8, and Newey-West HAC bandwidths 0, 2, 4, and 8. The run uses
250 null simulations and 399 bootstrap resamples per configuration with fixed
seed 271828. This produces 48 paired configurations (96 method-rate rows).

The grid is declared in advance and is not a search for the lowest false-positive
rate. Monte Carlo intervals will be wider than the 1,000-simulation baseline;
use this run to identify sensitivity patterns and select no setting. Any
candidate methodological change requires a separate, higher-precision,
predeclared confirmation experiment. The workflow uploads JSON, scenario CSV,
and paired-comparison CSV artifacts for 30 days.

This experiment does not use market
data, alter production p-values, qualify a strategy, or authorize execution.


## DEMO-only automatic execution (opt-in)

The live scanner evaluates only the approved forex-major and Boom/Crash trading universe on each scan cycle. Completed M1 EMA9/EMA21 determines entry direction; completed M5 EMA9/EMA21 confirms it. M15 EMA context and M5 market structure are observational only. Entries require a confirmed M1 protective swing for server-side SL, buffered by 0.10 M1 ATR; the target uses the opposing confirmed M1 swing or a 2R fallback when that swing is not ahead of price. A missing protective swing blocks the entry.

DEMO execution is armed by default. On startup, the service enables entries only after MT5 confirms `trade_mode=DEMO`; REAL, CONTEST, and unknown accounts are rejected.

Initial fixed-dollar guardrails (in the MT5 account currency) are `RISK_PER_TRADE=4.00` maximum estimated stop risk per new position and `MAX_TOTAL_OPEN_RISK=15.00` maximum combined open stop risk across all account positions. These are exposure ceilings, not early-close thresholds. A setup is rejected if its minimum broker volume exceeds the per-position budget or if the full initial batch / next pyramid position cannot fit within the remaining aggregate budget. Any open account position without a verifiable stop blocks new entries. The first qualifying setup opens three broker-minimum-volume positions; each later same-direction qualifying M1 signal adds exactly one position. `MAX_POSITIONS_PER_ASSET=0` means no fixed per-symbol or pyramid-level ceiling; the aggregate risk budget remains the controlling limit. Opposite-direction KVR-owned positions on the same symbol block new entries until the existing side is closed. Each signal is processed once per completed M1 bar per symbol, and orders carry server-side SL/TP.

This is experimental DEMO execution, not a validated profitable strategy. Basket harvesting closes KVR-magic positions when their aggregate floating profit reaches the configured +30.00 account-currency target or the configured -20.00 floating-loss limit; the independent manager reconciles broker positions and retries unresolved closes. ATR trailing can modify KVR-owned stops only when explicitly enabled. Manual and foreign-magic positions are excluded from these management actions. REAL, CONTEST, and unknown account modes are rejected. Verify broker symbol specifications, contract sizing, close behaviour, and DEMO execution before arming.

## Causal M1 feature dataset export

The dashboard can export a selected Market Watch instrument's completed M1
history as a CSV dataset for downstream research. The endpoint is
`POST /api/research/features/{symbol}`; it requires a connected DEMO account
and verifies that the symbol is visible in Market Watch.

Each row contains:
- The observation timestamp, future label-end timestamp, and horizon.
- Causal predictors calculated using only the current and earlier completed
  candles: 1/5/15-bar returns, EMA distances and spreads, ATR(14) fraction,
  20-bar return volatility, candle body/wick fractions, and range relative to ATR.
- A raw close-to-close forward-return target over the requested future horizon.

The default feature warm-up is 50 bars and the default target horizon is five
M1 bars. Rows without a complete warm-up or future target horizon are omitted.
The `forward_return` and `label_end_time` fields are future-dependent labels;
they must never be included as live predictor features. Use chronological
train/validation/test partitions and enforce each row's actual label-end
timestamp at partition boundaries. Targets exclude transaction costs and are
not broker-fill simulations.

The export is research-only and cannot place, modify, or close orders.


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


## Cross-asset walk-forward robustness

The **Run predictive walk-forward across Market Watch** report now includes a
cross-asset robustness comparison. It summarizes each instrument's successive
held-out test folds, counting qualified folds with positive net mean returns,
and shows whether pooled net mean remains positive under the 1.5x, 2x, and 3x
transaction-cost stress scenarios already calculated by the fold evaluator.

The descriptive resilience tier requires at least three qualified folds, at
least 70% positive net folds, and a positive pooled net mean at 1.5x assumed
transaction costs. Other tiers distinguish mixed, weak/negative, and
insufficient-fold evidence. These thresholds are explicit research diagnostics,
not significance tests, confidence intervals, or proof of an edge. The summary
does not change a model, threshold, trade, or portfolio allocation. It uses
only the already frozen held-out walk-forward test-fold outputs and remains
DEMO-only and READ-ONLY.


## Held-out portfolio drawdown risk diagnostics

The full Market Watch predictive batch adds realized portfolio drawdown diagnostics
to its synchronized, untouched test-period replay. It reports peak-to-recovery
drawdown episodes, episode depth and duration, whether the final drawdown remains
unrecovered, and the maximum number of overlapping negative-return trade
intervals.

These are exit-event and trade-interval measurements, not intratrade mark-to-market
drawdown, margin utilization, or broker stop-loss exposure. They do not replace
the DEMO execution guardrails ($4 maximum stop risk per position and $15 maximum
aggregate open stop risk), and they do not generate allocation weights, orders,
or live risk decisions. Results remain DEMO-only and READ-ONLY.

The drawdown-risk helper independently validates its equity curve and trade
intervals. Non-monotonic timestamps, malformed values, and overlapping trades
within one symbol raise an error rather than being silently omitted from the
drawdown or concurrent-loss diagnostics.

The single-window cross-asset portfolio replay also validates every completed
instrument's test window and trade journal before accounting. Trade timestamps
must be integer and chronological; trades within one symbol must not overlap,
because each symbol is represented by one fixed compounding sleeve. Missing or
malformed rows and overlapping same-symbol positions invalidate the portfolio
result instead of being silently skipped or compounded against the same sleeve.

The held-out redundancy report reuses this validated trade journal. If any
completed instrument has malformed or overlapping same-symbol test trades, the
pairwise correlation report is withheld for the entire family rather than
computed from a silently reduced set of observations.


## Synchronized walk-forward portfolio replay

The full Market Watch walk-forward endpoint now returns a combined virtual
portfolio replay across common calendar intersections of same-numbered held-out
folds. Each fold's model and confidence threshold are frozen before its test
period; the portfolio layer does not tune thresholds or select instruments from
test outcomes.

The $100 virtual capital is divided into fixed equal sleeves across the entire
visible Market Watch universe. Skipped and failed instruments remain in cash.
Each symbol compounds only its own sleeve across sequential folds. A fold is
included only when participating instruments have a common test-time interval;
overlapping common windows across adjacent folds are rejected to prevent
double-counting.

The report includes fold windows, final virtual equity, net return, realized
exit-event drawdown, trade concurrency, and drawdown duration diagnostics. It
remains an unlevered research accounting model, not MT5 margin, broker stop-risk,
intratrade mark-to-market, fill, or execution simulation. It does not generate
portfolio weights or authorize orders.

### Walk-forward portfolio evidence validation

Before synchronized portfolio accounting, every completed symbol, fold, and
trade row is validated. Missing fields, malformed timestamps/returns, duplicate
fold numbers, out-of-window trades, and overlapping or out-of-order trades
invalidate the replay. Invalid evidence is reported explicitly; rows are never
silently discarded to produce a smaller, apparently cleaner equity curve.
Trades outside the cross-symbol common-window intersection remain intentionally
excluded after their source rows pass validation.


## Statistical confidence and edge qualification

The synchronized held-out portfolio replay now estimates return uncertainty using
a deterministic circular moving-block bootstrap over chronological portfolio
exit-event returns (2,000 resamples by default). Contiguous blocks preserve some
local serial dependence. The report includes a 95% percentile interval for
compounded return, bootstrap probability of a positive return, median and 95th
percentile maximum drawdown, sample count, and block length.

A descriptive block-length sensitivity diagnostic also repeats the interval
calculation at half, baseline, and double the default block length (up to 500
resamples per length). It reports interval bounds, positive-return probability,
and drawdown-tail estimates for each setting. This diagnostic does not alter
the predeclared qualification gate or select a preferred block length; a change
in the sign of the lower confidence bound is a warning that the conclusion is
sensitive to the serial-dependence assumption.

The predeclared research gate requires at least 100 portfolio exit events, at
least 5 active common held-out folds, a strictly positive lower bound of the
95% bootstrap return interval, and at least 95% bootstrap probability of a
positive return. Failing any condition leaves the portfolio NOT_QUALIFIED.
Passing means only QUALIFIED_FOR_FURTHER_DEMO_RESEARCH. These thresholds are
evidence-screening rules, not statistical proof, p-values, or live-trading
authorization. Bootstrap intervals cannot eliminate multiple-testing bias,
selection effects, regime change, overlapping strategy discovery, or model
misspecification. The replay remains unlevered and based on realized exit events.


## Per-instrument significance and multiple-testing control

The cross-asset walk-forward report includes exploratory per-instrument
one-sided bootstrap p-value diagnostics for held-out mean net returns. Each
assessable test uses a centered circular moving-block bootstrap null. The Holm
family includes every completed instrument result, including invalid and
underpowered entries with conservative p=1 placeholders.

**Important calibration restriction:** direct synthetic calibration of the
production raw-mean bootstrap found empirical false-positive rates of 6.3% to
12.6% across the tested Gaussian and standardized Student-t(5) null scenarios,
against a nominal 5% target. The one-sided bootstrap comparator correctly
compares centered null resamples with the observed sample statistic; the source
of the size inflation remains under investigation. Holm-adjusted values are
diagnostic only; the report withholds family-wise significance labels
(family_wise_significant = null) until an inferential method passes independent
calibration. Holm correction cannot repair invalid marginal p-values.

The report also exposes the finite Monte Carlo p-value resolution: with B
bootstrap replicates, the smallest raw p-value is 1/(B+1). It calculates the
smallest attainable Holm-adjusted p-value for the current assessable family,
the replicate count required to make alpha attainable, and a
`holm_resolution_limited` flag. If that flag is true, no symbol can reach the
configured family-wise alpha at the current replicate count, regardless of the
observed ranking. Increase the replicate count and rerun the frozen research
family; do not interpret a resolution-limited non-significant result as evidence
that the candidate has no edge.

A separate Monte Carlo null-calibration diagnostic exercises the production
centered circular block-bootstrap p-value routine on synthetic zero-mean iid
Gaussian and stationary AR(1) return sequences. It reports empirical type-I error,
Wilson 95% Monte Carlo intervals, and Monte Carlo standard errors. This is an
explicit diagnostic, not a qualification gate: exclusion of nominal alpha is a
warning, while inclusion is not proof that the method is valid for market data.
The synthetic nulls do not represent all market-return distributions or strategy
selection effects.

The significance report also recalculates raw and Holm-adjusted p-values under
half, baseline, and double the default block length for every assessable symbol.
Each scenario uses up to 500 deterministic diagnostic resamples per symbol and
re-runs Holm correction across the complete original family, retaining p=1
placeholders for invalid and underpowered completed results. These are
sensitivity diagnostics, not additional independent hypothesis tests or a
replacement qualification rule; changes in family-wise decisions indicate
dependence on the block-length assumption.

Holm correction addresses the multiple-comparison burden across the assessable
Market Watch symbol family when individual p-values are valid. The p-values
remain bootstrap approximations and do not eliminate strategy-selection bias,
regime changes, model misspecification, or repeated research-cycle bias.
Statistical significance is not proof of a durable edge and does not authorize
live trading.


The exploratory HAC-studentized calibration diagnostic now accepts explicit
block-length and Newey-West bandwidth grids. Each configuration is evaluated
on the same generated null datasets within its scenario and reports empirical
Type-I error with Wilson 95% Monte Carlo intervals and Monte Carlo standard
errors. This enables controlled sensitivity comparisons without choosing a
parameter setting based on the best-looking rejection rate. The default
calibration grid remains a screening run; higher simulation and bootstrap
replicate counts are required for precise size estimates. These diagnostics
remain separate from production significance, Holm adjustment, qualification,
and execution permissions.


## Production significance-method null calibration

The separate Production Bootstrap Null Calibration workflow tests the exact
centered circular moving-block bootstrap p-value routine used by the per-symbol
significance report. It uses the production block-length rule ceil(sqrt(n)),
1,000 null simulations and 999 bootstrap resamples for each combination of
sample size (50/100), distribution (Gaussian/standardized Student-t(5)), and
null structure (iid/stationary AR(1), with AR(1) rho=0.5). The workflow stores
the full JSON and scenario CSV reports for 90 days.

This is distinct from the exploratory HAC-studentized comparison: it calibrates
the production raw-mean test itself. An interval excluding nominal 5% is a
warning that the production test may be anti-conservative under that synthetic
null. Inclusion is not proof of validity. The run cannot validate market
returns, remove multiple-testing or strategy-selection bias, change qualification
gates, or authorize trading.


## Portfolio qualification-gate null calibration

The Portfolio Confidence Gate Null Calibration workflow exercises the exact
portfolio qualification function under zero-mean Gaussian and standardized
Student-t(5) return processes, both iid and stationary AR(1) with rho=0.5.
It uses the minimum 100 held-out exit-event observations, five active folds,
500 outer simulations per scenario, and 999 bootstrap resamples per simulation.
The existing production square-root block-length rule is preserved.

The calibration records how often a zero-mean synthetic process is incorrectly
labelled QUALIFIED_FOR_FURTHER_DEMO_RESEARCH, with Wilson 95% Monte Carlo
intervals. Block-length sensitivity resampling is omitted in this calibration
because it is descriptive only and does not participate in the gate decision;
the production gate's return interval and positive-return probability are
computed by the existing function unchanged. No gate threshold or execution
permission is modified.


## Independent portfolio-gate null confirmation

The initial portfolio-gate null run found a potentially elevated false-qualification
rate under zero-mean Student-t(5) AR(1) returns. A separate predeclared confirmation
workflow now tests all four Gaussian/Student-t(5), iid/AR(1) scenarios with 2,000
outer simulations and 1,999 bootstrap resamples each, at the minimum 100-event
sample size. It uses a fresh seed and 200-step AR(1) burn-in for heavy-tailed
innovations. This confirmation measures the false-qualification rate of the
existing gate; it does not alter thresholds or authorize execution.


The independent portfolio-gate confirmation also compares the minimum 100-event
sample with a 250-event sample under the same four null processes. This tests
whether requiring more held-out observations reduces false qualification before
any minimum-sample threshold is changed.


## DEMO broker-position reconciliation and ATR trailing

The API now exposes `GET /api/positions`, a fresh read-only snapshot of broker positions
including ticket, symbol, side, volume, entry/current prices, SL/TP, floating profit,
swap, magic number and open time. Use this endpoint to compare the live MT5 terminal
with the API's execution report; the broker terminal remains the source of truth.

ATR trailing is deliberately opt-in and disabled by default. After this change has been
merged, installed and validated on a DEMO terminal, the local `.env` may enable it:

```env
TRAILING_ENABLED=true
TRAILING_ACTIVATION_R=1.0
TRAILING_ATR_MULTIPLE=1.5
```

The manager only considers positions with the KVR M2 magic number. It waits for a
favorable move of at least 1R, proposes a volatility-scaled stop, preserves the existing
take-profit, and rejects stop changes that widen risk or violate the current broker
quote/stops-distance checks. The trailing-stop routine itself never closes positions; global basket harvesting is a separate close path. A successful modification must
still be confirmed from the broker's returned position snapshot.

Keep `TRAILING_ENABLED=false` until supervised DEMO validation confirms the broker's
symbol-specific tick sizes, stop levels, freeze levels, and order-modification behavior.


## Dashboard execution controls and journal

The dashboard includes START, STOP, CLOSE KVR POSITIONS and DOWNLOAD JOURNAL controls.
The service remains DEMO-only. START requires both `TRADING_ENABLED=true` and
`EXECUTION_ARMED=true` in the local `.env`, followed by an application restart and
verification of the DEMO safety endpoint. Both values remain false in `.env.example`.
STOP pauses new entries while the scan loop continues basket harvesting and configured
protective-stop management. CLOSE first pauses entries, then submits ticket-specific
close requests for KVR magic-number positions only and verifies the result against a
fresh broker position snapshot. Manual and foreign-magic positions are excluded.

DOWNLOAD JOURNAL exports the local persistent JSONL execution event journal plus
recent broker deals as CSV. It includes control actions, submitted/blocked entries, and
basket harvest trigger/retry/completion events. DOWNLOAD RECONCILED TRADES calls
`GET /api/journal/reconciled.csv?days=365`, filters to the KVR magic number, and groups
broker deals by MT5 position identifier. It reports OPEN, PARTIALLY_CLOSED, CLOSED, or
REVIEW_REQUIRED status, weighted entry/exit prices, volumes, deal tickets, realized
profit, commission, swap, fees, and realized net P/L. Reversals and unclassified deal
entries are flagged for review rather than silently misreported. This export depends on
broker history remaining available from the connected terminal; the append-only archive
documented below preserves newly observed broker deals locally. The +5.00 trigger is based on broker
position profit plus swap; separately booked commission, fees and close slippage can
change realized net P/L. Do not enable unattended DEMO execution until all automated
checks and supervised broker close/reconciliation tests pass. Never arm this system on
a REAL account.


## Broker-confirmed DEMO trade archive

The M2 service maintains an append-only local broker-deal archive at
`data/broker_deals_<account-fingerprint>.jsonl`. On startup it backfills up to 365 days of MT5 deal
history, then polls a rolling seven-day window every 15 seconds. A failed sync resets the backfill state, so the next successful cycle retries the 365-day recovery window. Deal tickets
are deduplicated across polls and restarts, and only records carrying the KVR
execution magic number are retained. Archive writes are flushed to disk. The connected DEMO login and server are fingerprinted at startup; changing to another DEMO account blocks scanning, execution, management and archival until the service is restarted, preventing cross-account journal contamination. The API also latches automated entries off and marks the connection unhealthy so the dashboard cannot imply that execution is still active.

The archive and reconciliation endpoints are:

- `GET /api/journal/archive.csv` — raw archived broker deals.
- `GET /api/journal/campaigns.csv` — broker positions enriched with campaign
  metadata where MT5 deal order tickets match locally journalled order tickets.
- `GET /api/journal/progress` — counts unique broker position identifiers,
  fully closed positions, unresolved campaign links, and realized net P/L; also
  returns descriptive win rate, profit factor, average/median outcomes, holding
  duration and symbol/direction/regime breakdowns. These are descriptive DEMO
  statistics only and are not evidence of a validated trading edge.

The 500-trade research target counts **unique, fully closed broker positions**,
not individual deal rows or partial exits. Reversal/ambiguous broker histories
are excluded from the completed count and surfaced for review. Campaign links
are only marked matched when every broker order ticket associated with a
position maps to the same locally journalled campaign; partial or multiple
matches remain explicitly classified. Campaign exports preserve the original
signal reference, stop/target, trigger, ATR, score, regime, spread and requested
volume, with COMPLETE/PARTIAL/CONFLICT signal-context quality labels. These
endpoints report broker evidence;
they do not generate synthetic trades or claim that any trade has occurred
before MT5 records it.

The archive sync requires the local MT5 terminal to be connected to a positively
identified DEMO account. No REAL or CONTEST account is accepted for M2 startup
or execution.

## Version-isolated trade and research history

Every independently tracked KVR release must have a unique `BOT_VERSION_ID` and `MAGIC_NUMBER`. This M1-entry/M5-confirmation release retains the existing version namespace `M5M15_V1` and MT5 magic `26120505` for journal and broker-position continuity. Its execution journal, broker-deal archive, EMA interaction journal, and scenario journal are stored under `data/M5M15_V1/`; the progress endpoint counts only broker positions captured with this release magic. A fresh version therefore begins with zero version-owned archived deals and zero completed positions, without deleting or resetting any older version records. MT5 account history remains shared at broker level; KVR separates ownership by magic number and local version directory. Never reuse a magic number for another version, and never delete old version directories to reset counters.
