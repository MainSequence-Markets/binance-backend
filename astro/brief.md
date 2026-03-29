# Project Brief

## Goal

Document the Binance connector project clearly enough that another engineer can understand the current asset-registration flows, project structure, operational checks, and known platform limitations without reverse-engineering the codebase.

## Current Scope

- Refactor shared Binance and QuantLib-related constants into `src/settings.py`.
- Bring the repository documentation under a consistent `docs/` structure.
- Keep the root `README.md` as the entry-point documentation map.
- Add a Binance market-cap extractor that can persist the latest top N symbols as MainSequence Artifacts in a `BinanceConnectors` bucket.

## Acceptance Criteria

- Shared settings live in a dedicated `src/settings.py` module and existing asset modules import from it without behavior changes.
- The repository contains the required Astro scaffold files with current project context.
- `docs/` contains a coherent project map, major-area pages, and `docs/SUMMARY.md`.
- `README.md` points to the current docs structure accurately.
- The repository contains a working extractor under `src/extractors/market_cap.py` that can persist the latest market-cap state as a MainSequence Artifact.

## Out of Scope

- Live MainSequence registry validation beyond the already-recorded focused checks.
- New DataNode implementations, job schedules, or dashboard releases.
