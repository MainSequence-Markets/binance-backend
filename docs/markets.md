# Markets

## Scope

The repository currently models Binance assets as explicit custom MainSequence `Asset` objects grouped by venue and market type.

## Spot Assets

Spot support lives in `src/assets/binance_spot.py`.

The current spot identity model separates:

- venue currencies such as `BTC__BINANCE`
- traded spot pairs such as `BTC/USDT__BINANCE`

Registration flow:

1. Fetch Binance spot `exchangeInfo`.
2. Build the deduplicated currency universe from base and quote assets.
3. Register venue currencies.
4. Register spot pairs.
5. Attach connector-owned pricing metadata if needed.

## Options Assets

Options support lives in `src/assets/binance_options.py`.

The current options identity model separates:

- options-venue currencies such as `USDT__BINANCE_OPTIONS`
- option contracts such as `BTC/USDT_260327_100000_C__BINANCE_OPTIONS`

Registration flow:

1. Fetch Binance options `exchangeInfo`.
2. Read options wallet assets and underlying contract metadata.
3. Register options-venue currencies.
4. Register option contracts with strike, expiry, and side metadata.
5. Attach an underlying spot reference when a matching spot pair exists.

## USD-M Futures Assets

USD-M futures support lives in:

- `src/assets/binance_usdm_futures.py`
- `src/assets/binance_usdm_delivery_futures.py`

The model keeps futures assets separate from spot identities:

- futures currencies such as `BTC__BINANCE_FUTURES`
- perpetuals such as `BTC/USDT__BINANCE_FUTURES`
- delivery futures such as `BTC/USDT_260626__BINANCE_FUTURES`

Registration flow:

1. Fetch Binance USD-M futures `exchangeInfo`.
2. Reuse spot `exchangeInfo` to identify optional spot references.
3. Register venue-scoped futures currencies.
4. Register perpetual or delivery contracts.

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
