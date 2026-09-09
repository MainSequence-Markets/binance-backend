# Binance Market-Cap Portfolio Interpolated Prices Graph Implementation Plan

## Purpose

Update the Binance market-cap portfolio workflow to match the current `msm_portfolios` contract:

```text
BinanceTradeTimeBarsNode
  -> InterpolatedPrices(ffill)
  -> PortfoliosDataNode.valuation_source_instance
```

The example must stop treating the bar table UID as a passive price configuration that
`PortfoliosDataNode` will wrap internally. The project must build an explicit
`InterpolatedPrices` DataNode from the Binance bars and pass that instance into
`PortfolioBuildConfiguration.valuation_source_instance`.

## Success Criteria

The task is complete when:

1. `src.portfolios.builder` constructs one Binance bars DataNode instance for the selected category
   and frequency.
2. The builder constructs `msm_portfolios.contrib.prices.data_nodes.InterpolatedPrices` with:
   - `source_price_instance=<the Binance bars node>`
   - `intraday_bar_interpolation_rule="ffill"`
   - `upsample_frequency_id=<portfolio frequency, initially "1d">`
   - `asset_list=<resolved portfolio universe>`
3. `PortfolioBuildConfiguration` receives:
   - `valuation_source_instance=<the InterpolatedPrices node>`
   - `valuation_column="close"`
   - `portfolio_prices_frequency=<portfolio frequency>`
4. `PortfolioBuildConfiguration` no longer receives `assets_configuration`.
5. `MarketCapConfig` is updated to the current contract and receives `asset_list=...`, not
   `signal_assets_configuration=...`.
6. The project owns the market-cap producer dependency by using a project signal wrapper that exposes
   `BinanceMarketCap` in `dependencies()`.
7. The normal portfolio path does not independently run the bars node or the market-cap node.
   Publication is driven by `portfolio_values_node.run(update_tree=True, ...)`.
8. Dynamic interpolated-price storage is prepared and verified before any graph run that needs to
   publish `InterpolatedPrices`.
9. Tests prove the valuation-source and market-cap graph shape and prevent regressions back to
   `PricesConfiguration.source_time_index_meta_table_uid` inside portfolio configuration.

## Current Gap

The current implementation still follows the old ms-markets portfolio language.

In `src/portfolios/builder.py`, the builder currently:

- imports `AssetsConfiguration` and `PricesConfiguration`
- creates `AssetsConfiguration(... prices_configuration=PricesConfiguration(...))`
- passes `assets_configuration=...` into `PortfolioBuildConfiguration`
- calls `_run_source_bars_update(...)` before creating the market-cap and portfolio graph

That conflicts with the updated `msm_portfolios` contract. Persistent interpolation now belongs to
`msm_portfolios.contrib.prices.InterpolatedPrices` and must be an explicit upstream DataNode, not an
implicit thing constructed inside `PortfoliosDataNode`.

The project documentation is stale too. `docs/adr/0008-market-cap-portfolios-from-asset-categories.md`
and `src/portfolios/prices.py` still describe `PricesConfiguration.source_time_index_meta_table_uid`
as the portfolio price contract.

## Required Graph Shape

The desired price branch is:

```text
BinanceTradeTimeBarsNode(config=BinanceTradeTimeBarsConfig(...))
  -> InterpolatedPrices(
       InterpolatedPricesConfig(
         asset_list=<category member identifiers>,
         source_price_instance=<bars node>,
         intraday_bar_interpolation_rule="ffill",
         upsample_frequency_id="1d",
       )
     )
  -> PortfolioBuildConfiguration.valuation_source_instance
  -> PortfoliosDataNode
```

The market-cap branch still needs a project-owned `BinanceMarketCap` producer:

```text
BinanceTradeTimeBarsNode
  -> BinanceMarketCap
  -> BinanceMarketCapSignal wrapper
  -> SignalWeights
  -> PortfoliosDataNode
```

Important: with the current ms-markets `MarketCap` implementation, the signal normally resolves its
historical market-cap source as a read-only table reference. That means a pure
`PortfoliosDataNode.run(update_tree=True, ...)` cannot automatically update the project-owned
`BinanceMarketCap` producer unless the signal is changed or wrapped to depend on that producer
instance. This project should implement that wrapper now so it owns both the market-cap producer and
the signal dependency boundary.

Market-cap identity is not the tradable instrument identity. The project must always construct and
use this mapping:

```text
source price asset            market-cap asset
BTC/USDT__BINANCE          -> BTC__BINANCE
BTC/USDT__BINANCE_FUTURES -> BTC__BINANCE
```

