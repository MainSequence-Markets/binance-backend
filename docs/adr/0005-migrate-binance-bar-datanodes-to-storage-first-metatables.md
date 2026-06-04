# ADR 0005: Migrate Binance Bar DataNodes To Storage-First ms-markets MetaTables

Status: Accepted

Date: 2026-06-01

## Context

The Binance bar DataNodes in
[src/data_nodes/binance_bars.py](/Users/jose/mainsequence/main-sequence-workbench/projects/binance-connectors-142/src/data_nodes/binance_bars.py)
(`BinanceKlineBarsNode`, `BinanceTradeTimeBarsNode`, `BinanceTradeImbalanceBarsNode`) were written
against the old `mainsequence.tdag` DataNode shape, where each node declared its own table schema
inline:

- `from mainsequence.tdag import DataNode`
- `get_table_metadata()` returning `mainsequence.client.TableMetaData`
- `get_column_metadata()` returning `[mainsequence.client.ColumnMetaData]`

Two things make that shape non-viable against the installed dependencies:

- The installed `mainsequence` package no longer ships `tdag`; `from mainsequence.tdag import
  DataNode` cannot resolve.
- The node base path the repo actually imports, `from msm.asset_indexed_data_node import ...`, is a
  stale module path. The current export is `from msm.data_nodes import ...`.

ms-markets (`msm`) now uses a **storage-first** pattern (its own ADR 0017): a SQLAlchemy
`PlatformTimeIndexMetaTable` storage class is the single source of truth for a table's identity,
columns, dtypes, index, and the asset foreign key. The DataNode binds to that storage class and only
produces the update frame. The reference implementation and the
`ms_markets/assets/asset_indexed_data_nodes` skill document this contract.

ADR 0003 already moved Binance **spot asset resolution and reader** behavior onto the ms-markets
asset-indexed foundation (asset-category membership, `BinanceAssetCharacteristics`). This ADR is the
distinct decision to move the **table schema** off inline node metadata onto storage-first
StorageTables for all three bar datasets (spot and USD-M perpetual scope alike), which ADR 0003 did
not cover.

## Decision

Declare one storage-first StorageTable per bar dataset and reduce each DataNode to update logic
bound to its StorageTable.

- Add
  [src/data_nodes/binance_bars_storage.py](/Users/jose/mainsequence/main-sequence-workbench/projects/binance-connectors-142/src/data_nodes/binance_bars_storage.py)
  with three `MarketsTimeIndexMetaTableMixin, MarketsBase` storage classes (the same `msm.base`
  bases the repo already uses for `BinanceAssetCharacteristicsTable`):
  - `BinanceTradeImbalanceBarsStorage` — fixed identifier `binance_trade_imbalance_bars`.
  - `kline_bars_storage(frequency_id)` / `trade_time_bars_storage(frequency_id)` — memoised factories
    that build one concrete subclass per frequency off a shared `__abstract__` columns base.
- Each storage class declares `time_index`, the `unique_identifier` column with the canonical
  `ForeignKey` to `AssetTable.unique_identifier`, the payload columns, `__time_index_name__`, and
  `__index_names__ = ["time_index", "unique_identifier"]`.
- In `binance_bars.py`, import the node base from `msm.data_nodes`, delete the inline
  `get_table_metadata()` / `get_column_metadata()`, and bind each node to its StorageTable —
  `_required_storage_table()` for the fixed-identifier imbalance node, `storage_table=<factory>(freq)`
  for the per-frequency kline and trade-time nodes (the classmethod hook cannot see a per-instance
  frequency).
- `update()` and the frame-building logic in `binance_bars_support.py` are unchanged; the node
  returns the `(time_index, unique_identifier)`-indexed frame and the SDK base validates it against
  the registered storage contract.

Registration is explicit and happens before node construction. A
`register_bars_storage_runtime(storage_tables)` helper in `src/assets/msm_runtime.py` registers the
StorageTables through `msm.start_engine(models=[...])`, and the CLI runner
([src/cli/bars_datanode.py](/Users/jose/mainsequence/main-sequence-workbench/projects/binance-connectors-142/src/cli/bars_datanode.py))
calls it before building the node.

## Why these specific choices

- **`MarketsTimeIndexMetaTableMixin, MarketsBase`, not raw `PlatformTimeIndexMetaTable`.** The repo's
  own tables use the `msm.base` bases; the time-index sibling is the asset-indexed variant.
- **Per-frequency identity via a factory.** The kline and trade-time tables share one column shape,
  so `MarketsTimeIndexMetaTableMixin` derives the physical table name from the shape and identical
  shapes would collide. Each frequency therefore needs both a distinct `__markets_base_identifier__`
  (`binance_{freq}_kline_bars` / `binance_{freq}_trade_bars`, preserving the existing identifiers)
  and a distinct `__metatable_extra_hash_components__`. The factory is `lru_cache`d on the
  **normalized** frequency so aliases such as `1day` and `1d` resolve to one mapped class.
- **`msm.start_engine(models=[...])`, not `create_schemas` or a manual `register(...)`.** The
  asset-indexed skill states registration is "normally reached through the markets catalog bootstrap
  or `msm.start_engine(models=[...])`. Do not manually bind a UID." `start_engine` is idempotent and
  reuses the cached runtime, so the runner can call it before every bars run. `create_schemas` is a
  thin wrapper on the row-model API classes (`CurrencySpot` / `Future`) and is not the storage-table
  registration path.

