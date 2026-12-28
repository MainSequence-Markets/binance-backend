# Binance Connectors

A Main Sequence connector for Binance accounts, instruments, public prices, holdings,
orders and analytical portfolios. The backend follows Alpaca `13eac47`. An application
publishes dated weights to a registered account. Several portfolios of that account can
follow the same definition with independent rebalance rules.

The packaged application is `binance_connectors`. Its API, CLI, Jobs and requester-bound Agent
share services. Markets holds the registries and published series. Connector tables hold
encrypted keys, configurations, operation state and private engine data.

Start with an empty installation. The old market-cap strategy, Universes, shared portfolios
and historical upgrade path have been retired. Existing exchange accounts and orders stay
outside this reset.

Read [the backend decision](adr/0025-binance-connector-backend.md), [API guide](api.md),
[portfolio workflow](portfolios/index.md) and [operating guide](operations/index.md).
Earlier decisions describe the former implementation where they conflict with ADR 0025.
