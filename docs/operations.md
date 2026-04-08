# Operations

## Local Environment

The repository is intended to be used through the project virtual environment and the MainSequence CLI.

Typical setup:

```bash
cp .env.example .env
mainsequence project build_local_venv --path .
uv sync
```

The repository root now includes a commit-safe `.env.example`. Fill the local `.env` with your MainSequence tokens and any optional raw-file mirror or runtime overrides needed for your environment.

If the Binance raw-file mirror uses MinIO or S3, sync the optional S3 client as well:

```bash
uv sync --extra s3
```

## Before Any Live Validation

Run:

```bash
mainsequence project current --debug
mainsequence project refresh_token --path .
```

Those checks confirm the selected project context and refresh the local token before backend operations.

For any Python process that imports `src.data_nodes`, make sure the MainSequence auth environment is present as well. The current SDK bootstraps project and auth context during import, so a plain import without the required token variables fails before a DataNode can be instantiated.

## macOS SSL Notes

The Binance fetch helpers use a shared SSL context builder in `src/http_utils.py`.

On macOS, the code prefers:

- `MAINSEQUENCE_SSL_CA_FILE`
- `SSL_CERT_FILE`
- `REQUESTS_CA_BUNDLE`
- otherwise the local `.venv` `certifi` bundle when available

This exists because Python.org macOS interpreters often fail certificate validation when they are run outside the project virtual environment.

## Registration Scripts

The canonical top-N asset registration entrypoint is:

```bash
./.venv/bin/python scripts/register_asset.py --asset-class spot --top-n 100
./.venv/bin/python scripts/register_asset.py --asset-class usdm-future --top-n 100
./.venv/bin/python scripts/sync_binance_raw_files.py --data-kind trades --destination-root s3://your-raw-mirror
./.venv/bin/python scripts/sync_binance_raw_files.py --asset-class spot --data-kind trades --symbols BTCUSDT ETHUSDT --start-date 2024-01-01 --end-date 2024-03-31
./.venv/bin/python scripts/run_daily_trade_bars.py --asset-class spot
./.venv/bin/python scripts/run_daily_trade_bars.py --asset-class usdm-future
./.venv/bin/python scripts/register_single_option.py --symbol BTC-260327-100000-C
./.venv/bin/python scripts/register_single_usdm_delivery_future.py --contract BTCUSDT_260626
./.venv/bin/python scripts/register_single_coinm_future.py --contract BTCUSD_PERP
```

To refresh the market-cap state artifact from Binance before registration:

```bash
./.venv/bin/python scripts/register_asset.py --asset-class spot --top-n 100 --force-refresh-top-n-market-cap-state
```

## Validation Rules

