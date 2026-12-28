# USD-M perpetual funding

The USD-M planner attaches a funding updater to the portfolio graph and records the event and
source revision. Funding uses the signed pre-event position, multiplier and settlement currency.
Observed marks drive variation margin. Both feed the private ledger. Conflicting revisions
must be reconciled before replay. See [ADR 0014](../adr/0014-binance-perpetual-funding-portfolio-accounting.md)
for the economics and [ADR 0025](../adr/0025-binance-connector-backend.md) for current ownership.
