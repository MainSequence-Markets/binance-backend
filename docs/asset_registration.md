# Asset Registration

## MainSequence Model

The latest MainSequence assets documentation treats `unique_identifier` as the stable platform identity and uses `AssetCategory` to group existing assets into reusable universes.

This repository now uses both patterns together:

1. Query existing assets by `unique_identifier`.
2. Register only the missing assets.
3. Refresh the top-N asset category that points at the resolved tradable assets.
4. Attach pricing details separately if the asset needs to be priceable.

This repository follows that pattern for Binance assets.

## What This Repository Persists

For each Binance market family, the connector can persist three related but distinct things:

1. The `Asset` itself.
   This includes the top-level asset fields plus `snapshot.venue_specific_properties`.
2. Optional pricing details.
   These are attached later with `asset.add_instrument_pricing_details(...)`.
3. A mutable `AssetCategory` for the selected top-N tradable universe.
   This stores the current set of registered spot pairs or USD-M perpetuals for the selected top-N scope.

Those layers should not be conflated:

- the `Asset` stores identity and connector-owned venue metadata
- pricing details store the connector-owned instrument payload and an as-of timestamp
- the `AssetCategory` stores the current reusable universe for downstream workflows such as DataNodes

## Shared Registration Entry Points

The canonical top-N entrypoint is:

```bash
./.venv/bin/binance-connectors register-top-market-cap-assets --asset-class spot --top-n 100
./.venv/bin/binance-connectors register-top-market-cap-assets --asset-class usdm-future --top-n 100
./.venv/bin/binance-connectors create-asset-category market-cap --asset-class usdm-future --top-n 10 --quote-asset USDT
```

By default, that CLI command reads top-N market-cap state from the `BinanceConnectors` artifact bucket. It only refreshes Binance website data when `--force-refresh-top-n-market-cap-state` is set.

The canonical single-asset entrypoint is:

```bash
./.venv/bin/binance-connectors register-asset --asset-class spot --symbol BTC/USDT
./.venv/bin/binance-connectors register-asset --asset-class option --symbol BTC-260327-100000-C
./.venv/bin/binance-connectors register-asset --asset-class usdm-future --symbol BTC/USDT
./.venv/bin/binance-connectors register-asset --asset-class usdm-delivery-future --symbol BTCUSDT_260626
./.venv/bin/binance-connectors register-asset --asset-class coinm-future --symbol BTCUSD_PERP
```

That command uses the live Binance exchange endpoint for the requested asset family, so it only builds a plan for assets that the exchange currently reports.

Other asset families are currently registered through the library helpers under `src/assets/`:

- `src/assets/binance_options.py`
- `src/assets/binance_usdm_delivery_futures.py`
- `src/assets/binance_coinm_futures.py`

## Shared Registration Workflow

Across the asset families, the connector uses the same core workflow:

1. Fetch Binance metadata from `exchangeInfo` or from the persisted top-N market-cap artifact.
2. Build an in-memory registration plan with the candidate currencies and contracts.
3. Query MainSequence for existing assets by `unique_identifier`.
4. Compare any existing asset against the full planned payload fields that this connector sets.
5. Register only the missing assets through `Asset.batch_get_or_register_custom_assets(...)`.
6. Refresh the matching top-N `AssetCategory` with the resolved tradable assets when the workflow is top-N scoped.
7. Optionally attach connector-owned pricing details.

For spot and USD-M perpetuals, the current shared CLI flow adds two extra constraints:

- it only works on the selected top-N market-cap universe
- in `usdm-future` mode it only keeps trading perpetuals whose spot pair is also present in that selected top-N spot universe

## Top-N Asset Categories

The shared top-N workflows maintain these MainSequence `AssetCategory` identifiers:

- `BINANCE__TOP_<N>_MCAP_SPOT__<QUOTE>`
- `BINANCE__TOP_<N>_MCAP_USDM_FUTURE__<QUOTE>`

These categories are intentionally current-state objects, not a dated history.

On each top-N spot or USD-M perpetual workflow, the code:

1. Computes the current selected universe from the market-cap state and Binance metadata.
2. Resolves or creates the corresponding Binance assets.
3. Replaces the category membership with the current resolved tradable asset ids.

Important constraints:

