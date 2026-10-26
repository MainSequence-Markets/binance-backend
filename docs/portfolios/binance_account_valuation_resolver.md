# Binance Account Valuation Resolver Implementation Plan

## Purpose

`plan_account_virtual_fund_allocations(...)` in ms-markets requires a valuation resolver. The Binance
account workflow currently snapshots account holdings and can create a position-set target, but it
does not provide the valuation boundary needed to plan account holdings into virtual-fund allocations.

This document defines the implementation plan for a Binance resolver that can compute:

- `nav`
- `exposure`
- target quantity conversions for `TargetNotionalDemand` rows

The first supported account families are Binance spot and Binance USD-M futures.

## Success Criteria

The task is complete when:

1. A project-owned valuation resolver can be passed to
   `msm.services.accounts.account_virtual_allocations.plan_account_virtual_fund_allocations(...)`.
2. The resolver returns `AllocationValuation.metrics["nav"]` for spot and futures accounts.
3. The resolver returns `AllocationValuation.metrics["exposure"]` when requested.
4. The resolver converts every notional target demand into a matching `TargetQuantityDemand` while
   preserving planner trace fields.
5. Spot valuation treats `nav == exposure`.
6. Futures valuation computes `nav` and `exposure` separately.
7. Offline tests cover spot NAV/exposure, futures NAV/exposure, stale-price behavior, and target
   notional-to-quantity conversion.
8. The full account portfolio workflow can create a dry-run virtual-fund allocation plan by passing
   this resolver.

## Current Gap

The current workflow can call `register_binance_account(...)` and create holdings snapshots, but the
account virtual-fund planner does not accept raw account balances or target rows alone. It calls a
resolver with this boundary:

```python
valuation_result = valuation_resolver(
    requested_metrics=requested_metrics,
    source_holdings=source_holdings,
    target_notional_demands=target_notional_demands,
    valuation_time=valuation_time,
    valuation_asset_uid=valuation_asset_uid,
    valuation_policy=valuation_policy,
)
```

The resolver must return an `AllocationValuation` from
`msm.services.accounts.account_virtual_allocations`.

The planner always needs `nav` unless `account_nav` was provided directly. The public planner path
resolves NAV through the resolver before it expands target weights, so this project should not bypass
the resolver by manually passing account NAV in examples.

## Non-Goals

- Do not write MetaTables or DataNode storage from the resolver.
- Do not execute trades.
- Do not rebalance account holdings.
- Do not fabricate source holdings.
- Do not fetch hidden "latest" prices unless `valuation_policy.stale_valuation_policy` allows it.
- Do not introduce a second account-allocation engine outside ms-markets.

## Proposed Module Layout

Create:

```text
src/account/valuation_resolver.py
tests/test_account_valuation_resolver.py
```

Optionally split helpers later if the implementation grows:

```text
src/account/valuation_prices.py
src/account/futures_valuation.py
```

Keep the first implementation simple and batch-oriented.

## Public API

Expose a callable resolver object:

```python
from src.account.valuation_resolver import BinanceAccountValuationResolver

valuation_resolver = BinanceAccountValuationResolver(
    account_family="spot",
    frequency_id="1d",
    price_field="close",
)
```

The class must implement the ms-markets `ValuationResolver` protocol:

```python
def __call__(
    self,
    requested_metrics: Sequence[str],
    source_holdings: Sequence[HoldingValuationInput],
    target_notional_demands: Sequence[TargetNotionalDemand],
    *,
    valuation_time: datetime,
    valuation_asset_uid: UUID | str,
    valuation_policy: ValuationPolicy,
) -> AllocationValuation:
    ...
```

Supported `account_family` values:

- `spot`
- `usdm_futures`

Supported metric names:

- `nav`
- `exposure`

Unknown metric names should raise a clear `ValueError`.

## Data Inputs

### Source Holdings

The resolver receives `HoldingValuationInput` rows from the ms-markets planner. Each row includes:

- `asset_uid`
- `asset_identifier`
- positive `quantity`
- `direction`
- `source_row`

The implementation must treat `asset_uid` as the valuation identity. Provider symbols and tickers
are internal lookup details only.

### Prices

Use project-published price tables, not live Binance calls, as the default valuation source.

Initial source:

- `trade_time_bars_storage(frequency_id)` from `src.data_nodes.binance_bars_storage`
- default price field: `close`
- optional policy-controlled field: `vwap`

Lookup rules:

1. Load all needed `asset_identifier` values in one query.
2. If `valuation_policy.stale_valuation_policy == "reject"`, require exact `valuation_time`.
3. If `valuation_policy.stale_valuation_policy == "allow_latest"`, use latest observation at or
   before `valuation_time`, subject to an optional max staleness rule.
