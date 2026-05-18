# Markets

## Scope

The repository currently models Binance assets as explicit custom MainSequence `Asset` objects grouped by venue and market type.

For the exact registration sequence and the fields persisted on each asset family, see [Asset Registration](asset_registration.md).

## Spot Assets

Spot support lives in `src/assets/binance_spot.py`.

The current spot identity model separates:

- venue currencies such as `BTC__BINANCE`
- traded spot pairs such as `BTC/USDT__BINANCE`

Registration flow:

1. Load the persisted top-N market-cap state artifact, or refresh it explicitly when requested.
2. Fetch Binance spot `exchangeInfo` and keep only quote-constrained spot pairs whose base asset is in that top-N market-cap set.
3. Build the deduplicated currency universe from those selected spot pairs.
4. Query MainSequence for already-registered spot currencies and pairs by `unique_identifier`.
5. Compare any existing spot asset against the full planned payload fields.
6. Register only the missing venue currencies.
7. Register only the missing spot pairs.
8. Refresh `BINANCE__TOP_<N>_MCAP_SPOT__<QUOTE>` with the resolved spot-pair asset ids.
9. Attach connector-owned pricing details if needed.

## Options Assets

Options support lives in `src/assets/binance_options.py`.

The current options identity model separates:

- options-venue currencies such as `USDT__BINANCE_OPTIONS`
- option contracts such as `BTC/USDT_260327_100000_C__BINANCE_OPTIONS`

Registration flow:

1. Fetch Binance options `exchangeInfo`.
2. Read options wallet assets and underlying contract metadata.
3. Build options-venue currencies and option contracts with strike, expiry, side, and settlement metadata.
4. Register options-venue currencies and option contracts.
5. Attach an underlying spot reference when a matching spot pair exists.
6. Attach connector-owned pricing details if needed.

## USD-M Futures Assets

USD-M futures support lives in:

- `src/assets/binance_usdm_futures.py`
- `src/assets/binance_usdm_delivery_futures.py`

The model keeps futures assets separate from spot identities:

- futures currencies such as `BTC__BINANCE_FUTURES`
- perpetuals such as `BTC/USDT__BINANCE_FUTURES`
- delivery futures such as `BTC/USDT_260626__BINANCE_FUTURES`

Registration flow:

1. Load the persisted top-N market-cap state artifact, or refresh it explicitly when requested.
2. Fetch Binance spot `exchangeInfo` and determine the top-N spot pairs for the chosen quote asset.
3. Fetch Binance USD-M futures `exchangeInfo` and keep only trading perpetuals whose base/quote pair matches that top-N spot set.
4. Build the venue-scoped futures currency universe from those selected perpetuals and preserve optional spot references.
5. Query MainSequence for already-registered futures currencies and perpetuals by `unique_identifier`.
6. Compare any existing futures asset against the full planned payload fields.
7. Register only the missing futures currencies.
8. Register only the missing perpetual contracts.
9. Refresh `BINANCE__TOP_<N>_MCAP_USDM_FUTURE__<QUOTE>` with the resolved perpetual asset ids.
10. Attach connector-owned pricing details if needed.

## Top-N Categories

The shared top-N workflows maintain a current-state `AssetCategory` per asset family:

- `BINANCE__TOP_<N>_MCAP_SPOT__<QUOTE>`
- `BINANCE__TOP_<N>_MCAP_USDM_FUTURE__<QUOTE>`

These categories store the currently selected registered tradable assets for the chosen top-N scope and quote asset. They do not store venue currencies, and they are refreshed in place rather than versioned by extraction date.

## COIN-M Futures Assets

COIN-M futures support lives in `src/assets/binance_coinm_futures.py`.

The model keeps COIN-M assets in a distinct venue namespace:

- `BTC__BINANCE_COIN_FUTURES`
- `BTC/USD__BINANCE_COIN_FUTURES`
- `BTC/USD_260626__BINANCE_COIN_FUTURES`

Registration flow:

1. Fetch Binance COIN-M `exchangeInfo`.
2. Filter tradable perpetual and delivery contracts.
3. Build the venue currency universe from base, quote, and margin assets.
4. Register currencies and contracts as custom assets.
5. Attach connector-owned pricing details if needed.

## Unique Identifier Rules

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

The project has validated focused dry runs and some targeted live checks, but it has not completed a full production rollout for the entire Binance universe across all asset classes.
