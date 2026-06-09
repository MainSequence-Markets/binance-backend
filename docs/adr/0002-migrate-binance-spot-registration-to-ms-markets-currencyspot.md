# ADR 0002: Migrate Binance Spot Registration To ms-markets CurrencySpot

Status: Proposed

Date: 2026-05-27

## Context

Binance spot registration currently lives in `src/assets/binance_spot.py`. It builds
project-owned Pydantic definitions for Binance venue currencies and spot pairs, converts those
definitions into Main Sequence custom `Asset` payloads, checks for existing assets by
`unique_identifier`, and writes missing rows through
`mainsequence.client.Asset.batch_get_or_register_custom_assets(...)`.

That model stores Binance spot pair structure and connector metadata inside
`asset.current_snapshot.venue_specific_properties`, including:

- `venue`
- `market_type`
- `asset_kind`
- `binance_symbol`
- `status`
- `base_asset`
- `quote_asset`
- precision fields
- pricing configuration

The new `ms-markets` package is already a project dependency. The installed package is
`ms-markets==0.0.5`, imported as `msm`. Its copied asset skill and local API surface define
`msm.api.assets.CurrencySpot` as the supported spot-pair model:

- `msm.api.assets.Asset` writes rows to `AssetTable`.
- `AssetTable` owns only `uid`, `unique_identifier`, and `asset_type`.
- `CurrencySpot.upsert(...)` writes the pair asset with `asset_type="currency_spot"`.
- `CurrencySpotTable` owns the relational `base_currency_uid` and `quote_currency_uid` fields.
- `AssetTypeTable` registers normalized asset types such as `currency` and `currency_spot`.
- `CurrencySpot.create_schemas(...)` or `msm.create_schemas(...)` must register or attach the
  required MetaTables before row operations execute.

Relevant source material inspected:

- Main Sequence documentation root:
  `https://mainsequence-sdk.github.io/mainsequence-sdk/`
- ms-markets package metadata documentation root:
  `https://mainsequence-projects.github.io/MainSequenceMarkets/`
- copied ms-markets asset skill:
  `.agents/skills/ms_markets/assets/SKILL.md`
- installed ms-markets API:
  `.venv/lib/python3.11/site-packages/msm/api/assets.py`
- installed ms-markets models:
  `.venv/lib/python3.11/site-packages/msm/models/assets/core.py`
  `.venv/lib/python3.11/site-packages/msm/models/assets/currency_spot.py`
  `.venv/lib/python3.11/site-packages/msm/models/assets/categories.py`
- current spot implementation:
  `src/assets/binance_spot.py`

This ADR is design-only. It does not execute the migration, create schemas, register assets, update
categories, or run platform validation.

## Decision

Migrate Binance spot registration from custom Main Sequence `Asset` payload creation to the
`ms-markets` asset model, using `msm.api.assets.Asset` for spot venue currencies and
`msm.api.assets.CurrencySpot` for spot pairs.

The first implementation phase is spot only. Options, USD-M futures, USD-M delivery futures, and
COIN-M futures remain on the existing custom-asset path until separate ADRs or implementation plans
cover their ms-markets equivalents.

Keep the existing Binance-scoped `unique_identifier` values for compatibility:

- spot currency: `<SYMBOL>__BINANCE`
- spot pair: `<BASE>/<QUOTE>__BINANCE`

This keeps existing CLI output, docs, and top-N universe identity stable while the storage model
changes underneath.

## Target Model

Spot currencies should be upserted as ms-markets assets. The migration should also make the
`currency` asset type explicit instead of relying on implied free-form values:

```python
from msm.api.assets import Asset, AssetType

AssetType.upsert(
    asset_type="currency",
    display_name="Currency",
    description="Currency asset.",
)

base = Asset.upsert(
    unique_identifier="BTC__BINANCE",
    asset_type="currency",
)
quote = Asset.upsert(
    unique_identifier="USDT__BINANCE",
    asset_type="currency",
)
```

Spot pairs should be upserted through `CurrencySpot`, using the ms-markets UUIDs of the base and
quote currency rows:

```python
from msm.api.assets import CurrencySpot

pair = CurrencySpot.upsert(
    unique_identifier="BTC/USDT__BINANCE",
    base_currency_uid=base.uid,
    quote_currency_uid=quote.uid,
)
```

The registered spot pair is still an asset, but it is now represented as:

