# binance-connectors

MainSequence project scaffolding for Binance integrations, currently focused on registering Binance SPOT assets, Binance Options contracts, Binance USD-M perpetual and dated futures, and Binance COIN-M futures as custom MainSequence assets.

## Documentation Map

Project documentation lives under `docs/`:

- `docs/index.md`: project overview
- `docs/data_nodes.md`: current DataNode state
- `docs/markets.md`: Binance asset registration design
- `docs/instruments.md`: pricing configuration and QuantLib mapping
- `docs/dashboards.md`: dashboard status
- `docs/operations.md`: local setup and validation workflow

## Quickstart

```bash
mainsequence project build_local_venv --path .
uv sync
```

The Binance SPOT asset implementation lives in `src/assets/binance_spot.py`.

The Binance options implementation lives in `src/assets/binance_options.py`.

The Binance USDM futures implementation lives in `src/assets/binance_usdm_futures.py`.

The Binance USD-M delivery futures implementation lives in `src/assets/binance_usdm_delivery_futures.py`.

The Binance COIN-M futures implementation lives in `src/assets/binance_coinm_futures.py`.

These changes implement registration plans and focused one-contract scripts, but do not execute the registry unless `--execute` is passed explicitly.
