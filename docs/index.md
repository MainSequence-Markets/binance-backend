# Binance Connectors

This project is preparing MainSequence assets and data flows for Binance market integrations.

Right now the implemented domain logic is focused on Binance SPOT asset registration and Binance USDM perpetual registration:

- venue-scoped currency assets such as `BTC__BINANCE`
- venue-scoped spot pair assets such as `BTC/USDT__BINANCE`
- options-venue currency assets such as `BTC__BINANCE_OPTIONS`
- option contract assets such as `BTC/USDT_260327_100000_C__BINANCE_OPTIONS`
- futures-venue currency assets such as `BTC__BINANCE_FUTURES`
- USDM perpetual assets such as `BTC/USDT__BINANCE_FUTURES`
- USD-M dated futures such as `BTC/USDT_260626__BINANCE_FUTURES`
- COIN-M futures assets such as `BTC/USD__BINANCE_COIN_FUTURES` and `BTC/USD_260626__BINANCE_COIN_FUTURES`
- connector-owned pricing configuration that records whether the asset is a currency, spot pair, USD-M future, or COIN-M future and how it maps to QuantLib when possible

Use the pages below for the current state of the project:

- [DataNodes](data_nodes.md)
- [Markets](markets.md)
- [Instruments](instruments.md)
- [Dashboards](dashboards.md)
- [Operations](operations.md)
