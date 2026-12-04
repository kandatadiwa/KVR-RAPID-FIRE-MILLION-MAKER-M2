# DEMO global basket profit harvesting

The execution engine has a global floating-profit harvest threshold of 5.00 in the
MT5 account currency. The threshold is evaluated across all open positions whose
magic number matches the KVR M2 strategy magic. Manual positions and positions
owned by other strategies are excluded from both the basket P/L and close requests.

The measured trigger value is the sum of MT5 position `profit + swap`. MT5 may
book commissions, fees, and close slippage separately; therefore the +5.00
trigger is a broker-reported floating P/L threshold, not a guarantee of +5.00
net realized account profit. The configured target is denominated in the
connected DEMO account currency; the UI labels USD only when the account
currency is USD. Reconcile the account deal history after each
harvest to measure realized net P/L.

When the threshold is reached, the engine stops opening new trades and submits
ticket-specific market close requests for every KVR-owned position. A successful
request response is not treated as proof of closure. The engine fetches a fresh
broker position snapshot and declares the harvest complete only when no KVR-owned
positions remain. Partial fills, rejected closes, stale quotes, or broker
reconciliation failures leave the harvest latched; subsequent cycles retry the
remaining KVR positions and block all new entries.

After a confirmed flat basket, the engine records the latest candidate M1 signal
bar times as a re-entry floor. A candidate from the same or an older completed
M1 bar is blocked. A newer completed M1 signal is required before trading resumes.

The basket threshold is evaluated before ATR trailing and new entries. The
independent management loop runs on a one-second polling cycle and is separate
from the market scanner. ATR trailing is opt-in and disabled by default; when
enabled, it only tightens stops for KVR-owned positions with qualifying M1 ATR
context. Existing individual SL/TP protection remains attached while the close
process is pending.
The close path checks the account is DEMO and verifies the position magic again
immediately before sending a close request.

## Activation and limits

This capability is part of the existing opt-in DEMO execution engine. It does
not start trading by itself: the application still requires the existing local
DEMO execution gates. It is not enabled in read-only scanner mode. Never set
the execution gates for a REAL account.

The default target is 5.00 account-currency units and is configurable through
`BASKET_PROFIT_TARGET_USD`. The $100 virtual
allocation is a dashboard/research allocation and is not used to calculate this
broker-side floating P/L target.

## Required DEMO validation

Before any unattended paper-trading study, validate on a supervised DEMO
terminal that:
- Every KVR-owned position is closed and no manual/foreign-magic position is touched.
- Rejected and partial closes leave the harvest pending and block new entries.
- A confirmed flat snapshot is required before the engine resumes.
- A same-bar signal cannot immediately reopen the just-harvested basket.
- Realized deal-history P/L, including commission and fees, is reconciled against
  the floating trigger value.

This implementation does not establish profitability and does not authorize
live trading.
