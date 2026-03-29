# DataNodes

## Current State

Production Binance DataNodes are not implemented in this repository yet.

The only DataNode code currently present is the scaffold under `src/data_nodes/nodes.py`.

## Intended Role

Future DataNodes should consume the registered Binance asset identities and produce durable MainSequence datasets for:

- spot market data
- options market data
- USD-M futures market data
- COIN-M futures market data

## Required Workflow

When DataNode work starts:

1. Re-read the latest relevant MainSequence DataNode documentation.
2. Keep identifiers and schemas stable unless intentionally versioning a dataset.
3. Test the first run in an isolated namespace.
4. Use a focused time range before any large update or backfill.
5. Verify storage objects and updates through the CLI instead of assuming success.

## Operational Notes

- Refresh the project token before validation with `mainsequence project refresh_token --path .`.
- Confirm project context with `mainsequence project current --debug`.
- Prefer deterministic dependencies declared outside `update()`.
- Keep production-quality metadata on DataNodes once real tables are added.
