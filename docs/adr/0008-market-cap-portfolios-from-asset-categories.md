# ADR 0008: Market-Cap Portfolios From Binance Asset Categories

Status: Proposed

Date: 2026-06-07

## Context

The project can already (a) build **market-cap asset categories** from Binance assets and (b) publish
**OHLC bar DataNodes** (prices) for those assets. It has **no portfolio layer** — nothing turns a
category + prices into a weighted, rebalanced portfolio with a NAV/return series.

What already exists in this project:

- **Universe** — `src/market_universe.py` builds and syncs the market-cap `AssetCategory`
  (`build_top_market_cap_asset_category_unique_identifier()`,
  `sync_top_market_cap_spot_asset_category()`), named
  `BINANCE__TOP_<N>_MCAP_<TYPE>__<QUOTE>` (e.g. `BINANCE__TOP_100_MCAP_SPOT__USDT`). The category
  holds **ranked `asset_uids`** via `msm.api.assets.AssetCategory.replace_memberships()`.
- **Market-cap facts** — `src/extractors/market_cap.py` → `MarketCapEntry(rank, symbol, price_usd,
  circulating_supply, market_cap_usd, …)`, retrieved from the Binance products API and cached
  (`get_market_cap_entries()`). This is a **current snapshot**, not a historical series.
- **Prices** — `src/data_nodes/binance_bars.py` (`BinanceTradeTimeBarsNode`) + per-frequency storage
  `binance_<freq>_trade_bars` / `binance_<freq>_kline_bars`
  (`src/data_nodes/binance_bars_storage.py`), keyed `(time_index, unique_identifier)` with
  `open/high/low/close/volume`. Bars can run for a whole category
  (`_load_assets_from_category_unique_identifier`).
- **Asset identity** — `unique_identifier` is the universal key (`BASE/QUOTE__BINANCE`);
  `src/assets/binance_spot_scope.py::resolve_spot_assets_from_category_unique_identifier()` resolves a
  category to ms-markets `Asset` objects.

What ms-markets already provides (installed here: `msm`, `msm_portfolios`, `msm_pricing`) — the
intent is to **reuse this 100%, not reimplement weighting/backtesting**:

- **Built-in market-cap signal** — `msm_portfolios.contrib.signals.market_cap.MarketCap`
  (+ `MarketCapConfig`), a `SignalWeights` DataNode that reads a market-cap time series, applies
  top-N + liquidity (ATVR) filters, and normalizes to weights
  (`weights = mc.div(mc.sum(axis=1), axis=0)`). `FixedWeights` is the static-weight alternative.
- **Rebalance strategies** — `msm_portfolios.rebalance_strategy.ImmediateSignal` / `TimeWeighted`.
- **Portfolio engine** — `msm_portfolios.data_nodes.PortfoliosDataNode` consumes signal weights +
  prices and writes `PortfolioWeightsTS` (executed weights) and `PortfoliosTS` (NAV/return).
- **Price contract** — `msm_portfolios.configuration.PricesConfiguration.source_time_index_meta_table_uid`
  points at a registered price MetaTable; `PortfoliosDataNode` wraps it with
  `InterpolatedPrices` (`msm_portfolios/contrib/prices/data_nodes.py`). The expected price schema is
  `ExternalPricesStorage` — `(time_index, asset_identifier, open/high/low/close/volume, …)`.
- **Identity** — `msm.api.portfolios.Portfolio.upsert(unique_identifier, calendar_uid,
  portfolio_index_uid, signal_weights_data_node_uid=…, portfolio_weights_data_node_uid=…,
  portfolio_data_node_uid=…)` persists the portfolio and links the produced DataNodes.
- **Config classes** — `msm_portfolios.configuration`: `AssetsConfiguration`, `PricesConfiguration`,
  `PortfolioConfiguration`, `PortfolioBuildConfiguration`, `PortfolioExecutionConfiguration`,
  `BacktestingWeightsConfig`, `PortfolioMarketsConfig`.

So the portfolio "brain" (weights, rebalance, NAV) is all in ms-markets. The project only needs an
**orchestration + adapter layer** that points ms-markets at our universe and our prices.

## Decision

