# Portfolios

The portfolio workflow builds Binance market-cap-weighted portfolios on top of ms-markets.

## Legacy Compatibility Workflow

The existing category-based full account example and legacy portfolio commands retain this path:

1. Resolve a Binance top-N asset category whose members identify the source tradables, such as
   `BTC/USDT__BINANCE`.
2. Resolve Binance asset characteristics for each source tradable, including base and quote assets.
3. Update the Binance bars DataNode for the source tradable scope.
4. Publish the return-anchored market-cap series keyed by base currency assets such as
   `BTC__BINANCE`.
5. Build persistent interpolated prices for the source tradable assets.
6. Run the ms-markets `MarketCap` signal and `PortfoliosDataNode`; the portfolio DataNode links the
   signal, weights, and portfolio storage UIDs onto the registered portfolio row.

The portfolio holds spot base assets such as `BTC__BINANCE` and futures contract assets such as
`BTC/USDT__BINANCE_FUTURES`. The source price branch may read quoted tradable assets such as
`BTC/USDT__BINANCE`. The bridge between held assets, source prices, and market-cap assets comes from
`BinanceAssetCharacteristics` plus the portfolio valuation resolver, not from ad hoc string parsing.

## Universe-Backed Workflow

[ADR 0013](../adr/0013-universe-backed-market-cap-portfolios.md) implements the preferred workflow
based on the Alpaca portfolio lifecycle. It starts from an ADR 0012 `AssetUniverse`, publishes a
market-cap signal from the project's single `BinanceMarketCapTS` table, and builds a durable
calendar-event portfolio through canonical ms-markets storage and execution stages.

Signals resolve that canonical market-cap table internally and use their Universe
to select its base-currency rows. Portfolios select a reusable Binance Bars
Configuration, which resolves the shared bars table internally. Operators never
enter MetaTable UIDs in the API, CLI, or monitor.

The portfolio keeps base currencies as holdings while resolving quote-specific Binance spot pairs
only for valuation. For example, a USDT portfolio stores a weight for `BTC__BINANCE` and reads its
price from `BTC/USDT__BINANCE`. The Portfolio Job consumes already-published signal and bar
data; it does not run CoinLore, refresh the Universe, or publish raw bars as hidden side effects.

## Pages

- [Market-Cap Interpolated Prices Graph](market_cap_interpolated_prices_graph.md)
- [Account Valuation Resolver](binance_account_valuation_resolver.md)
- [ADR 0008: Market-Cap Portfolios From Binance Asset Categories](../adr/0008-market-cap-portfolios-from-asset-categories.md)
- [ADR 0013: Universe-Backed Market-Cap Portfolios](../adr/0013-universe-backed-market-cap-portfolios.md)
