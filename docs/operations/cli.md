# CLI Reference

All commands are available both under the umbrella `binance-connectors <command>` and via the dedicated
console scripts in `pyproject.toml`. Run any command with `--help` for full options.

**Prerequisites for commands that hit the platform** (everything except `--help` and offline parsing):
authenticate with `mainsequence login`, and ensure the project MetaTables are migrated
(`mainsequence migrations upgrade head --provider src.migrations:migration`; see *Migrations* below).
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

The top-market-cap `AssetCategory` (`BINANCE__TOP_<N>_MCAP_<TYPE>__<QUOTE>`) is created/synced as part of
`register-top-market-cap-assets` (both spot and usdm-future). The standalone command builds the
**usdm-future** category from already-registered assets (`--asset-class` accepts `usdm-future` only):
```
create-asset-category market-cap --asset-class usdm-future --top-n 100 --quote-asset USDT
```
The standalone category command uses the same stablecoin exclusion policy and also accepts
`--include-stablecoins`.

## Bars (price DataNodes)

Run/backfill OHLC bars for a single ticker or a whole category, at a frequency:
```
run-bars-datanode ohlc --frequency-id 1d --asset-class spot --ticker BTC/USDT
run-bars-datanode ohlc --frequency-id 1d --asset-category BINANCE__TOP_100_MCAP_SPOT__USDT
```

## Accounts

Register a Binance account and snapshot its holdings (API key defaults to the `BINANCE_API_KEY`
platform secret; the secret is read from the secret store, never passed as a flag):
```
account register --account-family spot
account register --account-family usdm_futures
```

## Portfolios

Build a market-cap-weighted portfolio for an **existing** category (assumes assets + bars exist; the
portfolio run drives the whole DataNode graph via `update_tree`):
```
portfolio market-cap --asset-category BINANCE__TOP_100_MCAP_SPOT__USDT --frequency-id 1d
```

**One-shot** (creates the category + registers the top-N assets if missing, then builds the portfolio):
```
portfolio mkcap top_50
portfolio mkcap top_100 --asset-class usdm-future --quote-asset USDT --frequency-id 1d
portfolio mkcap top_50 --refresh        # force re-registering the top-N even if the category exists
```

## Migrations

Generate a **scoped, named** revision — only the tables you select, so you don't autogenerate all 21 at
once. Scopes: `assets`, `accounts`, `portfolio`, `bars`, `bars:imbalance`, per-frequency `bars:<freq>`,
`all`; or an explicit table identifier via `--table`. The `--name` becomes the Alembic message (revision
filename); all scopes share one version table / history.
```
binance-connectors migrations revision --scope portfolio --name "add market cap table"
binance-connectors migrations revision --scope bars:1d
binance-connectors migrations revision --scope accounts,assets --name "account + asset tables"
binance-connectors migrations revision --table BinanceMarketCapTS --name "market cap series"
```

Inspect / apply (SDK commands, full provider):
```
mainsequence migrations current  --provider src.migrations:migration
mainsequence migrations upgrade head --provider src.migrations:migration
```

## Physical table names

Project tables are named `binance_connectors__<concept>[_<frequency>]__<namespace>` — e.g.
`binance_connectors__barskl_1m__mainsequence_examples` (kline 1m),
`…__barstrd_1d__…` (trade-time 1d), `…__barsimb__…` (imbalance), `…__acct_spot__…`, `…__acct_usdm__…`,
`…__asset_char__…`, `…__mktcap_1d__…`. The logical identifier (`__metatable_identifier__`) is unchanged.
