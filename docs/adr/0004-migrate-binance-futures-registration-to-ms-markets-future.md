# ADR 0004: Migrate Binance Futures Registration To ms-markets Future And Index

Status: Accepted

Date: 2026-05-27

## Context

Binance futures registration currently lives in:

- `src/assets/binance_usdm_futures.py`
- `src/assets/binance_usdm_delivery_futures.py`
- `src/assets/binance_coinm_futures.py`

Those modules build project-owned Pydantic definitions for:

- legacy futures-scoped currency definitions
- USD-M perpetual contracts
- USD-M delivery contracts
- COIN-M perpetual contracts
- COIN-M delivery contracts

The current write path converts those definitions into legacy custom Main Sequence `Asset`
payloads and writes missing rows through
`mainsequence.client.Asset.batch_get_or_register_custom_assets(...)`.

That model stores Binance-specific contract structure inside
`asset.current_snapshot.venue_specific_properties`, including:

- `venue`
- `market_type`
- `futures_type`
- `asset_kind`
- `binance_symbol`
- `pair`
- `status` or `contract_status`
- `contract_type`
- `maturity_code`
- `base_asset`
- `quote_asset`
- `margin_asset`
- `delivery_date`
- `onboard_date`
- `contract_size`
- `underlying_type`
- `underlying_sub_type`
- `spot_reference_unique_identifier`
- pricing configuration

The installed `ms-markets` package now exposes a typed futures model. The relevant installed API
surface is:

- `msm.api.assets.Asset`
- `msm.api.assets.AssetType`
- `msm.api.indices.Index`
- `msm.api.derivatives.Future`

The installed model layer shows:

- `AssetTable` still owns only generic asset identity
- `IndexTable` stores reusable market index references
- `FutureDetailsTable` stores contract terms keyed 1:1 by `asset_uid`
- `FutureDetailsTable` points to `underlying_index_uid`, not to a spot pair asset row

The installed future API currently expects these generic terms:

- `unique_identifier`
- `kind`
- `underlying_index_uid`
- `quote_unit`
- `settlement_asset`
- `margin_asset`
- `settlement_model`
- `settlement_method`
- `contract_size`
- `contract_unit`
- `expires_at`
- `settles_at`
- optional `metadata`

Current Binance futures parsing already exposes the upstream fields needed to build most of that
model:

- `pair`
- `baseAsset`
- `quoteAsset`
- `marginAsset`
- `contractType`
- `deliveryDate`
- `onboardDate`
- `underlyingType`
- `underlyingSubType`
- COIN-M `contractSize`

The repository already moved Binance spot registration to `ms-markets` in ADR 0002 and already
uses a project-owned `BinanceAssetCharacteristics` sidecar for Binance-specific asset metadata.

Relevant source material inspected:

- Main Sequence documentation root:
  `https://mainsequence-sdk.github.io/mainsequence-sdk/`
- installed `ms-markets` future API:
  `.venv/lib/python3.11/site-packages/msm/api/derivatives.py`
- installed `ms-markets` index API:
  `.venv/lib/python3.11/site-packages/msm/api/indices.py`
- installed `ms-markets` future and index models:
  `.venv/lib/python3.11/site-packages/msm/models/derivatives.py`
  `.venv/lib/python3.11/site-packages/msm/models/indices.py`
- current Binance futures implementations:
  `src/assets/binance_usdm_futures.py`
  `src/assets/binance_usdm_delivery_futures.py`
  `src/assets/binance_coinm_futures.py`

This ADR is implemented in the local codebase for registration and category maintenance. Live
platform validation remains pending because the current environment does not have a usable
authenticated Main Sequence session.

## Decision

Migrate Binance futures registration to the `ms-markets` futures architecture using:

- `msm.api.assets.Asset` only for the settlement and margin currency references required by
  `FutureDetailsTable`
- `msm.api.indices.Index` for Binance underlying indexes
- `msm.api.derivatives.Future` for tradable futures contracts

This ADR covers:

- USD-M perpetual futures
- USD-M delivery futures
- COIN-M perpetual futures
- COIN-M delivery futures

Options remain out of scope.

