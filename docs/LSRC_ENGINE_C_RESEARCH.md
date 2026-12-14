# Engine C — LSRC research specification (research-only)

## Purpose and isolation

Liquidity Sweep → Reclaim → Continuation (LSRC) is a distinct failed-auction hypothesis, not an EMA pullback or momentum continuation variant. The first implementation is a pure, deterministic M1 signal generator in src/kvr_rapid_fire/lsrc.py.

**Execution boundary:** this module is not imported by the live scanner, API execution coordinator, or DEMO order engine. It cannot submit, modify, or close orders. No strategy promotion or activation is implied.

## Signal definitions

- **C1 — Simple reclaim:** a confirmed prior swing is swept, then the completed M1 candle closes back through the swept level.
- **C2 — Reclaim + microstructure break:** C1 occurs, then the immediately following completed M1 candle trades beyond the reclaim candle's high (BUY) or low (SELL).
- A swing is not usable until all configured right-side confirmation candles have closed. This prevents look-ahead pivot use.
- Each swing level can produce at most one sweep event in a given run.
- Signal time is the completed confirmation candle. A backtest must model entry no earlier than the next candle; C2 must not be filled on the reclaim candle.

## Initial research matrix

Run independently by instrument, direction, and variant:

- Instruments: XAUUSD, EURUSD, GBPUSD.
- Directions: BUY and SELL.
- Variants: C1 and C2.
- Freeze swing-left/right, lookback, sweep buffer, session definitions, and all cost assumptions before each confirmatory run.
- Record each event, skipped/invalid event, entry timestamp, exit timestamp, gross P&L, spread, commission, slippage, execution delay, and net P&L.

## Execution-cost model

Do not use a constant basis-point haircut as the only cost model. Prefer timestamped bid/ask quotes and broker deal data when available. At minimum, separately account for entry and exit spread, round-trip commission, entry and exit slippage, delay between signal confirmation and executable fill, and swap/financing if a position crosses rollover.

If historical quote/deal data are unavailable, mark the cost model as estimated and keep that result separate from broker-observed DEMO execution.

## Validation and promotion

- Split chronologically into train, validation, and untouched test periods; embargo at least the maximum holding horizon around boundaries.
- Report BUY and SELL separately, and each symbol separately.
- Report trade count, net expectancy, profit factor, win rate, average win/loss, max drawdown, cost share of gross edge, and performance by session/volatility regime.
- Do not tune parameters on the final test set.
- No promotion unless the untouched test remains net-positive after realistic costs, has sufficient sample size, and survives walk-forward checks. A positive historical result does not authorize DEMO execution.
