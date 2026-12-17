# Early Pullback Reclaim — Research Challenger (Not Active)

## Why this exists

The active `EMA_TREND_PULLBACK_V1` setup currently requires:
1. aligned EMA 9/21/50 trend;
2. the immediately previous completed M1 candle to touch EMA 9 or EMA 21; and
3. the latest completed candle to close beyond the previous candle's high (BUY) or low (SELL), with a directional body.

The third condition can confirm continuation only after the breakout candle has already travelled. The new challenger tests whether an earlier reclaim entry improves location without simply entering every EMA touch.

## Candidate hypothesis

`assess_early_pullback_reclaim` is an offline, read-only research function. It requires:
- aligned and sloping EMA 9/21/50;
- a recent EMA 9/21 pullback in the configured lookback;
- a directional reclaim candle closing back through EMA 9 and beyond the previous close;
- a minimum body/range quality;
- a maximum signal-candle range and maximum close-to-EMA9 extension;
- a structural stop beyond the pullback extreme plus an ATR buffer.

It deliberately does **not** require the reclaim candle to break the previous candle's extreme. The reference price is the signal close for diagnostics only.

## Safety and evaluation

- The challenger is not registered with the scanner or DEMO execution coordinator.
- It cannot submit, modify, or close orders.
- The active baseline engine and all risk, lot, instrument, spread, stop/target, and basket controls remain unchanged.
- No automatic strategy switch is made.

A fair comparison must replay both engines on identical chronological M1 data. Signals must enter at the **next M1 open**, not at the signal close, and must use contemporaneous bid/ask plus spread, commission, slippage, and the same broker contract specifications. Use chronological train/validation/test periods with an embargo; report missed moves, entry delay, distance from EMA9 in ATR, MFE, MAE, expectancy, profit factor and drawdown. Include every candidate signal, including losers, to avoid selection bias.

## Promotion gate

Do not promote the challenger into DEMO execution until the paired replay shows a repeatable improvement in net expectancy and entry efficiency without unacceptable drawdown or cost sensitivity. Then require explicit operator approval before changing the active engine.