Add a new `src/portfolios/` package that builds **market-cap-weighted portfolios from a Binance
market-cap `AssetCategory`** by configuring and running the ms-markets portfolio machinery. The
project supplies three project-specific things; ms-markets does the rest:

1. **Universe** = our existing market-cap `AssetCategory` (passed as
   `AssetsConfiguration.assets_category_unique_id`).
2. **Prices** = our Binance bar DataNodes, exposed to ms-markets through its price contract
   (`PricesConfiguration.source_time_index_meta_table_uid`).
3. **Market-cap series** = `bar close × circulating_supply`, published as the
   `market_cap_time_series` the `MarketCap` signal consumes — this is how "prices from our data
   nodes" feed the weighting.

The portfolio weights (`MarketCap` signal), execution (`ImmediateSignal`), and NAV
(`PortfoliosDataNode`) are **reused unchanged** from `msm_portfolios`.

## Architecture

```
        EXISTING (this project)                          NEW: src/portfolios/                 ms-markets (msm_portfolios) — reused
        ───────────────────────                          ────────────────────                ───────────────────────────────────

 ┌──────────────────────────────┐
 │ market_universe.py / extractors│  asset_uids (ranked)        ┌───────────────────────────┐
 │ AssetCategory                  │────────────────────────────▶│ builder.py                 │
 │  BINANCE__TOP_N_MCAP_SPOT__USDT│                             │ (orchestration)            │
 │ MarketCapEntry(circ_supply,…)  │──circulating_supply────────▶│                            │
 └──────────────────────────────┘                             │  configures + runs:        │
                                                                │                            │
 ┌──────────────────────────────┐   close prices               │                            │      ┌──────────────────────────┐
 │ binance_<freq>_*_bars DataNode │──(time_index,unique_id,OHLC)─┤                            │      │ MarketCap signal          │
 │ (ADR 0005)                     │           │                 │  ┌──────────────────────┐  │ feeds│ (contrib/signals/         │
 └──────────────────────────────┘           │                 │  │ market_cap_series.py │──┼─────▶│  market_cap.py)           │
                                              │                 │  │ close × circ_supply  │  │ mc TS└────────────┬─────────────┘
                                              │                 │  │  → market-cap TS     │  │                   │ SignalWeightsTS
                                              │                 │  └──────────────────────┘  │                   ▼
                                              │                 │  ┌──────────────────────┐  │      ┌──────────────────────────┐
                                              └────prices───────┼─▶│ prices.py            │──┼─────▶│ ImmediateSignal rebalance │
                                                                │  │ bars → ExternalPrices│  │price │  + InterpolatedPrices     │
                                                                │  │ (asset_identifier)   │  │ uid  └────────────┬─────────────┘
                                                                │  └──────────────────────┘  │                   ▼
                                                                └───────────────────────────┘      ┌──────────────────────────┐
                                                                                                    │ PortfoliosDataNode        │
                                                                            ┌───────────────────────┤  (data_nodes/portfolios)  │
                                                                            ▼                       └────────────┬─────────────┘
                                                                  PortfolioWeightsTS                             ▼
                                                                  (executed weights)               PortfoliosTS (NAV / return)
                                                                            └───────────────┬───────────────────┘
                                                                                            ▼
                                                                            msm.api.portfolios.Portfolio.upsert(...)
                                                                            (identity row; links the 3 DataNode uids)
```

## Components

### 1. Universe adapter (reuse existing)
Resolve the market-cap `AssetCategory` and pass its `unique_identifier` to
`AssetsConfiguration(assets_category_unique_id=…)`. No new universe code — reuse
`src/market_universe.py` + `binance_spot_scope.resolve_spot_assets_from_category_unique_identifier`.

### 2. `src/portfolios/prices.py` — price bridge to the ms-markets contract
ms-markets prices are keyed by **`asset_identifier`** (`ExternalPricesStorage`); our bars are keyed by
**`unique_identifier`**. This module makes our bar close prices consumable by `PortfoliosDataNode`,
producing the `source_time_index_meta_table_uid` it needs. Two candidate approaches (decide during
implementation — see Integration decisions):
- **(A, recommended) Republish** bar closes into ms-markets `ExternalPricesTS` (`asset_identifier`),
  then point the portfolio at that table. Contract-clean, reuses ms-markets interpolation.
