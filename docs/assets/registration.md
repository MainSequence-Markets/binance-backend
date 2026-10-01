# Asset Registration

## Main Sequence Model

The repository uses one project-owned ms-markets asset registration module:
`src.assets.msm_asset_registry`.

All spot, futures, options, and account-snapshot flows that need generic
`AssetTable` rows or typed ms-markets asset rows go through that module. It owns:

1. `AssetType` registration.
2. `AssetTable` lookup by `unique_identifier`.
3. Conflict detection for existing rows with the wrong `asset_type`.
4. Missing generic `AssetTable` creation.
5. Typed asset creation through `CurrencySpot.upsert(...)` and `Future.upsert(...)`.
6. Current snapshot publication.

Market-specific flows still build the plan and conflict analysis, but they do not directly create
ms-markets assets. They pass definitions into `msm_asset_registry.py`, which calls the correct
typed ms-markets APIs for the asset class.

## Spot Registration

Spot support lives in `src/assets/binance_spot.py`.

The migrated spot path separates three persisted layers:

1. Currency assets in ms-markets `AssetTable` with `asset_type="currency"`.
2. Spot pair assets in ms-markets `AssetTable` plus `CurrencySpotTable` for base/quote relations.
3. Binance-specific metadata in the project-owned `BinanceAssetCharacteristics` sidecar table.

The shared spot workflow is:

1. Read Binance spot `exchangeInfo`.
2. Build stable Binance `unique_identifier` values such as `BTC__BINANCE` and
   `BTC/USDT__BINANCE`.
3. Query ms-markets rows by `unique_identifier`.
4. Detect conflicts before writes:
   `wrong asset_type`, `duplicate base/quote relation`, or `mismatched relation for the same pair`.
5. Register missing currency `AssetTable` rows through `ensure_msm_assets(...)`.
6. Register missing pairs through the project registry helper, which calls
   `msm.api.assets.CurrencySpot.upsert(...)`.
7. Upsert one `BinanceAssetCharacteristics` row per resolved asset.

If the project does not expose a default dynamic table data source, set
`BINANCE_MARKETS_DATA_SOURCE_UID` to the target dynamic table data source UID before running the
spot workflow.

The single-asset spot CLI now reports UUID-based results:

- resolved currency UIDs
- resolved spot-pair UIDs
- existing rows
- created rows

## Spot Top-N Categories

The top-N spot workflow now maintains UUID-backed ms-markets category memberships for:

- `BINANCE__TOP_<N>_MCAP`

That path resolves the selected spot pairs for the requested quote, registers or reuses them through
ms-markets, and then replaces the category membership with the exact resolved base-currency UUID set
(`BTC__BINANCE`, `ETH__BINANCE`, ...). The category is the market-cap universe, not a price-route
or futures/spot universe.

The top-N spot CLI reports:

- `asset_category_uid`
- `asset_category_asset_uids`
- resolved, existing, and created asset UUIDs

## Futures Registration

Futures support lives in:

- `src/assets/binance_usdm_futures.py`
- `src/assets/binance_usdm_delivery_futures.py`
- `src/assets/binance_coinm_futures.py`
- `src/assets/binance_futures_msm.py`

The migrated futures path separates four persisted layers:

1. Shared settlement and margin currency reference assets in `AssetTable` with
   `asset_type="currency"`, using the same stable identifiers as spot currencies such as
   `USDT__BINANCE`.
2. Binance underlying index rows in `IndexTable`, for example `BTC/USDT__BINANCE_INDEX`.
3. Tradable futures assets through the project registry helper, which calls
   `msm.api.derivatives.Future.upsert(...)` to create `AssetTable` rows with canonical
   `asset_type="future"` plus `FutureDetailsTable` contract terms.
4. Binance-specific metadata in `BinanceAssetCharacteristics`.

The futures workflow no longer registers venue-scoped futures currency products such as
`USDT__BINANCE_FUTURES`. Those old plan objects remain only as parser compatibility structures.

