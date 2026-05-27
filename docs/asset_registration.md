# Asset Registration

## Main Sequence Model

The repository now uses two asset-registration models:

1. Binance spot registration is migrated to `ms-markets`.
2. Options, USD-M futures, USD-M delivery futures, and COIN-M futures still use legacy custom
   Main Sequence `Asset` registration.

Across both models, `unique_identifier` remains the stable identity contract.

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
5. Upsert missing currencies through `msm.api.assets.Asset.upsert(...)`.
6. Upsert missing pairs through `msm.api.assets.CurrencySpot.upsert(...)`.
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

- `BINANCE__TOP_<N>_MCAP_SPOT__<QUOTE>`

That path resolves the selected spot pairs, registers or reuses them through ms-markets, and then
replaces the category membership with the exact resolved spot-pair UUID set.

The top-N spot CLI reports:

- `asset_category_uid`
- `asset_category_asset_uids`
- resolved, existing, and created asset UUIDs

## BinanceAssetCharacteristics

The spot migration keeps Binance-specific metadata out of generic ms-markets asset tables.

The sidecar lives in `src/assets/binance_asset_characteristics.py` and keeps a 1:1 relationship
with the registered asset through `asset_uid` plus
`asset_unique_identifier`.

The current spot writer persists the narrow fields needed for registration and downstream reader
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
- `is_spot_trading_allowed`
- `is_margin_trading_allowed`
- `source_retrieved_at`
- `last_seen_at`

## Remaining Legacy Families

These asset families still register through custom Main Sequence `Asset` payloads and legacy
snapshot metadata:

- options
- USD-M perpetual futures
- USD-M delivery futures
- COIN-M futures

They are intentionally out of scope for ADR 0002.

## Pricing Details

Spot `--attach-pricing-details` is intentionally blocked on the migrated path for now.

The current pricing-details writer still depends on the legacy custom-asset metadata path and
integer Main Sequence asset ids. That compatibility bridge is a separate follow-up.

Non-spot asset families still use their existing pricing-details flow.

## Entry Points

Top-N spot registration:

```bash
./.venv/bin/binance-connectors register-top-market-cap-assets --asset-class spot --top-n 100
```

Single spot-pair registration:

```bash
./.venv/bin/binance-connectors register-asset --asset-class spot --symbol BTC/USDT
```

Legacy non-spot examples:

```bash
./.venv/bin/binance-connectors register-asset --asset-class option --symbol BTC-260327-100000-C
./.venv/bin/binance-connectors register-top-market-cap-assets --asset-class usdm-future --top-n 100
```
