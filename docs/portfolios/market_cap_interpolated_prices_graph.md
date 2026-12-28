# Binance Market-Cap Portfolio Graph

This page describes the graph of the category-based builder (`src/portfolios/builder.py`). The Jobs
run the same engine from a stored configuration (`src/portfolios/execution.py`); see
[Portfolios](index.md).

## Graph

One `BinanceTradeTimeBarsNode` is constructed for the selected category and feeds both branches:

```text
BinanceTradeTimeBarsNode ──> BinanceHeldAssetPrices ───────────┐
                         └─> BinanceMarketCap ─> MarketCap ────┤
PortfolioCalendarEvents ───────────────────────────────────────┤
                                                               v
                                           rebalance state ─> event ledger
                                                               │
                                                               v
                                    weights and values, published to Markets
```

`BinanceHeldAssetPrices` is ms-markets' `InterpolatedPrices`, forward filled at the portfolio's
daily frequency. `ImmediateSignal` rebalances on each new signal: an Asset trades at its next
observed price, inside an open session of `CRYPTO_24_7`.

## Execution

The builder updates the source bars first, because the signal can only start once every Asset has a
price. It then calls ms-markets' `run_portfolio` once, with this connector's rebalance-state and
event-ledger tables. That runs every node above in order and publishes the weights and values.

## Identity

Market-cap rows use the base currency identity while tradable price rows keep the actual instrument:

```text
source price asset             market-cap asset
BTC/USDT__BINANCE           -> BTC__BINANCE
BTC/USDT__BINANCE_FUTURES   -> BTC__BINANCE
```

Interpolated prices stay keyed by the instrument. A read of a held Asset is answered with the price
of its instrument, in memory, and the quote Asset is worth 1; no price row is written under a
currency's identifier.

## The Interpolated-Price Table

`BinanceInterpolatedPrices1dStorage` (`src/portfolios/series_instances.py`) holds the interpolation
of the 1d trade-time bars, for spot pairs and Futures. Its key comes from the bars table's physical
name and cadence, the upsample frequency and the rule, so it is the same in every Environment and an
ordinary revision (0023) creates it. To value portfolios from another bars table, add its class to
`INTERPOLATED_PRICES_BY_BARS_TABLE` and its table to the revision that adds those bars.

## Verification

- `tests/test_portfolio_builder.py`: the shared source bars, the signal's start and the Asset scopes.
- `tests/test_portfolio_run.py`: what a stored configuration gives `run_portfolio`.
- `tests/test_held_asset_prices.py`: prices read by held Asset.
- `tests/test_portfolio_series_instances.py`: the tables and revision 0023.