`BTC__BINANCE` is the currency asset identity used by account snapshots and by ms-markets
`MarketCap` lookups. `BinanceMarketCapStorage.asset_identifier` must therefore store `BTC__BINANCE`,
not `BTC`, not `BTC/USDT__BINANCE`, and not `BTC/USDT__BINANCE_FUTURES`. The `MarketCap` signal then
maps market-cap rows back to the tradable portfolio asset through the project wrapper or the
portfolio asset's market-cap reference field.

Build market-cap asset identifiers with the same spot currency convention used by registration and
spot account snapshots. For example, `BTC` becomes `BTC__BINANCE`. Do not switch to
`BTC__BINANCE_FUTURES` only because the portfolio instrument is a futures contract; the market cap is
a property of the base currency asset.

## Implementation Options For The Market-Cap Branch

### Option A - Keep a market-cap producer preflight

Use the explicit `InterpolatedPrices` graph for portfolio prices, but keep a separate
`market_cap_node.run(update_tree=True, force_update=True)` before the portfolio run.

This is the smallest project-only fix. It is still not a fully single-shot portfolio graph because
the `MarketCap` signal consumes the market-cap table by identifier.

Status: rejected for this project because the project should control the market-cap source as a graph
dependency.

### Option B - Add a project signal wrapper

Create a project-owned `BinanceMarketCapSignal` wrapper or subclass that accepts
`market_cap_source_instance=BinanceMarketCap(...)`, exposes it in `dependencies()`, and delegates the
actual weighting logic to ms-markets `MarketCap`.

This makes the project graph coherent without changing ms-markets, but it introduces project-owned
signal code.

Status: selected.

### Option C - Change ms-markets

Extend `msm_portfolios.contrib.signals.market_cap.MarketCapConfig` to support an explicit
`market_cap_source_instance`, mirroring `PortfolioBuildConfiguration.valuation_source_instance` and
`InterpolatedPricesConfig.source_price_instance`.

This is the cleanest library contract long-term, but it belongs in ms-markets, not this project.
The project wrapper should be implemented now and can be removed later if ms-markets adopts the same
instance-injection contract.

## Code Changes

### 1. Replace the bars update helper with a bars node builder

Change `_run_source_bars_update(...)` into a helper that attaches runtime and returns a configured
`BinanceTradeTimeBarsNode` without running it:

```python
def _build_source_bars_node(...) -> BinanceTradeTimeBarsNode:
    attach_bars_runtime(...)
    node = BinanceTradeTimeBarsNode(config=config, hash_namespace=namespace)
    ...
    return node
```

Do not call `node.run(...)` from this helper in the normal portfolio workflow.

### 2. Add an interpolated-price node builder

Add a helper in `src/portfolios/builder.py` or a small `src/portfolios/interpolated_prices.py` module:

```python
def _build_interpolated_prices_node(
    *,
    source_price_instance,
    asset_identifiers: Sequence[str],
    frequency_id: str,
    namespace: str | None,
):
    return InterpolatedPrices(
        interpolation_config=InterpolatedPricesConfig(
            asset_list=list(asset_identifiers),
            source_price_instance=source_price_instance,
            intraday_bar_interpolation_rule="ffill",
            upsample_frequency_id=frequency_id,
        ),
        hash_namespace=namespace,
    )
```

Use `source_price_instance`, not `source_time_index_meta_table_uid`, because the bars node is already
present in the graph.

### 3. Update portfolio configuration

Remove these imports from the portfolio builder path:

```python
AssetsConfiguration
PricesConfiguration
```

Build the current portfolio config:

```python
portfolio_configuration = PortfolioConfiguration(
    portfolio_build_configuration=PortfolioBuildConfiguration(
        valuation_source_instance=interpolated_prices_node,
        valuation_column="close",
        portfolio_prices_frequency=frequency_id,
        execution_configuration=PortfolioExecutionConfiguration(
            commission_fee=commission_fee,
        ),
        backtesting_weights_configuration=BacktestingWeightsConfig(
            signal_weights_instance=signal,
            rebalance_strategy_instance=rebalancer,
        ),
    ),
    portfolio_markets_configuration=PortfolioMarketsConfig(...),
)
```

### 4. Update market-cap signal construction

The current ms-markets `MarketCapConfig` contract is:

