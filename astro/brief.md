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
- Analyze the legacy Binance time-series DataNodes from the older `data-connectors` checkout and plan their migration to the current config-driven `DataNode` architecture.

## Acceptance Criteria

- Shared settings live in a dedicated `src/settings.py` module and existing asset modules import from it without behavior changes.
- The repository contains the required Astro scaffold files with current project context.
- `docs/` contains a coherent project map, major-area pages, and `docs/SUMMARY.md`.
- `README.md` points to the current docs structure accurately.
- The repository contains a working extractor under `src/extractors/market_cap.py` that can persist the latest market-cap state as a MainSequence Artifact.
- The spot registration workflow can distinguish already-registered assets from missing ones and only sends missing assets to the registration endpoint.
- The shared asset-registration script can register top-N spot assets or trading top-N USDM perpetuals, defaulting to artifact-backed market-cap state unless the refresh flag is used.
- The project has a concrete migration plan for rebuilding the legacy Binance price DataNodes with `DataNodeConfiguration`, explicit asset-universe handling, metadata, and isolated validation in the current SDK.

## Out of Scope

- Live MainSequence registry validation beyond the already-recorded focused checks.
- New DataNode implementations, job schedules, or dashboard releases.
