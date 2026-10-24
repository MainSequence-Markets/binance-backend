# ADR 0008: Market-Cap Portfolios From Binance Asset Categories

Status: Proposed

Implementation note: the portfolio execution contract in this record is superseded by
[ADR 0010](0010-ms-markets-1-0-13-and-capability-api.md). The market-cap domain decision remains
useful historical context. Migrations now follow [ADR 0016](0016-deployment-migration-job.md):
local development applies them with `metatables --local migrations upgrade --provider
src.migrations:migration`, and hosted runtimes are migrated only by the deployment workflow's
migration Job.

Date: 2026-06-07

## Context

The project can already (a) build **market-cap asset categories** from Binance assets and (b) publish
**OHLC bar DataNodes** (prices) for those assets. It has **no portfolio layer** — nothing turns a
category + prices into a weighted, rebalanced portfolio with a NAV/return series.

What already exists in this project:

- **Universe** — `src/market_universe.py` builds and syncs the market-cap `AssetCategory`
  (`build_top_market_cap_asset_category_unique_identifier()`,
  `sync_top_market_cap_spot_asset_category()`), named
  `BINANCE__TOP_<N>_MCAP` (e.g. `BINANCE__TOP_100_MCAP`). The category holds **ranked base
  market-cap asset UIDs** such as `BTC__BINANCE` via
  `msm.api.assets.AssetCategory.replace_memberships()`. It does not encode spot/futures or quote.
- **Market-cap facts** — `src/extractors/market_cap.py` → `MarketCapEntry(rank, symbol, price_usd,
  circulating_supply, market_cap_usd, …)`, from the Binance products API, cached
  (`get_market_cap_entries()`). This is a **current snapshot**, not a historical series.
- **Prices** — `src/data_nodes/binance_bars.py` (`BinanceTradeTimeBarsNode`) + per-frequency storage
  `binance_<freq>_trade_bars` / `binance_<freq>_kline_bars`
  (`src/data_nodes/binance_bars_storage.py`), keyed `(time_index, asset_identifier)` with
  `open/high/low/close/volume`. Bars can run for a whole category.
- **Asset identity** — market-cap category members are base assets (`BASE__BINANCE`). Source price
  assets are derived later from the base asset plus the requested quote (`BASE/QUOTE__BINANCE`).

What ms-markets already provides (installed here: `msm`, `msm_portfolios`, `msm_pricing`) — the intent
is to **reuse this 100%, not reimplement weighting/backtesting**:

- **Built-in market-cap signal** — `msm_portfolios.contrib.signals.market_cap.MarketCap`
  (+ `MarketCapConfig`), a `SignalWeights` DataNode that reads a market-cap time series, applies
  top-N + liquidity (ATVR) filters, and normalizes to weights
  (`weights = mc.div(mc.sum(axis=1), axis=0)`). `FixedWeights` is the static-weight alternative.
- **Rebalance strategies** — `msm_portfolios.rebalance_strategy.ImmediateSignal` / `TimeWeighted`.
- **Portfolio engine** — `msm_portfolios.data_nodes.PortfoliosDataNode` consumes signal weights +
  prices and writes `PortfolioWeightsTS` (executed weights) and `PortfoliosTS` (NAV/return).
- **Price contract** — the portfolio build receives an explicit
  `PortfolioBuildConfiguration.valuation_source_instance`. For this project that instance is
  `msm_portfolios.contrib.prices.InterpolatedPrices`, configured with the registered Binance
  trade-time bars table as its source and `ffill` interpolation.
- **Identity** — `msm.api.portfolios.Portfolio.upsert(unique_identifier, calendar_uid,
  published_index_uid=optional_index_reference, …)` pre-registers the portfolio row. The current
  `PortfoliosDataNode.run(update_pointers=True)` registration contract links
  `signal_weights_data_node_uid`, `portfolio_weights_data_node_uid`, and `portfolio_data_node_uid`.
- **Config classes** — `msm_portfolios.configuration`: `PortfolioConfiguration`,
  `PortfolioBuildConfiguration`, `PortfolioExecutionConfiguration`, `BacktestingWeightsConfig`,
  `PortfolioMarketsConfig`.