- the categories contain tradable spot-pair or perpetual assets, not venue currencies
- the categories are meant for downstream universe resolution
- the market-cap artifact remains the persisted snapshot of the extracted ranking state
- the category is the persisted pointer to the current registered top-N universe
- the category name is keyed by `top_n`, asset family, and quote asset

The category-only futures command has an extra constraint:

- `create-asset-category market-cap --asset-class usdm-future` never creates assets
- every selected Binance USD-M perpetual must already exist as a MainSequence asset
- if one expected futures asset is missing, the command fails before updating the category

The persisted category fields are the standard MainSequence fields:

- `unique_identifier`
- `display_name`
- `description`
- `assets`

## Common Asset Fields

Every registered Binance asset persists these top-level MainSequence fields:

- `unique_identifier`
- `is_tradable`
- `security_type`
- `security_type_2`
- `security_market_sector`
- `snapshot.name`
- `snapshot.ticker`
- `snapshot.exchange_code`
- `snapshot.asset_ticker_group_id`
- `snapshot.venue_specific_properties`

Within `snapshot.venue_specific_properties`, every Binance asset stores at least:

- `venue`
- `market_type`
- `asset_kind`
- `pricing_configuration`

The exact value of `asset_kind` and the rest of the venue metadata depend on the asset family.

## Metadata Consumed By DataNodes

The current Binance bar DataNodes now resolve their updater universe from one of the top-N `AssetCategory` objects above and then inspect the asset snapshot metadata already persisted by the registration helpers.

The DataNode layer currently expects:

- `snapshot.venue_specific_properties.venue`
- `snapshot.venue_specific_properties.market_type`
- `snapshot.venue_specific_properties.asset_kind`
- `snapshot.venue_specific_properties.binance_symbol`

For USD-M perpetual bars it also requires:

- `snapshot.venue_specific_properties.contract_type = PERPETUAL`

That means the asset registration payload is not just a registry detail. It is also the contract that the DataNode layer uses to determine which assets it can ingest and how to locate the corresponding Binance raw files.

## Spot Assets

Spot support lives in `src/assets/binance_spot.py`.

### Spot Currency Assets

Spot currencies such as `BTC__BINANCE` persist:

- `venue = BINANCE`
- `market_type = spot`
- `asset_kind = currency`
- `pricing_configuration`

### Spot Pair Assets

Spot pairs such as `BTC/USDT__BINANCE` persist:

- `venue = BINANCE`
- `market_type = spot`
- `asset_kind = spot`
- `binance_symbol`
- `status`
- `base_asset`
- `quote_asset`
- `base_asset_precision`
- `quote_asset_precision`
- `is_margin_trading_allowed`
- `pricing_configuration`

### Spot `pricing_configuration`

The embedded spot `pricing_configuration` stores:

- `asset_kind`
- `venue`
- `market_type`
- `unique_identifier`
- `base_asset`
- optional `quote_asset`
- `base_asset_symbol`
- optional `quote_asset_symbol`
- optional `binance_symbol`

## Options Assets

Options support lives in `src/assets/binance_options.py`.

### Options Currency Assets

Options currencies such as `USDT__BINANCE_OPTIONS` persist:

- `venue = BINANCE_OPTIONS`
- `market_type = option`
- `asset_kind = currency`
- `is_option_asset`
- `pricing_configuration`

### Option Contract Assets

Option contracts such as `BTC/USDT_260327_100000_C__BINANCE_OPTIONS` persist:

- `venue = BINANCE_OPTIONS`
- `market_type = option`
- `asset_kind = option`
- `binance_symbol`
- `status`
- `option_side`
- `strike_price`
- `expiry_date`
- `underlying_symbol`
- optional `underlying_spot_reference_unique_identifier`
- `base_asset`
- `quote_asset`
- `settle_asset`
- `naked_sell_allowed`
- `contract_unit`
- `price_scale`
- `quantity_scale`
- `min_qty`
- `max_qty`
- `initial_margin`
- `maintenance_margin`
- `min_initial_margin`
- `min_maintenance_margin`
- `liquidation_fee_rate`
- `pricing_configuration`

### Options `pricing_configuration`

The embedded options `pricing_configuration` extends the spot-style fields with:

