# Independent Per-Symbol Basket Harvesting

## Execution contract

- Each visible Market Watch symbol has its own basket state.
- The harvest trigger is **+$2.00 net floating P&L per symbol**, denominated in USD.
- Trigger P&L is the sum of MT5 position profit, accrued swap, and opening-deal commissions for that symbol.
- A trigger only closes positions for the matching symbol. Other symbols continue independently.
- All positions on the triggered symbol are closed; the manager verifies the broker's remaining position list before marking the basket complete.
- Failed or partial closes remain in HARVESTING state and are retried on the next five-second M1 scan.
- Realised P&L is reconciled from broker deal history, including profit, commission, swap, and fees. A completed close can be reported as HARVESTED_BELOW_TARGET if execution costs or price movement reduce realised net below $2.
- Completed basket records are appended to `data/basket_harvest_journal.jsonl`. The journal is excluded from version control and survives process restarts.

## Direction and safety rules

- Gold and Forex instruments retain BUY and SELL capability.
- Symbols beginning with BOOM are BUY-only.
- Symbols beginning with CRASH are SELL-only.
- The engine blocks new opposite-direction positions on a symbol, including opposite directions proposed in the same scan cycle.
- Basket harvesting and market order submission both verify the broker account is DEMO.
- The basket target requires a USD-denominated account.
- Existing stop-loss, per-trade risk, account open-risk, maximum-position, live-spread and stale-tick checks remain in force.
- No lot-size or risk-budget increase is part of this change.

## Journal and research fields

Each completed basket records:
- trigger net P&L and number of positions at trigger;
- time from oldest position open to target;
- basket-level maximum favourable and adverse net excursion (MFE/MAE) observed by the five-second scanner;
- spread in points and estimated spread cost in USD at the trigger;
- broker-reported close slippage in points;
- realised net P&L and realised-minus-trigger execution delta.

The research summary reports win rate, average win/loss, expectancy, profit factor, realised net P&L, maximum dollar drawdown, average time-to-target, MFE/MAE, spread-cost estimate, close slippage, and harvest frequency. It remains in COLLECTING_DEMO_BASKETS state until at least 500 completed baskets have been recorded.

## Local rollout

The sample configuration defaults to DEMO execution armed and a five-second scan interval. An existing local `.env` takes precedence over code defaults; set `ACCOUNT_MODE=DEMO`, `TRADING_ENABLED=true`, and `EXECUTION_ARMED=true` only for a DEMO terminal. Never use REAL account mode.

The dashboard's Independent Symbol Baskets panel displays live per-symbol state and the 500-basket research summary. Download the JSONL journal from the panel when analysing completed DEMO baskets.

## Validation boundary

Automated unit tests and CI validate the state machine, isolation, partial-close retries, reset behaviour, directional restrictions, persistence, and research calculations. A live MT5 DEMO terminal run is still required to validate broker-specific fill modes, partial fills, deal-history semantics, real commissions, and actual realised P&L. This feature must not be treated as production-validated until that DEMO verification and the 500-basket sample are complete.