So the portfolio "brain" (weights, rebalance, NAV) is all in ms-markets. The project only needs an
**orchestration + adapter layer** that points ms-markets at our universe and our prices.

## Decision

Add a new `src/portfolios/` package that builds **market-cap-weighted portfolios from a Binance
market-cap `AssetCategory`** by configuring and running the ms-markets portfolio machinery. The project
supplies three project-specific things; ms-markets does the rest:

1. **Universe** = our existing market-cap `AssetCategory` resolved to an explicit asset list.
2. **Prices** = an explicit `InterpolatedPrices` node sourced from our Binance trade-time bars.
3. **Market-cap series** = `bar close × circulating_supply`, published as the `market_cap_time_series`
   the `MarketCap` signal consumes — this is how "prices from our data nodes" feed the weighting.

The weights (`MarketCap`), execution (`ImmediateSignal`), and NAV (`PortfoliosDataNode`) are **reused
unchanged** from `msm_portfolios`.

## Architecture

```
Legend:   [E] existing code        [N] new (src/portfolios)        [M] ms-markets (reused as-is)


[E] UNIVERSE ── market_universe.py → AssetCategory
                BINANCE__TOP_N_MCAP  →  ranked base asset_uids
        │
        ▼
[E] BAR DATANODES ── binance_<freq>_*_bars
                     key (time_index, asset_identifier) · open/high/low/close · volume
        │ close prices
        ├─────────────────────────────────────────────┐
        ▼                                               ▼
[N] market_cap_series.py                        [N] prices.py
    market_cap = close × S_last                  bars table (keys on asset_identifier)
    (S_last = last-observed supply)               → read directly, no re-key
    → market-cap series (+ price, volume)        → price table uid
        │ market-cap TS                                 │ price table uid
        ▼                                               │
[M] MarketCap signal                                    │
    → SignalWeightsTS                                   │
        │                                               │
        ▼                                               │
[M] ImmediateSignal (rebalance)                         │
        │ executed weights                              │
        ▼                                               ▼
[M] PortfoliosDataNode.run(update_pointers=True)
    consumes explicit InterpolatedPrices to value the book
        ├──▶ PortfolioWeightsTS   (executed weights, per asset)
        └──▶ PortfoliosTS         (portfolio NAV / return)
        │
        ▼
[M] Portfolio.upsert(...) ── links signal / weights / portfolio node uids


End-to-end orchestration:  [N] src/portfolios/builder.py
```

## Historical market cap (return-anchored estimate)

We have no historical circulating-supply feed (Binance exposes only a **current** snapshot via the
products API, `extractors/market_cap.py`). We do already have historical **price** and **volume** (our
bar DataNodes), so the only missing input is historical **supply**. We estimate it by **anchoring on the
last observed supply per asset and carrying market cap back with daily price returns**:

```
anchor:      MC_i(T) = S_i(last) × close_i(T)
carry back:  MC_i(t) = MC_i(T) × Π_{k=t+1..T} 1/(1+r_k)      (r_k = daily close return)
  ⇒          MC_i(t) = S_i(last) × close_i(t)                (daily market-cap return = price return)
```

At the anchor `T` (now), `MC = S_last × close_T` is the **true current market cap**, so a backtest is
pinned to the real market cap at the present and is the return-implied estimate before that. This needs
**no external feed** — only our bars + the supply snapshot we already pull.

**Be clear-eyed (documented so the weights aren't silently biased):**

- The per-asset **last supply is the cross-sectional anchor** — it is what sets the *relative* sizes
  between assets at each date. Returns alone can't (they're scale-free per asset), but we have that
  supply per asset, so it works.
- The estimate is **tight for established large-caps and short lookbacks** (supply ≈ flat) and **drifts
  on long backtests for high-issuance / token-unlock / burn names** (their real past supply was
  smaller/larger). For top-N market-cap **ranking and weighting** that is usually acceptable; for a
  multi-year backtest it is an approximation to note.

If a real supply history ever lands (multi-point supply snapshots or an external feed), the only change
is to anchor on the *most-recent supply as-of each date* and return-chain within the gaps — same code
path.

## Components

### 1. Universe adapter (reuse existing)
Resolve the market-cap `AssetCategory` `unique_identifier` to an explicit base-asset list. The
portfolio builder derives tradable source price assets from that list plus the valuation quote asset.

