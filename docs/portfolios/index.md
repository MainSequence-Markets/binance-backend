# Account-owned portfolios

The application supplies complete, dated, finite weights for an account-owned definition.
The account and key scope the signal. Several portfolios of that account can follow the same
definition. Every portfolio owns its bars configuration. Historical membership retains exit
prices. Pausing a portfolio leaves its pricing scope intact. Retirement removes it from scope.

Both creation routes use the same resources. A calendar or immediate rule consumes observations,
and trading waits for an observed price. The shared planner starts with 1,000,000 quote units.
USD-M adds marks, funding and variation margin. Markets publishes weights and values. The
private ledger supplies signed contract quantities for sizing.

See [the API flow](../api.md) and [release verification](../adr/0025-binance-connector-backend.md#release-verification).
