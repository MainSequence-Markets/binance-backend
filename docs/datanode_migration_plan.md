# DataNode Migration Plan

> **Architectural premise.** binance-connectors builds **on top of ms-markets (`msm`)**, not on
> mainsequence-sdk (`mainsequence`) directly. The layering is:
>
> ```
> mainsequence  (mainsequence-sdk)  ── low-level: meta_tables, client, PlatformTimeIndexMetaTable …
>      ▲
> msm           (ms-markets)        ── domain layer: AssetIndexedDataNode, MarketsBase/…MetaTableMixin,
>      ▲                                Asset, AssetCategory, models, repositories
> binance-connectors (this repo)    ── builds on msm; imports from msm, NOT from mainsequence
> ```
>
> So every author-facing import in this plan comes from **`msm`**. `mainsequence.*` names appear only
> to explain what ms-markets sits on; this project should not import them directly.
>
> **Scope.** Migrate this repo's DataNodes to the ms-markets DataNode pattern, which is
> **storage-first / MetaTable-first**: a table's schema and identity are *declared* once on a
> **StorageTable**, and the **DataNode only does `update()`** (produce the data frame).
>
> **Key fact for this repo.** The Binance bars are **asset-indexed timestamped facts** (index =
> `time_index` + `unique_identifier`) — a textbook fit for ms-markets'
> **`AssetIndexedDataNode`**, which this repo already extends
> (`BaseBinanceBarsNode(AssetIndexedDataNode)`).
>
> **Two parts:**
> - **Part A — the general ms-markets DataNode pattern.** Written to be **reusable for any project
>   migrating off the old `mainsequence.tdag` DataNode architecture onto ms-markets** — not just this
>   repo. It is self-contained: pick your bases by data shape, follow the checklist. Binance details
>   appear only as clearly-labelled examples.
> - **Part B — concrete tasks for this repo** (`src/data_nodes/`).

---

## 0. TL;DR

| | Old (this repo today) | New (target) |
| --- | --- | --- |
| Node base | `DataNode` imported via `mainsequence.tdag` | `AssetIndexedDataNode` from **`msm.data_nodes`** |
| Where the schema lives | inline on the node: `get_table_metadata()` → `msc.TableMetaData`, `get_column_metadata()` → `msc.ColumnMetaData` | on a **StorageTable**: a `MarketsTimeIndexMetaTableMixin, MarketsBase` model (from **`msm.base`**) declaring `time_index`, `unique_identifier`, and the payload columns |
| How a table is registered | implicit, from the returned metadata | **declarative schema, explicit registration**: declare the StorageTable, then register it via `msm.start_engine(models=[...])` **before** constructing the node — the SDK gates node construction on a registered storage_table (resolved MetaTable UID + data-source UID) |
| The node's job | resolve assets **+** declare schema **+** produce data | **produce the update frame only** (normalised to the StorageTable) |
| The configuration | identity + scope mixed | `AssetIndexedDataNodeConfiguration` subclass (from `msm.data_nodes`) — update-scope fields only |

**Two concrete breaks against the installed deps (verified):**
1. `src/data_nodes/binance_bars.py` does `from mainsequence.tdag import DataNode` — `tdag` is gone
   from the installed `mainsequence`, and reaching into `mainsequence` is the wrong layer anyway.
2. The same file does `from msm.asset_indexed_data_node import …` — that module path does **not**
   exist in the installed `msm`; the real path is **`msm.data_nodes`** (it lazily re-exports
   `AssetIndexedDataNode` from `msm.data_nodes.assets`).

Plus the schema is still declared inline via `get_table_metadata()`/`get_column_metadata()`, which the
ms-markets `AssetIndexedDataNode` ignores in favour of `_required_storage_table()`. Closing these is
the migration; the asset machinery and frame-building logic are already correct.

---

# Part A — The ms-markets DataNode pattern (general, reusable)

> **Applicability.** Use this part for any project that today has DataNodes on the old
> `mainsequence.tdag` architecture (a `DataNode`/`TimeSerie` subclass that declares its schema inline
> via `get_table_metadata()`/`get_column_metadata()`) and needs to move to ms-markets' storage-first
> model. The shape of the *old* code is the same across these projects; the *new* target differs only
> in which ms-markets base you pick (A0).

## A0. Pick the node base + StorageTable base for your data shape

ms-markets ships a family of node bases (`msm.data_nodes`) and storage bases (`msm.base`). Choose by
how your table is keyed — then the rest of Part A is identical:

