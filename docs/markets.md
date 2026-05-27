# Markets

## Scope

The repository now has a split market-asset model:

- Binance spot uses ms-markets typed assets plus a Binance-specific sidecar table.
- Options, USD-M futures, USD-M delivery futures, and COIN-M futures still use legacy custom
  Main Sequence assets.

For the full registration workflow, see [Asset Registration](asset_registration.md).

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

## Remaining Asset Families

These asset families are still registered through legacy custom Main Sequence assets:

- options in `src/assets/binance_options.py`
- USD-M perpetual futures in `src/assets/binance_usdm_futures.py`
- USD-M delivery futures in `src/assets/binance_usdm_delivery_futures.py`
- COIN-M futures in `src/assets/binance_coinm_futures.py`

Their identities remain separate from the spot ms-markets migration:

- options-venue currencies and option contracts
- futures-venue currencies and perpetual or delivery contracts

## Unique Identifier Rules

The migration does not change Binance identity rules:

- Spot currency: `<SYMBOL>__BINANCE`
- Spot pair: `<BASE>/<QUOTE>__BINANCE`
- Options currency: `<SYMBOL>__BINANCE_OPTIONS`
- Option contract: `<BASE>/<QUOTE>_<EXPIRY>_<STRIKE>_<SIDE>__BINANCE_OPTIONS`
- USD-M futures currency: `<SYMBOL>__BINANCE_FUTURES`
- USD-M perpetual: `<BASE>/<QUOTE>__BINANCE_FUTURES`
- USD-M delivery future: `<BASE>/<QUOTE>_<MATURITY>__BINANCE_FUTURES`
- COIN-M futures currency: `<SYMBOL>__BINANCE_COIN_FUTURES`
- COIN-M perpetual: `<BASE>/<QUOTE>__BINANCE_COIN_FUTURES`
- COIN-M delivery future: `<BASE>/<QUOTE>_<MATURITY>__BINANCE_COIN_FUTURES`

## Current Constraint

Spot asset registration is migrated, but spot DataNodes are not yet migrated to read
`BinanceAssetCharacteristics`. That reader migration is tracked separately in ADR 0003.

Spot `--attach-pricing-details` also remains blocked until the legacy pricing-details bridge is
reworked for the ms-markets path.
