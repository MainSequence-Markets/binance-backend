# Status

## Verified

- Binance spot bars now resolve migrated spot metadata through a shared `BinanceAssetCharacteristics` lookup keyed by registered asset identity.
- `src/data_nodes/binance_bars.py` preloads spot sidecar rows by `asset_uid` and/or `asset_unique_identifier` and no longer requires `current_snapshot.venue_specific_properties` for migrated spot assets.
- The canonical bars support module now lives at `src/data_nodes/binance_bars_support.py`; the top-level `src/binance_bars_support.py` file is only a compatibility shim.
- The spot bars binding contract remains stable for migrated spot assets:
  `unique_identifier`, `binance_symbol`, `source_kind`, `venue`, `market_type`, and `asset_kind`.
- ADR 0004 now defines the proposed Binance futures migration path onto `ms-markets`
  `Index` plus `Future`, including explicit underlying-index registration from Binance API `pair`
  data.
- `src/assets/msm_runtime.py` now exposes `create_futures_markets_runtime(...)`, which bootstraps
  the minimum `ms-markets` futures runtime through `Future.create_schemas(...)` and can include
  category membership models for top-N futures category updates.
- Binance futures source parsing now lives in dedicated source modules:
  `src/assets/binance_usdm_futures_source.py` and
  `src/assets/binance_coinm_futures_source.py`.
- USD-M perpetual lookup, USD-M delivery lookup, COIN-M lookup, and the market-cap futures
  selector now consume source helpers instead of registration/write modules, preserving the
  existing matching and quote-filter behavior while decoupling parsing from the storage path.
- Focused validation passed:
  - `python3 -m py_compile src/binance_bars_support.py src/data_nodes/binance_bars_support.py src/data_nodes/binance_bars.py tests/test_binance_bars_frames.py tests/test_binance_spot_scope.py`
  - `set -a; source .env; set +a; ./.venv/bin/python -m unittest tests/test_binance_bars_frames.py tests/test_binance_spot_scope.py tests/test_bars_datanode_runner.py tests/test_binance_asset_characteristics.py`
- Focused ADR 0004 helper validation passed:
  - `python3 -m py_compile src/assets/msm_runtime.py src/assets/__init__.py tests/test_msm_runtime.py`
  - `./.venv/bin/python -m unittest tests/test_msm_runtime.py`
- Focused ADR 0004 source-separation validation passed:
  - `python3 -m py_compile src/assets/binance_usdm_futures_source.py src/assets/binance_coinm_futures_source.py src/assets/binance_usdm_futures.py src/assets/binance_usdm_delivery_futures.py src/assets/binance_coinm_futures.py src/assets/binance_options.py src/assets/__init__.py src/market_universe.py tests/test_binance_usdm_futures_source.py tests/test_binance_coinm_futures_source.py tests/test_market_universe.py`
  - `./.venv/bin/python -m unittest tests/test_binance_usdm_futures_source.py tests/test_binance_coinm_futures_source.py tests/test_market_universe.py tests/test_market_cap_categories.py`
- `git diff --check` passed after the spot reader helper changes.

## Pending

- Authenticated spot DataNode validation is still pending for a migrated pair such as `BTC/USDT__BINANCE`.
- The repo-local Main Sequence CLI and runtime environment still need repair before the live validation can be considered complete.

## Known Limitations

- `./.venv/bin/mainsequence project refresh_token --path .` still fails immediately with `ModuleNotFoundError: No module named 'click'`.
- Direct local API access confirmed two dynamic table datasource candidates for project `142`:
  `61a2bc7e-97e9-4c9b-ac01-b14ecca34f14` (`MainSequenceDevData`) and
  `864e7c22-482a-464a-8758-0d3408abd77f` (`Default DB`).
- The `MainSequenceDevData` datasource bootstraps the spot ms-markets schemas, but it currently has
  no registered `BTC/USDT__BINANCE` asset and migrated spot registration still fails with
  `Compiled SQL database error: there is no unique or exclusion constraint matching the ON CONFLICT specification`.
- The `Default DB` datasource still fails during MetaTable registration with
  `409 ... A physical table with this name already exists but no MetaTable row is registered for it.`
- Attempting to enumerate `DynamicTableDataSource` rows through the SDK still fails with a model
  validation error on `related_resource.status=None`, but raw local API access can retrieve the rows.
- Full `unittest discover tests` still has one unrelated raw-storage failure in `tests/test_binance_raw_storage.py`; the spot reader work did not touch that path.
