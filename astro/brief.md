# Project Brief

## Goal

Document the Binance connector project clearly enough that another engineer can understand the current asset-registration flows, project structure, operational checks, and known platform limitations without reverse-engineering the codebase, then extend the project with Binance DataNodes built against the current MainSequence SDK architecture.

## Current Scope

- Refactor shared Binance and QuantLib-related constants into `src/settings.py`.
- Bring the repository documentation under a consistent `docs/` structure.
- Keep the root `README.md` as the entry-point documentation map.
- Add a Binance market-cap extractor that can persist the latest top N symbols as MainSequence Artifacts in a `BinanceConnectors` bucket.
- Make the spot registration workflow query the MainSequence backend for existing assets before attempting registration so only missing assets are sent for creation.
- Consolidate the top-N spot and USDM futures registration workflows behind a shared `scripts/register_asset.py` entrypoint that reads market-cap state from the artifact by default.
- Maintain MainSequence `AssetCategory` objects for the current top-N registered spot and USDM perpetual universes.
- Rebuild the legacy Binance time-series DataNodes from the older `data-connectors` checkout into the current config-driven `DataNode` architecture, while keeping raw-file persistence configurable through environment-driven cache and mirror endpoints.
- Split raw-file location planning and raw-file mirror I/O away from the bar-transformation path so raw ingestion can run separately from DataNode execution.
- Add a raw-file sync script that downloads Binance trade or kline zip files and stores them in a local or S3-compatible mirror without running a DataNode, including a no-symbol mode that resolves the top-N spot and USDM futures universes automatically.
- Add a migration helper script that reorganizes legacy flat S3 raw-file keys into the canonical nested mirror layout used by the runtime path planner.
- Add MainSequence logger progress output to the raw-file sync script so runs show which asset classes, symbols, and raw files are being processed.
- Add an env-driven terminal progress mode for raw downloads so operators can watch file-level download progress directly on `stderr` without relying on MainSequence logger output.
- Add a daily trade-bar runner script that selects the top market-cap spot or USDM universe, builds the `1d` trade-bar DataNode config, and runs one update cycle.

## Acceptance Criteria

- Shared settings live in a dedicated `src/settings.py` module and existing asset modules import from it without behavior changes.
- The repository contains the required Astro scaffold files with current project context.
- `docs/` contains a coherent project map, major-area pages, and `docs/SUMMARY.md`.
- `README.md` points to the current docs structure accurately.
- The repository contains a working extractor under `src/extractors/market_cap.py` that can persist the latest market-cap state as a MainSequence Artifact.
- The spot registration workflow can distinguish already-registered assets from missing ones and only sends missing assets to the registration endpoint.
- The shared asset-registration script can register top-N spot assets or trading top-N USDM perpetuals, defaulting to artifact-backed market-cap state unless the refresh flag is used.
- The shared top-N workflows refresh `BINANCE__TOP_<N>_MCAP_SPOT` and `BINANCE__TOP_<N>_MCAP_USDM_FUTURE` as the current registered tradable universes.
- The project contains first-pass Binance bar DataNodes with `DataNodeConfiguration`, explicit asset-universe handling from MainSequence asset categories plus persisted Binance asset metadata, production metadata methods, and configurable raw-file cache or mirror settings.
- The Binance bar DataNode outputs follow the current MainSequence DataFrame contract: `time_index` stays on the index as `datetime64[ns, UTC]`, and timestamp payload fields such as `open_time` are stored as numeric `int64` epoch values instead of datetime payload columns.
- The project separates raw-file path planning and mirror I/O from the bar-building helpers so DataNode failures are not coupled to bulk raw-file ingestion concerns.
- The project contains a script that can sync Binance raw trade or kline zip files into a local or S3-compatible mirror independently from any DataNode run, defaulting to the top-N spot and USDM futures universes from `2018-01-01` through yesterday UTC when `--symbols` is not provided.
- The runtime mirror layout is the canonical nested Binance layout under the configured spot and USD-M prefixes, not the old flat-by-filename mirror layout.
- The project contains a helper script that can migrate legacy flat S3 raw-file keys into that canonical nested mirror layout with observable progress output.
- The raw-file sync script emits MainSequence logger progress that shows the resolved asset classes and symbols plus per-file sync start and completion state.
- The raw-file download path also supports `BINANCE_RAW_FILE_PRINT_PROGRESS=true`, which prints byte-level download progress to `stderr` while preserving the final machine-readable JSON summary on `stdout`.
- The project contains a script that builds and runs a daily trade-bar DataNode for the top-market-cap spot or USDM universe using the registered Binance assets.

## Out of Scope

- Live MainSequence registry validation beyond the already-recorded focused checks.
- Running or live-validating the new DataNodes, job schedules, or dashboard releases.
