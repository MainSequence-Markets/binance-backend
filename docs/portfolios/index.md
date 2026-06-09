# Portfolios

The portfolio workflow builds Binance market-cap-weighted portfolios on top of ms-markets.

## Current Workflow

The full account example and portfolio CLI use this path:

1. Resolve a Binance top-N asset category whose members are tradable assets such as
   `BTC/USDT__BINANCE`.
2. Resolve Binance asset characteristics for each tradable asset, including base and quote assets.
3. Update the Binance bars DataNode for the tradable scope.
4. Publish the return-anchored market-cap series keyed by base currency assets such as
   `BTC__BINANCE`.
5. Build persistent interpolated prices for the tradable assets.
6. Run the ms-markets `MarketCap` signal and `PortfoliosDataNode`.

The portfolio holds tradable assets. The market-cap series holds base currency assets. The bridge
between those identities comes from `BinanceAssetCharacteristics`, not from string parsing.

## Pages

- [Market-Cap Interpolated Prices Graph](market_cap_interpolated_prices_graph.md)
- [Account Valuation Resolver](binance_account_valuation_resolver.md)
- [ADR 0008: Market-Cap Portfolios From Binance Asset Categories](../adr/0008-market-cap-portfolios-from-asset-categories.md)
