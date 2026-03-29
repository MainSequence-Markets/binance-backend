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
- DataNode scaffold: `src/data_nodes/`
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

## Operational Notes

- Use `mainsequence project current --debug` to confirm project context before live checks.
- Use `mainsequence project refresh_token --path .` before backend validation or registration runs.
- Use a dedicated namespace first when validating new DataNode behavior.