### 2. `src/portfolios/prices.py` — resolve the valuation source
The Binance bar storage keys on the ms-markets **`asset_identifier`** dimension (ADR 0005 /
`binance_bars_storage.py`, conformed to the `AssetIndexedDataNode` contract), so `PortfoliosDataNode`
reads it **directly — no bridge/re-key**. This module resolves the registered trade-time bars
storage UID used to configure the explicit `InterpolatedPrices` node.

### 3. `src/portfolios/market_cap_series.py` — market-cap time series DataNode
Publishes the `MarketCap` signal's `market_cap`/`price`/`volume` series using the **return-anchored
estimate** (see *Historical market cap* above): `market_cap = bar.close × S_last`, `price = bar.close`,
`volume = bar volume`, keyed `(time_index, asset_identifier)`. `S_last` is the last-observed circulating
supply per asset (`MarketCapEntry.circulating_supply`, `src/extractors/market_cap.py`) folded in as a
**static per-asset anchor** (not a DataNode). The node's only updater dependency is the bar updater;
when only a table UID is available, it uses `TimeIndexTableRef.from_uid(<bar table uid>)` for
read-only access. Its project-owned output table (`BinanceMarketCapStorage`, keyed
`(time_index, asset_identifier)`) is registered through the SDK migration provider per ADR 0006 (§6).

### 4. `src/portfolios/builder.py` — orchestration (the only "new logic")
Assembles the ms-markets config and runs it:
- `InterpolatedPricesConfig(source_time_index_meta_table_uid=<bars uid>, upsample_frequency_id=…, intraday_bar_interpolation_rule="ffill", asset_list=…)`
- `PortfolioBuildConfiguration(valuation_source_instance=<InterpolatedPrices>, valuation_column="close", …)`
- `MarketCapConfig(asset_list=…, market_cap_time_series=MarketsTimeSeries(unique_identifier=<our market-cap series>), …)` → `MarketCap.from_signal_configuration(...)`
- `ImmediateSignal(calendar_key="24/7")` (crypto trades 24/7)
- `PortfolioConfiguration(PortfolioBuildConfiguration(...), PortfolioMarketsConfig(portfolio_name=…))`
- `Portfolio.upsert(unique_identifier=<…__PORTFOLIO>, …)` → pre-register the portfolio identity.
- `PortfoliosDataNode(...).set_portfolio_configuration(...).run(update_pointers=True)` → writes
  `SignalWeightsTS`, `PortfolioWeightsTS`, `PortfoliosTS`, then links the produced DataNode UIDs onto
  the `Portfolio` row.

### 5. `src/portfolios/config.py` — project defaults + identifiers
Portfolio `unique_identifier` scheme (e.g. `BINANCE__TOP_100_MCAP__PORTFOLIO`), default
frequency (`1d`), commission, rebalance strategy, calendar (`24/7`). Mirrors `src/settings.py`
conventions (`PROJECT_NAMESPACE`, `PROJECT_TABLE_APP`).

### 6. Migrations
- Portfolio/signal/price **library** tables (`PortfoliosTS`, `PortfolioWeightsTS`, `SignalWeightsTS`,
  `PortfolioMetadata`, `RebalanceStrategyMetadata`, `SignalMetadata`, `ExternalPricesTS`) are
  **ms-markets-owned** — they must exist in the active namespace but are
  **not** added to this project's migration registry (ADR 0006).
- The `InterpolatedPricesTS.<hash>` storage table is dynamic and depends on the source bars table UID,
  cadence, upsample frequency, and interpolation rule. The example prepares this derived table with a
  project-local dynamic migration provider before the portfolio graph runs.
- §3's project-owned `BinanceMarketCapStorage` (the market-cap series storage) is added to
  `src/migrations/registry.py` and migrated via `mainsequence migrations upgrade head`.

### 7. CLI
New `portfolio` subcommand in `src/cli/main.py` (+ `src/cli/portfolio_entry.py`), e.g.
`portfolio create market-cap --asset-category BINANCE__TOP_100_MCAP --quote-asset USDT --frequency 1d
[--rebalance immediate]`, plus `.vscode/launch.json` debug configs mirroring the existing CLI entries.

