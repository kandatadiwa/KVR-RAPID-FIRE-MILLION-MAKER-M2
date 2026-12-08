# DEMO global basket profit harvesting

The KVR-owned global floating-profit harvest threshold defaults to +$30 in the
connected MT5 DEMO account currency. The threshold is evaluated across all open
positions whose magic number matches the KVR M2 strategy magic. Manual positions
and positions owned by other strategies are excluded.

The measured trigger is the sum of MT5 position `profit + swap`. Commissions,
fees and close slippage may be booked separately, so +$30 floating P/L is not a
guarantee of +$30 net realized account profit. Reconcile broker deal history
after each harvest.

When the threshold is reached, the engine blocks new entries and submits
ticket-specific market close requests for every KVR-owned position. A successful
request response is not treated as proof of closure. A fresh broker position
snapshot must confirm that no KVR-owned positions remain. Partial fills, rejected
closes, stale quotes or reconciliation failures leave the harvest latched and
block new entries until a later snapshot confirms flat.

After a confirmed flat basket, the latest candidate M1 signal bar is recorded as
a re-entry floor. A newer completed M1 signal is required before trading resumes.

## Approved DEMO execution controls

- DEMO account only; REAL, CONTEST and unknown account modes are rejected.
- A fresh symbol setup opens exactly three broker-minimum-volume positions.
- Same-direction pyramid continuations add exactly one position per new qualifying
  M1 signal; there is no fixed pyramid-level cap.
- Maximum estimated stop risk is $4 per position and $15 combined open risk.
- A new position is rejected if broker-minimum volume exceeds the per-position
  risk limit or the combined open-risk ceiling would be exceeded.
- The global KVR basket harvest threshold is +$30 account-currency floating P/L.
- ATR trailing remains disabled unless explicitly enabled.

The $100 virtual allocation is a dashboard/research allocation and is not used
to calculate broker-side floating P/L or order volume. DEMO execution does not
establish profitability and does not authorize live trading.

## Required supervised validation

Before unattended paper-trading collection, verify on Windows with the Deriv
DEMO terminal that account identity is bound correctly, all three initial orders
use broker minimum volume, pyramids add one position at a time, broker-side
stops are present, risk gates reject unsafe batches, and harvest closes are
confirmed by fresh broker position snapshots. Reconcile realized deal-history
P/L, including commissions and fees, against the floating trigger value.