- **(B) Direct** — point `source_time_index_meta_table_uid` at our bars table if ms-markets can be
  told the identifier column is `unique_identifier` (avoids duplication; needs verification).

### 3. `src/portfolios/market_cap_series.py` — market-cap time series DataNode
The `MarketCap` signal needs a `market_cap_time_series` (`market_cap`/`price`/`volume`). Build it as
**`market_cap(t) = bar.close(t) × circulating_supply`** per asset, joining our bar DataNode (price)
with `MarketCapEntry.circulating_supply` from `src/extractors/market_cap.py`. Output a time series
keyed `(time_index, asset_identifier)`. If it needs a project-owned storage table, that table is added
to the SDK migration provider per ADR 0006 (see §6). (Supply is a current snapshot — see limitations.)

### 4. `src/portfolios/builder.py` — orchestration (the only "new logic")
Assembles the ms-markets config and runs it:
- `AssetsConfiguration(assets_category_unique_id=…, price_type="close", prices_configuration=PricesConfiguration(source_time_index_meta_table_uid=<bars/ExternalPrices uid>, upsample_frequency_id=…))`
- `MarketCapConfig(signal_assets_configuration=…, market_cap_time_series=MarketsTimeSeries(unique_identifier=<our market-cap series>), …)` → `MarketCap.from_signal_configuration(...)`
- `ImmediateSignal(calendar_key="24/7")` (crypto trades 24/7)
- `PortfolioConfiguration(PortfolioBuildConfiguration(assets_configuration, execution_configuration=PortfolioExecutionConfiguration(commission_fee=…), backtesting_weights_configuration=BacktestingWeightsConfig(signal_weights_instance=signal, rebalance_strategy_instance=rebalancer)), PortfolioMarketsConfig(portfolio_name=…))`
- `PortfoliosDataNode(...).set_portfolio_configuration(...).run(...)` → writes `SignalWeightsTS`, `PortfolioWeightsTS`, `PortfoliosTS`
- `Portfolio.upsert(unique_identifier=<BINANCE__…_PORTFOLIO>, …, *_data_node_uid=…)` to persist + link.

### 5. `src/portfolios/config.py` — project defaults + identifiers
Portfolio `unique_identifier` scheme (e.g. `BINANCE__TOP_100_MCAP_SPOT__USDT__PORTFOLIO`), default
frequency (`1d`), commission, rebalance strategy, calendar (`24/7`). Single source of truth, mirroring
`src/settings.py` conventions (`PROJECT_NAMESPACE`, `PROJECT_TABLE_APP`).

### 6. Migrations
- Portfolio/signal/price **library** tables (`PortfoliosTS`, `PortfolioWeightsTS`, `SignalWeightsTS`,
  `PortfolioMetadata`, `RebalanceStrategyMetadata`, `SignalMetadata`, `ExternalPricesTS`,
  `InterpolatedPricesTS`) are **ms-markets-owned** — they must exist in the active namespace but are
  **not** added to this project's migration registry (ADR 0006: the project registry holds
  project-owned tables only).
- If §3 introduces a **project-owned** market-cap storage table, add it to
  `src/migrations/registry.py` and migrate via `mainsequence migrations upgrade head`.

### 7. CLI
New `portfolio` subcommand in `src/cli/main.py` (+ `src/cli/portfolio_entry.py`), e.g.
`portfolio create market-cap --asset-category BINANCE__TOP_100_MCAP_SPOT__USDT --frequency 1d
[--rebalance immediate]`, plus debug configs in `.vscode/launch.json` mirroring the existing CLI
entries.

## Data flow

1. Resolve the market-cap `AssetCategory` → ranked `asset_uids` (existing).
2. Ensure bars exist for the category (`run-bars-datanode --asset-category … --frequency 1d`).
3. `market_cap_series` joins bar `close` × `circulating_supply` → market-cap time series.
4. `MarketCap` signal reads the market-cap series → `SignalWeightsTS` (raw market-cap weights).
5. `ImmediateSignal` applies execution → `PortfolioWeights` node → `PortfolioWeightsTS`.
6. `PortfoliosDataNode` reads weights + interpolated bar prices → `PortfoliosTS` (NAV/return).
7. `Portfolio.upsert(...)` persists identity and links the signal/weights/portfolio DataNode uids.

