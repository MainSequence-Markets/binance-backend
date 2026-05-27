# ADR 0003: Migrate Binance Spot DataNodes To ms-markets Asset-Indexed DataNodes

Status: Proposed

Date: 2026-05-27

## Context

The first migration step for ADR 0003 is not the Binance metadata sidecar reader. The first step is
to move Binance spot bars onto the supported `ms-markets` asset-indexed DataNode pattern, because
spot bars are 2D asset-indexed datasets with `(time_index, unique_identifier)` as the effective
row identity.

For any DataNode that has assets in the index, the canonical contract is:

- `unique_identifier` represents a registered asset identity
- `get_asset_list()` reflects the updater's effective asset scope
- category-driven runs resolve assets from platform asset-category membership, not from legacy
  custom-asset snapshots

ADR 0002 migrates Binance spot asset registration onto `ms-markets` using:

- `msm.api.assets.Asset` for Binance-scoped currencies
- `msm.api.assets.CurrencySpot` for Binance spot pairs
- a narrow Binance-specific sidecar table named `BinanceAssetCharacteristics`

That registration change intentionally keeps Binance spot `unique_identifier` values stable:

- spot currency: `<SYMBOL>__BINANCE`
- spot pair: `<BASE>/<QUOTE>__BINANCE`

The stable `unique_identifier` contract is necessary because the spot DataNodes index and update by
asset `unique_identifier`.

The current spot DataNode implementation still depends on legacy custom-asset snapshot metadata.
In [src/data_nodes/binance_bars.py](/Users/jose/mainsequence/main-sequence-workbench/projects/binance-connectors-142/src/data_nodes/binance_bars.py),
the spot asset binding logic reads `asset.current_snapshot.venue_specific_properties` to obtain:

- `venue`
- `market_type`
- `asset_kind`
- `binance_symbol`

That reader path is still valid for legacy custom assets, but it is not the target state for
migrated ms-markets spot assets. The target state is:

- asset identity in `AssetTable`
- base/quote relation in `CurrencySpotTable`
- Binance-specific spot metadata in `BinanceAssetCharacteristics`

This migration needs its own ADR because the DataNode work is distinct from asset registration:

- it moves the spot updater onto the supported asset-indexed DataNode foundation
- it changes runtime asset resolution, not just registration writes
- it affects DataNode category loading and asset binding behavior
- it needs separate validation against the actual spot bars workflows

## Decision

Handle Binance spot DataNode migration in a separate ADR from spot asset registration.

For the migrated spot path, first update the spot DataNode implementation to use the supported
`ms-markets` asset-indexed DataNode pattern for assets in the `(time_index, unique_identifier)`
index. The `unique_identifier` emitted by the DataNode remains the stable `AssetTable`
`unique_identifier` of the registered Binance spot pair asset, for example `BTC/USDT__BINANCE`.

After the asset-indexed foundation is in place, update the spot DataNode readers to resolve Binance
metadata from `BinanceAssetCharacteristics` instead of depending on
`asset.current_snapshot.venue_specific_properties`.

This ADR covers reader migration for spot DataNodes. It does not redefine spot asset registration,
and it does not widen generic ms-markets asset tables with Binance-specific fields.

## Pre-Work: ms-markets Asset-Indexed Foundation

Before changing the Binance metadata lookup, migrate the spot path in
[src/data_nodes/binance_bars.py](/Users/jose/mainsequence/main-sequence-workbench/projects/binance-connectors-142/src/data_nodes/binance_bars.py)
to the ms-markets-supported asset-indexed DataNode foundation.

The pre-work requirements are:

- use the concrete `ms-markets` asset-indexed DataNode base class or helpers available in the
  installed library instead of maintaining a spot-specific legacy asset-resolution path
- keep the published spot bars index contract as `(time_index, unique_identifier)` unless
  implementation discovers a documented SDK requirement to version the dataset contract
- ensure `unique_identifier` values are the registered `AssetTable.unique_identifier` values for
  Binance spot-pair assets created through `CurrencySpot.upsert(...)`
- make `get_asset_list()` return the same effective updater scope selected by `asset_list`,
  ticker-based runtime selection, or `asset_category_unique_identifier`
- resolve spot category membership from ms-markets `AssetCategory` and `AssetCategoryMembership`
  rows, using asset UUID membership rather than legacy integer custom-asset ids
- leave Binance-only metadata such as `binance_symbol` outside generic ms-markets asset tables

## Reader Target

The migrated spot DataNode resolver should treat `BinanceAssetCharacteristics` as the Binance
metadata source of truth for registered spot assets.

At minimum, the spot resolver must be able to recover:

- stable asset `unique_identifier`
- `binance_symbol`
- `venue`
- `market_type`
- `asset_kind`

The reader should use those values to build the same `BinanceAssetBinding` semantics that the
current bars implementation expects.

## Scope

This ADR includes:

- migrating spot bars to the supported ms-markets asset-indexed DataNode foundation
- replacing legacy spot category loading with ms-markets asset-category membership reads
- migrating spot bars asset binding off legacy snapshot metadata
- reading Binance spot metadata from `BinanceAssetCharacteristics`
- preserving stable `unique_identifier`-indexed behavior
- validating that the spot DataNode runtime can resolve migrated spot assets

