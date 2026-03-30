# Project Structure

## Repository Layout

- `src/assets/`: Binance asset models, plan builders, and registration helpers
- `src/extractors/`: Binance website-data extraction helpers
- `src/market_universe.py`: top-market-cap selection and asset-category sync helpers
- `src/data_nodes/`: Binance bar DataNode definitions and package exports
- `src/binance_bars_support.py`: Binance bar calculation, raw-file, and source-resolution helpers
- `src/settings.py`: shared Binance connector constants and QuantLib alias settings
- `scripts/`: operational registration entrypoints, including the shared top-N asset registration script
- `data/`: optional local data scratch space
- `dashboards/`: dashboard scaffold code
- `agents/`: agent scaffold code
- `.agents/skills/`: repo-local agent skills, currently including `mainsequence-project`
- `.env.example`: commit-safe local environment template
- `docs/`: formal project documentation
- `astro/`: brief, tasks, record, status, and journal context files

## Main Code Paths

### Asset Helpers

- `src/assets/binance_spot.py`
- `src/assets/binance_options.py`
- `src/assets/binance_usdm_futures.py`
- `src/assets/binance_usdm_delivery_futures.py`
- `src/assets/binance_coinm_futures.py`

These files build the in-memory registration plans and the connector-owned pricing payloads for each Binance market family.

### Shared Settings

`src/settings.py` now holds the shared constants that were previously duplicated across asset modules:

- Binance venue and market-type constants
- Binance `exchangeInfo` URLs
- identifier suffixes
- contract-type constants
- QuantLib currency-alias maps

### Extractors

`src/extractors/market_cap.py` pulls Binance website product data, builds a top-N symbol ranking by estimated USD market capitalization, and can persist the latest state as a stable MainSequence Artifact in the `BinanceConnectors` bucket.

`src/market_universe.py` takes that ranking state, applies Binance market-specific filtering, and maintains the current top-N `AssetCategory` objects used by registration and DataNode workflows.

### DataNodes

`src/data_nodes/binance_bars.py` contains the first-pass Binance bar DataNode classes built on the current MainSequence SDK:

- `BinanceKlineBarsNode`
- `BinanceTradeTimeBarsNode`
- `BinanceTradeImbalanceBarsNode`

These nodes currently resolve only:

- registered Binance spot pairs
- registered Binance USD-M perpetuals

They read raw Binance Vision zip files and can optionally use a local cache directory or a local/remote mirror root configured through environment variables. Their updater scope is now driven by MainSequence asset-category names rather than explicit asset UID lists.

The bar-transformation logic lives in `src/binance_bars_support.py`. Raw-file path planning now lives in `src/binance_raw_locations.py`, and raw-file cache/mirror I/O now lives in `src/binance_raw_storage.py`.

### Registration Scripts

The `scripts/` directory now centers on `scripts/register_asset.py`, which registers top-N Binance spot assets or top-N Binance USDM perpetuals from the persisted market-cap artifact state.

The same directory now also includes `scripts/sync_binance_raw_files.py`, which downloads raw Binance trade or kline files into a local or S3-compatible mirror and can resolve symbols from the shared top-N market-cap workflow when `--symbols` is omitted, and `scripts/run_daily_trade_bars.py`, which syncs the current top-N asset category and then builds and runs a daily trade-bar DataNode for the spot or USDM universe using that category-backed asset scope.

## Current Implementation Boundaries

- The repo now contains first-pass Binance bar DataNodes, but they have not been live-validated in this checkout yet.
- Formal docs live under `docs/`.
- The dashboard area still reflects scaffold status more than production functionality.
- The current DataNode scope excludes Binance options, USD-M delivery futures, and COIN-M futures.
