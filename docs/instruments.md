# Instruments

## Asset Snapshot Metadata vs Pricing Details

This project persists connector metadata in two different places:

1. `snapshot.venue_specific_properties.pricing_configuration`
   This is stored as part of the registered `Asset`.
2. `asset.current_pricing_detail`
   This is stored separately when `add_instrument_pricing_details(...)` is called.

See [Asset Registration](asset_registration.md) for the exact asset fields that are stored in `snapshot.venue_specific_properties`.

This page focuses on the second layer: the connector-owned pricing-details payload.

## Why The Project Uses Connector-Owned Pricing Payloads

The repository currently stores pricing details in a connector-owned JSON shape because the installed MainSequence SDK does not yet expose a documented first-class instrument model for:

- crypto spot pairs
- Binance options
- Binance futures and perpetuals

The current implementation therefore treats the pricing-details payload as project-level metadata rather than as a stable SDK-native instrument contract.

That approach is consistent with the latest MainSequence asset and pricing-details docs:

- assets hold stable identity
- pricing details are attached separately when an asset needs priceability metadata

## Shared Pricing-Details Shape

Every connector pricing-details write stores:

- `pricing_details_date`
- `instrument.instrument_type`
- connector-owned instrument metadata for that asset family
- optional `main_sequence_asset_id`

The current `instrument_type` values are:

- `binance_spot_asset`
- `binance_option_asset`
- `binance_usdm_future_asset`
- `binance_usdm_delivery_future_asset`
- `binance_coinm_future_asset`

## Spot Pricing Details

Spot pricing-details payloads currently record:

- `asset_kind = currency | spot`
- base and quote asset references
- Binance symbol metadata

## Options Pricing Details

Options pricing-details payloads currently record:

- `asset_kind = currency | option`
- base, quote, and settlement asset references
- underlying symbol and optional spot reference
- strike, expiry, side, unit, and Binance risk-limit fields

The installed SDK does not currently expose a documented option-specific instrument layer for this workflow.

## USD-M Futures Pricing Details

USD-M perpetual and delivery-future pricing-details payloads currently record:

- `asset_kind = usdm_future | usdm_delivery_future`
- base, quote, and margin asset references
- Binance contract metadata such as symbol, contract type, delivery date, and onboard date
- optional spot reference metadata

## COIN-M Futures Pricing Details

COIN-M pricing-details payloads follow the same pattern with:

- venue-specific currency identities
- perpetual or delivery classification
- contract size
- contract status and maturity metadata when relevant

## Current Limitation

The project has not yet validated a long-term SDK-native migration path for these payloads. If MainSequence later ships first-class crypto or futures instrument helpers, this project should re-evaluate the custom payload layer.
