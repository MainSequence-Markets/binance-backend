# Journal

## 2026-05-27

- Updated `src/data_nodes/binance_bars.py` to use the real `AssetIndexedDataNode` and `AssetIndexedDataNodeConfiguration` classes from `msm.asset_indexed_data_node` instead of the legacy `msm.markets_data_node` compatibility aliases.
- Updated `tests/test_binance_spot_scope.py` to assert against the asset-indexed base classes.
- Verified from the installed package that `msm.markets_data_node` now aliases `MarketDataNode` to `AssetIndexedDataNode`, so the local rename aligns the repo with the actual implementation surface.
- Added a shared migrated-spot metadata lookup in `src/assets/binance_asset_characteristics.py` keyed by `asset_uid` and/or `asset_unique_identifier`.
- Updated `src/data_nodes/binance_bars.py` so migrated spot bindings preload and resolve `BinanceAssetCharacteristics` through registered asset identity instead of reading spot snapshot venue metadata.
- Moved the canonical bars support module under `src/data_nodes/binance_bars_support.py`, updated internal imports/tests/docs to the new path, and left `src/binance_bars_support.py` as a compatibility shim.
- Kept the bars binding contract stable for migrated spot assets: `unique_identifier`, `binance_symbol`, `source_kind`, `venue`, `market_type`, and `asset_kind`.
- Added unit coverage in `tests/test_binance_asset_characteristics.py` and `tests/test_binance_spot_scope.py` for lookup resolution, missing rows, malformed rows, conflicting rows, category-driven scope, and `get_asset_list()` behavior.
- `python3 -m py_compile src/binance_bars_support.py src/data_nodes/binance_bars_support.py src/data_nodes/binance_bars.py tests/test_binance_bars_frames.py tests/test_binance_spot_scope.py` passed.
- `set -a; source .env; set +a; ./.venv/bin/python -m unittest tests/test_binance_bars_frames.py tests/test_binance_spot_scope.py tests/test_bars_datanode_runner.py tests/test_binance_asset_characteristics.py` passed with 25 tests.
- `git diff --check` passed after the spot reader helper changes.
- `./.venv/bin/python -m unittest discover tests` still reports one unrelated failure in `tests/test_binance_raw_storage.py`; this turn did not touch raw location or storage behavior.
- Attempting `mainsequence project update-sdk --path .`, `mainsequence project update AGENTS.md --path .`, and `mainsequence project update_agent_skills --path .` exposed a local environment issue: the installed `mainsequence` CLI currently fails with `ModuleNotFoundError: No module named 'click'`.
- Queried the local Main Sequence API directly and confirmed two dynamic table datasource candidates for project `142`:
  `61a2bc7e-97e9-4c9b-ac01-b14ecca34f14` (`MainSequenceDevData`) and
  `864e7c22-482a-464a-8758-0d3408abd77f` (`Default DB`).
- The `MainSequenceDevData` datasource successfully bootstraps the ms-markets spot schemas, but it currently contains no registered `BTC/USDT__BINANCE` asset and migrated spot registration still fails on `AssetType.upsert(...)` with `Compiled SQL database error: there is no unique or exclusion constraint matching the ON CONFLICT specification`.
- The `Default DB` datasource still fails earlier during MetaTable registration with `409 ... A physical table with this name already exists but no MetaTable row is registered for it.`
- The authenticated spot DataNode validation remains open because the backend datasource state prevents migrated spot registration or lookup, not because datasource discovery is still unknown.