This ADR does not include:

- redesigning `AssetTable`
- redesigning `CurrencySpotTable`
- changing Binance spot `unique_identifier` rules
- migrating futures or options DataNodes
- changing non-spot bars behavior unless needed to preserve a shared base-class contract
- changing non-spot asset registration paths

## Implementation Tasks

- [x] Migrate spot bars to the supported ms-markets asset-indexed DataNode foundation.
  Scope: replace the migrated spot path's hand-rolled asset resolution with the concrete
  ms-markets-supported asset-indexed DataNode base class or helpers, while preserving the published
  `(time_index, unique_identifier)` table contract.

- [x] Replace legacy spot category and ticker asset loading with ms-markets asset lookups.
  Scope: resolve direct ticker scope and `asset_category_unique_identifier` scope to ms-markets
  `currency_spot` assets and UUID category memberships. Avoid per-row lookups for large top-N
  universes; use repository helpers or compiled MetaTable operations.

- [x] Replace spot snapshot metadata reads with `BinanceAssetCharacteristics` reads.
  Scope: update the spot path in `src/data_nodes/binance_bars.py` so the resolver no longer
  requires `current_snapshot.venue_specific_properties` for migrated spot assets.

- [x] Add a spot metadata lookup helper keyed by registered asset identity.
  Scope: introduce one shared repository/helper path that can resolve the
  `BinanceAssetCharacteristics` row for a migrated spot asset through `asset_uid` and/or
  `asset_unique_identifier`.

- [x] Preserve `BinanceAssetBinding` behavior for spot bars.
  Scope: keep the binding fields required by the bars pipeline identical in meaning:
  `unique_identifier`, `binance_symbol`, `source_kind`, `venue`, `market_type`, and `asset_kind`.

- [x] Add tests for migrated spot reader resolution.
  Scope: cover direct ticker resolution, category-driven resolution through ms-markets memberships,
  `get_asset_list()` scope behavior, missing `BinanceAssetCharacteristics` rows, and malformed or
  conflicting metadata rows.

- [ ] Run authenticated spot DataNode validation after implementation.
  Scope: run the spot bars flow against at least one migrated asset such as `BTC/USDT__BINANCE`
  and verify that the runtime resolves the expected `binance_symbol` and fetches the expected raw
  Binance history.
  Status note: attempted on 2026-05-27 and still blocked, but the remaining issue is now narrowed
  to backend datasource state rather than local discovery. The local API was queried directly and
  returned two usable dynamic table datasource UIDs:
  `61a2bc7e-97e-4c9b-ac01-b14ecca34f14` (`MainSequenceDevData`) and
  `864e7c22-482a-464a-8758-0d3408abd77f` (`Default DB`). The first datasource bootstraps the
  ms-markets spot schemas successfully, but it contains no registered `BTC/USDT__BINANCE` asset and
  attempting single-pair migrated spot registration still fails on `AssetType.upsert(...)` with
  `Compiled SQL database error: there is no unique or exclusion constraint matching the ON CONFLICT
  specification`. The second datasource still fails earlier during MetaTable registration with
  `409 ... A physical table with this name already exists but no MetaTable row is registered for
  it.` The local `mainsequence` CLI still has a separate `ModuleNotFoundError: No module named
  'click'`, but that is no longer the decisive blocker for this ADR item.

## Consequences

Benefits:

- The spot bars DataNodes follow the supported ms-markets asset-indexed pattern before adding
  Binance-specific metadata behavior.
- The spot DataNode path stops depending on legacy custom-asset snapshot metadata.
- Binance-specific metadata has one dedicated reader contract through
  `BinanceAssetCharacteristics`.
- The repository separates registration migration from runtime reader migration.

Costs and risks:

- The spot DataNode migration depends on the installed ms-markets asset-indexed DataNode API shape;
  implementation must verify the exact base class or helper contract before code changes.
- The bars resolver now depends on the correctness and completeness of the sidecar table.
- Missing or stale `BinanceAssetCharacteristics` rows can break runtime resolution even when the
  underlying ms-markets asset rows are correct.
- Category-driven DataNode runs need coordination with the spot category migration path.

## Validation Plan

Implementation should not be considered complete until:

1. Unit tests prove the migrated spot path uses the ms-markets asset-indexed DataNode foundation
   and that `get_asset_list()` returns the effective updater scope.
2. Unit tests prove direct ticker and category-driven spot runs resolve ms-markets `currency_spot`
   assets and UUID category memberships.
3. Unit tests prove the migrated spot reader resolves `binance_symbol`, `venue`, `market_type`,
   and `asset_kind` from `BinanceAssetCharacteristics`.
4. Unit tests prove the migrated spot reader still indexes and updates by the same
   `unique_identifier` values as before.
5. Unit tests prove missing or duplicate `BinanceAssetCharacteristics` rows fail loudly.
6. Unit tests or integration tests prove category-driven spot runs resolve the intended migrated
   asset set.
7. An authenticated spot bars run succeeds for at least one migrated pair such as
   `BTC/USDT__BINANCE`.
