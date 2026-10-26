# Project Structure

## Repository Layout

- `src/assets/`: Binance asset models, plan builders, and registration helpers
- `src/extractors/`: Binance website-data extraction helpers
- `src/market_universe.py`: top-market-cap selection and asset-category sync helpers
- `src/categories/`: category-only workflows built from already-registered assets
- `src/data_nodes/`: Binance bar DataNode definitions and package exports
- `src/data_nodes/binance_bars_support.py`: Binance bar calculation and DataNode-only support helpers
- `src/settings.py`: shared Binance connector constants
- `src/markets_api.py`: the one door to MainSequence Markets: selects the remote row backend and holds the set-based Markets reads (ms-markets ADR 0047)
- `src/registration/`: asset-registration workflows and registration comparison helpers
- `src/cli/`: packaged CLI entrypoints
- `src/jobs/`: Main Sequence Job entrypoints, including the deployment migration Job
- `src/migrations/`: the project's MetaTables Alembic migration provider and revisions
- `api/app/`: thin FastAPI routers and services over `ms-markets` plus Binance adapters
- `.mainsequence/workflows/binance-connectors-api.yaml`: the single deployment workflow (the API, its migration Job, and the bars Job)
- `scripts/`: remaining operational helper entrypoints
- `data/`: optional local data scratch space
- `dashboards/`: dashboard scaffold code
- `agents/`: agent scaffold code
- `.agents/`: project-state files plus repo-local agent skills
- `.env.example`: commit-safe local environment template
- `docs/`: formal project documentation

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

### Extractors

`src/extractors/market_cap.py` pulls Binance website product data, builds a top-N symbol ranking by estimated USD market capitalization, and can persist the latest state as a stable MainSequence Artifact in the `BinanceConnectors` bucket.

`src/market_universe.py` takes that ranking state, applies Binance market-specific filtering, and maintains the current top-N `AssetCategory` objects used by registration, category, and DataNode workflows.

### DataNodes

`src/data_nodes/binance_bars.py` contains the first-pass Binance bar DataNode classes built on the current MainSequence SDK:

- `BinanceKlineBarsNode`
- `BinanceTradeTimeBarsNode`
- `BinanceTradeImbalanceBarsNode`

These nodes currently resolve only:

- registered Binance spot pairs
- registered Binance USD-M perpetuals

They read raw Binance Vision zip files and can optionally use a local cache directory or a local/remote mirror root configured through environment variables. Their updater scope is now driven by MainSequence asset-category names rather than explicit asset UID lists.

The bar-transformation logic lives in `src/data_nodes/binance_bars_support.py`. Raw-file path planning lives in `src/binance_raw_locations.py`, and raw-file cache/mirror I/O lives in `src/binance_raw_storage.py`.

The CLI-only bars runner now lives in `src/cli/bars_datanode.py`.

### Registration Flows

The packaged CLI now centers on `binance-connectors register-top-market-cap-assets`, which registers top-N Binance spot assets or top-N Binance USDM perpetuals from the persisted market-cap artifact state.

The reusable registration implementation now lives under `src/registration/` instead of top-level `src/` files:

- `src/registration/top_market_cap.py`
- `src/registration/single_asset.py`
- `src/registration/utils.py`

Category-only market-cap workflows now live under `src/categories/`:

- `src/categories/market_cap.py`

The same directory now also includes `scripts/sync_binance_raw_files.py`, which downloads raw Binance trade or kline files into a local or S3-compatible mirror and can resolve symbols from the shared top-N market-cap workflow when `--symbols` is omitted.

The old daily bars runner script has been replaced by `src/cli/bars_datanode.py`, which is exposed through the packaged CLI as `binance-connectors run-bars-datanode`.

### Capability API

`api/app/main.py` creates the FastAPI application. Its asset, account, and holdings routers mirror the
core Alpaca Connectors route structure. Application services delegate canonical row access to
`ms-markets`; provider reads and writes call the reusable functions under `src/`.

### Deployment

`.mainsequence/workflows/binance-connectors-api.yaml` is the only workflow file. It builds the
image, runs the `migrate-binance-connectors` Job (`src/jobs/migrate_binance_connectors.py`) and
deploys the API only after the Job succeeds. The Job applies `src.migrations:migration` and then the
dynamic `src.portfolios.interpolated_prices_migration:migration` provider. The same file declares
the manual `binance-bars-update` Job outside the execution steps; see
[Deployment and migrations](../operations/index.md#deployment-and-migrations),
[ADR 0016](../adr/0016-deployment-migration-job.md) and
[ADR 0017](../adr/0017-single-deployment-workflow.md).

## Current Implementation Boundaries

- The repo now contains first-pass Binance bar DataNodes, but they have not been live-validated in this checkout yet.
- Formal docs live under `docs/`.
- The dashboard area still reflects scaffold status more than production functionality.
- The current DataNode scope excludes Binance options, USD-M delivery futures, and COIN-M futures.
