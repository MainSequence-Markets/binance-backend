# Project Record

## Stable Facts

- Project name: `binance-connectors`
- Local checkout: `<MAINSEQUENCE_WORKBENCH>/projects/binance-connectors-142`
- Python requirement: `>=3.11`
- Packaging metadata lives in `pyproject.toml`
- Formal project documentation lives under `docs/`
- MkDocs config lives in `mkdocs.yml`
- Repo-local skill lives under `.agents/skills/mainsequence-project/`

## Major Code Areas

- Asset registration helpers: `src/assets/`
- Extractors: `src/extractors/`
- DataNodes: `src/data_nodes/`
- Binance bar support helpers: `src/binance_bars_support.py`
- Binance raw-file location planning: `src/binance_raw_locations.py`
- Binance raw-file mirror and download helpers: `src/binance_raw_storage.py`
- Top-market-cap universe helpers: `src/market_universe.py`
- Shared asset registration script and other operational entrypoints: `scripts/`
- Optional local scratch data: `data/`
- Dashboard scaffold: `dashboards/sample_app/`
- Agent scaffold: `agents/example_agent/`
- Repo-local MainSequence skill: `.agents/skills/mainsequence-project/`

## Current Connector Coverage

- Binance spot currencies and spot pairs
- Binance options venue currencies and option contracts
- Binance USD-M perpetual futures
- Binance USD-M delivery futures
- Binance COIN-M perpetual and delivery futures
- Binance website market-cap extraction for top-N symbol state stored in MainSequence Artifacts
- Shared top-N asset registration via `scripts/register_asset.py` for spot and USDM perpetual workflows
- Shared top-N `AssetCategory` state for spot and USDM perpetual tradable universes
- Separate raw-file sync workflow via `scripts/sync_binance_raw_files.py` for preloading trade or kline zip files into a local or S3-compatible mirror
- S3 raw-file mirror migration helper via `scripts/migrate_binance_raw_mirror_layout.py` for reorganizing legacy flat keys into the canonical nested layout

## Operational Notes

- Use `mainsequence project current --debug` to confirm project context before live checks.
- Use `mainsequence project refresh_token --path .` before backend validation or registration runs.
- Use a dedicated namespace first when validating new DataNode behavior.