```python
MarketCapConfig(
    asset_list=list(asset_identifiers),
    market_cap_time_series=MarketsTimeSeries(
        unique_identifier=MARKET_CAP_SERIES_IDENTIFIER,
    ),
    volatility_control_configuration=None,
    source_frequency=frequency_id,
    num_top_assets=num_top_assets,
)
```

Do not pass `signal_assets_configuration`.

Do not pass plain tradable strings if that prevents the signal from resolving the market-cap
reference. The signal input must preserve both identities:

```text
portfolio/tradable asset: BTC/USDT__BINANCE or BTC/USDT__BINANCE_FUTURES
market-cap reference:    BTC__BINANCE
```

The market-cap reference is what is used to query `BinanceMarketCapStorage`; the tradable asset is
what receives the resulting portfolio weight.

### 5. Add the project-owned market-cap signal wrapper

Add a small project-owned signal wrapper, preferably in `src/portfolios/signals.py`:

```python
class BinanceMarketCapSignalConfig(MarketCapConfig):
    market_cap_source_instance: TimeIndexTableUpdater | TimeIndexTableRef


class BinanceMarketCapSignal(MarketCap):
    @property
    def historical_market_cap_ts(self) -> TimeIndexTableUpdater | TimeIndexTableRef:
        return self.signal_configuration.market_cap_source_instance

    def dependencies(self) -> dict[str, TimeIndexTableUpdater | TimeIndexTableRef]:
        return {"historical_market_cap_ts": self.historical_market_cap_ts}
```

The concrete implementation must preserve the current ms-markets `MarketCap` calculation behavior.
Only the source resolution boundary changes: instead of resolving by identifier inside the signal, the
project injects the `BinanceMarketCap` DataNode instance.

The wrapper configuration must be serializable in the same style as current `msm_portfolios`
configuration objects. If direct `DataNode` serialization is needed, use the SDK serializer pattern
already used by `PortfolioBuildConfiguration.valuation_source_instance`.

### 6. Run one coherent graph

The normal run sequence should become:

```text
build bars node
build interpolated prices node from bars node
build market-cap node from the same bars source
build BinanceMarketCapSignal from the market-cap node
build PortfolioBuildConfiguration with interpolated prices as valuation_source_instance
run portfolio_values_node with update_tree=True
```

No separate `bars_node.run(...)` or `market_cap_node.run(...)` should be needed in the normal path.
The single top-level portfolio run should update:

```text
bars -> interpolated prices -> portfolio values
bars -> market cap -> market-cap signal -> portfolio values
```

### 7. Prepare dynamic interpolated-price storage

`InterpolatedPrices` output storage is dynamic. The configured table identity depends on:

- source TimeIndexMetaTable UID
- source cadence
- upsample frequency
- interpolation rule

The source TimeIndexMetaTable UID is the bars storage configuration, for example the project
`trade_time_bars_storage("1d")` table. Spot and futures assets do not make separate interpolation
tables by themselves. They are different `asset_identifier` rows in the same configured bars storage
when that storage configuration is the same.

Do not create separate spot/futures interpolation storage just because the asset class differs. A
separate interpolation table is justified only when the actual source storage, source cadence,
upsample frequency, or interpolation rule differs.

The same rule applies to project "main" tables. Do not create separate spot/futures main tables for
market cap, portfolio prices, signal weights, portfolio weights, or portfolio values. The table
boundary is the storage contract:

- Binance bars live in the configured bars storage table, keyed by `asset_identifier`.
- Binance market-cap rows live in the project market-cap storage table, keyed by
  `(time_index, asset_identifier)`, where `asset_identifier` is the market-cap currency asset such as
  `BTC__BINANCE`.
- Interpolated prices live in the configured `InterpolatedPrices` storage derived from the source
  bars table UID/cadence/rule.
- Signal weights, portfolio weights, and portfolio values stay in the ms-markets portfolio tables.

Spot/futures is row-level asset identity, not a reason to allocate a new table family.

Add a project prep/check path based on the ms-markets equal-weight example:

```text
src/portfolios/interpolated_prices_schema.py
src/cli/portfolio_entry.py prepare-interpolated-prices ...
```

The prep path should:

1. Attach the Binance bars runtime for the requested frequency.
2. Resolve the bars source TimeIndexMetaTable UID and cadence.
3. Build the configured storage with
   `msm_portfolios.data_nodes.prices.storage.configured_interpolated_prices_storage(...)`.
4. Check whether the generated storage table has a registered `TimeIndexMetaTable`.
5. If missing, generate/apply the dynamic migration revision using a dedicated dynamic provider.
6. Fail clearly if the dynamic table is still missing after prep.