## Data flow

1. Resolve the market-cap `AssetCategory` → ranked base asset UIDs.
2. Derive source price assets from the base assets and quote asset, then ensure bars exist for those
   source price assets.
3. `market_cap_series` emits `market_cap = close × S_last`, `price = close`, `volume` (return-anchored
   estimate; see *Historical market cap*) → market-cap time series.
4. `MarketCap` signal reads the market-cap series → `SignalWeightsTS` (raw market-cap weights).
5. `ImmediateSignal` applies execution → `PortfolioWeights` node → `PortfolioWeightsTS`.
6. `PortfoliosDataNode` reads weights + interpolated bar prices → `PortfoliosTS` (NAV/return).
7. `PortfoliosDataNode.run(update_pointers=True)` links the signal/weights/portfolio DataNode UIDs
   onto the pre-registered `Portfolio` row.

## Integration decisions to settle during implementation

- **Price source**: resolved — the bar storage was conformed to the ms-markets `asset_identifier`
  dimension, so the portfolio reads our bars directly (no bridge). Requires migrating the renamed bar
  columns (see Consequences).
- **Historical market cap**: estimated via the return-anchored method (last-observed supply ×
  historical close); see *Historical market cap* for the formula and documented caveats. No external
  feed; the series equals the true market cap at the present.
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
  prices.py             # resolve registered Binance bars storage for explicit price dependencies
  market_cap_series.py  # market_cap = close × S_last (return-anchored) -> MarketCap signal series
  builder.py            # orchestrate ms-markets MarketCap + rebalance + PortfoliosDataNode pointer updates