4. Return a diagnostic for every missing or stale price.
5. Raise when a requested metric cannot be computed.

The first implementation should read prices with one set-based call per request, in the same
style as the existing project code: Markets registries through the `msm.api` row calls on the
Markets API (`src/markets_api.py`), and this repository's own tables on its own runtime.

### Futures Account Equity Inputs

Futures NAV cannot be inferred from position exposure alone. The resolver needs an account-equity
source.

Preferred source for USD-M futures:

- Binance `/fapi/v2/account` aggregate fields captured during account snapshot:
  - `totalWalletBalance`
  - `totalUnrealizedProfit`
  - `totalMarginBalance`
  - `availableBalance`
  - `multiAssetsMargin`

`nav` should use account equity:

```text
nav = totalMarginBalance
```

For normal USD-M accounts this is already denominated in USDT. If `valuation_asset_uid` is not the
USDT asset UID, the implementation must either convert with FX/crypto rates or raise an unsupported
valuation-asset error.

If this data is not available in `source_row`/detail-table metadata, the implementation must first
extend the futures account snapshot path so the data is available to the resolver. Do not approximate
futures NAV as gross exposure.

## Spot Valuation Rules

Spot source holdings represent owned balances of spot currency assets.

For each holding:

```text
signed_quantity = quantity * direction
line_value = signed_quantity * spot_price
```

For spot:

```text
nav = sum(line_value)
exposure = nav
```

Line output:

- one `ValuationMetricLine` per source holding
- `line_key`: asset identifier
- `asset_uid`: source holding asset UID
- `asset_identifier`: source holding asset identifier
- `value`: valuation amount in `valuation_asset_uid`
- `as_of`: actual price timestamp
- `source`: price source identifier, for example `binance_trade_time_bars:1d:close`

Cash-like valuation asset holdings can use price `1.0` when `asset_uid == valuation_asset_uid`.

## Futures Valuation Rules

Futures source holdings must represent actual futures positions, not only margin collateral balances.
If the current futures snapshot only publishes collateral balances, that is a blocker that must be
fixed before futures virtual-fund allocation can be correct.

For each futures position:

```text
signed_position_quantity = quantity * direction
unit_exposure = mark_price_or_close * contract_multiplier
signed_exposure = signed_position_quantity * unit_exposure
gross_exposure = abs(signed_exposure)
```

For USD-M futures:

```text
nav = account totalMarginBalance
exposure = sum(gross_exposure)
```

Do not set `nav = exposure` for futures. A 100,000 USDT futures notional can be backed by much less
equity, so using exposure as NAV would overstate account capital and produce unsafe virtual-fund
targets.

Line output:

- `nav` metric can have either one account-level line or collateral/PnL lines.
- `exposure` metric should have one line per futures instrument position.
- include gross and signed exposure details in line `value` when useful, for example:

```python
{
    "gross": 100000.0,
    "signed": -100000.0,
    "price": 50000.0,
    "contract_multiplier": 1.0,
}
```

If ms-markets callers require a numeric `ValuationMetricValue.value`, make `total.value` numeric and
reserve mappings for line details only.

## Target Notional Conversion

The resolver must convert every `TargetNotionalDemand` into a `TargetQuantityDemand`.

For spot:

```text
requested_signed_quantity = notional_value / spot_price
```

For futures:

```text
requested_signed_quantity = notional_value / unit_exposure
unit_exposure = mark_price_or_close * contract_multiplier
```

Preserve all trace fields from the demand:

- `target_row_key`
- `claim_type`
- `claim_uid`
- `requested_notional`
- `source_target_uid`
- `target_type`
- `target_portfolio_uid`
- `virtual_fund_unique_identifier`
- `source_row`

The output direction must follow the sign of `requested_signed_quantity`. Do not emit negative
`quantity` with a positive direction.

## Contract Multipliers

Spot multiplier:

```text
contract_multiplier = 1.0
```

USD-M futures initial rule:

```text
contract_multiplier = 1.0
```

Before implementation, verify whether the existing Binance futures asset detail model stores enough
contract metadata for all supported contracts. If not, add a read-only helper that resolves the
multiplier from the registered futures asset details. Do not hardcode a universal multiplier beyond
USD-M perpetuals unless the registered instrument metadata proves it.

## Resolver Diagnostics

Use `ValuationDiagnostic` for non-fatal issues:

- stale price used under `allow_latest`
- missing optional futures metadata with safe fallback
- zero holdings after filtering
- target demand converted with a fallback price field