## Integration decisions to settle during implementation

- **Price column bridge** (`unique_identifier` → `asset_identifier`): pick approach A (republish to
  `ExternalPricesTS`) vs B (direct table reuse). Recommend A unless B is confirmed supported. This is
  the main integration risk.
- **Market-cap series fidelity**: we only have a **current** `circulating_supply` snapshot, so
  `close × supply` gives a *price-driven* historical market cap (supply held constant). Acceptable for
  v1 ranking/weighting; document the approximation. Future: snapshot supply over time.
- **Simpler first step**: `FixedWeights` from current `MarketCapEntry.market_cap_usd` shares is a valid
  v0 that exercises the whole pipeline before the historical market-cap series lands.
- **Library-table availability**: confirm the `msm_portfolios` tables are migrated in the active
  namespace before first run (dependency, not project-owned).
- **Auth/namespace**: runs in the active `MSM_AUTO_REGISTER_NAMESPACE`; the SDK auto-resolves the pod
  data source once authenticated (`mainsequence login`).

## Proposed module layout

```
src/portfolios/
  __init__.py
  config.py             # identifiers, defaults (frequency, commission, calendar, rebalance)
  prices.py             # bar series -> ms-markets price contract (source_time_index_meta_table_uid)
  market_cap_series.py  # close × circulating_supply -> market-cap time series for the MarketCap signal
  builder.py            # orchestrate ms-markets MarketCap + rebalance + PortfoliosDataNode -> Portfolio.upsert
src/cli/portfolio_entry.py   # `portfolio` CLI entry (+ wire into src/cli/main.py)
```

## Reused ms-markets API (do not reimplement)

| Concern | ms-markets symbol | Location |
|---|---|---|
| Market-cap weighting | `MarketCap`, `MarketCapConfig` | `msm_portfolios/contrib/signals/market_cap.py` |
| Static weighting (v0) | `FixedWeights`, `FixedWeightsConfig` | `msm_portfolios/contrib/signals/fixed_weights.py` |
| Rebalance | `ImmediateSignal` / `TimeWeighted` | `msm_portfolios/rebalance_strategy/` |
| Portfolio engine | `PortfoliosDataNode` | `msm_portfolios/data_nodes/portfolios/` |
| Prices | `PricesConfiguration`, `InterpolatedPrices`, `ExternalPricesStorage` | `msm_portfolios/configuration.py`, `…/contrib/prices/data_nodes.py`, `…/data_nodes/prices/storage.py` |
| Config | `AssetsConfiguration`, `PortfolioConfiguration`, … | `msm_portfolios/configuration.py` |
| Identity | `Portfolio.upsert` | `msm.api.portfolios` / `msm/models/portfolios/core.py` |

## Open questions

1. Can `PortfoliosDataNode` consume a price table keyed by `unique_identifier` directly, or is
   republishing to `ExternalPricesTS` required? (decides `prices.py`).
2. Is there an existing ms-markets market-cap **DataNode** (not just the signal) we should publish to,
   or do we own the market-cap series table?
3. Calendar/`portfolio_index` prerequisites: does `Portfolio.upsert` require a pre-existing
   `Calendar` (`24/7`) and `Index` row, and should the builder get-or-create them?
4. Spot-only first, or also USD-M futures categories?

## Consequences

- **Pros**: portfolio logic (weights, rebalance, backtest NAV) is ms-markets', so it stays consistent
  with the platform and needs no maintenance here; the project only owns thin adapters + orchestration.
  Reuses the existing universe and bar DataNodes directly.
- **Cons / risks**: the price column bridge and the market-cap-series construction are new integration
  surfaces; the current supply snapshot makes historical market cap an approximation; library tables
  must be migrated in the namespace as a prerequisite.
- **Scope**: net-new `src/portfolios/` + a CLI command (+ optional project-owned market-cap storage
  table in the migration provider). No changes to existing asset/bar/account code.
```