src/cli/portfolio_entry.py   # `portfolio` CLI entry (+ wire into src/cli/main.py)
```

## Reused ms-markets API (do not reimplement)

| Concern | ms-markets symbol | Location |
|---|---|---|
| Market-cap weighting | `MarketCap`, `MarketCapConfig` | `msm_portfolios/contrib/signals/market_cap.py` |
| Static weighting (v0) | `FixedWeights`, `FixedWeightsConfig` | `msm_portfolios/contrib/signals/fixed_weights.py` |
| Rebalance | `ImmediateSignal` / `TimeWeighted` | `msm_portfolios/rebalance_strategy/` |
| Portfolio engine | `PortfoliosDataNode` | `msm_portfolios/data_nodes/portfolios/` |
| Prices | `InterpolatedPrices`, `ExternalPricesStorage` | `…/contrib/prices/data_nodes.py`, `…/data_nodes/prices/storage.py` |
| Config | `PortfolioBuildConfiguration`, `PortfolioConfiguration`, … | `msm_portfolios/configuration.py` |
| Identity | `Portfolio.upsert` | `msm.api.portfolios` / `msm/models/portfolios/core.py` |

## Implementation Tasks

- [x] **T1 — Package skeleton + config** (done). `src/portfolios/__init__.py`, `config.py`: portfolio /
  index `unique_identifier` scheme (`…__PORTFOLIO` / `…__INDEX`), defaults (frequency `1d`, commission,
  `num_top_assets`), 24/7 calendar identifiers, and `MARKET_CAP_SERIES_IDENTIFIER`.
- [x] **T2 — Return-anchored market-cap series** (done). `src/portfolios/market_cap_series.py`:
  `BinanceMarketCapStorage` (project-app MetaTable keyed `(time_index, asset_identifier)` with
  `market_cap`/`price`/`volume`) + `BinanceMarketCap` (`AssetIndexedDataNode`) computing
  `market_cap = close × S_last`, `dependencies() -> {"bars_ts": …}`, supply as a static anchor.
- [x] **T3 — Conform bars to `asset_identifier`** (done; schema migration pending).
  `binance_bars_storage.py` (3 storage classes) + `binance_bars.py` (3 frame sites): asset
  dimension/column renamed `unique_identifier → asset_identifier` (value + FK unchanged) to match the
  `AssetIndexedDataNode` contract, so the portfolio reads our bars directly. Migrating the existing bar
  tables is the operator step — see *Remaining*.
- [x] **T4 — Price source** (done). `src/portfolios/prices.py`: resolves the registered bar storage
  UID used to configure explicit `InterpolatedPrices` dependencies (no bridge — bars key on
  `asset_identifier`).
- [x] **T5 — Orchestration builder** (done; live run auth-gated). `src/portfolios/builder.py`:
  `build_market_cap_portfolio(...)` — resolve the category universe + per-asset supply anchor, publish
  the market-cap series, pre-register the portfolio row, configure the ms-markets `MarketCap` signal +
  `ImmediateSignal` + `PortfoliosDataNode`, and run with the default `update_pointers=True` so
  ms-markets links the signal/weights/portfolio node UIDs. Heavy `msm_portfolios` imports deferred so
  the module imports offline.
- [x] **T6 — Migration registration** (provider updated; apply pending auth). `BinanceMarketCapStorage`
  added to `src/migrations/registry.py` (project-owned table → SDK migration provider, ADR 0006).
- [x] **T7 — CLI** (done). `portfolio market-cap --asset-category … --frequency-id … --top-n …` in
  `src/cli/main.py` + `src/cli/portfolio_entry.py` + `pyproject` script + a `.vscode/launch.json` debug
  config. Args parse-verified.

### Remaining (not code-complete)

- **Migrate** the renamed bar columns + the new `BinanceMarketCapStorage` and dynamic
  `InterpolatedPrices` storage: the full example setup now generates/applies the static project
  migration and then the dynamic interpolation migration. Backfill / re-run bars so existing data
  carries the `asset_identifier` column.
- **Live run** (auth-gated): `mainsequence login` → run bars for the category → `portfolio market-cap …`,
  verifying `SignalWeightsTS` / `PortfolioWeightsTS` / `PortfoliosTS` and the `Portfolio` identity
  linked by `PortfoliosDataNode.run(update_pointers=True)`, then an idempotent re-run.
- **Confirm the code `NOTE`s** against the live API: market-cap series identifier resolution
  (namespaced), the `PortfoliosDataNode` portfolio-resolver interface, and the returned portfolio
  registration object.

## Open questions

1. (Resolved) Bars now key on the ms-markets `asset_identifier` dimension, so `PortfoliosDataNode`
   reads them directly — no `ExternalPricesTS` republish needed.
2. Is there an existing ms-markets market-cap **DataNode** (not just the signal) we should publish to,
   or do we own the market-cap series table?
3. (Resolved) The builder pre-registers the `Calendar`, optional published `Index`, and `Portfolio`
   identity; ms-markets owns the final DataNode pointer update during `PortfoliosDataNode.run`.
4. Spot-only first, or also USD-M futures categories?

## Consequences

- **Pros**: portfolio logic (weights, rebalance, backtest NAV) stays ms-markets', consistent with the
  platform and needing no maintenance here; the project owns only thin adapters + orchestration, and
  reuses the existing universe and bar DataNodes directly.
- **Cons / risks**: conforming the bars to `asset_identifier` is a schema change to the existing
  `binance_<freq>_*_bars` tables (column rename → migration + backfill/re-run); the market cap is a
  return-anchored estimate (supply held flat — exact at the present, an approximation for long backtests
  on high-supply-change names); library tables must be migrated in the namespace as a prerequisite.
- **Scope**: net-new `src/portfolios/` + a CLI command (+ optional project-owned market-cap storage
  table in the migration provider). No changes to existing asset/bar/account code.

## Validation Plan

1. Offline: `compileall src` passes; `import src.portfolios` and `import src.portfolios.builder`
   (deferred ms-markets imports) succeed; the three bar tables key on `(time_index, asset_identifier)`;
   `BinanceMarketCapStorage` is in the migration registry; the `portfolio market-cap` CLI parses to its
   handler. (All run here.)
2. Migrate (auth): `mainsequence migrations upgrade head --provider src.migrations:migration` creates
   `BinanceMarketCapStorage` and applies the bar-column rename.
3. End-to-end (auth + data source): run bars for the category, then `portfolio market-cap
   --asset-category … --frequency-id 1d` — verify the market-cap series, `SignalWeightsTS`,
   `PortfolioWeightsTS`, `PortfoliosTS`, and the `Portfolio` row with the three node UIDs linked by
   `PortfoliosDataNode.run`; re-run to confirm idempotency.
