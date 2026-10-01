# CLI Reference

All commands are available both under the umbrella `binance-connectors <command>` and via the dedicated
console scripts in `pyproject.toml`. Run any command with `--help` for full options.

**Prerequisites for commands that hit the platform** (everything except `--help` and offline parsing):
authenticate with `mainsequence login`, and ensure the project MetaTables are migrated
(`metatables migrations upgrade head --provider src.migrations:migration`; see *Migrations* below).
Commands run in the active namespace (`MSM_AUTO_REGISTER_NAMESPACE`).

## Console scripts (`pyproject.toml`)

| Script | Maps to |
|---|---|
| `binance-connectors <command>` | `src.cli.main:main` (umbrella for every command below) |
| `register-asset …` | `src.cli.register_asset_entry:main` |
| `register-top-market-cap-assets …` | `src.cli.register_top_market_cap_assets_entry:main` |
| `create-asset-category …` | `src.cli.create_asset_category_entry:main` |
| `run-bars-datanode …` | `src.cli.run_bars_datanode_entry:main` |
| `account …` | `src.cli.account_entry:main` |
| `portfolio …` | `src.cli.portfolio_entry:main` |

`migrations` is available as `binance-connectors migrations …` (no dedicated script).

## Market-cap Universes

Create and preview a source, create its empty Universe, then dry-run and explicitly execute it:

```bash
binance-connectors universe-source create --name "Top 100 crypto" --top-n 100
binance-connectors universe-source preview <SOURCE_UID>
binance-connectors universe create --source-uid <SOURCE_UID>
binance-connectors universe run <UNIVERSE_UID>
binance-connectors universe run <UNIVERSE_UID> --execute
binance-connectors universe lock <UNIVERSE_UID>
binance-connectors universe unlock <UNIVERSE_UID>
binance-connectors run-market-cap-datanode --universe-uid <UNIVERSE_UID>
```

The source selects base currencies; it does not store a quote currency or register spot/futures
instruments. Stablecoins are excluded by default.

Universe locking is a reversible materialization and signal-consumption gate. It preserves
the linked category, membership, published observations, configurations, and Job definitions. It
does not pause or unschedule those Jobs; manage their lifecycle separately when a full operational
stop is required. An existing Signal Job will fail on its next run while the Universe is locked,
whereas a Portfolio Job may continue from already-published signal and bars data.

## Assets

Register a single Binance asset (spot pair or USD-M perpetual):
```
register-asset --asset-class spot         --symbol BTC/USDT
register-asset --asset-class usdm-future  --symbol BTCUSDT
```

Register the top-N assets by market cap (also creates/syncs the market-cap category):
```
register-top-market-cap-assets --asset-class spot --top-n 100 --quote-asset USDT
```
Stablecoin base assets are excluded by default when resolving the market-cap universe. Pass
`--include-stablecoins` only when the category should include symbols such as USDT, USDC, USDS,
USD1, or USDE.

## Asset categories

The top-market-cap `AssetCategory` (`BINANCE__TOP_<N>_MCAP`) is created/synced as part of
`register-top-market-cap-assets`. The category stores base market-cap assets such as
`BTC__BINANCE`; quote and asset class are selection/valuation inputs, not category identity. The
standalone command refreshes the same category from already-registered base assets
(`--asset-class` accepts `usdm-future` only):
```
create-asset-category market-cap --asset-class usdm-future --top-n 100 --quote-asset USDT
```
The standalone category command uses the same stablecoin exclusion policy and also accepts
`--include-stablecoins`.

## Bars (price DataNodes)

Run/backfill OHLC bars for a single ticker or a whole category, at a frequency:
```
run-bars-datanode ohlc --frequency-id 1d --asset-class spot --ticker BTC/USDT
run-bars-datanode ohlc --frequency-id 1d --asset-category BINANCE__SPOT_PAIRS__USDT
```

## Accounts

Register a Binance account and snapshot its holdings (API key defaults to the `BINANCE_API_KEY`
platform secret; the secret is read from the secret store, never passed as a flag):
```
account register --account-family spot
account register --account-family usdm_futures
```

## Portfolios

The preferred ADR 0013 workflow uses durable resources and dedicated Main Sequence Jobs:

