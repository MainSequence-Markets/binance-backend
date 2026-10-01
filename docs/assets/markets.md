# Markets

## Scope

The repository now has a split market-asset model:

- Binance spot uses ms-markets typed currency and `CurrencySpot` assets plus a Binance-specific
  sidecar table.
- Binance futures use ms-markets `Index` and `Future` rows plus the same Binance-specific sidecar
  table.
- Binance options use generic ms-markets `AssetTable` rows without a typed contract table or
  the Binance-specific sidecar.

For the full registration workflow, see [Asset Registration](registration.md).

## Spot Assets

Spot support lives in `src/assets/binance_spot.py`.

The migrated spot identity model separates:

- venue currencies such as `BTC__BINANCE`
- traded spot pairs such as `BTC/USDT__BINANCE`

The persisted storage model is:

1. `AssetTable` currency rows for venue currencies.
2. `AssetTable` spot-pair rows with `asset_type="currency_spot"`.
3. `CurrencySpotTable` rows for `base_currency_uid` and `quote_currency_uid`.
4. `BinanceAssetCharacteristics` rows for Binance-specific metadata such as `binance_symbol`.

Top-N spot universes are stored through UUID-backed ms-markets category memberships, not legacy
integer asset-id memberships.

## Futures Assets

Futures registration preserves the existing contract asset identifiers but no longer registers
futures-scoped currency products. Settlement and margin currency references use shared currency
asset identities such as `USDT__BINANCE` and `BTC__BINANCE`.

The persisted futures model is:

1. `AssetTable` currency reference rows for settlement and margin assets.
2. `IndexTable` rows for Binance underlying pairs such as `BTC/USDT__BINANCE_INDEX`.
3. `FutureDetailsTable` rows linked 1:1 to `AssetTable` rows with `asset_type="future"`.
4. `BinanceAssetCharacteristics` rows for Binance-only fields such as `binance_symbol`,
   `contract_type`, `maturity_code`, and `contract_size`.

USD-M top-N futures universes are stored through UUID-backed ms-markets category memberships, not
legacy integer asset-id memberships.

## Options Assets

Options support lives in `src/assets/binance_options.py`. Options-venue currencies and option
contracts are generic `AssetTable` rows with `asset_type="currency"` and
`asset_type="option"`; there is no typed option contract table.

Options identities remain separate from the spot and futures ms-markets migrations.

## Unique Identifier Rules

The migration does not change Binance identity rules:

- Spot currency: `<SYMBOL>__BINANCE`
- Spot pair: `<BASE>/<QUOTE>__BINANCE`
- Options currency: `<SYMBOL>__BINANCE_OPTIONS`
- Option contract: `<BASE>/<QUOTE>_<EXPIRY>_<STRIKE>_<SIDE>__BINANCE_OPTIONS`
- Futures settlement and margin currency reference: `<SYMBOL>__BINANCE`
- Binance futures underlying index: `<BASE>/<QUOTE>__BINANCE_INDEX`
- USD-M perpetual: `<BASE>/<QUOTE>__BINANCE_FUTURES`
- USD-M delivery future: `<BASE>/<QUOTE>_<MATURITY>__BINANCE_FUTURES`
- COIN-M perpetual: `<BASE>/<QUOTE>__BINANCE_COIN_FUTURES`
- COIN-M delivery future: `<BASE>/<QUOTE>_<MATURITY>__BINANCE_COIN_FUTURES`

## Current Constraint

Spot and futures asset registration are migrated, but futures DataNodes are intentionally not
migrated by ADR 0004. DataNode migration is tracked separately in ADR 0003.

Spot and futures `--attach-pricing-details` remain blocked until the legacy pricing-details bridge
is reworked for the ms-markets paths.
