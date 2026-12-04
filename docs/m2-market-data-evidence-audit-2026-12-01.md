# M2 Market-Data Evidence Audit — 1 December 2026

## Decision

**M2 market-data qualification remains NO-GO.** The repository contains a reasonably developed DEMO-only research pipeline, but this audit found no broker market-data dataset or empirical walk-forward report committed to the repository. Code-level safeguards are not a substitute for held-out market evidence.

This is a source and evidence-availability audit, not a claim that the strategy is profitable. No strategy, production inference, risk, or execution setting is changed.

## Verified implementation

### Closed-bar and data-integrity controls

- `MT5Adapter.m1_rates` requests M1 position 1, excluding the currently forming candle.
- The live scanner requires the MT5 account mode to be DEMO and scans visible Market Watch symbols.
- OHLC validation rejects malformed prices and non-chronological bars.
- The research history audit reports returned bar count, gaps, maximum gap, duplicate timestamps, out-of-order timestamps, and invalid OHLC.
- The predictive batch requests 50,000 closed M1 bars by default, allows 500–100,000, and reports requested/received bars, first/last timestamps, feature-row count, and whether the request was fulfilled.

### Held-out boundaries and leakage controls

The source and tests implement the following controls:

- Causal feature rows use only bars at or before each feature timestamp. Future returns and label-end timestamps are kept as labels, not predictors.
- Chronological train/validation/test partitions reject unsorted or duplicate timestamps and reject labels that overlap the next partition.
- Predictive walk-forward uses an expanding training window, a later validation window, and a subsequent test window.
- Feature scaling and logistic weights are refit inside each fold.
- Confidence thresholds are selected only on that fold's validation window from the fixed candidate set 0.52, 0.55, 0.58, 0.60, 0.62, 0.65, and 0.70.
- The default walk-forward proportions are 45% initial training, 10% validation, 10% test, and 10% advancing step. The default horizon and embargo are both five M1 bars; the API rejects an embargo shorter than the label horizon.
- Test windows do not overlap. A test trade whose label endpoint would reach or cross the next test window is excluded from the earlier fold.
- Minimum validation and test trade counts default to 10 per fold.

These are meaningful code-level safeguards. They still require empirical tests against the actual returned history and exact timestamp boundaries.

### Transaction costs and stress

Every instrument must supply its own:

- round-trip spread in basis points;
- round-trip commission in basis points; and
- slippage per side in basis points.

The current net-return deduction is:

`(spread_round_trip + commission_round_trip + 2 × slippage_per_side) / 10,000`

Walk-forward cost stress holds each validation-selected threshold fixed and evaluates 1.0×, 1.5×, 2.0×, and 3.0× the supplied costs.

These are explicit assumptions, not verified broker costs or simulated fills. The current research does not model variable spread paths, swap/financing, market impact, queue position, latency, partial fills, or intrabar stop execution. Broker-specific cost evidence must be recorded per instrument and session before any performance conclusion.

### Multiple testing and inference

