# CLI Reference

All commands are available both under the umbrella `binance-connectors <command>` and via the dedicated
console scripts in `pyproject.toml`. Run any command with `--help` for full options.

**Prerequisites for commands that hit the platform** (everything except `--help` and offline parsing):
authenticate with `mainsequence login`, and ensure the project MetaTables are migrated in the
environment the command uses: the local runtime with
`metatables --local migrations upgrade --provider src.migrations:migration`, hosted environments
by the deployment workflow's migration Job (see *Migrations* below). Commands run in the active
namespace (`MSM_AUTO_REGISTER_NAMESPACE`).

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

Register a Binance account and snapshot its holdings. The command validates the key and secret
against Binance and stores them encrypted in the account's detail row
([ADR 0021](../adr/0021-application-encrypted-account-credentials.md)); it reads nothing from
environment variables or shared Secrets. Pass the key and type the secret at the prompt, or pipe the
secret on stdin, so it never reaches the shell history:
```
account register --api-key <KEY> --account-family spot
printf '%s\n' "$SECRET" | account register --api-key <KEY> --account-family usdm_futures --api-secret-stdin
```
The process needs `value_reader` on the `BINANCE_CONNECTORS_DATA_KEY` Secret: a developer's SDK
session that can read it, or a workload that declares it.

## Portfolios

The preferred ADR 0013 workflow uses durable resources. Two Jobs declared in the workflow file run
them, one for signals and one for portfolios
([ADR 0018](../adr/0018-workflow-declared-configuration-jobs.md)). A configuration holds no
schedule or compute of its own: `--no-scheduled` leaves it out of its Job's daily scheduled run.

```bash
binance-connectors signal-job create --name "Top crypto market cap" --universe-uid <UNIVERSE_UID>
binance-connectors signal-job list
binance-connectors signal-job run <SIGNAL_CONFIGURATION_UID>
binance-connectors signal-job pause <SIGNAL_CONFIGURATION_UID>
binance-connectors signal-job resume <SIGNAL_CONFIGURATION_UID>
binance-connectors signal-job observations <SIGNAL_CONFIGURATION_UID>

binance-connectors bars-configuration create --name "Daily Binance bars"
binance-connectors bars-configuration list

binance-connectors portfolio-rebalance create --name "Daily crypto close"

binance-connectors portfolio create --name "Top crypto in USDT" --signal-configuration-uid <SIGNAL_CONFIGURATION_UID> --bars-configuration-uid <BARS_CONFIGURATION_UID> --rebalance-configuration-uid <REBALANCE_CONFIGURATION_UID> --valuation-quote-asset-uid <USDT_ASSET_UID>
binance-connectors portfolio preflight <PORTFOLIO_CONFIGURATION_UID>
binance-connectors portfolio run <PORTFOLIO_CONFIGURATION_UID>
binance-connectors portfolio runs <PORTFOLIO_CONFIGURATION_UID>
```

Prepare persistent interpolated-price storage in the local runtime, or verify it without writes:

```bash
binance-connectors portfolio prepare-interpolated-prices --frequency-id 1d
binance-connectors portfolio prepare-interpolated-prices --frequency-id 1d --check-only
```