Raise for hard failures:

- missing required price
- unsupported metric
- unsupported account family
- valuation asset not supported
- futures NAV source missing
- target notional demand cannot be converted

## Integration Points

### Account Workflow Example

Update `examples/full_account_portfolio_workflow.py` after the resolver exists:

1. Instantiate `BinanceAccountValuationResolver(account_family="spot", frequency_id=frequency_id)`.
2. Pass it into `plan_account_virtual_fund_allocations(...)`.
3. Keep the workflow dry-run by default.
4. Only call `apply_account_virtual_fund_allocation_plan(...)` behind an explicit CLI flag.

### CLI

Do not add a CLI flag until the resolver is working in the example. Then consider:

```text
account plan-virtual-fund-allocation --position-set-uid ... --valuation-asset-uid ...
```

The CLI should not expose raw account holdings, raw target rows, or resolver internals.

## Implementation Phases

### Phase 1: Resolver Skeleton

- Add `src/account/valuation_resolver.py`.
- Import ms-markets dataclasses from `msm.services.accounts.account_virtual_allocations`.
- Implement metric validation.
- Implement `AllocationValuation` construction.
- Add pure unit tests for unsupported metric and empty inputs.

### Phase 2: Price Loading

- Add a batch price loader for all source holdings and target demands.
- Use `trade_time_bars_storage(frequency_id)`.
- Implement exact timestamp and latest-prior timestamp modes.
- Add tests for:
  - exact match
  - allow latest
  - reject stale
  - missing price

### Phase 3: Spot NAV and Exposure

- Compute spot line values.
- Return `nav` and `exposure`.
- Enforce `nav == exposure`.
- Convert spot target notionals to quantities.
- Add tests with BTC, ETH, and USDT.

### Phase 4: Futures Preconditions

- Audit current futures account holdings snapshot.
- Confirm whether it publishes actual futures positions or only collateral balances.
- If it only publishes collateral balances, extend `read_binance_account(...)` and
  `register_binance_account(...)` so futures holdings include position asset identifiers and signed
  quantities.
- Ensure account-equity fields needed for NAV are available to the resolver.

### Phase 5: Futures NAV and Exposure

- Compute futures NAV from `totalMarginBalance` or equivalent account-equity source.
- Compute futures exposure from instrument positions and mark/close prices.
- Keep NAV and exposure as separate metrics.
- Convert futures target notionals to contract quantities.
- Add tests where NAV is 10,000 USDT and gross exposure is 50,000 USDT to prove the values diverge.

### Phase 6: Planner Integration

- Wire the resolver into the full workflow example.
- Add an example dry-run path that prints:
  - account NAV
  - exposure
  - virtual-fund allocation lines
  - residual account sleeve
  - deficits or target gaps

### Phase 7: Live Validation

After migrations and credentials are available:

1. Register a spot account.
2. Build a target `PositionSet`.
3. Run `plan_account_virtual_fund_allocations(...)` with the spot resolver.
4. Confirm the plan has NAV, virtual-fund allocations, and residuals.
5. Repeat with a futures account only after futures holdings contain actual positions and NAV source
   metadata.

## Test Plan

Create `tests/test_account_valuation_resolver.py`.

Minimum tests:

- spot NAV equals exposure
- spot target notional converts to signed quantity
- valuation asset holding prices at 1.0
- missing spot price raises
- stale spot price rejected by default
- latest prior spot price allowed by policy
- futures NAV uses account equity, not exposure
- futures exposure is gross position notional
- futures target notional converts using unit exposure
- target trace fields are preserved
- unsupported metric raises

## Documentation Updates After Implementation

Update:

- `docs/accounts/index.md`
- `docs/adr/0007-binance-account-registration-and-holdings.md`
- this implementation plan with actual file names and validation evidence

If the futures snapshot path needs to change, add a new ADR or ADR update explaining why futures
holdings must include positions and why collateral-only holdings are insufficient for virtual-fund
allocation.

## Open Questions

1. Which valuation asset UID should the example use by default: USDT cash asset, USD stable asset, or
   a platform-level USD asset?
2. Should futures NAV use `totalMarginBalance` only, or should the resolver support a policy switch
   between `totalMarginBalance`, `totalWalletBalance + totalUnrealizedProfit`, and
   `availableBalance`?
3. Do Binance USD-M futures registered assets already store enough multiplier metadata for every
   contract the workflow supports?
4. Should the first implementation support only USD-M futures, or also COIN-M futures later?
5. Should portfolio target expansion use close prices or NAV-aligned marks when futures are involved?