- `settle_asset`
- `settle_asset_symbol`
- `underlying_spot_reference_unique_identifier`
- `underlying_symbol`
- `option_side`
- `strike_price`
- `expiry_date`
- `contract_unit`
- `naked_sell_allowed`
- `price_scale`
- `quantity_scale`
- `min_qty`
- `max_qty`
- margin requirement fields
- `liquidation_fee_rate`

## USD-M Perpetual Assets

USD-M perpetual support lives in `src/assets/binance_usdm_futures.py`.

### USD-M Futures Currency Assets

Futures currencies such as `BTC__BINANCE_FUTURES` persist:

- `venue = BINANCE_FUTURES`
- `market_type = futures`
- `asset_kind = currency`
- `is_margin_asset`
- optional `margin_available`
- optional `auto_asset_exchange`
- `pricing_configuration`

### USD-M Perpetual Assets

Perpetuals such as `BTC/USDT__BINANCE_FUTURES` persist:

- `venue = BINANCE_FUTURES`
- `market_type = futures`
- `futures_type = usdm`
- `asset_kind = usdm_future`
- `binance_symbol`
- `pair`
- `status`
- `contract_type`
- `base_asset`
- `quote_asset`
- `margin_asset`
- optional `underlying_type`
- optional `underlying_sub_type`
- optional `delivery_date`
- optional `onboard_date`
- optional `spot_reference_unique_identifier`
- `pricing_configuration`

### USD-M Perpetual `pricing_configuration`

The embedded USD-M perpetual `pricing_configuration` stores:

- the futures venue and market-type fields
- `futures_type`
- `unique_identifier`
- `base_asset`, `quote_asset`, `margin_asset`
- `base_asset_symbol`, `quote_asset_symbol`, `margin_asset_symbol`
- `binance_symbol`
- `contract_type`
- optional `spot_reference_unique_identifier`

## USD-M Delivery Futures

USD-M delivery support lives in `src/assets/binance_usdm_delivery_futures.py`.

Delivery futures such as `BTC/USDT_260626__BINANCE_FUTURES` persist the same core futures references as the perpetual flow, plus:

- `asset_kind = usdm_delivery_future`
- `maturity_code`
- `delivery_date`
- `onboard_date`

The embedded delivery `pricing_configuration` carries those same maturity and date fields as part of the connector-owned instrument metadata.

## COIN-M Futures

COIN-M support lives in `src/assets/binance_coinm_futures.py`.

### COIN-M Currency Assets

COIN-M venue currencies such as `BTC__BINANCE_COIN_FUTURES` persist:

- `venue = BINANCE_COIN_FUTURES`
- `market_type = coinm_futures`
- `asset_kind = currency`
- `pricing_configuration`

### COIN-M Contract Assets

COIN-M perpetuals and delivery futures persist:

- `venue = BINANCE_COIN_FUTURES`
- `market_type = coinm_futures`
- `futures_type = coinm`
- `asset_kind = coinm_perpetual | coinm_delivery_future`
- `binance_symbol`
- `pair`
- `contract_type`
- `contract_status`
- `maturity_code`
- `base_asset`
- `quote_asset`
- `margin_asset`
- `delivery_date`
- `onboard_date`
- optional `contract_size`
- optional `underlying_type`
- optional `underlying_sub_type`
- `pricing_configuration`

### COIN-M `pricing_configuration`

The embedded COIN-M `pricing_configuration` stores the common futures fields plus:

- `contract_status`
- `maturity_code`
- `delivery_date`
- `onboard_date`
- `contract_size`

## Pricing Details vs Asset Snapshot Metadata

The embedded `pricing_configuration` is stored inside the asset snapshot under `snapshot.venue_specific_properties`.

That is different from pricing details attached through `asset.add_instrument_pricing_details(...)`.

In this repository, pricing details use connector-owned instrument payloads with these `instrument_type` values:

- `binance_spot_asset`
- `binance_option_asset`
- `binance_usdm_future_asset`
- `binance_usdm_delivery_future_asset`
- `binance_coinm_future_asset`

Those pricing-detail payloads repeat the connector metadata needed to reconstruct the connector view of the instrument together with `pricing_details_date`.

Current behavior:

- spot and shared USD-M perpetual registration only attach pricing details when `--attach-pricing-details` is requested
- the dedicated options, USD-M delivery, and COIN-M helper functions can also attach pricing details through their corresponding `apply_*_pricing_configurations(...)` helpers