Keep the current Binance-scoped `unique_identifier` contract for compatibility:

- USD-M perpetual: `<BASE>/<QUOTE>__BINANCE_FUTURES`
- USD-M delivery future: `<BASE>/<QUOTE>_<MATURITY>__BINANCE_FUTURES`
- COIN-M perpetual: `<BASE>/<QUOTE>__BINANCE_COIN_FUTURES`
- COIN-M delivery future: `<BASE>/<QUOTE>_<MATURITY>__BINANCE_COIN_FUTURES`

Introduce a stable Binance underlying index identity derived from the Binance API `pair` relation:

- underlying index: `<BASE>/<QUOTE>__BINANCE_INDEX`

That index identity should be built from `baseAsset` and `quoteAsset`, not from the current
`spot_reference_unique_identifier` compatibility field. The future's canonical underlying relation
must point to `IndexTable`, not to a spot asset.

Do not use `Future.metadata` or `Index.metadata_json` as a full Binance `exchangeInfo` mirror.
Store only the minimum generic fields that belong with the index or future model there. Keep
Binance-specific contract metadata in the project-owned sidecar path.

## Target Model

### Settlement And Margin Currency References

Futures registration should not model base, quote, margin, or settlement currencies as tradable
Binance futures exchange assets. The future contract itself is the tradable asset.

The installed `ms-markets` `Future` schema still requires `settlement_asset` and `margin_asset`
UUID foreign keys into `AssetTable`. Resolve those UUIDs from the project's existing currency
registration path. If a required settlement or margin currency is missing, create only the minimal
`AssetTable` currency reference row using the same stable currency identity as that shared currency
registration path. Do not create venue-scoped futures currency products such as
`USDT__BINANCE_FUTURES` only because a future references USDT.

```python
from msm.api.assets import Asset

usdt = Asset.upsert(
    unique_identifier="USDT__BINANCE",
    asset_type="currency",
)
btc = Asset.upsert(
    unique_identifier="BTC__BINANCE",
    asset_type="currency",
)
```

### Underlying Indexes

Each Binance futures `pair` should register or reuse one `IndexTable` row.

Example:

```python
from msm.api.indices import Index

index_row = Index.upsert(
    unique_identifier="BTC/USDT__BINANCE_INDEX",
    display_name="Binance BTC/USDT Index",
    provider="BINANCE",
    metadata_json={
        "pair": "BTCUSDT",
        "base_asset_symbol": "BTC",
        "quote_asset_symbol": "USDT",
    },
)
```

The index row is the canonical future underlying reference for all Binance contract families that
share that same underlying pair.

### Futures Contracts

Tradable futures contracts should register through `Future.upsert(...)`.
The installed `ms-markets` API owns the asset type for these rows:
`msm.api.derivatives.FUTURE_ASSET_TYPE == "future"`. Do not store family-specific asset types such
as `usdm_future`, `usdm_delivery_future`, `coinm_perpetual`, or `coinm_delivery_future` in
`AssetTable.asset_type`; those labels belong only in Binance-specific sidecar metadata.

Example perpetual mapping:

```python
from decimal import Decimal
from msm.api.derivatives import (
    Future,
    FutureKind,
    FutureSettlementMethod,
    FutureSettlementModel,
)

future_row = Future.upsert(
    unique_identifier="BTC/USDT__BINANCE_FUTURES",
    kind=FutureKind.PERPETUAL,
    underlying_index_uid=index_row.uid,
    quote_unit="USDT",
    settlement_asset=usdt.uid,
    margin_asset=usdt.uid,
    settlement_model=FutureSettlementModel.LINEAR,
    settlement_method=FutureSettlementMethod.CASH,
    contract_size=Decimal("1"),
    contract_unit="BTC",
    expires_at=None,
    settles_at=None,
    metadata=None,
)
```

## Family Mapping Rules

The implementation should map Binance families to `Future` generic terms as follows.

### USD-M Perpetual

