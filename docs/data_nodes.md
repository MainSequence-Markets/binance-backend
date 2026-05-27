# DataNodes

## Implemented Nodes

The repository now contains a first-pass Binance bar DataNode module at `src/data_nodes/binance_bars.py`.

The node-support logic lives separately in `src/data_nodes/binance_bars_support.py` so the DataNode module stays focused on config models and `DataNode` classes.

Raw-file path planning and raw-file storage concerns now live separately in `src/binance_raw_locations.py` and `src/binance_raw_storage.py`. That split allows bulk Binance raw-file ingestion to run outside the DataNode path.

The repository also includes `scripts/sync_binance_raw_files.py` for raw-file ingestion and `binance-connectors run-bars-datanode`, which builds a bars DataNode from explicit hashed configuration plus an explicit runtime scope and then runs one update cycle. The raw sync script can ingest an explicit symbol list, or when `--symbols` is omitted it resolves the same top-N spot and USD-M perpetual universes that the registration workflows use.

Current node classes:

- `BinanceKlineBarsNode`
- `BinanceTradeTimeBarsNode`
- `BinanceTradeImbalanceBarsNode`

Current config classes:

- `BinanceBarsBaseConfig`
- `BinanceKlineBarsConfig`
- `BinanceTradeTimeBarsConfig`
- `BinanceTradeImbalanceBarsConfig`

The package exports are available through `src/data_nodes/__init__.py`.

## Dataset Contracts

The migrated nodes are intentionally split by dataset meaning instead of reusing one legacy class for multiple incompatible outputs.

### `BinanceKlineBarsNode`

- table identifier pattern: `binance_<frequency>_kline_bars`
- source: Binance Vision kline zip files
- scope today: registered Binance spot pairs and registered Binance USD-M perpetuals
- output columns: `open`, `high`, `low`, `close`, `volume`, `quote_asset_volume`, `number_of_trades`, `taker_buy_base_asset_volume`, `taker_buy_quote_asset_volume`, `open_time`
- `open_time` is stored as `int64` UTC epoch nanoseconds because MainSequence forbids datetime payload columns outside the `time_index`

### `BinanceTradeTimeBarsNode`

- table identifier pattern: `binance_<frequency>_trade_bars`
- source: Binance Vision raw trades zip files
- scope today: registered Binance spot pairs and registered Binance USD-M perpetuals
- output columns: `open`, `high`, `low`, `close`, `volume`, `vwap`, `open_time`
- `open_time` is stored as `int64` UTC epoch nanoseconds because MainSequence forbids datetime payload columns outside the `time_index`

### `BinanceTradeImbalanceBarsNode`

- table identifier: `binance_trade_imbalance_bars`
- source: Binance Vision raw trades zip files
- scope today: registered Binance spot pairs and registered Binance USD-M perpetuals
- output columns: `open`, `high`, `low`, `close`, `volume`, `vwap`, `open_time`, `imbalance_at_close`
- `open_time` is stored as `int64` UTC epoch nanoseconds because MainSequence forbids datetime payload columns outside the `time_index`

## Asset Resolution Contract

The new nodes do not use the legacy `AssetCurrencyPair` or `AssetFutureUSDM` assumptions.

Spot bars now use the ms-markets asset-indexed DataNode foundation. Spot ticker scope resolves to
registered `currency_spot` assets in ms-markets `AssetTable`, and spot category scope resolves from
ms-markets `AssetCategory` / `AssetCategoryMembership` UUID memberships. The emitted
`unique_identifier` remains the registered spot pair identity, such as `BTC/USDT__BINANCE`.
Spot binding metadata for those migrated assets now comes from the project-owned
`BinanceAssetCharacteristics` sidecar instead of `asset.current_snapshot.venue_specific_properties`.

USD-M futures still use the legacy MainSequence `AssetCategory` and
`asset.current_snapshot.venue_specific_properties` reader path until the futures DataNode migration
is handled separately.

The category-backed flow is:

1. A top-N workflow maintains quote-specific categories such as `BINANCE__TOP_<N>_MCAP_SPOT__USDT` or `BINANCE__TOP_<N>_MCAP_USDM_FUTURE__USDT`.
2. The DataNode config points at that category by `unique_identifier`.
3. For spot categories, the node loads ms-markets UUID memberships and bulk-loads the corresponding `currency_spot` asset rows.
4. For USD-M futures categories, the node loads the legacy category asset ids and validates their Binance venue metadata.

Supported assets today:

- Binance spot pairs where:
  - `asset_type = currency_spot`
  - `unique_identifier` uses `<BASE>/<QUOTE>__BINANCE`
- Binance USD-M perpetuals where:
  - `venue = BINANCE_FUTURES`
  - `asset_kind = usdm_future`
  - `contract_type = PERPETUAL`
  - `binance_symbol` is present

Not supported yet:

- spot currencies
- futures venue currencies
- Binance options
- Binance USD-M delivery futures
- Binance COIN-M futures

## Config Model

The migrated config models follow the current MainSequence split between dataset meaning and updater scope.

Common updater-scope field:

- `asset_category_unique_identifier`
  - marked as `update_only`
  - used to resolve the live asset universe from MainSequence `AssetCategory`

Dataset-meaning fields:

- `frequency_id` for kline bars and trade-derived time bars
- `ema_alpha`, `warmup_bars`, and `warmup_lookahead_trades` for trade imbalance bars

The SDK-native `asset_list` path is still supported through the inherited `DataNodeConfiguration`, but the repository-level operational workflow now uses asset categories instead of explicit UID lists.

## Current CLI Runner Contract

The packaged CLI command is:

