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

Signals resolve that canonical market-cap table internally and use a materialized
Derived Universe to select and key their target-Asset rows. Portfolios select a reusable Binance Bars
Configuration, which resolves the shared bars table internally. Operators never
enter MetaTable UIDs in the API, CLI, or monitor.

The portfolio keeps base currencies as holdings while resolving quote-specific Binance spot pairs
only for valuation. For example, a USDT portfolio stores a weight for `BTC__BINANCE` and reads its
price from `BTC/USDT__BINANCE`. The Portfolio Job consumes already-published signal and bar
data; it does not run CoinLore, refresh the Universe, or publish raw bars as hidden side effects.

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
preflight reports exact currency-to-Future mappings, bars coverage, stored funding-event coverage,
upstream execution-simulation availability, and Binance Job-composition availability.

In ms-markets 1.0.16, `BacktestingWeightsConfig` owns the signal and rebalance strategy. The
strategy owns `TargetWeightExecutionModel`, explicit `InstrumentExecutionSpec` terms, and
optional cost models. `PortfolioAccountingConfiguration` owns initial state, valuation,
lifecycle cash flows, and accounting policies. `PortfolioEngine` applies pre-execution lifecycle
events, simulates strategy executions, applies post-execution events, values state, and records the
canonical ledger.

The USD-M Portfolio Job now composes that upstream engine. Its execution scope includes every
current or former source-signal constituent, so historical Universe membership changes remain
replayable. Registration persists `LOT_SIZE.stepSize` and a normalized execution-terms revision in the
Binance Asset sidecar. `BinancePortfolioMarkTS` supplies revisioned execution
marks; a pre-execution variation-margin model settles price P&L; the funding
model settles Binance funding; and the strategy's execution-cost model charges
commission. `PortfolioEngine` writes the sole authoritative ledger. No quantity
is inferred from legacy portfolio weights, and spot execution remains
unchanged.

`GET /v1/portfolio-configurations/{configuration_uid}/accounting` resolves the
ledger internally and returns pure ledger-derived state, cash flows, current
executed weights, normalized value/return history, and event attribution. It
does not accept a MetaTable UID.

## Where The Series Live

ms-markets owns the contracts of the portfolio time series; this connector keeps its own instances
of them in the `binance-connectors` namespace (ms-markets ADR 0047), created by revision 0019 and
registered by `src.migrations:migration` (`src/portfolios/series_storage.py`):

| Contract | Instance table | Written by |
|---|---|---|
| `SignalWeightsTS` | `binance_connectors__signalweightsts__main` | the market-cap signals and the USD-M exposure signal |
| `PortfoliosTS` | `binance_connectors__portfoliosts__main` | spot portfolio values |
| `PortfolioWeightsTS` | `binance_connectors__portfolioweightsts__main` | spot executed weights |
| `PortfolioRebalanceStateTS` | `binance_connectors__portfoliorebalancestatets__main` | spot rebalance intents and fills |
| `PortfolioCalendarEventsTS` | `binance_connectors__portfoliocalendareventsts__main` | `CRYPTO_24_7` session events |
| `PortfolioEventLedgerTS` | `binance_connectors__portfolioeventledgerts__main` | the USD-M `PortfolioEngine` ledger |
| `InterpolatedPricesTS` | `binance_connectors__interpolated_prices__<suffix>` | interpolation of the 1d trade-time bars |

Each signal and portfolio configuration records in `series_storage` where its rows are:
`provider` (the instances above) for every configuration created since revision 0019, `markets`
(the ms-markets core tables) for older ones until `binance-connectors portfolio move-series` copies
their history ([Operations](../operations/index.md#portfolio-series-cutover)). A run writes where
its configuration's history is, so nothing is recomputed into an empty table, and the output table
never changes a signal's `signal_uid` or an updater's update hash. Interpolated prices follow this
connector's table as soon as it is registered: they are a deterministic function of the bars.

After a run of a `provider` portfolio, the Portfolio Job registers its instances in the Markets
portfolio catalog with `PortfolioDatasets.register` (values; weights for spot portfolios; the
signal when it lives in the instance) and reconciles it, so Markets reads them by table uid. A
portfolio without a catalog row is read from the core tables. `register` binds only the signal a
Portfolio row names, so signals are also bound by uid with `PortfolioDatasets.register_signal`:
the signal Job binds each `provider` signal after its run, and the Portfolio Job binds the
portfolio's signal when it lives in the instance (a USD-M Portfolio row names no signal). A
refused registration or binding does not fail the run; it is reported as `dataset_catalog` in the
run summary and retried by the next run.

## Pages

- [Market-Cap Interpolated Prices Graph](market_cap_interpolated_prices_graph.md)
- [Account Valuation Resolver](binance_account_valuation_resolver.md)
- [ADR 0008: Market-Cap Portfolios From Binance Asset Categories](../adr/0008-market-cap-portfolios-from-asset-categories.md)
- [ADR 0013: Universe-Backed Market-Cap Portfolios](../adr/0013-universe-backed-market-cap-portfolios.md)
- [ADR 0014: Binance Perpetual Funding In Portfolio Accounting](../adr/0014-binance-perpetual-funding-portfolio-accounting.md)