- `kind=PERPETUAL`
- `underlying_index_uid=<BASE>/<QUOTE>__BINANCE_INDEX`
- `quote_unit=<QUOTE>`
- `settlement_asset=<MARGIN currency Asset.uid>`
- `margin_asset=<MARGIN currency Asset.uid>`
- `settlement_model=LINEAR`
- intended `settlement_method=CASH`
- `expires_at=None`
- `settles_at=None`

### USD-M Delivery

- `kind=EXPIRING`
- `underlying_index_uid=<BASE>/<QUOTE>__BINANCE_INDEX`
- `quote_unit=<QUOTE>`
- `settlement_asset=<MARGIN currency Asset.uid>`
- `margin_asset=<MARGIN currency Asset.uid>`
- `settlement_model=LINEAR`
- intended `settlement_method=CASH`
- `expires_at=delivery_date`
- `settles_at=delivery_date`

### COIN-M Perpetual

- `kind=PERPETUAL`
- `underlying_index_uid=<BASE>/<QUOTE>__BINANCE_INDEX`
- `quote_unit=<QUOTE>`
- `settlement_asset=<MARGIN currency Asset.uid>`
- `margin_asset=<MARGIN currency Asset.uid>`
- `settlement_model=INVERSE`
- intended `settlement_method=CASH`
- `expires_at=None`
- `settles_at=None`

### COIN-M Delivery

- `kind=EXPIRING`
- `underlying_index_uid=<BASE>/<QUOTE>__BINANCE_INDEX`
- `quote_unit=<QUOTE>`
- `settlement_asset=<MARGIN currency Asset.uid>`
- `margin_asset=<MARGIN currency Asset.uid>`
- `settlement_model=INVERSE`
- intended `settlement_method=CASH`
- `expires_at=delivery_date`
- `settles_at=delivery_date`

For all four families:

- do not use spot pair asset rows as `underlying_index_uid`
- preserve the current Binance contract `unique_identifier`
- keep `binance_symbol` and other Binance-only fields out of generic futures tables

## Contract Size And Unit

The migration must explicitly verify how Binance contract sizing maps into:

- `contract_size`
- `contract_unit`

Implemented mapping:

- USD-M contracts use `contract_size=Decimal("1")` and `contract_unit=<BASE>`. Binance USD-M order
  quantities are expressed in the base asset for these linear contracts, so one ms-markets contract
  unit represents one base-asset quantity unit.
- COIN-M contracts use Binance `exchangeInfo.contractSize` and `contract_unit=<QUOTE>`. COIN-M
  contract size is the quote-unit notional amount, for example USD notional for `BTCUSD` contracts.
  Registration fails instead of guessing if a COIN-M contract lacks `contractSize`.
- All migrated Binance futures currently use `settlement_method=CASH` because PnL settles through
  the margin asset reference instead of physical delivery of the underlying.

## Binance Metadata

The generic `Future` and `Index` models intentionally do not hold all Binance-specific fields.

For futures assets, continue using the project-owned `BinanceAssetCharacteristics` direction rather
than widening generic ms-markets tables. The sidecar should be extended to support futures asset
families and keep a 1:1 relationship with each registered future asset.

For migrated futures assets, the sidecar should remain narrow and persist only the Binance-specific
fields the connector and downstream readers actually need, such as:

- `asset_family`
- `asset_kind`
- `binance_symbol`
- `display_symbol`
- `pair`
- `status` or `contract_status`
- `base_asset_unique_identifier`
- `quote_asset_unique_identifier`
- `margin_asset_unique_identifier`
- `underlying_index_unique_identifier`
- `contract_type`
- `maturity_code`
- `onboard_date`
- `underlying_type`
- `underlying_sub_type`
- optional `spot_reference_unique_identifier` for compatibility
- `source_retrieved_at`
- `last_seen_at`

Do not create a second asset-style sidecar for indexes. For index rows, keep only minimal index
provenance in `Index.metadata_json`.

## Implementation Tasks

The local registration migration is complete except for authenticated platform validation.

- [x] Add a futures ms-markets runtime bootstrap helper.
  Scope: extend `src/assets/msm_runtime.py` or an equivalent module so futures registration can
  initialize the minimum required `Asset`, `Index`, and `Future` MetaTables, plus category models
  when the same command updates top-N futures categories.