Preparation requires the laptop's running local MetaTables API (`metatables serve --local`, started
from any checkout) in Local mode and runs `metatables --local migrations revision` and `upgrade`.
When no revision creates the local runtime's table yet, `revision --autogenerate` refuses it
("cannot see any provider physical tables"). Author that revision with the variables the
deployment migration Job prints, adding `--sqlalchemy-url sqlite:///<file>` with the local runtime
file that `metatables --local runtime status` reports, then run the command again
([Known gaps](index.md#known-gaps)).
Hosted environments get the storage from the deployment workflow's migration Job once a committed
revision creates the table. Portfolio preflight and `--check-only` never register assets, publish data, generate a revision, or apply a migration; `--check-only` verifies the environment the process selects. The signal and portfolio Job entry points take `--configuration-uid <uid>` for one configuration or `--scheduled` for the Job's scheduled run, and no other arguments.

Move the history of configurations still on the ms-markets core tables into this connector's
instances, switch them and register their Markets catalog rows (ms-markets ADR 0047; runbook in
[Portfolio series cutover](index.md#portfolio-series-cutover)). Without `--execute` it only reads
and counts:

```bash
binance-connectors portfolio move-series
binance-connectors portfolio move-series --execute
binance-connectors portfolio move-series --execute --portfolio-configuration-uid <PORTFOLIO_CONFIGURATION_UID>
```

Both directions run ms-markets' shared series moves; `msm series move
src.portfolios.series_cutover:series_moves` and `msm series rollback
src.portfolios.series_cutover:series_rollbacks` run the same moves for every configuration.
`--rollback` moves configurations on the instances back to the core tables while the Team still
writes them: it copies the instances' new rows back, removes each portfolio's Markets catalog row
(`PortfolioDatasets.unregister`), clears the moved signals' bindings
(`PortfolioDatasets.unregister_signal`) and sets `series_storage = markets`. It is a dry run
without `--execute` too:

```bash
binance-connectors portfolio move-series --rollback
binance-connectors portfolio move-series --rollback --execute --portfolio-configuration-uid <PORTFOLIO_CONFIGURATION_UID>
```

The category-based commands below remain available as legacy compatibility paths. They still write
the ms-markets core signal, portfolio and weights tables; only the interpolated prices follow this
connector's table.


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
`portfolio`, `universes`, `market-cap`, `portfolio-series` (the six ms-markets portfolio contract
instances), `bars` (default `1d` trade-time bars),
`bars:<freq>` / `bars:trade:<freq>` for one
trade-time bar table, `bars:kline:<freq>` for one kline table, `bars:imbalance`, and `all` for the
default provider scope; or an explicit table identifier via `--table`. The `--name` becomes the
Alembic message (revision filename); all scopes share one version table / history. `--local`
autogenerates against the laptop's running local MetaTables API (`metatables serve --local`, started
from any checkout). A scope whose tables are all new, such as `bars:kline:1d` before that table
exists, is refused while the history has heads ("cannot see any provider physical tables"). Write
such a revision by hand with `--no-autogenerate`; see [Known gaps](index.md#known-gaps).
```
binance-connectors migrations revision --local --scope portfolio --name "add market cap table"
binance-connectors migrations revision --local --scope bars:1d
binance-connectors migrations revision --local --scope bars:kline:1d --name "add 1d kline bars"
binance-connectors migrations revision --local --scope accounts,assets --name "account + asset tables"
binance-connectors migrations revision --local --table BinanceMarketCapTS --name "market cap series"
binance-connectors migrations revision --local --scope universes,market-cap --name "ADR 0012 universes and observed market cap"
binance-connectors migrations revision --local --scope portfolio-configurations --name "ADR 0013 portfolio configurations"
```

Apply and inspect in the local runtime (`metatables` client commands from `mainsequence-metatable`,
full provider):
```
metatables --local migrations upgrade --provider src.migrations:migration head
metatables --local migrations current --provider src.migrations:migration
```

Run `upgrade` and `downgrade` yourself only against the local runtime. Hosted environments are
migrated by the deployment workflow's migration Job, `src/jobs/migrate_binance_connectors.py`, which
runs before the API deploys; see [Deployment and migrations](index.md#deployment-and-migrations).
Revisions applied by the Job must stay usable by the release still serving: add first, and drop or
rename in a later release. `metatables migrations current --provider src.migrations:migration`
(read-only) reports the revision of the environment the process selects.

The scoped `binance-connectors migrations revision` wrapper calls the same `metatables migrations
revision` command in-process. `python -m metatables.cli.app` is the module form of the `metatables`
console script. The `mainsequence` 9 CLI no longer has a `migrations` command group.

## Physical table names

Project tables are named `binance_connectors__<concept>[_<frequency>]__<namespace>` — e.g.
`binance_connectors__barskl_1m__<namespace_slug>` (kline 1m),
`…__barstrd_1d__…` (trade-time 1d), `…__barsimb__…` (imbalance), `…__acct_spot__…`, `…__acct_usdm__…`,
`…__asset_char__…`, `…__mktcap_1d__…`, `…__universe_source__…`,
`…__asset_universe__…`, `…__market_cap_signal_configuration__…`, `…__portfolio_rebalance_configuration__…`, and `…__market_cap_portfolio_configuration__…`. The logical identifier
(`__metatable_identifier__`) is unchanged. The ms-markets portfolio contract instances are named
`binance_connectors__<contract>__main` (for example `binance_connectors__portfoliosts__main`,
identifier `binance-connectors.PortfoliosTS.main`) and the interpolated prices
`binance_connectors__interpolated_prices__<suffix>`.
