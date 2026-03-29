# Instruments

## Pricing Configuration Model

The connector defines a pricing configuration payload for every planned Binance asset it builds.

Depending on the asset class, that payload records:

- `asset_kind`
- `unique_identifier`
- `base_asset`
- `quote_asset`
- `margin_asset` or `settle_asset` when relevant
- Binance venue and symbol metadata
- optional QuantLib-compatible currency metadata

## Why The Project Uses Connector-Owned Payloads

The repository currently stores pricing details in a connector-owned JSON shape because the installed MainSequence SDK does not yet expose a documented first-class instrument model for:

- crypto spot pairs
- Binance options
- Binance futures and perpetuals

The current implementation therefore treats the payload as project-level metadata rather than as a stable SDK-native instrument contract.

## QuantLib Mapping

QuantLib is used as an optional normalization layer for currency metadata only.

Rules:

- Asset identity remains Binance- and venue-specific.
- If QuantLib exposes a matching currency class, the connector records that metadata.
- Some stablecoins are proxied to `USD` only inside the QuantLib metadata layer.
- That proxying does not change the MainSequence asset identifier.

Examples:

- `USDT__BINANCE` remains `USDT__BINANCE`
- its QuantLib metadata may resolve through `USDCurrency`

## Spot Pricing Configuration

Spot pricing payloads currently record:

- `asset_kind = currency | spot`
- base and quote asset references
- Binance symbol metadata
- QuantLib base and quote currency metadata when available

## Options Pricing Configuration

Options pricing payloads currently record:

- `asset_kind = currency | option`
- base, quote, and settlement asset references
- underlying symbol and optional spot reference
- strike, expiry, side, unit, and Binance risk-limit fields

The installed SDK does not currently expose a documented option-specific instrument layer for this workflow.

## USD-M Futures Pricing Configuration

USD-M perpetual and delivery-future payloads currently record:

- `asset_kind = usdm_future | usdm_delivery_future`
- base, quote, and margin asset references
- Binance contract metadata such as symbol, contract type, delivery date, and onboard date
- optional spot reference metadata
- QuantLib base, quote, and margin currency metadata when available

## COIN-M Futures Pricing Configuration

COIN-M payloads follow the same pattern with:

- venue-specific currency identities
- perpetual or delivery classification
- contract size
- contract status and maturity metadata when relevant

## Current Limitation

The project has not yet validated a long-term SDK-native migration path for these payloads. If MainSequence later ships first-class crypto or futures instrument helpers, this project should re-evaluate the custom payload layer.
