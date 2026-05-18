# ADR 0001: Track Binance Asset Characteristics In A SimpleTable

Status: Proposed

Date: 2026-05-18

## Context

The connector currently registers Binance instruments as Main Sequence custom `Asset` objects.
Those assets use stable `unique_identifier` values and store connector-owned metadata under
`asset.current_snapshot.venue_specific_properties`.

That is the correct place for identity and routing metadata, but it is not the right place for all
Binance exchange characteristics. Binance `exchangeInfo` responses include trading status, filters,
precision fields, margin-related fields, order types, and lifecycle fields that can change while the
Main Sequence asset identity remains the same. We need a project-owned, updateable record that can
be refreshed without re-registering the asset.

Main Sequence SimpleTables are the appropriate model for row-oriented project data. The SDK exposes
backend-managed row ids, so the table must not declare its own `id` field. A unique business key is
useful for lookup, but overwrite/upsert writes require the backend row id after an existing row has
been read.

Relevant source material:

- Main Sequence docs root lists SimpleTables as the app-facing row-data model:
  `https://mainsequence-sdk.github.io/mainsequence-sdk/`
- Local SDK surface inspected:
  `mainsequence.tdag.simple_tables.SimpleTable`, `SimpleTableUpdater`, `Index`, and `Ops`
- Binance Spot `GET /api/v3/exchangeInfo` documents status, asset precision, order types,
  trading flags, filters, permissions, and permission sets:
  `https://developers.binance.com/docs/binance-spot-api-docs/rest-api/general-endpoints#exchange-information`
- Binance USD-M Futures `GET /fapi/v1/exchangeInfo` documents asset margin availability,
  contract metadata, lifecycle timestamps, precision fields, filters, order types, time-in-force,
  liquidation fee, market-take bound, and trigger protection:
  `https://developers.binance.com/docs/derivatives/usds-margined-futures/market-data/rest-api/Exchange-Information`
- Binance COIN-M Futures `GET /dapi/v1/exchangeInfo` documents contract status, contract size,
  lifecycle timestamps, precision fields, filters, order types, time-in-force, liquidation fee,
  market-take bound, and trigger protection:
  `https://developers.binance.com/docs/derivatives/coin-margined-futures/market-data/rest-api/Exchange-Information`
- Binance options support in this repo currently parses `eapi/v1/exchangeInfo` fields such as
  underlying, quote asset, expiry, strike, side, unit, status, price and quantity scales, quantity
  limits, option margin fields, liquidation fee, and filters.

## Decision

Add a project SimpleTable named `BinanceAssetCharacteristics`.

The table will keep a 1:1 row relationship with registered Main Sequence assets through:

- `asset_unique_identifier`: unique business key, equal to the Main Sequence asset
  `unique_identifier`
- `mainsequence_asset_id`: backend asset id for operational lookup and debugging

The table will be updated whenever a Binance asset is registered and later by any explicit
characteristics refresh workflow.

This table is not an asset registry and does not replace `Asset`. The `Asset` remains the platform
identity. `BinanceAssetCharacteristics` is the updateable Binance-exchange metadata mirror.

The schema should stay narrow. Only stable, commonly-filtered fields should become first-class
columns. The long tail of market-family-specific Binance details should be stored in canonical JSON
string fields.

## Proposed Schema

The table should live under a future module such as:

```text
src/tables/binance_asset_characteristics.py
```

Proposed table identifier:

```python
physical_table_name = "binance_asset_characteristics"
```

That is the table-level identifier. The row-level 1:1 business key remains
`asset_unique_identifier`.

Proposed row fields:

```python
class BinanceAssetCharacteristics(SimpleTable):
    asset_unique_identifier: Annotated[str, Index(unique=True)]
    mainsequence_asset_id: int | None = None
    asset_family: str
    venue: str
    market_type: str
    asset_kind: str
    binance_symbol: str | None = None
    display_symbol: str | None = None
    asset_name: str | None = None
    status: str | None = None

    base_asset: str | None = None
    quote_asset: str | None = None
    margin_asset: str | None = None
    settle_asset: str | None = None

    contract_type: str | None = None
    option_side: str | None = None
    onboard_date: datetime | None = None
    delivery_date: datetime | None = None
    expiry_date: datetime | None = None

    is_spot_trading_allowed: bool | None = None
    is_margin_trading_allowed: bool | None = None
    margin_available: bool | None = None
    precision_json: str | None = None
    order_rules_json: str | None = None
    permissions_json: str | None = None
    margin_json: str | None = None
    lifecycle_json: str | None = None
    market_details_json: str | None = None
    filters_json: str | None = None
    raw_exchange_info_json: str

    source_endpoint: str
    source_retrieved_at: datetime
    last_seen_at: datetime
```

The intent is:

- keep direct columns only for identity, status, common joins, and obvious filters
- keep precision, order, margin, lifecycle, and market-family-specific details compressed in JSON

JSON-like Binance fields should be stored as canonical JSON strings, not Python `dict` or `list`
fields. The current SimpleTable column metadata maps unknown annotations to string-like storage, so
explicit JSON strings keep the schema predictable and filterable.

Do not declare `id`. The backend owns it.

## Binance Field Mapping

Spot assets should normalize into typed columns:

