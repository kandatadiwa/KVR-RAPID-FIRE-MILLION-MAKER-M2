# KVR Three-Engine M1 Build Specification

## Locked execution universe

Exactly six selected instruments are permitted: XAUUSD, XAUUSDmicro, EURUSD, EURUSDmicro, GBPUSD, and GBPUSDmicro. All other instruments are excluded from scanning, research batches, market-data exports, and order execution. Broker suffixes are accepted for these approved symbols.

## Shared operating constraints

- M1 signals only.
- DEMO account only; no LIVE mode or LIVE order submission.
- Existing shared position, volume, per-position risk, aggregate risk, spread, and basket safeguards remain authoritative.
- Every engine is evaluated independently and separately attributed in the journal.
- A valid READY signal from implemented Engine A or Engine C is automatically submitted to the DEMO execution engine when entries are armed. Existing account, spread, stop, volume, exposure, position-count, and broker-reconciliation safeguards remain mandatory.

## Engine A — EMA Touch & Reject

Current research implementation:
1. Use completed M1 candles only.
2. Require EMA 9 / EMA 21 / EMA 50 alignment.
3. In bullish alignment, require the trigger candle range to touch EMA 9 within 0.05 ATR tolerance, then close bullish and above EMA 9.
4. In bearish alignment, require the symmetric EMA 9 touch and bearish close below EMA 9.
5. Structural stop is beyond the trigger candle extreme with a 0.1 ATR buffer; target is 2R for research output.

This is an initial measurable entry definition, not a claim of profitability. A valid READY signal is routed automatically to guarded DEMO execution.

## Engine B — First Red Point

Status: NOT IMPLEMENTED.

The exact candle/structure definition has not been formally specified by the strategy owner. The scanner emits WAIT with FIRST_RED_POINT_RULES_NOT_FORMALISED. Do not infer, substitute, or activate a generic momentum rule under this name.

## Engine C — Liquidity Sweep → Reclaim → Continuation (LSRC)

Current research implementation:
1. Identify the prior 20 completed M1 bars as the swing liquidity reference, excluding the sweep, reclaim, and confirmation bars.
2. Require a sweep beyond the prior swing by at least 0.05 ATR.
3. Require the next completed candle to close back through the swept level.
4. C1 records a basic reclaim as RESEARCH_ONLY; it is not executable.
5. C2 requires the following completed candle to break the reclaim candle high (BUY) or low (SELL), closing in the continuation direction.
6. Structural stop is beyond the sweep/reclaim extreme with a 0.1 ATR buffer; target is 2R for research output.

Swing levels are computed only from prior bars to avoid look-ahead pivots. C1 and C2 results must be evaluated separately.

## Current execution gate

The legacy single-engine pullback-breakout trigger is disabled for order submission. Engine A and Engine C2 READY signals are automatically routed to the DEMO execution controller when the user starts DEMO execution. C1 remains research-only. Engine B remains disabled until its exact rules are formalised. If A and C are simultaneously READY on one broker symbol, one basket is selected for that symbol (A has deterministic priority); no duplicate same-symbol basket is submitted in the same scan.

## Research acceptance

Evaluate each engine independently on XAUUSD, XAUUSDmicro, EURUSD, EURUSDmicro, GBPUSD, and GBPUSDmicro. Report BUY and SELL separately. Include spread, commission, slippage, and execution delay where available. Use chronological train/validation/test partitions and out-of-sample evaluation. Track net expectancy, profit factor, drawdown, trade count, win/loss distribution, signal overlap, and incremental contribution when other engines have no signal.

No engine is promoted on an in-sample result alone.