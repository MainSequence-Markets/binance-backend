# Instruments

## Pricing Configuration

The connector defines a pricing configuration for every planned Binance asset.

Each configuration records:

- `asset_kind`: `currency`, `spot`, `option`, `usdm_future`, `usdm_delivery_future`, `coinm_perpetual`, or `coinm_delivery_future`
- `base_asset`
- `quote_asset`
- Binance venue and symbol metadata
- QuantLib currency metadata when a matching currency class exists

For currencies:

- `base_asset` points to the currency asset itself
- `quote_asset` is `null`

For spot pairs:

- `base_asset` points to the registered base-currency unique identifier
- `quote_asset` points to the registered quote-currency unique identifier

## QuantLib Mapping

The project uses QuantLib as an optional normalization layer, not as the source of identity.

Rules:

- If QuantLib exposes a matching currency class, the connector records that metadata.
- Known stablecoins such as `USDT` are proxied to `USD` only inside the QuantLib metadata.
- The MainSequence unique identifier always stays venue-true, for example `USDT__BINANCE`.

## Current Limitation

MainSequence currently ships fixed-income instrument helpers, but this project did not find a first-class SDK instrument model for FX or crypto spot assets.

Because of that:

- the connector prepares a custom pricing payload shape
- the registration function can attach that payload later through `current_pricing_detail`
- no registry execution was performed in this change

This should be revalidated once a native SDK instrument model exists for spot assets.

## Binance Options Pricing Configuration

The options connector defines a dedicated pricing configuration for:

- options-venue currency assets
- option contract assets

For option contracts, each configuration records:

- `base_asset`
- `quote_asset`
- `settle_asset`
- `underlying_symbol`
- `underlying_spot_reference_unique_identifier` when a matching spot pair exists
- `option_side`
- `strike_price`
- `expiry_date`
- contract unit and exchange risk limits such as margin and liquidation fee fields

The current implementation stores Binance options as custom `Asset` objects. The installed MainSequence SDK does not currently expose a documented options instrument model or option-specific exchange/security constants.

## Binance USDM Futures Pricing Configuration

The USDM futures connector defines a dedicated pricing configuration for:

- futures-venue currency assets
- perpetual contract assets

For perpetuals, each configuration records:

- `asset_kind`: `usdm_future`
- `base_asset`
- `quote_asset`
- `margin_asset`
- Binance contract metadata such as `binance_symbol` and `contract_type`
- an optional `spot_reference_unique_identifier` when the matching spot pair exists
- QuantLib metadata for base, quote, and margin currencies when available

The current implementation stores perpetuals as custom `Asset` objects even though the SDK exposes `AssetFutureUSDM`, because the native futures object still requires `AssetCurrencyPair` and this project is currently keeping the registry flow on plain custom assets.

## Dated Futures and COIN-M

The new futures flows extend the same pattern:

- USD-M dated futures record `maturity_code`, `delivery_date`, and `onboard_date`
- COIN-M contracts record the same fields plus `contract_size`
- COIN-M contracts use venue-specific currency assets such as `BTC__BINANCE_COIN_FUTURES`, which stay distinct from both spot and USD-M futures currencies

## MainSequence SDK Scope Check

As of the installed `mainsequence` package version `3.15.4`, the documented `mainsequence.instruments` layer is still centered on rates and fixed-income workflows. The exported instrument models currently cover bonds, swaps, and positions, not futures or perpetual crypto contracts.

The SDK does expose `AssetFutureUSDM` in `mainsequence.client.models_vam`, but that is an asset ORM model rather than a documented `mainsequence.instruments` pricing model, and it still requires `AssetCurrencyPair`.

The project did not find a comparable `AssetOption` or `mainsequence.instruments` option model in the installed package.