- `scripts/register_asset.py` executes registration immediately; it does not have a dry-run flag.
- `scripts/register_asset.py` reads the top-N market-cap universe from the persisted MainSequence Artifact when it exists; if it is missing, the helper rebuilds and persists it automatically. `--force-refresh-top-n-market-cap-state` still forces a fresh rebuild from Binance.
- `scripts/register_asset.py` queries MainSequence for the candidate asset `unique_identifier`s before registration and previews which assets already exist versus which ones will be created.
- `scripts/register_asset.py` refreshes the current top-N `AssetCategory` after each spot or USDM run. The maintained category names are `BINANCE__TOP_<N>_MCAP_SPOT` and `BINANCE__TOP_<N>_MCAP_USDM_FUTURE`.
- Those category names are keyed by top-N size and asset family, so rerunning with a different quote filter refreshes the same category contents in place.
- In `--asset-class usdm-future` mode, the script only registers trading Binance USDM perpetuals whose pairs are also present in the selected top-market-cap spot universe.
- If the filtered top-N spot or futures universe is empty, `scripts/register_asset.py` prints the empty preview and exits without attempting registration.
- Verify created assets or updates through the MainSequence CLI instead of assuming success.
- Use isolated namespaces first for future DataNode work.
- Keep explicit records of the exact command and outcome when a validation fails.
- For Binance website data pulls, prefer the website API used by the overview page instead of scraping the WAF-challenged HTML directly.
- The market-cap extractor is a library function in `src/extractors/market_cap.py`; it is not exposed as a project script.
- The market-cap extractor persists state through MainSequence `Artifact.upload_file(...)` in the `BinanceConnectors` bucket rather than writing long-lived local CSV files.
- The default artifact name is stable per extraction size, for example `market_cap_top_100.csv`; the extractor deletes the previous artifact with that logical name before uploading the refreshed state.
- When the MainSequence SDK returns market-cap artifact content as a signed HTTP(S) URL instead of inline CSV text, the extractor downloads the referenced file before parsing it.
- The market-cap artifact is the ranking snapshot. The top-N asset categories are the current registered-universe pointers built from that snapshot after market-specific filtering.
- `scripts/sync_binance_raw_files.py` downloads raw Binance trade or kline zip files and stores them in a local or S3-compatible mirror without running a DataNode.
- The sync script now emits MainSequence logger progress for resolved symbols, per-file sync start, per-file completion, and failures, so long runs show which assets are being processed before the final JSON summary is printed.
- The sync script now defaults to trade files, and kline mode defaults to `--frequency-id 1d`.
- When `scripts/sync_binance_raw_files.py` is run without `--symbols`, it resolves symbols from the persisted top-N market-cap workflow instead of requiring a manual symbol list.
- The sync script now defaults to `--asset-class both`, `--top-n 100`, `--start-date 2018-01-01`, and `--end-date <yesterday UTC>`. Use `--asset-class spot` or `--asset-class usdm-future` to limit the sync to one market family.
- In no-symbol mode, the sync script uses the same `quote_asset`, market-cap artifact, and Binance exchange-info filtering rules as the shared top-N registration and daily trade-bar runner paths.
- The Binance bar DataNodes read raw Binance Vision zip files and can be pointed at a local or remote raw-file mirror through `BINANCE_RAW_FILE_MIRROR_ROOT` so large files do not have to be re-downloaded from Binance for every workflow.
- Native `s3://...` mirrors are supported through the optional `s3` extra and `BINANCE_RAW_FILE_S3_ENDPOINT_URL` for MinIO-style endpoint overrides.
- `BINANCE_RAW_FILE_SPOT_DATA_PATH` and `BINANCE_RAW_FILE_USDM_DATA_PATH` let the mirror use deployment-specific prefixes while the node logic keeps the same symbol/date conventions.
- Those prefix overrides do not change the upstream Binance Vision download URL, which always stays on the canonical `data/spot/...` or `data/futures/um/...` path.
- Set `BINANCE_RAW_FILE_PRINT_PROGRESS=true` to print raw-download progress directly to the terminal on `stderr`; the final JSON summary still stays on `stdout`.
- The sync script now writes the canonical nested mirror key under those prefixes, for example `binance/spot/monthly/trades/BTCUSDT/...` and `binance/futures/um/monthly/trades/BTCUSDT/...`.
- `scripts/migrate_binance_raw_mirror_layout.py` takes no CLI arguments. It reads `BINANCE_RAW_FILE_MIRROR_ROOT`, migrates both spot and USD-M flat S3 mirror keys into the canonical nested layout with a `tqdm` progress bar, and always deletes the old flat key after the nested target is present.
- If Binance has not published a requested raw zip yet, the sync script now marks that file as `skipped_missing` and continues with the rest of the run instead of aborting the full batch.
- The bar DataNodes also support `BINANCE_RAW_FILE_CACHE_DIR` for local zip-file reuse across runs.
- `BINANCE_RAW_FILE_ALLOW_PRIMARY_DOWNLOAD_ON_MISS` controls whether a DataNode may fall back to Binance Vision when the configured mirror is missing a file. Leave it enabled for development; disable it when the separate raw-file sync process is the required ingestion path.
- `scripts/run_daily_trade_bars.py` syncs the current top-N asset category, builds `BinanceTradeTimeBarsNode(frequency_id='1d')` with that category as updater scope, and then runs one update cycle for either the spot or USDM universe.
- Trade-derived nodes now aggregate time bars at asset scope instead of keeping one DataFrame per zip file, and the shared update path can compact completed per-asset frames when `BINANCE_BARS_MAX_PENDING_FRAMES` or `BINANCE_BARS_MAX_MEMORY_MB` is configured.
- `BINANCE_BARS_SOFT_RSS_MB` can stop new asset scheduling when process RSS gets too high, while `BINANCE_BARS_HARD_RSS_MB` raises before the node starts more work after a completed asset or zip.
- The memory-pressure stop is boundary-based: once a raw Binance zip starts, the node reads that zip fully and only then decides whether to continue with the next zip or asset.

## Known Gaps

- Shared recurring jobs are not documented yet because `scheduled_jobs.yaml` does not exist.
- Dashboard release operations are not active yet because the repository only contains the scaffold app.
- The new Binance DataNodes were implemented but were not run in this task.