```bash
./.venv/bin/binance-connectors run-bars-datanode ohlc --frequency-id 1d --asset-category BINANCE__TOP_100_MCAP_SPOT__USDT
./.venv/bin/binance-connectors run-bars-datanode ohlc --frequency-id 1d --asset-class spot --ticker BTC/USDT
```

For the current CLI shape:

- `--frequency-id`
- `--asset-category` and `--ticker` are runtime scope selectors
- `--asset-class` is only used for ticker-based resolution
- `--force-update` controls the update cycle only

The important split is:

- hash configuration:
  - `ohlc`
  - `--frequency-id`
- runtime/update-only scope:
  - `--asset-category`
  - or `--ticker` plus `--asset-class`

The CLI enforces that exactly one runtime scope is provided. It no longer creates or refreshes top-N categories as part of the bars update path.

## Raw File Persistence And Mirrors

Large Binance raw files can be slow to download. The DataNode implementation therefore keeps a generalized raw-file materialization path instead of assuming Binance Vision is always the only source.

Default behavior:

- primary source is Binance Vision
- raw files are downloaded on demand
- temporary files are cleaned up after processing if no cache directory is configured

Optional environment-driven overrides:

- `BINANCE_RAW_FILE_CACHE_DIR`
  - local cache root for raw zip files
- `BINANCE_RAW_FILE_MIRROR_ROOT`
  - alternate raw-file root
  - supported forms: local path, `file://...`, `http://...`, `https://...`, `s3://bucket[/prefix]`
- `BINANCE_RAW_FILE_S3_ENDPOINT_URL`
  - endpoint override for S3-compatible backends such as MinIO
- `BINANCE_RAW_FILE_SPOT_DATA_PATH`
  - override for the spot raw-file prefix used under the selected mirror root
- `BINANCE_RAW_FILE_USDM_DATA_PATH`
  - override for the USD-M raw-file prefix used under the selected mirror root
- `BINANCE_RAW_FILE_TIMEOUT_SECONDS`
  - download timeout
- `BINANCE_RAW_FILE_MAX_RETRIES`
  - download retry count
- `BINANCE_BARS_JOBS`
  - max worker count for parallel per-asset processing
- `BINANCE_BARS_MAX_PENDING_FRAMES`
  - completed per-asset frames kept in memory before the node compacts them into one merged frame
- `BINANCE_BARS_MAX_MEMORY_MB`
  - optional memory budget for the accumulated update output
  - when this budget is set, the node compacts pending asset outputs aggressively and fails fast if the merged result itself is already too large
- `BINANCE_BARS_SOFT_RSS_MB`
  - optional process-RSS soft limit
  - when this limit is crossed, the node stops scheduling new assets after the current asset or raw zip finishes
- `BINANCE_BARS_HARD_RSS_MB`
  - optional process-RSS hard limit
  - when this limit is crossed, the node raises after the current asset or raw zip finishes instead of starting more work
- `BINANCE_TRADES_DATES_LIMIT_UPDATE`
  - update batch size for trade-derived bar nodes
- `BINANCE_TRADES_READ_CHUNK_ROWS`
  - pandas chunk size used while reading raw trade CSV data from the zip files

This keeps the old “persist raw files elsewhere” idea but removes hardcoded legacy cache or storage glue from the node architecture.

For mirror lookups, the node now expects the canonical nested layout under the configured spot or USD-M prefix:

- spot: `spot/<daily|monthly>/<trades|klines>/<SYMBOL>/...`
- USD-M: `futures/um/<daily|monthly>/<trades|klines>/<SYMBOL>/...`

## Current RAM Protections

The trade-derived bar path now includes four concrete RAM protections:

1. Time bars aggregate at asset scope instead of building one DataFrame per raw zip file and concatenating them later.
2. The shared `update()` path tracks completed asset outputs in an ordered per-asset mapping and compacts them into one merged frame as they accumulate, so the node does not have to keep a long anonymous list of individual asset outputs alive at once.
3. The scheduler checks process RSS before starting more assets and can stop queuing additional assets when the configured soft RSS limit is reached.
4. Each node checks process RSS again only after a raw zip has finished. If memory is tight, the node stops before the next zip for that asset instead of interrupting the zip that already started.

There is still one hard SDK boundary: `update()` must return a full DataFrame before persistence. That means these protections reduce avoidable intermediate spikes, but they do not remove the need to keep the final update batch itself in memory.

The zip-boundary rule is intentional: raw Binance zip files are never processed partially. A run may end early with only a subset of assets or only a subset of completed zips for an asset, but every started zip is read fully before the node stops or raises.

If the mirror root uses `s3://...`, enable the optional `s3` extra with:

```bash
uv sync --extra s3
```

That extra installs `boto3` only for deployments that actually need native S3 or MinIO access.

## Validation State

Verified in this repository:

- the new DataNode module exists under `src/data_nodes/binance_bars.py`
- the support module exists under `src/data_nodes/binance_bars_support.py`
- package exports are wired through `src/data_nodes/__init__.py`
- `python3 -m py_compile` passed for the new DataNode files

Not yet verified here:

- a sourced-auth import path for the DataNode module
- any live table creation or update against MainSequence

One important operational detail: importing `mainsequence.tdag` without the required MainSequence auth environment fails before a node can be instantiated, because the SDK bootstraps project/auth context during import.

## Required Workflow

Before the first real validation run:

1. Refresh the project token with `mainsequence project refresh_token --path .`.
2. Ensure the Python process that imports `src.data_nodes` has the required MainSequence auth environment.
3. Start with a small asset set and a narrow date range.
4. Verify the resulting table metadata, columns, updates, and stored data through the CLI before any wider rollout.