The normal portfolio workflow should not silently continue if this table is missing.

### 8. Update diagnostics

Keep the useful logs, but move them to graph-aware checkpoints:

- resolved bars source node/update hash
- resolved bars storage UID and cadence
- configured interpolated prices storage table
- interpolated price node update hash
- market-cap node update hash
- market-cap signal update hash
- portfolio graph start/end
- row count and time range for market-cap output
- row count and time range for interpolated prices output when available

Do not print only "running graph" before entering long SDK calls.

## Files To Change

- `src/portfolios/builder.py`
  - replace `_run_source_bars_update(...)` with `_build_source_bars_node(...)`
  - add `_build_interpolated_prices_node(...)`
  - use the current `PortfolioBuildConfiguration`
  - use current `MarketCapConfig(asset_list=...)`
  - remove old `AssetsConfiguration`/`PricesConfiguration` usage

- `src/portfolios/prices.py`
  - change the module purpose from "portfolio price config UID resolver" to "bars storage metadata
    resolver for building explicit price dependencies"

- `src/portfolios/market_cap_series.py`
  - accept `source_price_instance` so the same bars node object can feed both `InterpolatedPrices`
    and `BinanceMarketCap`
  - keep `bars_table_uid` compatibility for existing callers, but use `source_price_instance` in the
    portfolio workflow
  - emit market-cap rows keyed by Binance currency asset identity, e.g.
    `BTC/USDT__BINANCE -> BTC__BINANCE`

- `src/portfolios/signals.py`
  - add `BinanceMarketCapSignalConfig`
  - add `BinanceMarketCapSignal`
  - expose `market_cap_source_instance` in `dependencies()`
  - delegate weighting behavior to ms-markets `MarketCap`

- `src/portfolios/flow.py`
  - update text and flow comments so it no longer says the builder explicitly updates source bars or
    market cap before the graph

- `src/cli/portfolio_entry.py`
  - add a prepare/check command for dynamic interpolation storage if one does not already exist

- `src/cli/main.py`
  - wire the prepare/check command under the existing `portfolio` command group

- `docs/adr/0008-market-cap-portfolios-from-asset-categories.md`
  - replace old `PricesConfiguration` contract language with the explicit `InterpolatedPrices`
    dependency contract

- `tests/test_portfolio_builder.py`
  - replace tests that assert `_run_source_bars_update(...).run(...)`
  - add tests that assert `InterpolatedPricesConfig(source_price_instance=...)`
  - add tests that assert `PortfolioBuildConfiguration(valuation_source_instance=...)`
  - add tests that assert the signal dependency is `BinanceMarketCap`
  - add tests that assert no `AssetsConfiguration`/`PricesConfiguration` is passed into portfolio
    build configuration

- `tests/test_portfolio_signals.py`
  - verify `BinanceMarketCapSignal.dependencies()` exposes the injected market-cap source
  - verify the wrapper preserves ms-markets `MarketCap` asset-list and weighting configuration fields

## Validation Plan

Offline validation:

```bash
python3 -m py_compile src/portfolios/builder.py src/portfolios/prices.py src/portfolios/market_cap_series.py src/portfolios/signals.py
.venv/bin/python -m pytest tests/test_portfolio_builder.py tests/test_market_cap_series.py tests/test_portfolio_signals.py
```

Live validation after authentication and migrations:

```bash
mainsequence code-repository refresh-token --path .
.venv/bin/portfolio prepare-interpolated-prices --frequency-id 1d
.venv/bin/portfolio mkcap top_20 --frequency-id 1d
```

Expected live evidence:

- the dynamic interpolated-price storage table exists
- the portfolio graph updates the market-cap producer through the signal dependency
- the portfolio run logs the interpolated price node UID
- `SignalWeightsTS`, `PortfolioWeightsTS`, and `PortfoliosTS` are written
- the `Portfolio` row is updated with signal, weights, and values DataNode UIDs

## Non-Goals

- Do not make `PortfoliosDataNode` construct interpolation internally.
- Do not reintroduce `PricesConfiguration.source_time_index_meta_table_uid` into the project
  portfolio config.
- Do not create a project-owned replacement for `InterpolatedPricesStorage`.
- Do not remove the ms-markets equal-weight example code.
- Do not change ms-markets just to make this project work; keep the project wrapper local unless the
  same instance-injection contract is promoted upstream.

## Open Questions

1. Should the dynamic interpolation prep command create a new revision every time source UID/cadence
   changes, or only fail with an instruction when the configured table is missing?