- `symbol`, `status`, `baseAsset`, `quoteAsset`, `display_symbol`
- `isSpotTradingAllowed`, `isMarginTradingAllowed`

Spot assets should compress into JSON:

- `baseAssetPrecision`, `quoteAssetPrecision`
- `baseCommissionPrecision`, `quoteCommissionPrecision` when present
- `orderTypes`
- `filters`
- `permissions`, `permissionSets`

USD-M perpetual and delivery futures should normalize into typed columns:

- `symbol`, `status`, `contractType`
- `baseAsset`, `quoteAsset`, `marginAsset`, `display_symbol`
- `deliveryDate`, `onboardDate`
- asset-level `marginAvailable`

USD-M perpetual and delivery futures should compress into JSON:

- `pair`
- `underlyingType`, `underlyingSubType`
- `pricePrecision`, `quantityPrecision`, `baseAssetPrecision`, `quotePrecision`
- `triggerProtect`
- `filters`, `orderTypes`, `timeInForce`
- `liquidationFee`, `marketTakeBound`
- `autoAssetExchange`

COIN-M perpetual and delivery futures should normalize into typed columns:

- `symbol`, `contractType`, `contractStatus`
- `baseAsset`, `quoteAsset`, `marginAsset`, `display_symbol`
- `deliveryDate`, `onboardDate`

COIN-M perpetual and delivery futures should compress into JSON:

- `pair`
- `contractSize`
- `pricePrecision`, `quantityPrecision`, `baseAssetPrecision`, `quotePrecision`
- `triggerProtect`
- `filters`, `orderTypes`, `timeInForce`
- `liquidationFee`, `marketTakeBound`

Options should normalize into typed columns:

- `symbol`, `side`, `quoteAsset`, `expiryDate`, `status`, `display_symbol`
- underlying contract data such as `baseAsset`, `quoteAsset`, and `settleAsset`

Options should compress into JSON:

- `strikePrice`
- `unit`, `priceScale`, `quantityScale`
- `minQty`, `maxQty`
- `initialMargin`, `maintenanceMargin`, `minInitialMargin`, `minMaintenanceMargin`
- `liquidationFeeRate`
- `filters`
- underlying contract extras such as `nakedSell`

Recommended JSON column contents:

- `precision_json`
  - all precision and scale fields
- `order_rules_json`
  - order types, time-in-force, notional bounds, tick size, step size, min/max price, min/max qty
- `permissions_json`
  - permissions and permission sets
- `margin_json`
  - initial/maintenance margin fields, margin availability, liquidation and trigger protection fields
- `lifecycle_json`
  - raw lifecycle and schedule-adjacent fields not promoted to columns
- `market_details_json`
  - market-family-specific extras such as underlying metadata, contract size, option unit, and
    unsupported-but-preserved fields

Binance futures responses include `maintMarginPercent` and `requiredMarginPercent`, but the
Binance USD-M and COIN-M docs mark those fields as "ignore". They should be preserved only in
`raw_exchange_info_json` unless a later ADR makes them explicit and explains the semantics.

General trading hours are not exposed as a stable field in the `exchangeInfo` responses. For this
table, represent availability through `status`, lifecycle timestamps, and optional raw schedule
payloads in a later extension if the project starts using a Binance trading-schedule endpoint.

## Registration Integration

Every successful asset-registration path should call a shared characteristics writer after the
Main Sequence asset exists:

```text
registration plan -> register/reuse Asset -> build BinanceAssetCharacteristics row -> upsert row
```

The writer must be idempotent:

1. Build the row from the same Binance exchange-info payload used to register the asset.
2. Query the SimpleTable by `asset_unique_identifier`.
3. If no row exists, insert the row without `id`.
4. If one row exists, copy its backend `id` into the row and write with overwrite/upsert semantics.
5. If more than one row exists for the same key, fail because the 1:1 invariant is broken.

This is necessary because the SimpleTable backend row id, not the business key alone, is the update
key for overwrite writes.

## Consequences

Positive consequences:

- Asset identity remains stable and focused.
- Binance trading rules and exchange metadata become inspectable without reading raw asset
  snapshots.
- Registration and later refresh jobs can update exchange characteristics without re-registering
  assets.
- Downstream APIs, dashboards, and validation checks get a single table keyed by
  `asset_unique_identifier`.

Costs and constraints:

- The registration workflow must perform an additional SimpleTable lookup/write after asset
  resolution.
- The implementation must handle backend-managed row ids correctly.
- Some field-level queries will require parsing JSON strings instead of using dedicated typed
  columns.
- Raw JSON string columns are intentionally less ergonomic than normalized typed fields, but they
  preserve full endpoint fidelity when Binance changes the response surface.

## Validation Plan

Implementation should not be considered complete until:

- `BinanceAssetCharacteristics` declares no user `id` field.
- `asset_unique_identifier` has a unique index.
- Unit tests prove insert-first and update-existing flows.
- Unit tests prove duplicate rows for one `asset_unique_identifier` fail.
- Registration tests prove every registered/reused asset writes or updates one characteristics row.
- A small authenticated run registers or reuses one spot asset and one USD-M future and verifies the
  SimpleTable rows through the Main Sequence SDK or CLI.
