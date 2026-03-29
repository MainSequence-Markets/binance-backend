# binance-connectors

MainSequence project scaffolding for Binance integrations, currently focused on registering Binance spot assets, Binance options contracts, Binance USD-M perpetual and delivery futures, and Binance COIN-M futures as custom MainSequence assets.

The repository also includes a Binance website-data extractor that can persist the latest top-N market-cap state as a MainSequence Artifact in the `BinanceConnectors` bucket.

## Documentation Map

Project documentation lives under `docs/`:

- `docs/index.md`: project overview and current scope
- `docs/agents.md`: agent contract files and repo-local skill entrypoint
- `docs/project_structure.md`: repository layout and major code paths
- `docs/settings.md`: shared settings and constant conventions
- `docs/asset_registration.md`: registration workflow and persisted asset metadata
- `docs/markets.md`: Binance asset identity and registration flows
- `docs/instruments.md`: pricing configuration and QuantLib mapping
- `docs/data_nodes.md`: current DataNode state and future workflow
- `docs/dashboards.md`: dashboard status and release expectations
- `docs/operations.md`: local setup and validation workflow
- `docs/SUMMARY.md`: docs table of contents

## Quickstart

```bash
mainsequence project build_local_venv --path .
uv sync
```

## Code Areas

- Spot assets: `src/assets/binance_spot.py`
- Options assets: `src/assets/binance_options.py`
- USD-M futures: `src/assets/binance_usdm_futures.py`
- USD-M delivery futures: `src/assets/binance_usdm_delivery_futures.py`
- COIN-M futures: `src/assets/binance_coinm_futures.py`
- Market-cap extractor: `src/extractors/market_cap.py`
- Shared top-N asset registration script: `scripts/register_asset.py`
- Shared settings: `src/settings.py`
- Repo-local MainSequence skill: `.agents/skills/mainsequence-project/SKILL.md`

The canonical asset entrypoint is `scripts/register_asset.py`, and the market-cap universe is read from the persisted MainSequence Artifact by default unless the refresh flag is used.