- [x] Keep Binance futures source parsing separate from the storage model.
  Scope: preserve the current Binance symbol loaders, quote filters, top-N selection, and
  single-symbol lookup behavior. Parsing should not depend on whether storage is legacy custom
  assets or ms-markets rows.

- [x] Introduce stable Binance underlying index identifier helpers.
  Scope: add reusable builders for `<BASE>/<QUOTE>__BINANCE_INDEX`, display names, and minimal
  `Index.metadata_json` content derived from Binance `pair`, `baseAsset`, and `quoteAsset`.

- [x] Remove futures currency custom-asset writes.
  Scope: remove the migrated futures write dependency on
  `Binance*CurrencyAssetDefinition.to_mainsequence_payload()` and stop registering Binance
  futures-scoped currency products through
  `mainsequence.client.Asset.batch_get_or_register_custom_assets(...)`. Futures registration should
  resolve the settlement and margin currency UUIDs required by `Future.upsert(...)` from the shared
  currency registration path, creating only a missing minimal `msm.api.assets.Asset` currency
  reference row when required by the installed `Future` schema.

- [x] Register or verify underlying indexes through `msm.api.indices.Index.upsert(...)`.
  Scope: upsert one reusable `IndexTable` row per Binance futures `pair` before future contract
  writes, and reuse the same index row across perpetual and delivery contracts that share the same
  underlying pair.

- [x] Replace futures contract custom-asset writes with `msm.api.derivatives.Future.upsert(...)`.
  Scope: map USD-M and COIN-M perpetual and delivery contracts onto `Future.upsert(...)`, including
  `underlying_index_uid`, `settlement_asset`, `margin_asset`, `settlement_model`,
  `settlement_method`, `contract_size`, `contract_unit`, `expires_at`, and `settles_at`. The
  resulting `AssetTable` row must use the canonical ms-markets asset type `future`.

- [x] Verify and document contract-size, contract-unit, and settlement-method mappings before first write.
  Scope: use verified Binance API fields or explicitly documented rules. Do not hard-code guessed
  defaults for USD-M size or delivery semantics.

- [x] Replace futures asset lookup with ms-markets row lookup.
  Scope: replace legacy `mainsequence.client.Asset.query(...)` or `Asset.filter(...)` reads in the
  migrated futures registration path with `AssetTable`, `IndexTable`, and `FutureDetailsTable`
  reads. For large universes, use compiled MetaTable operations or repository helpers instead of
  per-row lookup loops.

- [x] Preserve futures conflict detection.
  Scope: keep current CLI safety behavior by detecting at least these conflicts: same
  `unique_identifier` with `asset_type` other than `future`, same future detail relation under a
  different `unique_identifier`, same future `unique_identifier` with different
  underlying/settlement terms, and same Binance underlying index identity mapped to incompatible
  pair metadata.

- [x] Extend `BinanceAssetCharacteristics` for futures asset families.
  Scope: keep Binance-specific futures metadata outside generic ms-markets tables by extending the
  existing sidecar direction for futures assets, while keeping the index provenance inside
  `Index.metadata_json`.

- [x] Migrate top-N USDM futures categories to ms-markets category memberships.
  Scope: update the current `BINANCE__TOP_<N>_MCAP_USDM_FUTURE__<QUOTE>` category path from legacy
  integer asset ids to ms-markets `AssetCategoryTable` and `AssetCategoryMembershipTable` UUID
  memberships.

- [x] Update CLI output contracts for migrated futures registration.
  Scope: make `register-asset` for futures families and
  `register-top-market-cap-assets --asset-class usdm-future` report settlement and margin currency
  reference UUIDs, underlying index UUIDs, future UUIDs, existing rows, created rows, and category
  membership changes clearly while preserving existing futures `unique_identifier` wording.

- [x] Update tests for the migrated futures path.
  Scope: cover stable Binance futures `unique_identifier` generation, index `unique_identifier`
  generation from Binance `pair`, canonical `asset_type="future"` rows for all migrated futures
  families, `asset_type="currency"` only for settlement and margin currency references, future
  field mapping for each family, conflict detection, category UUID membership replacement, and the
  `BinanceAssetCharacteristics` futures writer behavior.