- one `AssetTable` row with `asset_type="currency_spot"`
- one `CurrencySpotTable` row with `asset_uid`, `base_currency_uid`, and `quote_currency_uid`

Do not add Binance spot-specific fields to `AssetTable` or `CurrencySpotTable`.

## Binance Metadata

The ms-markets spot model intentionally separates asset identity from exchange-specific metadata.
Current Binance metadata stored in `snapshot.venue_specific_properties` cannot move into
`CurrencySpotTable` without widening a generic markets table.

The migration should therefore use a project-owned Binance-specific sidecar table instead of
widening `AssetTable` or `CurrencySpotTable`.

## BinanceAssetCharacteristics

For the migrated spot path, add a narrow project-owned table named
`BinanceAssetCharacteristics`.

This table is intentionally not a full Binance `exchangeInfo` mirror. Its purpose is to keep the
minimum Binance-specific details that must stay in a 1:1 relationship with the registered asset.

The relationship should be 1:1 with the assets created or reused by the connector registration
flow:

- `asset_uid`: the `AssetTable.uid` of the registered asset
- `asset_unique_identifier`: the stable Binance-scoped asset `unique_identifier`

Both values should be unique in the table so one Binance detail row maps to one registered asset.

For migrated spot assets, the table should stay narrow and store only the fields the connector
registration flow and downstream Binance-specific integrations actually need:

- `asset_uid`
- `asset_unique_identifier`
- `asset_family`
- `venue`
- `market_type`
- `asset_kind`
- `binance_symbol`
- `display_symbol`
- `status`
- `base_asset_unique_identifier`
- `quote_asset_unique_identifier`
- `is_spot_trading_allowed`
- `is_margin_trading_allowed`
- `source_retrieved_at`
- `last_seen_at`

Spot pair rows should populate `binance_symbol`. Currency rows may keep it null.

The writer plan is:

1. Register or reuse the ms-markets asset rows first.
2. Build one `BinanceAssetCharacteristics` row from the same Binance `exchangeInfo` payload used
   during registration.
3. Upsert that row by `asset_uid` and `asset_unique_identifier`.
4. Keep the existing snapshot metadata path unchanged for now.

## Implementation Tasks

These tasks are intentionally unchecked because this ADR proposes the migration but does not execute
it.

- [x] Add an ms-markets spot runtime bootstrap helper.
  Scope: create `src/assets/msm_runtime.py` or an equivalent module that initializes the minimum
  ms-markets MetaTables required for spot registration. Use `CurrencySpot.create_schemas(...)` for
  the core spot asset path, and include ms-markets category models when the same command updates
  top-N categories. Prefer explicit initialization over relying on `MSM_AUTO_REGISTER_NAMESPACE` in
  production code.

- [x] Keep Binance spot source parsing separate from the storage model.
  Scope: preserve the current `BinanceSpotSymbol`, `load_binance_spot_symbols(...)`,
  quote-filtering, top-N filtering, and single-symbol lookup behavior. These functions model Binance
  `exchangeInfo` data and should not depend on whether the storage backend is legacy custom assets
  or ms-markets rows.

- [x] Replace spot currency custom-asset writes with ms-markets `Asset` upserts.
  Scope: remove the registration write dependency on
  `BinanceCurrencyAssetDefinition.to_mainsequence_payload()` for the migrated spot path. Register or
  verify `AssetType(asset_type="currency")`, then upsert each Binance-scoped currency
  `unique_identifier` through `msm.api.assets.Asset.upsert(...)`.

- [x] Replace spot pair custom-asset writes with `CurrencySpot` upserts.
  Scope: remove the registration write dependency on
  `BinanceSpotPairAssetDefinition.to_mainsequence_payload()` for the migrated spot path. Resolve the
  base and quote currency UUIDs, then call `msm.api.assets.CurrencySpot.upsert(...)` for each
  `<BASE>/<QUOTE>__BINANCE` pair.

- [x] Replace spot asset lookup with ms-markets row lookup.
  Scope: replace `mainsequence.client.Asset.query(unique_identifier__in=...)` in the migrated spot
  registration path with ms-markets `AssetTable` reads. For large top-N universes, use compiled
  MetaTable operations or repository helpers instead of per-row lookups.

- [x] Preserve spot conflict detection.
  Scope: keep the current CLI safety behavior by detecting at least these conflicts: same
  `unique_identifier` with the wrong `asset_type`, same base/quote `CurrencySpotTable` relation under
  a different `unique_identifier`, and same pair `unique_identifier` with a different base or quote
  relation.