The futures CLI reports UUID-based results:

- resolved settlement and margin currency-reference UIDs
- resolved underlying index UIDs
- resolved future asset UIDs
- existing rows
- created rows

USD-M top-N futures selection uses the same market-cap category identity and membership contract:

- `BINANCE__TOP_<N>_MCAP`

The futures quote is a selection input for resolving available contracts; it is not encoded in the
category identity.

## BinanceAssetCharacteristics

The spot migration keeps Binance-specific metadata out of generic ms-markets asset tables.

The sidecar lives in `src/assets/binance_asset_characteristics.py` and keeps a 1:1 relationship
with the registered asset through `asset_uid` plus
`asset_unique_identifier`.

The current writer persists the narrow fields needed for registration and downstream reader
migration:

- `asset_family`
- `venue`
- `market_type`
- `asset_kind`
- `binance_symbol`
- `display_symbol`
- `status`
- `base_asset_unique_identifier`
- `quote_asset_unique_identifier`
- `margin_asset_unique_identifier`
- `underlying_index_unique_identifier`
- `futures_type`
- `pair`
- `contract_type`
- `maturity_code`
- `delivery_date`
- `onboard_date`
- `underlying_type`
- `underlying_sub_type`
- `contract_size`
- `spot_reference_unique_identifier`
- `is_spot_trading_allowed`
- `is_margin_trading_allowed`
- `source_retrieved_at`
- `last_seen_at`

## Options Registration

Options support lives in `src/assets/binance_options.py`.
`register_binance_options_assets(...)` registers the options-venue currencies
(`<SYMBOL>__BINANCE_OPTIONS`) and the option contracts as generic ms-markets `AssetTable` rows
with `asset_type="currency"` and `asset_type="option"` through `ensure_msm_assets(...)`, and
publishes their current snapshots. Options have no typed contract table and no
`BinanceAssetCharacteristics` rows. The legacy custom-asset payload builders
(`to_mainsequence_payload()`) and the single-contract preview scripts that used them were
removed with the `mainsequence` 9 upgrade ([ADR 0015](../adr/0015-mainsequence-9-and-metatables-client.md)).

Options are intentionally out of scope for ADR 0002 and ADR 0004.

## Pricing Details

Spot `--attach-pricing-details` is intentionally blocked on the migrated path for now.

The current pricing-details writer still depends on the legacy custom-asset metadata path and
integer Main Sequence asset ids. That compatibility bridge is a separate follow-up.

Options and futures pricing-details attachment is blocked as well: `--attach-pricing-details`
raises `NotImplementedError` on their ms-markets registration paths until the legacy
pricing-details bridge is redesigned for ms-markets rows.

## Entry Points

Top-N spot registration:

```bash
./.venv/bin/binance-connectors register-top-market-cap-assets --asset-class spot --top-n 100
```

Top-N market-cap registration excludes connector-classified stablecoin base symbols by default. Pass `--include-stablecoins` only when stablecoin bases should be part of the ranked category.

Separately, the canonical `Stablecoins` Universe is the user-maintained registry for selectable Futures and portfolio quote Assets. API startup and every ordinary Universe registration ensure that registry exists and that its initial symbols are registered as canonical currency Assets. `GET /v1/assets/currencies` returns only its current membership.

Single spot-pair registration:

```bash
./.venv/bin/binance-connectors register-asset --asset-class spot --symbol BTC/USDT
```

Futures and options examples:

```bash
./.venv/bin/binance-connectors register-asset --asset-class usdm-future --symbol BTC/USDT
./.venv/bin/binance-connectors register-asset --asset-class coinm-future --symbol BTCUSD_PERP
./.venv/bin/binance-connectors register-asset --asset-class option --symbol BTC-260327-100000-C
./.venv/bin/binance-connectors register-top-market-cap-assets --asset-class usdm-future --top-n 100
```
