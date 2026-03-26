# Markets

## Binance SPOT Assets

The project now models two distinct MainSequence asset identities for Binance SPOT:

- Currency assets such as `BTC__BINANCE`
- Spot pair assets such as `BTC/USDT__BINANCE`

This separation keeps the identity layer explicit:

- `BTC__BINANCE` represents the venue-scoped currency on Binance
- `BTC/USDT__BINANCE` represents the traded SPOT pair

## Registration Strategy

The implementation lives in `src/assets/binance_spot.py`.

The registration plan:

1. Fetch Binance SPOT `exchangeInfo`.
2. Build a deduplicated currency universe from all SPOT base and quote assets.
3. Register currency assets with `Asset.batch_get_or_register_custom_assets(...)`.
4. Register spot pairs as custom `Asset` objects with `Asset.batch_get_or_register_custom_assets(...)`.
5. Optionally attach pricing configuration after the asset objects exist.

## MainSequence Object Mapping

- Currency assets are stored as custom `Asset` objects.
- Spot pairs are also stored as custom `Asset` objects.
- Both asset types carry Binance metadata in `snapshot.venue_specific_properties`.

## Unique Identifier Rules

- Currency: `<SYMBOL>__BINANCE`
- Spot pair: `<BASE>/<QUOTE>__BINANCE`

The venue suffix is intentional because Binance does not provide FIGIs for these assets and the project must keep venue identity explicit.

## Binance Options Assets

The project also models Binance options in a separate venue namespace:

- Options-venue currency assets such as `BTC__BINANCE_OPTIONS`
- Option contract assets such as `BTC/USDT_260327_100000_C__BINANCE_OPTIONS`

Registration strategy:

1. Fetch Binance options `exchangeInfo`.
2. Read `optionContracts` to map the underlying family and settlement asset.
3. Read `optionAssets` to identify options-venue wallet assets such as `USDT`.
4. Register options-venue currency assets as custom `Asset` objects.
5. Register option contracts as custom `Asset` objects with strike, expiry, and side metadata.
6. Attach an underlying spot reference when the corresponding spot pair exists on Binance SPOT.

## Options MainSequence Object Mapping

- Options-venue currencies are stored as custom `Asset` objects.
- Option contracts are also stored as custom `Asset` objects.
- The current implementation reuses `BINANCE_EV_SYMBOL` as the exchange code because the installed MainSequence constants do not expose a dedicated Binance options exchange constant.

## Binance USDM Futures Assets

The project also models Binance USDM perpetuals as a separate venue:

- Futures-venue currency assets such as `BTC__BINANCE_FUTURES`
- Perpetual contract assets such as `BTC/USDT__BINANCE_FUTURES`

This keeps the futures identity separate from spot:

- `BTC__BINANCE_FUTURES` is not the same asset as `BTC__BINANCE`
- `BTC/USDT__BINANCE_FUTURES` is not the same asset as `BTC/USDT__BINANCE`

## Futures Registration Strategy

The implementation lives in `src/assets/binance_usdm_futures.py`.

The registration plan:

1. Fetch Binance USDM futures `exchangeInfo`.
2. Fetch Binance SPOT `exchangeInfo` to identify a spot reference when the corresponding spot pair exists.
3. Build a futures currency universe from `exchangeInfo["assets"]` plus all perpetual `baseAsset`, `quoteAsset`, and `marginAsset` values.
4. Register futures currencies as custom `Asset` objects.
5. Register USDM perpetuals as custom `Asset` objects with MainSequence futures security constants.
6. Optionally attach pricing configuration after the asset objects exist.

## Futures MainSequence Object Mapping

- Futures-venue currencies are stored as custom `Asset` objects.
- USDM perpetuals are also stored as custom `Asset` objects.
- Perpetual payloads use MainSequence `MARKETS_CONSTANTS` values for:
  - `security_type`
  - `security_type_2`
  - `security_market_sector`
  - `exchange_code`

## Futures Unique Identifier Rules

- Futures currency: `<SYMBOL>__BINANCE_FUTURES`
- USDM perpetual: `<BASE>/<QUOTE>__BINANCE_FUTURES`

The perpetual asset stores `base_asset`, `quote_asset`, and `margin_asset` references in its pricing configuration and venue metadata.

## Binance USD-M Delivery Futures

The project also models dated Binance USD-M futures separately from perpetuals.

- Dated future example: `BTC/USDT_260626__BINANCE_FUTURES`

Registration strategy:

1. Fetch Binance USD-M `exchangeInfo`.
2. Filter active `CURRENT_QUARTER` and `NEXT_QUARTER` contracts.
3. Reuse the Binance futures currency assets such as `BTC__BINANCE_FUTURES` and `USDT__BINANCE_FUTURES`.
4. Register dated contracts as custom `Asset` objects with expiry-aware unique identifiers.

## Binance COIN-M Futures

The project models COIN-M futures in a separate venue namespace:

- Futures-venue currency assets such as `BTC__BINANCE_COIN_FUTURES`
- COIN-M perpetuals such as `BTC/USD__BINANCE_COIN_FUTURES`
- COIN-M dated futures such as `BTC/USD_260626__BINANCE_COIN_FUTURES`

Registration strategy:

1. Fetch Binance COIN-M `exchangeInfo`.
2. Filter active `PERPETUAL`, `CURRENT_QUARTER`, and `NEXT_QUARTER` contracts.
3. Exclude `PERPETUAL DELIVERING` contracts that are already in settlement.
4. Build currency assets from the base, quote, and margin assets referenced by tradable contracts.
5. Register perpetual and dated contracts as custom `Asset` objects.

## MainSequence Capability Note

The SDK currently exposes one Binance futures exchange constant, `BINANCE_FUTURES_EV_SYMBOL`, and the current implementation reuses that exchange code for both USD-M and COIN-M payloads while keeping venue names and unique-identifier suffixes distinct.
