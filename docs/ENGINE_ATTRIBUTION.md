# KVR Engine Attribution

## Active DEMO engine

New scanner assessments are tagged `EMA_TREND_PULLBACK_V1`. The ID is written to broker order comments as `KVR:<engine_id>`, copied back from MT5 position metadata, and included in entry and reconciled basket-harvest journal records.

The journal summary groups entries and broker-reconciled basket outcomes by engine ID. The dashboard exposes entry count, completed baskets and positions, win rate, expectancy, profit factor, realised net P&L, and realised drawdown for each group.

## Attribution rules

- Newly tagged positions are attributed using the engine ID persisted in the MT5 order/position comment.
- Positions without a recognised KVR engine tag are reported as `UNATTRIBUTED_LEGACY`; no historical engine is guessed.
- A basket containing positions from more than one engine is labelled `MIXED_ENGINE` rather than assigning its aggregate P&L to one strategy.
- Engine-level realised metrics use broker-reconciled `BASKET_HARVEST` journal records, not signal counts or simulated returns.

## Execution boundary

Only `EMA_TREND_PULLBACK_V1` is currently approved for the DEMO order path. LSRC Engine C and other engine IDs remain research-only and are explicitly rejected by the execution coordinator. This change does not modify strategy conditions, lot sizing, risk limits, position caps, stop/target logic, or basket targets.

The MT5 broker comment must be verified on the user's terminal before relying on per-engine live-position attribution. If a broker does not preserve the comment, affected positions remain unattributed rather than being guessed.