- [x] Migrate top-N spot categories to ms-markets category memberships.
  Scope: update the spot `BINANCE__TOP_<N>_MCAP_SPOT__<QUOTE>` category path from legacy
  `mainsequence.client.AssetCategory` integer asset ids to ms-markets `AssetCategoryTable` and
  `AssetCategoryMembershipTable` UUID memberships.

- [x] Update CLI output contracts for spot registration.
  Scope: make `register-asset --asset-class spot` and
  `register-top-market-cap-assets --asset-class spot` report ms-markets UUIDs, existing rows, created
  rows, and category membership changes clearly while preserving existing `unique_identifier`
  wording.

- [x] Update tests for the migrated spot path.
  Scope: cover stable Binance `unique_identifier` generation, currency `asset_type="currency"`,
  `CurrencySpot` base/quote UUID wiring, conflict detection, category UUID membership replacement,
  and the `BinanceAssetCharacteristics` 1:1 writer behavior.

- [x] Update user-facing documentation after implementation.
  Scope: update `docs/assets/registration.md`, `docs/assets/markets.md`, and `README.md` so they describe
  the ms-markets spot path, the remaining legacy non-spot paths, and the
  `BinanceAssetCharacteristics` sidecar direction.

- [ ] Run authenticated spot migration validation.
  Scope: after implementation, run a single-pair validation for `BTC/USDT__BINANCE`, verify the
  expected `AssetTable`, `CurrencySpotTable`, and `BinanceAssetCharacteristics` rows, then run a
  top-N spot category validation.
  Status note: attempted on 2026-05-27 and blocked by platform/runtime issues. The project had no
  default dynamic table data source, so the spot runtime now supports
  `BINANCE_MARKETS_DATA_SOURCE_UID`. With an explicit data source, the first live registration hit
  `Compiled SQL database error: there is no unique or exclusion constraint matching the ON
  CONFLICT specification`. Retrying against the second available dynamic table data source failed
  with `409 ... A physical table with this name already exists but no MetaTable row is registered
  for it.`

## Non-Goals

- Do not migrate options, USD-M futures, USD-M delivery futures, or COIN-M futures in the spot
  migration.
- Do not change Binance spot `unique_identifier` rules.
- Do not place Binance exchange-info fields into generic ms-markets asset tables.
- Do not rely on `CurrencySpot` alone as a replacement for Binance venue metadata.
- Do not execute live registration as part of this ADR.

## Consequences

Benefits:

- Spot pairs become first-class typed ms-markets assets.
- Base and quote relationships move out of opaque snapshot metadata into relational rows.
- The repository aligns spot registration with the supported Main Sequence markets library.
- Future market-domain consumers can use ms-markets APIs instead of custom Binance-specific asset
  snapshots.

Costs and risks:

- Spot categories now use UUID-backed ms-markets memberships, while non-spot category flows still
  use legacy Main Sequence asset ids.
- Binance-specific metadata needs a companion 1:1 sidecar table before the old snapshot metadata
  can be safely removed.
- `CurrencySpot.upsert(...)` performs row operations through registered MetaTables, so schema
  initialization and platform validation become part of the registration path.

## Validation Plan

Implementation should be considered complete only after these checks pass:

1. Unit tests prove that a single Binance spot pair builds the same stable currency and pair
   `unique_identifier` values as today.
2. Unit tests prove that currencies are upserted with `asset_type="currency"`.
3. Unit tests prove that spot pairs are upserted through `CurrencySpot` with the expected
   `base_currency_uid` and `quote_currency_uid`.
4. Unit tests cover the conflict cases for wrong `asset_type`, duplicate pair relation, and
   mismatched base/quote relation.
5. The `BinanceAssetCharacteristics` design keeps a 1:1 relationship with the registered asset
   through `asset_uid` and `asset_unique_identifier`.
6. Unit tests prove the spot registration path writes or updates the expected
   `BinanceAssetCharacteristics` row, including `binance_symbol` for spot pairs.
7. Unit tests or integration tests prove that the top-N spot category stores the exact migrated
   spot pair UUID set.
8. An authenticated dry run creates or reuses one pair such as `BTC/USDT__BINANCE` in ms-markets
   and confirms the `AssetTable`, `CurrencySpotTable`, and `BinanceAssetCharacteristics` row.

Live validation was attempted for this ADR but did not complete because the backing MetaTable
provisioning path failed on the available project data sources.
