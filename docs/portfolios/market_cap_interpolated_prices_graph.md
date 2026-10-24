# Binance Market-Cap Portfolio Graph

This page records the implemented `ms-markets` 1.0.13 dependency graph.

## Graph

One `BinanceTradeTimeBarsNode` instance is constructed for the selected category and frequency. The
same object feeds both branches:

```text
BinanceTradeTimeBarsNode ──> InterpolatedPrices ───────────────┐
                         └─> BinanceMarketCap ─> MarketCap ────┤
                                                              v
                                                     PortfoliosDataNode
```

`InterpolatedPricesConfig` receives `source_price_instance=<bars node>`, `ffill`, the portfolio
frequency, and the resolved tradable asset identifiers. `PortfolioBuildConfiguration` receives that
interpolated node as `valuation_source_instance`, `valuation_column="close"`, an explicit
`ValuationAlignmentPolicy`, the execution configuration, and backtesting weights configuration.

There is no `portfolio_prices_frequency` field in the current contract. The rebalance strategy is
`ImmediateSignal()` with no legacy calendar constructor argument.

## Execution

The builder does not call `run()` on source bars or market cap separately. It calls:

```python
portfolio_values_node.run(update_tree=True, update_pointers=True)
```

The SDK dependency graph owns execution ordering and incremental state. The CLI does not pass removed
`debug_mode` or `force_update` keywords.

## Identity

Market-cap rows use the base currency identity while tradable price rows keep the actual instrument:

```text
source price asset             market-cap asset
BTC/USDT__BINANCE           -> BTC__BINANCE
BTC/USDT__BINANCE_FUTURES   -> BTC__BINANCE
```

Interpolated price storage remains keyed by the source tradable instrument. Valuation alignment maps
those prices to held portfolio assets in memory; it does not write false market-price rows under base
currency identifiers.

## Dynamic Storage

The interpolated-price storage identity derives from the source TimeIndexMetaTable UID, cadence,
upsample frequency, and interpolation rule, so every environment has its own table. In local
development, prepare it before the first graph run:

```bash
./.venv/bin/binance-connectors portfolio prepare-interpolated-prices --frequency-id 1d
```

The preparation selects the laptop's running local MetaTables API (`metatables serve --local`,
started from any checkout), generates the revision when none creates the table, applies it with
`metatables --local migrations`, and fails if the configured storage is still absent.
`--check-only` verifies the environment the process selects without writes.

In hosted environments the deployment workflow's migration Job registers the storage of the 1d
trade-time bars source, configured from that environment's catalog, once a committed revision creates
its table. When none does, the Job skips this provider and prints the table name and the provider
variables; author the revision locally with those variables set
(`metatables --local migrations revision --provider src.portfolios.interpolated_prices_migration:migration`),
commit it, and deploy. Spot and futures rows share the table when those storage-defining inputs are
the same; market family is row identity, not a table boundary.

## Verification

`tests/test_portfolio_builder.py` asserts the shared source instance, current valuation configuration,
single top-level run, and absence of the removed portfolio price field. `tests/test_sdk8_migration.py`
prevents reintroduction of removed updater run keywords.
