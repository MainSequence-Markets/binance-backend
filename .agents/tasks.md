# Tasks

- Repair the local Main Sequence CLI environment so `./.venv/bin/mainsequence project refresh_token --path .` no longer fails on missing `click`.
- Fix the backend `AssetType.upsert(...)` / `ON CONFLICT` constraint issue on datasource `61a2bc7e-97e9-4c9b-ac01-b14ecca34f14`, then rerun migrated spot registration and authenticated DataNode validation for `BTC/USDT__BINANCE`.
- Repair the broken MetaTable registration state on datasource `864e7c22-482a-464a-8758-0d3408abd77f` (`physical table exists but no MetaTable row is registered`) or confirm it is intentionally not the target datasource for spot migration.
- Investigate the SDK-side `DynamicTableDataSource.filter()` validation failure on `related_resource.status=None`, because it currently blocks local datasource discovery.
- Run the authenticated spot bars validation end to end and capture evidence that the runtime resolves `BTCUSDT` from `BinanceAssetCharacteristics` and reads expected raw Binance trade history.
- Continue ADR 0004 with the next futures registration step: add stable Binance underlying-index identifier helpers and wire them into the futures planning path before any `Index.upsert(...)` writes.
- Investigate the unrelated `tests/test_binance_raw_storage.py` full-suite failure so `unittest discover tests` returns green again.
- Replace the placeholder project-specific instructions in `AGENTS.md` and define the repo-local agent capability surface before adding agent-card metadata.