- The cross-asset diagnostic forms a Holm family from all completed symbols.
- Invalid and underpowered completed symbols remain in the family with conservative p=1 placeholders; they are not silently dropped.
- The current raw-mean circular block-bootstrap p-values are marked uncalibrated. The report sets `inference_enabled=false`, `family_wise_significant=null`, and diagnostic-only status.
- The independent portfolio-gate confirmation (run [46714768202](https://github.com/kandatadiwa/KVR-RAPID-FIRE-MILLION-MAKER-M2/actions/runs/46714768202), artifact 15524673212) found excess false qualification under the existing percentile gate. The audit is recorded in [statistical-calibration-audit-2026-12-01.md](statistical-calibration-audit-2026-12-01.md).
- A separate studentized log-return candidate completed independent synthetic null confirmation in run [46721464993](https://github.com/kandatadiwa/KVR-RAPID-FIRE-MILLION-MAKER-M2/actions/runs/46721464993), artifact 15527846426. Its predeclared 16-scenario screen failed because one Bonferroni simultaneous Wilson lower bound exceeded the 2.5% one-sided target. Candidate v1 remains diagnostic-only and is not connected to production.
- Candidate v2 (dependent-wild/Mammen) failed its development screen in run [46727955306](https://github.com/kandatadiwa/KVR-RAPID-FIRE-MILLION-MAKER-M2/actions/runs/46727955306), artifact 15531771089: six of 16 simultaneous lower bounds exceeded 2.5%, and five observed rates exceeded 5%; its independent confirmation was correctly not launched.
- Candidate v3 (HAC t-reference) failed its development screen in run [46731894017](https://github.com/kandatadiwa/KVR-RAPID-FIRE-MILLION-MAKER-M2/actions/runs/46731894017), artifact 15532333797: Student-t(5) AR(1)+GARCH(1,1), n=100 produced 21/400 false qualifications (5.25%) and a simultaneous lower bound of 2.809%; independent confirmation was not launched.
- Candidate v4 (self-normalized partial-sum bridge) passed its corrected development screen in run [46734356857](https://github.com/kandatadiwa/KVR-RAPID-FIRE-MILLION-MAKER-M2/actions/runs/46734356857), artifact 15535220782, but failed independent confirmation in run [46734477317](https://github.com/kandatadiwa/KVR-RAPID-FIRE-MILLION-MAKER-M2/actions/runs/46734477317), artifact 15534863306. Two of 16 simultaneous lower bounds exceeded 2.5%: Gaussian AR(1), n=100 (82/2,000; 4.10%; 2.977%–5.622%) and Gaussian AR(1)+GARCH(1,1), n=100 (76/2,000; 3.80%; 2.724%–5.277%). Aggregate 834/32,000 (2.606%) does not override the cell-wise failures. Candidate v4 remains diagnostic-only.
- Candidate v5 (least-favourable finite-sample HAC on mean log returns) passed its development holdout in run [46737808296](https://github.com/kandatadiwa/KVR-RAPID-FIRE-MILLION-MAKER-M2/actions/runs/46737808296), artifact 15536338460, and its independent synthetic null confirmation in run [46738504887](https://github.com/kandatadiwa/KVR-RAPID-FIRE-MILLION-MAKER-M2/actions/runs/46738504887), artifact 15535284262. Across 54 confirmation cells (5,000 simulations each), false-qualification rates were 0%–1.64%; all 54 Bonferroni simultaneous Wilson intervals were entirely below 2.5%, with maximum upper endpoint 2.3495%. The separate synthetic power study [46739549260](https://github.com/kandatadiwa/KVR-RAPID-FIRE-MILLION-MAKER-M2/actions/runs/46739549260), artifact 15535074968, found low sensitivity to small hypothetical drifts. Critical values remain frozen at 3.7748544542915323, 3.372077837920979, and 3.1692089484085564 for n=100/250/500. Candidate v5 remains diagnostic-only and disconnected from production.

Holm adjustment does not repair invalid individual p-values. No family-wise significance claim is permitted for the production model: its p-values remain uncalibrated; candidates v1 and v4 failed independent confirmation; candidates v2 and v3 failed development screens. Candidate v5 passed its synthetic null confirmation; its separate 216-cell synthetic power study indicates low sensitivity to small hypothetical drifts. It remains isolated from production pending market validity and release criteria.

### Regime coverage

The live scanner labels the latest market state using EMA9/EMA50 separation relative to ATR:

- `TRENDING` at separation at least 0.8 ATR;
- `RANGING` at separation at most 0.25 ATR;
- `TRANSITIONAL` otherwise.

The predictive walk-forward pipeline now carries the same completed-bar regime label into every causal feature row and simulated trade. For each held-out fold and pooled test window it reports sample counts and shares by regime, plus gross/net trade metrics by regime; the 1.0×, 1.5×, 2.0×, and 3.0× cost-stress outputs also retain regime-specific trade metrics. The feature CSV and dashboard expose the labels and held-out breakdown.

The regime rule is `abs(EMA9 - EMA50) / ATR14`: TRENDING at or above 0.8 ATR, RANGING at or below 0.25 ATR, TRANSITIONAL otherwise. It is computed from the completed signal bar only and is not added as a model predictor or trade filter. This closes the code/reporting gap, **not** the empirical-evidence gap: no local MT5/Deriv DEMO history has yet been committed or evaluated, so actual regime coverage, net performance, drawdowns, and false-signal rates remain unknown. The thresholds remain heuristic scanner labels, not statistically validated market-state boundaries.


### Independent high-precision inference confirmation

Run [46711177288](https://github.com/kandatadiwa/KVR-RAPID-FIRE-MILLION-MAKER-M2/actions/runs/46711177288), artifact 15528093530, completed 1,000 simulations × 1,999 bootstrap replicates across 48 predeclared block/HAC configurations. The centered raw-mean method's 16 unique cells all had pointwise 95% Monte Carlo intervals wholly above nominal 5%; HAC studentization reduced average rejection from 10.62% to 7.28%, but 38/48 HAC intervals still lay wholly above 5%. The optimized-source repeat [46718718845](https://github.com/kandatadiwa/KVR-RAPID-FIRE-MILLION-MAKER-M2/actions/runs/46718718845), artifact 15536275099, completed with exact CSV and paired-CSV equality to the original run; the JSON result payloads also match exactly apart from creation time. The raw/HAC inference remains disabled. Holm correction cannot repair uncalibrated individual p-values.
## Empirical evidence availability

The repository tree contains no M1 OHLC CSV/Parquet dataset, no broker execution-cost capture, and no completed per-symbol empirical walk-forward artifact. The current GitHub Actions workflows test code and synthetic null processes; they do not have access to the user's local MT5 terminal or Deriv DEMO feed.

Consequently, the following remain unknown and must not be inferred:

- actual returned M1 sample size and calendar coverage for each symbol;
- per-symbol gap, duplicate, invalid-bar and stale-history rates;
- number of usable features, validation trades, held-out trades and qualified folds;
- which volatility/trend/ranging regimes are represented in each held-out fold;
- actual spread distributions by symbol and session;
- commission, slippage, swaps, and realized demo fill differences;
- walk-forward net results, cost-stress survival, drawdown, and portfolio overlap on real broker data.

The local endpoint is `POST /api/research/model-walk-forward-all`. It requires a running local API connected to a verified DEMO MT5 account and explicit per-symbol cost assumptions. This environment cannot execute that request against the user's desktop terminal.

### DEMO export and independent import audit

PR [#78](https://github.com/kandatadiwa/KVR-RAPID-FIRE-MILLION-MAKER-M2/pull/78) was merged as `79ea41a74d16e756da775a86370ce4d0e53895d0`. The dashboard can now export up to 100,000 closed DEMO M1 bars with broker/server metadata, symbol contract fields, per-bar broker-reported spread points, and the source OHLC/timestamp audit. The endpoint rechecks DEMO mode and Market Watch membership and is READ-ONLY.

The companion `scripts/audit_demo_market_data_export.py` utility independently recomputes the integrity counters, compares them with the exporter metadata, calculates a SHA-256 checksum, and summarizes the broker-reported spread-point observations. It does not alter the source rows. Time gaps above 90 seconds remain elapsed-time observations; no market calendar or missing-session classification is inferred. Commission and slippage remain explicitly uncaptured.

After exporting a symbol from the local dashboard, preserve the CSV and run:

```powershell
python scripts/audit_demo_market_data_export.py "C:\path\to\KVR_M2_DEMO_M1_XAUUSD.csv"
```

The companion audit JSON is suitable for attaching alongside the raw CSV. It is not a substitute for per-symbol cost capture or the held-out walk-forward. The GitHub runner cannot access the local MT5 terminal, and no actual broker history or empirical walk-forward result is present in this repository yet.

## Required evidence before M2 can advance

1. Export or capture the exact closed M1 history used for every Market Watch instrument, with symbol, broker/server, account mode, retrieval timestamp, first/last bar time, requested/received count, and SHA-256 checksum.
2. Preserve the raw history and audit output; do not silently fill gaps, deduplicate, or repair OHLC rows for qualification.
3. Record actual spread observations by symbol and session, commission schedule, swap/financing rules, and measured DEMO slippage. Keep assumptions separate from observed fills.
4. Run the predeclared 45/10/10 expanding walk-forward with five-bar label horizon and embargo, per-symbol costs, and at least 10 validation/test trades per fold. Report every fold, including insufficient or failed folds.
5. Add held-out regime stratification using regime labels fixed without reference to test outcomes. Report coverage and sample counts for TRENDING, RANGING, and TRANSITIONAL separately; do not retune regime boundaries on the test results.
6. Re-run the cross-asset family with all completed, skipped, failed, and underpowered instruments accounted for. Keep inference disabled until independent calibration is demonstrated.
7. Review net returns at 1×/1.5×/2×/3× costs, drawdown duration/depth, concurrent losing trades, and synchronized portfolio replay. The $100 virtual replay is an unlevered accounting model, not an MT5 margin or fill simulator.
8. Keep continuous paper trading isolated from broker order submission. The current repository has a historical $100 virtual portfolio replay but no persistent, continuous live-paper ledger.

## Safety boundary

The scanner and research endpoints remain DEMO-only and READ-ONLY. The optional DEMO order path remains disabled unless local environment flags are deliberately armed; this audit does not arm it. No live orders are authorized. A paper-trading or research-candidate pass is not a strategy GO, and no synthetic calibration result is market evidence.