## Preserved contract

The published table identifiers, columns, dtypes, and index are reproduced exactly so the migration
continues the existing tables rather than creating new ones. Index for all three:
`(time_index, unique_identifier)`. `open_time` stays `int64` UTC epoch nanoseconds (MainSequence
forbids datetime payload columns outside `time_index`).

| Node | identifier | payload columns |
| --- | --- | --- |
| `BinanceKlineBarsNode` | `binance_{frequency}_kline_bars` | open, high, low, close, volume, quote_asset_volume, number_of_trades, taker_buy_base_asset_volume, taker_buy_quote_asset_volume, open_time |
| `BinanceTradeTimeBarsNode` | `binance_{frequency}_trade_bars` | open, high, low, close, volume, vwap, open_time |
| `BinanceTradeImbalanceBarsNode` | `binance_trade_imbalance_bars` | open, high, low, close, volume, vwap, open_time, imbalance_at_close |

## Scope

This ADR includes:

- adding storage-first StorageTables for the three bar datasets with the asset foreign key
- switching the node base and config imports to `msm.data_nodes`
- removing inline `get_table_metadata()` / `get_column_metadata()`
- registering StorageTables via `msm.start_engine(...)` before node construction
- preserving the published identifiers, columns, dtypes, and `(time_index, unique_identifier)` index
- contract-parity, asset-FK, per-frequency-distinctness, and memoisation unit tests

This ADR does not include:

- changing the bar frame-building logic in `binance_bars_support.py`
- changing the CLI identity-vs-scope split (`--frequency-id` identity; `--asset-category` / `--ticker`
  runtime scope)
- migrating futures registration (ADR 0004) or options DataNodes
- the authenticated live register-then-update run (tracked below)

## Implementation Tasks

- [x] Add `src/data_nodes/binance_bars_storage.py` with the three storage-first StorageTables,
  reproducing the identifiers, columns, dtypes, and asset foreign key.
- [x] Switch `binance_bars.py` to `from msm.data_nodes import AssetIndexedDataNode,
  AssetIndexedDataNodeConfiguration` and `from msm.data_nodes.assets import MarketAssetScopeItem`;
  remove the `mainsequence.tdag` import and the stale `msm.asset_indexed_data_node` path.
- [x] Delete inline `get_table_metadata()` / `get_column_metadata()`; bind each node to its
  StorageTable (`_required_storage_table()` for imbalance, `storage_table=<factory>(freq)` for
  kline/trade-time).
- [x] Add `register_bars_storage_runtime(...)` using `msm.start_engine(models=[...])` and call it
  from the CLI runner before node construction; fix the dropped `get_table_metadata().identifier`
  reference.
- [x] Add `tests/test_binance_bars_storage.py` covering column/index contract, the
  `unique_identifier -> AssetTable.unique_identifier` foreign key, per-frequency physical-table
  distinctness, and factory memoisation.
- [ ] Run authenticated register-then-update validation. Construct a bar node and run one
  frequency/ticker (for example `--frequency-id 1d --asset-class spot --ticker BTC/USDT`), confirm
  the StorageTable is registered with the declared schema before any rows are written, and confirm a
  re-run is idempotent. Blocked offline: node construction requires MainSequence auth plus a
  dynamic-table data-source UID (`BINANCE_MARKETS_DATA_SOURCE_UID`); the SDK gates node construction
  on a registered `storage_table`.

## Consequences

Benefits:

- The bar DataNodes import against the installed dependencies again and follow the supported
  storage-first ms-markets pattern.
- Table schema has one source of truth (the StorageTable), so the published columns/dtypes cannot
  drift from a hand-written metadata block.
- The `unique_identifier -> AssetTable.unique_identifier` foreign key ties bar rows to registered
  assets.

Costs and risks:

- Per-frequency StorageTable identity depends on a distinct `__metatable_extra_hash_components__`;
  any change to that value or the identifier string would point a node at a different physical table.
  The contract values are locked by `tests/test_binance_bars_storage.py`.
- The live register-then-update path is unverified offline (auth-gated). The first authenticated run
  must confirm registration precedes writes and is idempotent.
- `register_bars_storage_runtime` currently registers only the trade-time storage used by the OHLC
  runner; the imbalance and kline tables register through the same `start_engine` path when their
  run entrypoints are wired.

## Validation Plan

Implementation should not be considered complete until:

1. Unit tests prove each StorageTable's columns, dtypes, and `(time_index, unique_identifier)` index
   match the frame produced by the corresponding support builder. (done)
2. Unit tests prove the `unique_identifier` column declares the `AssetTable` foreign key. (done)
3. Unit tests prove each frequency maps to a distinct physical table and the factory is memoised.
   (done)
4. `import src.data_nodes` raises no `ModuleNotFoundError`. (done — offline import smoke test)
5. An authenticated run registers the StorageTable, then constructs and updates a bar node for at
   least one migrated pair such as `BTC/USDT__BINANCE`, and a re-run is idempotent. (pending auth)