```bash
binance-connectors signal-job create --name "Top crypto market cap" --universe-uid <UNIVERSE_UID> --schedule-type interval --schedule-every 1 --schedule-period days
binance-connectors signal-job list
binance-connectors signal-job run <SIGNAL_CONFIGURATION_UID>
binance-connectors signal-job observations <SIGNAL_CONFIGURATION_UID>

binance-connectors bars-configuration create --name "Daily Binance bars"
binance-connectors bars-configuration list

binance-connectors portfolio-rebalance create --name "Daily crypto close"

binance-connectors portfolio create --name "Top crypto in USDT" --signal-configuration-uid <SIGNAL_CONFIGURATION_UID> --bars-configuration-uid <BARS_CONFIGURATION_UID> --rebalance-configuration-uid <REBALANCE_CONFIGURATION_UID> --valuation-quote-asset-uid <USDT_ASSET_UID> --schedule-type interval --schedule-every 1 --schedule-period days
binance-connectors portfolio preflight <PORTFOLIO_CONFIGURATION_UID>
binance-connectors portfolio run <PORTFOLIO_CONFIGURATION_UID>
binance-connectors portfolio runs <PORTFOLIO_CONFIGURATION_UID>
```

Prepare persistent interpolated-price storage as an operator migration step, or verify it without writes:

```bash
binance-connectors portfolio prepare-interpolated-prices --frequency-id 1d
binance-connectors portfolio prepare-interpolated-prices --frequency-id 1d --check-only
```

Portfolio preflight and `--check-only` never register assets, publish data, generate a revision, or apply a migration. Signal and portfolio Job entrypoints resolve their configuration from `JOB_RUN_UID`; they do not accept business arguments.

The category-based commands below remain available as legacy compatibility paths.


Build a market-cap-weighted portfolio for an **existing** category (assumes assets + bars exist; the
portfolio run drives the whole DataNode graph via `update_tree`):
```
portfolio market-cap --asset-category BINANCE__TOP_100_MCAP --frequency-id 1d --quote-asset USDT
```

**One-shot** (creates the category + registers the top-N assets if missing, then builds the portfolio):
```
portfolio mkcap top_50
portfolio mkcap top_100 --asset-class usdm-future --quote-asset USDT --frequency-id 1d
portfolio mkcap top_50 --refresh        # force re-registering the top-N even if the category exists
```

## Migrations

Generate a **scoped, named** revision — only the tables you select. The default project provider is
narrow and does not enumerate every Binance bar family/frequency. Scopes: `assets`, `accounts`,
`portfolio`, `universes`, `market-cap`, `bars` (default `1d` trade-time bars),
`bars:<freq>` / `bars:trade:<freq>` for one
trade-time bar table, `bars:kline:<freq>` for one kline table, `bars:imbalance`, and `all` for the
default provider scope; or an explicit table identifier via `--table`. The `--name` becomes the
Alembic message (revision filename); all scopes share one version table / history.
```
binance-connectors migrations revision --scope portfolio --name "add market cap table"
binance-connectors migrations revision --scope bars:1d
binance-connectors migrations revision --scope bars:kline:1d --name "add 1d kline bars"
binance-connectors migrations revision --scope accounts,assets --name "account + asset tables"
binance-connectors migrations revision --table BinanceMarketCapTS --name "market cap series"
binance-connectors migrations revision --scope universes,market-cap --name "ADR 0012 universes and observed market cap"
binance-connectors migrations revision --scope portfolio-configurations --name "ADR 0013 portfolio configurations"
```

Inspect / apply (`metatables` client commands from `mainsequence-metatable`, full provider):
```
metatables migrations current --provider src.migrations:migration
metatables migrations upgrade head --provider src.migrations:migration
```

The scoped `binance-connectors migrations revision` wrapper calls the same `metatables migrations
revision` command in-process. `python -m metatables.cli.app` is the module form of the `metatables`
console script. The `mainsequence` 9 CLI no longer has a `migrations` command group.

## Physical table names

Project tables are named `binance_connectors__<concept>[_<frequency>]__<namespace>` — e.g.
`binance_connectors__barskl_1m__<namespace_slug>` (kline 1m),
`…__barstrd_1d__…` (trade-time 1d), `…__barsimb__…` (imbalance), `…__acct_spot__…`, `…__acct_usdm__…`,
`…__asset_char__…`, `…__mktcap_1d__…`, `…__universe_source__…`,
`…__asset_universe__…`, `…__market_cap_signal_configuration__…`, `…__portfolio_rebalance_configuration__…`, and `…__market_cap_portfolio_configuration__…`. The logical identifier
(`__metatable_identifier__`) is unchanged.
