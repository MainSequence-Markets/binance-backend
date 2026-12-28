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
6. Run the ms-markets `MarketCap` signal and the portfolio's ledger, and publish its weights and
   values to Markets.

The portfolio holds spot base assets such as `BTC__BINANCE` and futures contract assets such as
`BTC/USDT__BINANCE_FUTURES`. The source price branch may read quoted tradable assets such as
`BTC/USDT__BINANCE`. The bridge between held assets, source prices, and market-cap assets comes from
`BinanceAssetCharacteristics` plus the portfolio valuation resolver, not from ad hoc string parsing.

## Universe-Backed Workflow

[ADR 0013](../adr/0013-universe-backed-market-cap-portfolios.md) implements the preferred workflow
based on the Alpaca portfolio lifecycle. It starts from an ADR 0012 `AssetUniverse`, publishes a
market-cap signal from the project's single `BinanceMarketCapTS` table, and builds a durable
calendar-event portfolio with ms-markets' engine.

Signals resolve that canonical market-cap table internally and use a materialized
Derived Universe to select and key their target-Asset rows. Portfolios select a reusable Binance Bars
Configuration, which resolves the shared bars table internally. Operators never
enter MetaTable UIDs in the API, CLI, or monitor.

The portfolio keeps base currencies as holdings while resolving quote-specific Binance spot pairs
only for valuation. For example, a USDT portfolio stores a weight for `BTC__BINANCE` and reads its
price from `BTC/USDT__BINANCE`. The Portfolio Job reads the signal weights and bars other Jobs
stored; it does not run CoinLore, refresh the Universe, or publish raw bars as hidden side effects.

For a Top-10 currency portfolio valued in USDT, create a Top-10 source Universe, materialize a
`base_currency` Derived Universe, create its market-cap signal, then create a portfolio whose
`valuation_quote_asset_uid` points to `USDT__BINANCE`. The Derived Universe contains
`BTC__BINANCE`, `ETH__BINANCE`, and other selected currency Assets; the portfolio holds those Assets and uses registered `BTC/USDT__BINANCE`,
`ETH/USDT__BINANCE`, and equivalent spot pairs for prices.

A Top-10 USD-M perpetual workflow materializes an `usdm_perpetual` Derived Universe with quote USDT,
then creates its signal and a Portfolio with positive `initial_nav`. The connector publishes that
signal directly on registered Futures such as
`BTC/USDT__BINANCE_FUTURES`. Mapping validates both the generic ms-markets Future detail and the
Binance sidecar: perpetual kind, linear settlement, matching quote/margin/settlement Asset, positive
contract size, base currency, and active trading status.

Eligibility is applied before the final Top-N cutoff. If a high-ranked currency has no valid
USDT perpetual, it is skipped and the ranked scan continues until ten eligible Futures are selected.
The persisted Derived Universe mapping—not the Portfolio—owns and explains that decision.

The connector resolves the single `BinancePerpetualFundingRateTS` table internally. Futures
preflight reports exact currency-to-Future mappings, bars coverage and stored funding-event coverage.

Spot and USD-M portfolios run through the same engine
([ADR 0024](../adr/0024-publish-portfolio-series-and-keep-the-engine-tables.md)). The ledger opens in
cash with the configuration's `initial_nav`, at the last UTC midnight before the signal's first
observation. At each configured calendar event the strategy takes the latest valid signal, sizes the
trades with the last price before it, and each Asset trades at its next observed price. The commission
is a cost of each fill. The portfolio's value and weights are projections of that ledger.

A spot portfolio values each currency by its direct pair with the quote Asset. A USD-M portfolio
adds explicit contract terms (`LOT_SIZE.stepSize` and a normalized terms revision, persisted at
registration), revisioned marks (`BinanceUsdmMarkTS`), a variation-margin model that settles price
P&L before same-time executions, and the funding model. Its execution scope includes every current or
former constituent of the signal, so historical membership changes remain replayable. A Future whose
gains are settled in cash has no value of its own, so its published weight is 0; its exposure is in
the ledger.

`GET /v1/portfolio-configurations/{configuration_uid}/accounting` resolves the
ledger internally and returns pure ledger-derived state, cash flows, current
executed weights, normalized value/return history, and event attribution. It
does not accept a MetaTable UID.

## Where The Series Live

Markets stores what other applications read, and this connector keeps what only it needs
([ADR 0024](../adr/0024-publish-portfolio-series-and-keep-the-engine-tables.md)). The private tables
are declared in `src/portfolios/series_instances.py` and `src/portfolios/marks.py`, in the
`binance-connectors` namespace:

| Series | Where it lives | Written by |
|---|---|---|
| Signal weights | `binance_connectors__signalweightsts__main`, and published to Markets | the market-cap signals and the USD-M exposure signal |
| Portfolio weights and values | published to Markets only | each portfolio run |
| Rebalance state | `binance_connectors__portfoliorebalancestatets__engine` | each portfolio run |
| Calendar events | `binance_connectors__portfoliocalendareventsts__engine` | `CRYPTO_24_7` session events, shared by every portfolio |
| Event ledger | `binance_connectors__portfolioeventledgerts__engine` | each portfolio run |
| Interpolated prices | `binance_connectors__interpolatedpricests__cbfe79d41bcedb52` | interpolation of the 1d trade-time bars |
| USD-M marks | `binance_connectors__usdm_mark_1d` | each USD-M portfolio run |

Markets reads none of these tables and needs no access to them. A run publishes only rows newer than
the last one Markets holds, and Markets never restates a published row. A failed publication fails
the run, and the next run publishes what is missing.

ms-markets 6.6.1 has two limits that stop a portfolio from rebalancing after its first run, or from
taking in a new Asset; see
[ADR 0024](../adr/0024-publish-portfolio-series-and-keep-the-engine-tables.md#known-limits-in-ms-markets-661).

## Pages

- [Market-Cap Interpolated Prices Graph](market_cap_interpolated_prices_graph.md)
- [Account Valuation Resolver](binance_account_valuation_resolver.md)
- [ADR 0008: Market-Cap Portfolios From Binance Asset Categories](../adr/0008-market-cap-portfolios-from-asset-categories.md)
- [ADR 0013: Universe-Backed Market-Cap Portfolios](../adr/0013-universe-backed-market-cap-portfolios.md)
- [ADR 0014: Binance Perpetual Funding In Portfolio Accounting](../adr/0014-binance-perpetual-funding-portfolio-accounting.md)
