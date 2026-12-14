# Engine C — LSRC research specification (research-only)

## Purpose and isolation

Liquidity Sweep → Reclaim → Continuation (LSRC) is a distinct failed-auction hypothesis, not an EMA pullback or momentum continuation variant. The first implementation is a pure, deterministic M1 signal generator in src/kvr_rapid_fire/lsrc.py.

**Execution boundary:** the signal engine is not called by the live scanner or DEMO execution coordinator. The API exposes it only through an explicitly requested, read-only historical research endpoint. It cannot submit, modify, or close orders. No strategy promotion or activation is implied.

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

If historical quote/deal data are unavailable, mark the cost model as estimated and keep that result separate from broker-observed DEMO execution. The first replay endpoint currently accepts round-trip spread and commission plus per-side slippage as explicit basis-point assumptions. These are deducted from directional notional returns; they are a screening approximation, not tick-level bid/ask reconstruction.

## Research endpoint and replay assumptions

With the local service connected to a DEMO MT5 terminal, request `POST /api/research/lsrc/{symbol}`. The endpoint accepts explicit cost assumptions, M1 history count, holding horizon, confirmed-swing parameters, and sweep buffer. It returns C1/C2 BUY/SELL groups independently. Entries occur at the next M1 open after the signal confirmation. The structural stop is the sweep extreme; a gap through the stop is filled at the worse of the stop or candle open. Otherwise, the trade exits at the close after the fixed holding horizon. Trades are non-overlapping within each variant/direction group.

The replay reports only the untouched final chronological test partition. It applies an embargo at least as long as the holding horizon between partitions. The current endpoint does not yet use timestamped tick quotes, broker deal fills, currency-converted commission, session classification, or swap records; those are explicit follow-on research requirements before claiming execution-realistic expectancy.

## Validation and promotion

- Split chronologically into train, validation, and untouched test periods; embargo at least the maximum holding horizon around boundaries.
- Report BUY and SELL separately, and each symbol separately.
- Report trade count, net expectancy, profit factor, win rate, average win/loss, max drawdown, cost share of gross edge, and performance by session/volatility regime.
- Do not tune parameters on the final test set.
- No promotion unless the untouched test remains net-positive after realistic costs, has sufficient sample size, and survives walk-forward checks. A positive historical result does not authorize DEMO execution.
