# Settings

## Purpose

The project keeps shared Binance connector constants in `src/settings.py`.

This module exists to avoid repeating the same venue names, URL endpoints, suffixes, and QuantLib alias maps across multiple asset builders.

## What Lives There

- Binance spot, options, USD-M futures, and COIN-M futures `exchangeInfo` URLs
- Binance API and Binance Vision raw-data roots
- venue names and market-type labels
- unique-identifier suffixes
- contract-type constants
- default local security-type labels used by the custom asset payloads
- QuantLib alias maps used when a Binance symbol does not have a direct QuantLib currency class
- environment-variable names for Binance raw-file cache, mirror, timeout, retry, and worker controls

## QuantLib Alias Policy

The alias maps only affect the QuantLib metadata layer.

They do not change:

- the Binance symbol
- the MainSequence `unique_identifier`
- the venue-specific asset identity

The current settings preserve an existing behavior difference:

- spot assets proxy selected stablecoins such as `USDT` to `USD`
- futures assets additionally proxy `USDC` to `USD`

That difference is preserved intentionally so the refactor does not change payload behavior.

## Raw File Environment Variables

The Binance bar DataNodes use `src/settings.py` for the environment-variable names that control large raw-file handling:

- `BINANCE_RAW_FILE_CACHE_DIR`: optional local cache root for downloaded Binance Vision zip files
- `BINANCE_RAW_FILE_MIRROR_ROOT`: optional raw-file mirror root; can be a local path, `file://` path, `http(s)://` root, or `s3://bucket[/prefix]` root
- `BINANCE_RAW_FILE_S3_ENDPOINT_URL`: optional endpoint override for S3-compatible backends such as MinIO
- `BINANCE_RAW_FILE_SPOT_DATA_PATH`: optional mirror-only override for the spot raw-file prefix
- `BINANCE_RAW_FILE_USDM_DATA_PATH`: optional mirror-only override for the USD-M raw-file prefix
- `BINANCE_RAW_FILE_ALLOW_PRIMARY_DOWNLOAD_ON_MISS`: whether DataNodes may fall back to Binance Vision when the mirror is missing a file
- `BINANCE_RAW_FILE_PRINT_PROGRESS`: print raw-download progress directly to the terminal on `stderr`
- `BINANCE_RAW_FILE_TIMEOUT_SECONDS`: download timeout for raw-file fetches
- `BINANCE_RAW_FILE_MAX_RETRIES`: retry count for raw-file downloads
- `BINANCE_BARS_JOBS`: max worker count for per-asset processing
- `BINANCE_BARS_MAX_PENDING_FRAMES`: how many completed per-asset frames can stay live before the node compacts them
- `BINANCE_BARS_MAX_MEMORY_MB`: optional memory budget used to compact pending asset outputs and fail fast when the final update batch itself is too large
- `BINANCE_BARS_SOFT_RSS_MB`: optional process-RSS soft limit that stops scheduling new assets after the current asset or zip boundary
- `BINANCE_BARS_HARD_RSS_MB`: optional process-RSS hard limit that raises before the node starts more work after a completed asset or zip
- `BINANCE_TRADES_DATES_LIMIT_UPDATE`: day window used by trade-derived bar nodes per update batch
- `BINANCE_TRADES_READ_CHUNK_ROWS`: chunk size used while reading raw trade CSV files from Binance zip archives

These names live in settings so the DataNode implementation can stay strict while the deployment environment chooses where large raw Binance files are persisted and how aggressively they are fetched.

The RSS limits are intentionally enforced only at asset and zip boundaries. Once a raw zip starts, the node reads that zip to completion instead of aborting the file halfway through.

When a raw-file mirror is configured, the runtime mirror layout is now the canonical nested Binance layout. Under the configured spot prefix that means paths such as `spot/monthly/trades/BTCUSDT/...`. Under the configured USD-M prefix that means paths such as `futures/um/monthly/trades/BTCUSDT/...`.

The separate `scripts/sync_binance_raw_files.py` workflow uses the same relative-path planning so bulk raw-file ingestion can happen before any DataNode run. `scripts/migrate_binance_raw_mirror_layout.py` can migrate older flat S3 keys into that canonical nested layout. Set `BINANCE_RAW_FILE_ALLOW_PRIMARY_DOWNLOAD_ON_MISS=false` when you want DataNodes to fail fast on mirror misses instead of downloading from Binance Vision themselves.

## Optional S3 Extra

The project now exposes an optional `s3` extra in `pyproject.toml` that installs `boto3`.

That extra exists so:

- MinIO or S3-backed raw-file mirrors can be read through native `s3://...` roots
- the base project install does not need to carry an S3 client when plain Binance Vision, local paths, or HTTP mirrors are sufficient

Typical enablement:

```bash
uv sync --extra s3
```