| Your data is… | Node base (`msm.data_nodes`) | Config base | StorageTable base (`msm.base`) | Index |
| --- | --- | --- | --- | --- |
| **Asset-indexed time series** (keyed by `unique_identifier` over time) | `AssetIndexedDataNode` (or higher-level `AssetTimestampedDataNode`) | `AssetIndexedDataNodeConfiguration` | `MarketsTimeIndexMetaTableMixin, MarketsBase` | `["time_index", "unique_identifier"]` |
| **Generic time series** (time-indexed, reference key that isn't an asset) | `StampedDataNode` | `StampedDataNodeConfiguration` | `MarketsTimeIndexMetaTableMixin, MarketsBase` | `["time_index", <your_reference>]` |
| **Index-keyed time series** | `IndexTimestampedDataNode` | `IndexDataNodeConfiguration` | `MarketsTimeIndexMetaTableMixin, MarketsBase` | `["time_index", "index_unique_identifier"]` |
| **Non-time-indexed managed table** (a lookup/sidecar, not a DataNode update target) | — (not a DataNode; declare the table only) | — | `MarketsMetaTableMixin, MarketsBase` | platform-managed |

> Verified to exist in the installed `msm`: the `AssetIndexed*`, `AssetTimestamped*`, `Stamped*`,
> `IndexTimestamped*` families in `msm.data_nodes`, and `MarketsMetaTableMixin` /
> `MarketsTimeIndexMetaTableMixin` in `msm.base`. The asset-indexed row is documented in full below;
> the others follow the **same three-declaration pattern** with the substitutions in this table.
> (This repo's bars are the **asset-indexed** row.)

## A1. The three things an author writes — all from `msm`

A migrated DataNode is **three declarations**, whichever row of A0 you picked. The examples below use
the asset-indexed family; swap in your row's bases where noted. Every import is from ms-markets.

### 1. A StorageTable — *this is the MetaTable*
A SQLAlchemy declarative model that is the **single source of truth** for the table's columns,
dtypes, index, and identity. Subclass the `msm.base` base for your A0 row, set the identity/index
class attributes, and declare every column as a `mapped_column(...)`. For a **time-indexed** table
(asset-indexed, generic, or index-keyed) that means `MarketsTimeIndexMetaTableMixin, MarketsBase`
with `time_index` + your reference key + the payload columns (mirrors the ms-markets reference
`msm/data_nodes/storage.py`, e.g. `AssetSnapshotsStorage`):

```python
import datetime
from typing import ClassVar
from sqlalchemy import DateTime, Float, String
from sqlalchemy.orm import Mapped, mapped_column
from msm.base import MarketsTimeIndexMetaTableMixin, MarketsBase   # ms-markets bases

class MyBarsStorage(MarketsTimeIndexMetaTableMixin, MarketsBase):
    __markets_base_identifier__: ClassVar[str] = "my_bars"          # table identity
    __time_index_name__: ClassVar[str] = "time_index"
    __index_names__: ClassVar[list[str]] = ["time_index", "unique_identifier"]

    time_index: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False,
        info={"label": "Time Index", "description": "UTC timestamp for the row."})
    unique_identifier: Mapped[str] = mapped_column(
        String(255), nullable=False,
        info={"label": "Unique Identifier", "description": "Asset unique identifier."})
    close: Mapped[float] = mapped_column(Float, info={"label": "Close", "description": "Close price."})
    # ... one mapped_column per payload column ...
```

The schema (columns, dtypes, `info` labels/descriptions) and identity live **here** — not on the
node, not on the configuration. There is **no** `TableMetaData`/`ColumnMetaData` hand-construction
anymore. (`MarketsTimeIndexMetaTableMixin` is ms-markets' wrapper over the SDK primitive
`PlatformTimeIndexMetaTable`; the author uses the ms-markets class. For a non-time-indexed managed
table, use `MarketsMetaTableMixin, MarketsBase` instead and omit `time_index`/`__index_names__`.)

> *Example (this repo):* binance-connectors already declares a managed table this way in
> [`src/assets/binance_asset_characteristics.py`](assets/binance_asset_characteristics.py) —
> `class BinanceAssetCharacteristicsTable(MarketsMetaTableMixin, MarketsBase)`. That is the
> non-time-indexed variant; the bars use the time-indexed sibling shown above.

### 2. A Configuration — *update-scope only*
Subclass `AssetIndexedDataNodeConfiguration` (from `msm.data_nodes`); it already carries the
asset-scope fields (e.g. `asset_list`). Add only extra update-scope fields:

```python
from msm.data_nodes import AssetIndexedDataNodeConfiguration

class MyConfiguration(AssetIndexedDataNodeConfiguration):
    # update-scope only (e.g. an asset-category selector); never schema or identity
    ...
```

### 3. A DataNode — *extend the ms-markets asset-indexed base, name the StorageTable, update*
Extend `AssetIndexedDataNode` (from `msm.data_nodes`). Its `__init__(config, storage_table=None, …)`
falls back to `self._required_storage_table()`, so a subclass just names its StorageTable and
implements `update()`:

```python
from msm.data_nodes import AssetIndexedDataNode

class MyNode(AssetIndexedDataNode):
    @classmethod
    def _required_storage_table(cls):     # name the StorageTable (the MetaTable)
        return MyBarsStorage

    def get_asset_list(self):             # runtime updater scope (assets / category)
        ...

    def update(self) -> pd.DataFrame:     # the ONLY runtime job
        return self._build_frame()        # produce the (time_index, unique_identifier)-indexed frame
```

> **Note — `update()` output validation.** Plain `AssetIndexedDataNode` does **not** expose
> `validate_frame()`/`set_frame()` (those live on the higher-level `StampedFrameMixin` /
> `AssetTimestampedDataNode` family). A node that builds its own frame in `update()` returns it as-is;
> the SDK base validates the output against the registered storage contract during
> `_execute_local_update()`. Only reach for the Stamped/Timestamped base + `set_frame()`/`build_frame()`
> if you want that family's explicit frame-attach API (the Binance bars do not — they build inline).

`AssetIndexedDataNode` already owns the asset machinery (`get_asset_list`, `validate_asset_list`,
per-asset update-range maps, asset-scoped `update_statistics`), so the node carries only data
production. ms-markets also offers a higher-level `AssetTimestampedDataNode` (+ the `AssetSnapshot` /
`AssetSnapshotsStorage` pair in `msm/data_nodes/assets/snapshots.py`) whose `update()` normalises a
frame attached via `set_frame()`. The bars build their frame inside `update()`, so extending
`AssetIndexedDataNode` and normalising the built frame is the natural fit.

## A2. What ms-markets provides (verified)

- **`msm.data_nodes`** lazily re-exports `AssetIndexedDataNode`, `AssetIndexedDataNodeConfiguration`,
  `MarketAssetScopeItem`, `AssetTimestampedDataNode`, `AssetSnapshot`, `StampedDataNode`, … from its
  submodules. **Correct import is `from msm.data_nodes import AssetIndexedDataNode`** (not
  `msm.asset_indexed_data_node`).
- **`msm.base`** provides the StorageTable bases the author subclasses: `MarketsBase(DeclarativeBase)`
  (abstract), `MarketsMetaTableMixin` (platform-managed), `MarketsTimeIndexMetaTableMixin`
  (time-indexed), plus `markets_fk_name`/`markets_table_name` helpers.
- `AssetIndexedDataNode` is the ms-markets node base; `_required_storage_table()` is the hook a
  concrete node overrides (it raises `NotImplementedError` until defined). It exposes
  `update(self)` (no `update_statistics` arg — it reads `self.update_statistics`),
  `run(self, debug_mode=True, *, update_tree=True, force_update=False, …)`, and asset-scoping helpers.
- *(Lineage, not an author concern:)* under the hood ms-markets sits on
  `mainsequence.meta_tables` (the SDK), whose `DataNode`/`PlatformTimeIndexMetaTable` the ms-markets
  classes wrap, and which performs registration on build/run. The author never imports those.

## A3. Reading another node's table (only if your node has dependencies)
If a node consumes another already-registered table, declare it in `dependencies()` and read it
through ms-markets' data-node layer rather than reaching into the SDK; resolve the exact read helper
against `msm.data_nodes` when that need arises. Nodes with no upstreams return `{}` from
`dependencies()` (this repo's bars do), so this is out of scope for them.

## A4. Old → new

| Old | New (ms-markets) |
| --- | --- |
| `from mainsequence.tdag import DataNode` | `from msm.data_nodes import AssetIndexedDataNode` |
| `from msm.asset_indexed_data_node import …` (stale path) | `from msm.data_nodes import AssetIndexedDataNode, AssetIndexedDataNodeConfiguration, MarketAssetScopeItem` |
| `node.get_table_metadata()` → `msc.TableMetaData(...)` | a `MarketsTimeIndexMetaTableMixin, MarketsBase` StorageTable (`msm.base`) + `_required_storage_table()` |
| `node.get_column_metadata()` → `[msc.ColumnMetaData(...)]` | `mapped_column(...)` declarations on the StorageTable |

## A5. General migration checklist (per DataNode)

Pick your A0 row first; the steps are the same with that row's bases substituted.

1. [ ] Drop any `mainsequence.tdag` / direct-`mainsequence` import; take the node base from
       `msm.data_nodes` (your A0 row — e.g. `AssetIndexedDataNode`, `StampedDataNode`,
       `IndexTimestampedDataNode`).
2. [ ] Create a **StorageTable** subclassing your A0 storage base (e.g.
       `MarketsTimeIndexMetaTableMixin, MarketsBase`): set `__markets_base_identifier__`,
       `__time_index_name__`, `__index_names__` (your time + reference key), and declare every index
       and payload column as `mapped_column(...)`. Move the schema out of the node. If multiple tables
       share the same column shape, give each a unique `__metatable_extra_hash_components__` (see B3 —
       same-shape tables collide on the physical name without it).
3. [ ] Trim the **Configuration** to update-scope fields only (subclass your A0 config base, e.g.
       `AssetIndexedDataNodeConfiguration`).
4. [ ] Bind the node to its StorageTable: `_required_storage_table()` for a fixed identity, or pass
       `storage_table=` into `super().__init__()` when identity depends on a per-instance value
       (e.g. frequency). Delete `get_table_metadata()` / `get_column_metadata()`.
5. [ ] Keep `update(self)` producing the `(time_index, …)`-indexed frame and return it; the SDK base
       validates it against the registered contract. (Only call `validate_frame(...)` if you extend
       the Stamped/Timestamped family — plain `AssetIndexedDataNode` has no such method.)
6. [ ] Register the StorageTable through `msm.start_engine(models=[...])` **before** constructing the
       node (the SDK gates node construction on a registered `storage_table`).
7. [ ] Add a test asserting the StorageTable columns/dtypes/index and the asset FK; for
       per-instance/parameterised tables, that distinct values map to distinct physical tables.

> You do **not** call `register()`/`create_schemas` by hand, bind a MetaTable UID, or "do it on
> run". You **declare** the StorageTable and **register it via `msm.start_engine(models=[...])`** (the
> documented bootstrap, idempotent across runs) before building the node. That is the whole
> registration story.

---

# Part B — Repository plan (binance-connectors)

## B1. Current state (verified)

DataNodes live in [`src/data_nodes/binance_bars.py`](data_nodes/binance_bars.py); frame-building
helpers in [`binance_bars_support.py`](data_nodes/binance_bars_support.py); exported from
[`__init__.py`](data_nodes/__init__.py); run via `binance-connectors run-bars-datanode ohlc` →
[`src/cli/bars_datanode.py`](cli/bars_datanode.py).

The repo is **already mostly on the ms-markets family**:

```python
import mainsequence.client as msc
from mainsequence.tdag import DataNode                       # ← (1) wrong layer + tdag is gone
from msm.asset_indexed_data_node import (                    # ← (2) stale path; real one is msm.data_nodes
    AssetIndexedDataNode, AssetIndexedDataNodeConfiguration, MarketAssetScopeItem,
)
```

- **Configs** (already right shape): `BinanceBarsBaseConfig(AssetIndexedDataNodeConfiguration)` with
  `asset_category_unique_identifier` marked `json_schema_extra={"update_only": True}`; per-dataset
  subclasses. Scope-only fields.
- **Nodes** (right family): `BaseBinanceBarsNode(AssetIndexedDataNode)` + three concrete nodes.
  `update(self)` already reads `self.update_statistics` (`get_last_update_index_2d`,
  `limit_update_time`) and returns a `(time_index, unique_identifier)`-indexed frame; asset
  resolution already works.
- **(3) The schema leftover**: schema is declared **inline on each node** via `get_table_metadata()`
  (`msc.TableMetaData`) and `get_column_metadata()` (`msc.ColumnMetaData`). The ms-markets
  `AssetIndexedDataNode` wants `_required_storage_table()` and ignores the inline metadata.

> Net: the repo currently **breaks against the installed deps** (both imports above fail) and no node
> defines `_required_storage_table()`. Closing these three gaps is the migration.

### Table contracts to preserve (reproduce exactly on the StorageTables)
Index for all three: `time_index`, `unique_identifier`. `open_time` is `int64` epoch-ns on purpose
(MainSequence forbids datetime payload columns outside `time_index`).

| Node | identifier (today) | payload columns |
| --- | --- | --- |
| `BinanceKlineBarsNode` | `binance_{frequency_id}_kline_bars` | open, high, low, close, volume, quote_asset_volume, number_of_trades, taker_buy_base_asset_volume, taker_buy_quote_asset_volume, open_time(int64) |
| `BinanceTradeTimeBarsNode` | `binance_{frequency_id}_trade_bars` | open, high, low, close, volume, vwap, open_time(int64) |
| `BinanceTradeImbalanceBarsNode` | `binance_trade_imbalance_bars` | open, high, low, close, volume, vwap, open_time(int64), imbalance_at_close |

## B2. What actually changes

1. **Fix the imports** — remove `from mainsequence.tdag import DataNode`; change
   `from msm.asset_indexed_data_node import …` to `from msm.data_nodes import AssetIndexedDataNode,
   AssetIndexedDataNodeConfiguration, MarketAssetScopeItem`. Everything comes from `msm`.
2. **Schema moves to StorageTables** — three `MarketsTimeIndexMetaTableMixin, MarketsBase` models
   replace the inline `get_table_metadata()` / `get_column_metadata()`.
3. **Nodes name their StorageTable** — add `_required_storage_table()` (imbalance) or pass
   `storage_table=<factory>(freq)` (kline/trade-time); delete the inline metadata methods. Asset
   resolution + `update()` (frame logic in `binance_bars_support.py`) are unchanged; `update()`
   returns the frame and the SDK base validates it against the contract.
4. **Register before construction** — the CLI runner registers the StorageTable via
   `msm.start_engine(models=[...])` before building the node (the SDK gates construction on a
   registered `storage_table`).

## B3. Target: a StorageTable per dataset

New `src/data_nodes/binance_bars_storage.py`, using the **same ms-markets bases the repo already uses
for `BinanceAssetCharacteristics`** — here the time-index sibling — reproducing B1 exactly. The
identity rule is fixed by the base class itself; quoting the installed
`msm.base.MarketsTimeIndexMetaTableMixin` docstring:

> Concrete subclasses set `__markets_base_identifier__`, `__time_index_name__`, `__index_names__`, and
> a unique `__metatable_extra_hash_components__` (**the physical table name derives from the storage
> shape, so identical shapes collide without it**).

This directly settles the frequency question (below): all kline tables share one column shape, so each
frequency needs a **distinct `__metatable_extra_hash_components__`** as well as a distinct
`__markets_base_identifier__`, or they would collide onto one physical table. Every storage class in
the reference `msm/data_nodes/storage.py` follows the convention
`__metatable_extra_hash_components__ = {"storage_name": "<identifier>"}`.

### Fixed-identifier table (imbalance) — a plain class
`binance_trade_imbalance_bars` has a single identifier, so it is one ordinary class:

```python
import datetime
from typing import Any, ClassVar
from sqlalchemy import BigInteger, DateTime, Float, String
from sqlalchemy.orm import Mapped, mapped_column
from msm.base import MarketsTimeIndexMetaTableMixin, MarketsBase

class BinanceTradeImbalanceBarsStorage(MarketsTimeIndexMetaTableMixin, MarketsBase):
    __markets_base_identifier__: ClassVar[str] = "binance_trade_imbalance_bars"
    __metatable_extra_hash_components__: ClassVar[dict[str, Any]] = {"storage_name": "binance_trade_imbalance_bars"}
    __time_index_name__: ClassVar[str] = "time_index"
    __index_names__: ClassVar[list[str]] = ["time_index", "unique_identifier"]

    time_index: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True), nullable=False,
        info={"label": "Time Index", "description": "Bar close time (UTC)."})
    unique_identifier: Mapped[str] = mapped_column(String(255), nullable=False,
        info={"label": "Unique Identifier", "description": "Binance asset unique identifier."})
    open:  Mapped[float] = mapped_column(Float, info={"label": "Open",  "description": "Bar open price."})
    high:  Mapped[float] = mapped_column(Float, info={"label": "High",  "description": "Bar high price."})
    low:   Mapped[float] = mapped_column(Float, info={"label": "Low",   "description": "Bar low price."})
    close: Mapped[float] = mapped_column(Float, info={"label": "Close", "description": "Bar close price."})
    volume: Mapped[float] = mapped_column(Float, info={"label": "Volume", "description": "Base volume."})
    vwap:  Mapped[float] = mapped_column(Float, info={"label": "VWAP", "description": "Volume-weighted average price."})
    open_time: Mapped[int] = mapped_column(BigInteger, info={"label": "Open Time", "description": "Bar open time, UTC epoch ns."})
    imbalance_at_close: Mapped[float] = mapped_column(Float, info={"label": "Imbalance At Close", "description": "Order-flow imbalance at bar close."})
```

### Frequency-parameterised tables (kline, trade-time) — one class per frequency
The columns are identical across frequencies, so declare them once on an `__abstract__` base, then a
small **memoised factory** builds one concrete subclass per frequency with a distinct identifier
**and** `__metatable_extra_hash_components__`. Memoisation matters: SQLAlchemy maps a declarative
class on definition, so the same frequency must resolve to the *same* class object (don't rebuild it
per node instantiation).

```python
from functools import lru_cache
from .binance_bars_support import normalize_frequency_id

class _BinanceKlineBarsColumns(MarketsTimeIndexMetaTableMixin, MarketsBase):
    __abstract__ = True   # columns inherited by every concrete per-frequency subclass
    __time_index_name__: ClassVar[str] = "time_index"
    __index_names__: ClassVar[list[str]] = ["time_index", "unique_identifier"]
    time_index: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True), nullable=False,
        info={"label": "Time Index", "description": "Bar close time (UTC)."})
    unique_identifier: Mapped[str] = mapped_column(String(255), nullable=False,
        info={"label": "Unique Identifier", "description": "Binance asset unique identifier."})
    open:  Mapped[float] = mapped_column(Float, info={"label": "Open",  "description": "Bar open price."})
    high:  Mapped[float] = mapped_column(Float, info={"label": "High",  "description": "Bar high price."})
    low:   Mapped[float] = mapped_column(Float, info={"label": "Low",   "description": "Bar low price."})
    close: Mapped[float] = mapped_column(Float, info={"label": "Close", "description": "Bar close price."})
    volume: Mapped[float] = mapped_column(Float, info={"label": "Volume", "description": "Base volume."})
    quote_asset_volume: Mapped[float] = mapped_column(Float, info={"label": "Quote Volume", "description": "Quote volume."})
    number_of_trades: Mapped[float] = mapped_column(Float, info={"label": "Trades", "description": "Trade count."})
    taker_buy_base_asset_volume:  Mapped[float] = mapped_column(Float, info={"label": "Taker Buy Base",  "description": "Taker-buy base volume."})
    taker_buy_quote_asset_volume: Mapped[float] = mapped_column(Float, info={"label": "Taker Buy Quote", "description": "Taker-buy quote volume."})
    open_time: Mapped[int] = mapped_column(BigInteger, info={"label": "Open Time", "description": "Bar open time, UTC epoch ns."})

@lru_cache(maxsize=None)
def kline_bars_storage(frequency_id: str) -> type[_BinanceKlineBarsColumns]:
    freq = normalize_frequency_id(frequency_id)
    identifier = f"binance_{freq}_kline_bars"                       # preserves today's identifier exactly
    return type(
        f"BinanceKlineBarsStorage_{freq}",
        (_BinanceKlineBarsColumns,),
        {
            "__markets_base_identifier__": identifier,
            "__metatable_extra_hash_components__": {"storage_name": identifier},
        },
    )

# Trade-time bars mirror this: an _BinanceTradeTimeBarsColumns abstract base
# (open, high, low, close, volume, vwap, open_time) + a memoised
# trade_time_bars_storage(frequency_id) -> "binance_{freq}_trade_bars".
```

> **Verify during Task 1:** confirm that `mapped_column`s declared on an `__abstract__` base are
> inherited by the `type(...)`-built concrete subclasses under the venv's SQLAlchemy version (2.0
> supports this). If a column-inheritance edge case appears, the fallback is one explicit class per
> supported frequency — more verbose, identical result.

Wiring in `binance_bars.py` (see Task 3): the **imbalance** node defines
`_required_storage_table()` (a classmethod — fine for a fixed identifier); the **kline** and
**trade-time** nodes can't use that hook because the classmethod can't see the per-instance
`frequency_id`, so they pass the per-frequency class explicitly via `super().__init__(...,
storage_table=kline_bars_storage(config.frequency_id))` (the base accepts a `storage_table=` argument
that overrides `_required_storage_table()`).

## B4. Implementation tasks

> **Status (2026-06-01):** Tasks 0–8 are **done** and committed on branch
> `migrate-bars-datanodes-msm` (`90f2251` code, `4de0e0b` docs, `088cfed` watermark fix); 37 offline
> tests pass. The only outstanding item is the **authenticated live register-then-update run**
> (B6 / ADR 0005), which is blocked offline because node construction requires MainSequence auth and
> a data-source UID.

### Task 0 — Confirm (no open decisions remain) — ✅ done
- **Bases are settled**: node base `AssetIndexedDataNode` / `AssetIndexedDataNodeConfiguration` from
  `msm.data_nodes`; StorageTable base `MarketsTimeIndexMetaTableMixin, MarketsBase` from `msm.base` —
  the same `msm.base` pattern the repo already uses for `BinanceAssetCharacteristics`
  (`MarketsMetaTableMixin, MarketsBase`).
- **Frequency identity is settled** (B3): per-frequency identifier **plus** matching
  `__metatable_extra_hash_components__`, built by a memoised `type(...)` factory off an `__abstract__`
  columns base — the base-class docstring requires the unique hash component for same-shape tables.
- Confirm in the venv: `from msm.data_nodes import AssetIndexedDataNode,
  AssetIndexedDataNodeConfiguration, MarketAssetScopeItem` resolves, and `AssetIndexedDataNode.__init__`
  accepts `storage_table=` (verified: it does, overriding `_required_storage_table()`).

### Task 1 — Add `src/data_nodes/binance_bars_storage.py` — ✅ done
- One plain class `BinanceTradeImbalanceBarsStorage` (fixed identifier) and two
  `__abstract__` columns bases + memoised factories `kline_bars_storage(frequency_id)` /
  `trade_time_bars_storage(frequency_id)`, all per B3. Reproduce B1 identifiers/columns/dtypes and the
  `(time_index, unique_identifier)` index exactly, and set `__metatable_extra_hash_components__` on
  every concrete class.
- Verify the `__abstract__`-base column inheritance under the venv's SQLAlchemy (B3 note); fall back
  to explicit per-frequency classes only if needed.

### Task 2 — Fix the imports in `binance_bars.py` — ✅ done
- Delete `from mainsequence.tdag import DataNode`. Change `from msm.asset_indexed_data_node import …`
  → `from msm.data_nodes import …`. For the `dependencies()` return hint use `AssetIndexedDataNode`.
  Keep `mainsequence.client` only if still needed for non-schema helpers; the
  `msc.TableMetaData`/`msc.ColumnMetaData` usage goes away with Task 3.

### Task 3 — Bind nodes to StorageTables; delete inline metadata — ✅ done
- **Imbalance node** (fixed identifier): add `_required_storage_table()` returning
  `BinanceTradeImbalanceBarsStorage`.
- **Kline & trade-time nodes** (per-frequency): in `__init__`, pass the factory result through to the
  base — `super().__init__(config=config, storage_table=kline_bars_storage(config.frequency_id))`
  (resp. `trade_time_bars_storage`). The classmethod hook can't see `frequency_id`, so use the
  `storage_table=` argument instead.
- In all three, **delete** `get_table_metadata()` / `get_column_metadata()` and the
  `msc.TableMetaData` / `msc.ColumnMetaData` usage.

### Task 4 — Keep update; register before construction — ✅ done
- `update(self)` stays for data production and returns the `(time_index, unique_identifier)`-indexed
  frame as-is; the SDK base validates it against the registered StorageTable contract during
  `_execute_local_update()`. (Plain `AssetIndexedDataNode` has no `validate_frame()`.)
- Add a `register_bars_storage_runtime(storage_tables)` helper in `src/assets/msm_runtime.py` that
  calls `msm.start_engine(models=storage_tables, data_source_uid=...)`, and call it from the CLI
  runner before constructing each node (Task 6). `start_engine` is idempotent across runs.

### Task 5 — Reconcile the watermark surface — ✅ done (a method was renamed)
- `update(self)` stays argument-free and keeps `self.update_statistics`, but the old per-asset
  watermark call **was renamed**: the legacy `update_statistics.get_last_update_index_2d(...)` does
  **not** exist on the ms-markets `UpdateStatistics` class. The supported method is
  `get_last_update_for_identity(unique_identifier)`, which returns `None` for a never-updated asset.
- Fix (`088cfed`): added `BaseBinanceBarsNode._last_update_for_asset()` that calls
  `get_last_update_for_identity(...)` and coerces `None` → `self.get_offset_start()` (preserving the
  prior "fall back to `OFFSET_START`" behavior), and routed both call sites through it.
  `limit_update_time` is unchanged (it still exists). A watermark-contract test pins the method name
  and the `None`-for-unknown-asset behavior so this can't silently drift again.

### Task 6 — CLI runner — ✅ done
- In [`src/cli/bars_datanode.py`](cli/bars_datanode.py), update node construction
  (`_build_ohlc_node_from_asset_category`, `_build_ohlc_node_from_tickers`) for the new node shape.
  Keep the CLI split: `--frequency-id` = identity; `--asset-category` / `--ticker` = runtime scope.

### Task 7 — Tests — ✅ done
- Added `tests/test_binance_bars_storage.py` (contract parity, asset FK, per-frequency table
  distinctness, factory memoisation, and the `UpdateStatistics` watermark contract). The existing
  `tests/test_bars_datanode_runner.py` / `tests/test_msm_runtime.py` continue to pass against the new
  `msm` imports/base. (`tests/test_binance_bars_frames.py` exercises only the support module's frame
  builders, which were unchanged.)
- **Contract-parity test**: each StorageTable's columns/dtypes/index equal the frame produced by the
  corresponding support builder — no missing/extra columns; index is `(time_index, unique_identifier)`.
  (ms-markets `data_nodes/utils` exposes a storage→dtype map helper; use it if available.)
- Assert the three identifiers are preserved, plus a per-frequency check: `kline_bars_storage("1d")`
  and `kline_bars_storage("1h")` are **distinct** classes with distinct `__markets_base_identifier__`
  **and** `__metatable_extra_hash_components__` (so they map to distinct physical tables), while
  `kline_bars_storage("1d") is kline_bars_storage("1d")` (memoised — same object).
- Import smoke test: `import src.data_nodes` raises no `ModuleNotFoundError`.

### Task 8 — Docs & ADR — ✅ done
- Added ADR **0005** "Migrate Binance Bar DataNodes To Storage-First ms-markets MetaTables" and
  linked it from `docs/adr/index.md`; updated [`docs/data_nodes.md`](data_nodes.md) ("Dataset
  Contracts", "Validation State", "Required Workflow") and the README DataNode lines. (The README
  edit is staged but left uncommitted because it overlaps the in-progress futures-registration README
  changes already in the working tree.)

## B5. Sequencing
Task 0 → Task 1 → (Tasks 2–4 for the **kline** node first, with the Task 7 parity test) → repeat for
trade-time and imbalance → Task 5 → Task 6 → Task 8. Do the **kline** node end-to-end as the template
(it exercises the per-frequency factory + `storage_table=` path; the imbalance node is the simpler
`_required_storage_table()` case).

## B6. Validation
- Offline (done, 37 tests): `pytest` is not installed in the venv, so run with `unittest`:
  `PYTHONWARNINGS=ignore .venv/bin/python -m unittest tests.test_binance_bars_storage
  tests.test_bars_datanode_runner tests.test_cli_main tests.test_msm_runtime`.
- Live (pending auth): run one frequency/ticker and confirm the table comes up with the
  StorageTable-declared schema,
  then re-run for idempotency (no duplicate table; only new rows append):
  `./.venv/bin/binance-connectors run-bars-datanode ohlc --frequency-id 1d --asset-class spot --ticker BTC/USDT`
  (export `BINANCE_MARKETS_DATA_SOURCE_UID` if no default dynamic-table data source is set; requires
  MainSequence auth env — see `docs/data_nodes.md` "Required Workflow").

## B7. Risks & open questions
- **Frequency-parameterised identity — resolved** (B3): per-frequency identifier + matching
  `__metatable_extra_hash_components__` via a memoised factory; nodes pass it through `storage_table=`.
  The only thing left to *verify* (not decide) is `__abstract__`-base column inheritance under the
  venv's SQLAlchemy — Task 1.
- **Identifier/column parity is critical.** Any drift creates a *new* table instead of continuing the
  existing one. The B1 contract values are the spec; lock them with the Task 7 parity test — and note
  the physical table also depends on `__metatable_extra_hash_components__`, so keep that stable too.
- **Stay on the ms-markets layer for the DataNode/StorageTable surface.** Take the node base,
  configuration, and StorageTable bases from `msm` (`msm.data_nodes`, `msm.base`) — not from
  `mainsequence.tdag`/`mainsequence.meta_tables`. (The repo does legitimately import
  `mainsequence.client` types like `MetaTable`/`ConflictError` elsewhere, e.g.
  `binance_asset_characteristics.py`; that's fine — the rule here is specifically that the DataNode
  and StorageTable *bases* come from ms-markets, mirroring how `BinanceAssetCharacteristicsTable`
  already subclasses `MarketsMetaTableMixin, MarketsBase`.)
- **Scope** — futures DataNode migration stays deferred (ADR 0004); this plan covers the bar
  DataNodes only. New asset classes should be StorageTable-first on ms-markets from day one.

---

## Appendix — Author-facing imports (all from `msm`)

```python
# OLD (removed / wrong layer / stale path)
import mainsequence.client as msc
from mainsequence.tdag import DataNode                       # tdag gone; wrong layer
from msm.asset_indexed_data_node import AssetIndexedDataNode # wrong path
#   get_table_metadata()  -> msc.TableMetaData(...)
#   get_column_metadata() -> [msc.ColumnMetaData(...)]

# NEW — everything from ms-markets (msm)
from msm.data_nodes import (
    AssetIndexedDataNode,                 # node base: update() + _required_storage_table()
    AssetIndexedDataNodeConfiguration,    # config base: update-scope fields only
    MarketAssetScopeItem,
)
from msm.base import MarketsTimeIndexMetaTableMixin, MarketsBase   # StorageTable base (time + asset)
from sqlalchemy import DateTime, Float, String, BigInteger
from sqlalchemy.orm import Mapped, mapped_column

# Take the DataNode/StorageTable BASES from msm, not from mainsequence.tdag/meta_tables.
# (Importing mainsequence.client types — MetaTable, ConflictError — is fine and already done
#  elsewhere in this repo; it's the node/storage *base classes* that must come from ms-markets.)
# Registration machinery (register_*, build_meta_table_storage_hash, slugify_identifier,
# MetaTable.get) is SDK-internal and runs automatically; never called by this project.
```