- [x] Update user-facing documentation after implementation.
  Scope: update `docs/assets/registration.md`, `docs/assets/markets.md`, and `README.md` so they describe
  the ms-markets futures path, the new underlying index registration model, and the remaining
  legacy non-futures paths.

- [ ] Run authenticated futures migration validation.
  Scope: after implementation, run at least one migrated USD-M perpetual such as
  `BTC/USDT__BINANCE_FUTURES`, verify the expected `AssetTable`, `IndexTable`, `FutureDetailsTable`,
  and `BinanceAssetCharacteristics` rows, then run the top-N USD-M category validation. Before
  closing the ADR for all families, also validate at least one expiring contract or one COIN-M
  contract against the same model.
  Status note: attempted on 2026-05-28 with the authenticated helper below after refreshing the
  local token:

  ```bash
  set -a
  source .env
  set +a
  ./.venv/bin/python scripts/validate_binance_futures_migration.py --top-n 10 --quote-asset USDT
  ```

  The helper is implemented and verifies `AssetTable`, `IndexTable`, `FutureDetailsTable`,
  `BinanceAssetCharacteristics`, and top-N category membership rows after writes. The local run is
  still blocked before any futures write because ms-markets bootstrap reports:
  `This Pod does not have a default data source`. Set
  `BINANCE_MARKETS_DATA_SOURCE_UID=<dynamic-table-data-source-uid>` or run inside a Main Sequence
  session/pod with a default data source, then rerun the command before marking this item complete.

## Non-Goals

- Do not migrate options in this ADR.
- Do not change Binance futures `unique_identifier` rules.
- Do not use spot pair assets as the canonical future underlying relation.
- Do not place Binance-specific contract metadata into generic ms-markets asset or future tables.
- Do not migrate futures DataNodes in this ADR.
- Do not assume new top-N category workflows for futures families that do not currently have one.

## Consequences

Benefits:

- Binance futures registration moves onto the supported `ms-markets` derivative model instead of
  custom asset payloads.
- Futures contracts gain a canonical underlying relation through `IndexTable`.
- The repository stops overloading spot-pair compatibility fields as the canonical future
  underlying link.
- Futures CLI outputs and category sync paths can move to UUID-based ms-markets semantics, the same
  way spot already did.

Costs and risks:

- The migration depends on correctly mapping Binance contract semantics into generic `Future`
  fields, especially `contract_size`, `contract_unit`, and `settlement_method`.
- The repository must maintain one more persisted relation layer through `IndexTable`.
- `BinanceAssetCharacteristics` will need a controlled schema extension for futures families.
- Existing downstream readers that expect legacy snapshot metadata may need their own migration
  ADRs later.

## Validation Plan

Implementation should not be considered complete until:

1. Unit tests prove settlement/margin currency references, underlying indexes, and future contracts
   map to stable `unique_identifier` values, with future contract rows using `asset_type="future"`.
2. Unit tests prove the migrated path uses `Index.upsert(...)` plus `Future.upsert(...)` with the
   intended family-specific field mappings.
3. Unit tests prove futures conflict detection still blocks mismatched registrations.
4. Unit tests prove the futures sidecar writer persists the required Binance-specific metadata.
5. Unit tests or integration tests prove top-N USD-M futures categories use UUID-backed ms-markets
   memberships.
6. An authenticated single-pair USD-M perpetual validation succeeds and verifies the expected
   `IndexTable`, `FutureDetailsTable`, and futures sidecar rows.
7. At least one expiring or COIN-M contract also validates successfully before calling the broader
   futures migration complete.

The runnable validation entry point is:

```bash
set -a
source .env
set +a
./.venv/bin/python scripts/validate_binance_futures_migration.py --top-n 10 --quote-asset USDT
```

By default this validates USD-M `BTC/USDT`, COIN-M `BTCUSD_PERP`, and the
`BINANCE__TOP_10_MCAP_USDM_FUTURE__USDT` category. Use `--secondary-family usdm-delivery` to
validate an expiring USD-M contract instead of the default COIN-M contract.
