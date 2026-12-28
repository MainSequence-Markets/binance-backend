# ADR 0014: Binance Perpetual Funding In Portfolio Accounting

- Status: Accepted and implemented in the repository (live migration verification pending)
- Date: 2026-09-12
- Amended: 2026-09-13 — move instrument derivation out of Portfolio Configuration
  into a first-class Derived Universe resource
- Amended: 2026-12-28 by [ADR 0024](0024-publish-portfolio-series-and-keep-the-engine-tables.md): spot portfolios
  keep a ledger too, so the legacy spot accounting path and the opt-in described below are gone, and
  the marks are `BinanceUsdmMarkTS`

## Context

[ADR 0012](0012-universe-configured-base-currency-market-cap.md) defines
market-cap Universes whose members are Binance base-currency Assets such as
`BTC__BINANCE`. [ADR
0013](0013-universe-backed-market-cap-portfolios.md) defines market-cap signals
and a preferred portfolio workflow for those currency weights.

ADR 0013 deliberately implements only the currency-holding case. It documents,
but does not implement, the later transformation:

```text
currency weight BTC__BINANCE
  + exposure=usdm_perpetual
  + quote=USDT__BINANCE
  -> held contract BTC/USDT__BINANCE_FUTURES
```

The connector already registers Binance futures through the generic
`ms-markets` `Future` API. A USD-M perpetual such as
`BTC/USDT__BINANCE_FUTURES` has:

- Asset type `future`;
- `FutureKind.PERPETUAL`;
- a canonical underlying Index;
- linear settlement;
- explicit contract size and contract unit; and
- USDT settlement and margin Asset references.

Before this ADR, portfolio calculation remained weight-return based. It used
instrument price changes and turnover commission, but did not maintain position
quantities or apply the periodic funding cash flow paid or received by an open
perpetual position.

Funding is not a rebalance rule. It can occur while weights remain unchanged,
its sign can be positive or negative, and an exact simulated amount requires the
eligible position quantity and contract terms. Actual funding posted to a
Binance account is also a different fact from a modeled portfolio payment.

[ms-markets ADR
0042](https://github.com/MainSequence-Markets/MainSequenceMarkets/blob/main/docs/ADR/0042-position-cash-flow-portfolio-accounting.md)
defines the provider-neutral position-accounting, authoritative event ledger,
restart, lifecycle-model, and read-projection contracts. The accounting contracts
were introduced in `ms-markets` 1.0.15; version 1.0.16 adds the coordinated
target-weight execution path and is consumed here rather than recreated.

In the released architecture, `BacktestingWeightsConfig` still owns the signal
and `RebalanceStrategyBase`. The strategy owns a `PositionExecutionModel`,
per-instrument `InstrumentExecutionSpec` terms, and optional execution-cost
models. `PortfolioAccountingConfiguration` owns initial state, valuation,
lifecycle cash-flow models, and accounting policies. `PortfolioEngine`
orchestrates the two boundaries and writes their events into one authoritative
ledger. External execution facts are no longer an accounting input.

## Decision

Implement Binance perpetual funding as a connector-owned adapter over the
provider-neutral `ms-markets` portfolio accounting contracts.

The target graph and current release boundary are:

```text
market-cap AssetUniverse (base currencies and ranking policy)
        +----------------------+
        |                      |
        v                      v
BinanceMarketCapTS       DerivedUniverse
                          target type + quote
                          live eligibility intersection
                          persisted mappings + target category
        |                      |
        +----------+-----------+
                   v
        target-Asset SignalWeights (currencies or Futures)
        |
        v
PortfolioBuildConfiguration
  BacktestingWeightsConfig
    signal + RebalanceStrategy
      TargetWeightExecutionModel
      InstrumentExecutionSpec(s)
      fill-time cost model(s)
  accounting_configuration
    initial NAV + zero-fair-value perpetual PositionValuationModel
    Binance variation-margin LifecycleEventModel
    Binance funding LifecycleEventModel
    accounting policies
        |
        v
PortfolioEngine (TimeIndexTableUpdater and orchestration boundary)
  pre-execution lifecycle -> strategy execution -> post-execution lifecycle -> valuation
        |
        v
PortfolioAccounting (pure deterministic reducer)
        |
        v
PortfolioEventLedgerTS
  sole authoritative persisted output
        |
        +------------------------+---------------------------+
        v                        v                           v
  project_state            project_cash_flows      project_portfolio_values
  PortfolioStateTS         PortfolioCashFlowsTS     normalized NAV/returns
  schema available         schema available         pure read projection

  future upstream publishers: state / cash flow / weight / value / analytics
```

The released projection functions are pure ledger reads. The state and cash-flow
storage schemas exist, but dedicated projection publisher updaters are still
pending upstream. A projection failure or lag does not alter ledger truth, and
this connector must not invent publisher updaters or a second authoritative
checkpoint.

The source `AssetUniverse` remains connector-owned and contains currencies. A
first-class connector-owned `DerivedUniverse` owns any translation from those
ranked currencies to a target instrument set. A Derived Universe records its
source Universe, target type, quote when applicable, owned target
`AssetCategory`, lifecycle, and persisted source-to-target mappings. Signals are
keyed by the Derived Universe's target Assets. Portfolios consume those signal
Assets and never choose or dynamically resolve a currency-to-Future mapping.

The user never supplies a market-cap, bars, funding-rate, ledger, state,
cash-flow, or portfolio-output TimeIndexMetaTable UID. Durable business
configuration selects semantic resources. The connector resolves its one
canonical funding storage class internally.

## Derived Universe And Portfolio Contract

The bridge is a user-relevant resource with this semantic identity:

| Field | Contract |
| --- | --- |
| `source_universe_uid` | Market-cap currency Universe supplying ranking policy |
| `target_type` | `base_currency` or `usdm_perpetual` |
| `valuation_quote_asset_uid` | Required for USD-M perpetuals; absent for base currencies |
| `asset_category_uid` | Owned category containing current target membership |

Target cardinality is derived from the source Universe. For a Top-25 source
Universe, the connector queries Binance USD-M exchange metadata and keeps each
source member with exactly one compatible `TRADING` `PERPETUAL` for the selected
quote and margin Asset. A source member without an eligible Future is recorded as
a rejection; a lower-ranked currency outside the source Top-25 is not substituted.

Each accepted mapping persists source currency, target Asset, provider rank,
selection time, and the Binance execution terms required for replay. Former
mappings remain inactive historical evidence. A source currency cannot be
silently remapped to another target inside the same Derived Universe; that
semantic change requires a new Derived Universe.

The preferred Portfolio Configuration retains `valuation_quote_asset_uid` and
`initial_nav`, but it does not expose `exposure_type` as a creation primitive.
The implementation infers the accounting path from the signal's Derived
Universe. Positive `initial_nav` remains required for a USD-M perpetual Derived
Universe. The stored `exposure_type` column remains a compatibility/execution
cache for existing rows and is not independently selectable for new rows.

`base_currency` preserves ADR 0013:

```text
Universe member and signal Asset  BTC__BINANCE
held portfolio Asset              BTC__BINANCE
valuation route                   BTC/USDT__BINANCE
valuation Asset                   USDT__BINANCE
```

An `usdm_perpetual` Derived Universe performs the explicit transformation:

```text
source Universe member                   BTC__BINANCE
Derived Universe and signal Asset        BTC/USDT__BINANCE_FUTURES
valuation source Asset                   BTC/USDT__BINANCE_FUTURES
settlement and valuation Asset           USDT__BINANCE
```

For example, two Derived Universes may reuse the same Top-10 source Universe:

```text
Top-10 market cap, excluding stablecoins and configured symbols
  -> Derived Universe A(target_type=base_currency)
       -> base-currency signal -> Portfolio A(quote=USDT)
  -> Derived Universe B(target_type=usdm_perpetual, quote=USDT)
       -> Future-keyed signal -> Portfolio B(quote=USDT, initial_nav>0)
```

The target membership and signal identity are not shared: they belong to each
Derived Universe. Changing target type or target quote requires a
new Derived Universe. Changing portfolio valuation quote or initial NAV requires
a new Portfolio Configuration once outputs exist.

## Derived-Universe Signal

The connector-owned market-cap signal references a materialized Derived
Universe. It reads the base-currency market-cap observations selected during
materialization and publishes canonical signal-weight rows keyed directly by
the persisted target Assets.

Its semantic identity contains:

```text
Derived Universe UID
weighting method
maximum forward-fill bound
```

At every signal timestamp it must:

1. preserve the timestamp and weight exactly;
2. use the Derived Universe's persisted active mapping for every currency;
3. preserve explicit zero rows, including liquidation rows;
4. reject incomplete or inconsistent persisted mappings before publishing; and
5. upsert canonical Signal metadata for the derived signal identity.

For `usdm_perpetual`, mapping uses registered `Future` and Binance Asset
characteristics, not string construction alone. A valid target must:

- have Asset type `future`;
- have `FutureKind.PERPETUAL`;
- use `FutureSettlementModel.LINEAR`;
- have the selected valuation quote as its quote, margin, and settlement Asset;
- have a valid positive contract size; and
- resolve to the same base currency represented by the source signal Asset.

The signal therefore targets Future Asset identifiers. The
position-aware path passes that signal and its existing `RebalanceStrategy`
directly to `PortfolioEngine`; legacy `PortfolioRebalance` or
`PortfolioWeightsStorage` rows are never accepted as execution inputs.
Position-aware weights are ledger-derived read models.

The `base_currency` Derived Universe uses identity mappings and retains the
legacy `PortfoliosDataNode` accounting workflow. Legacy signal rows without a
Derived Universe remain readable, but no new preferred workflow performs
instrument translation inside a Portfolio.

## Position-Aware Build, Execution, And Valuation Contract

Position-aware accounting is an explicit, hash-bearing opt-in through
`PortfolioBuildConfiguration.accounting_configuration`. Omission or explicit
`None` preserves the legacy spot configuration payload, dependency graph,
output identity, and stored history. Enabled accounting creates a distinct
history. `PortfoliosDataNode` must reject enabled accounting; the USD-M Job
must build `PortfolioEngine.from_portfolio_configuration(...)`.

The opening-state contract is exactly a finite positive `initial_nav` held as
settled cash in `valuation_asset_identifier` at a timezone-aware
`initial_state_time_index`. Arbitrary opening positions, obligations, and cash
balances are not current public inputs, and restart must not create a second
opening contribution.

The configured signal and `RebalanceStrategy` are the only source of simulated
Portfolio executions. A Portfolio is a backtest model: it does not ingest
Binance account holdings, broker orders, trades, fills, custody cash, or actual
account funding payments.

For every economically required mapped Future, the strategy-owned
`TargetWeightExecutionModel` must receive one explicit
`InstrumentExecutionSpec` with:

| Field | USD-M perpetual contract |
| --- | --- |
| `asset_identifier` | Registered Binance Future identifier |
| `quantity_unit` | Registered contract unit |
| `target_measure` | `notional_weight` |
| `contract_multiplier` | Registered positive contract size |
| `quantity_step` | Binance order-quantity step from persisted exchange terms |
| `price_asset_identifier` | Selected USDT quote/settlement Asset |
| `settlement_style` | `variation_margin` |
| `terms_version` | Stable version or digest of the exact registered terms |

The connector resolves the complete source-signal history before graph construction, so every
current or former constituent receives a Future mapping, execution terms, marks, bars, and
funding coverage required for deterministic replay.

The connector persists Binance `LOT_SIZE.stepSize` and a canonical SHA-256
terms revision on the one-to-one `BinanceAssetCharacteristics` provider detail
keyed by `AssetTable.uid`, never on core `AssetTable`. Registration fails closed
when the step is absent, duplicated, non-finite, or non-positive. The Job never
defaults quantity step to one, infers it from display precision, or derives it
from a symbol string.

Fill-time commission and other execution costs belong in the strategy's
`execution_cost_model_instances`. Funding remains a holding-period
`LifecycleEventModel` under `PortfolioAccountingConfiguration`; it is not an
execution cost model.

`settlement_style="variation_margin"` prevents an execution from debiting or
crediting the full contract notional. It does not by itself calculate price
P&L. The Binance Job therefore injects `BinanceUsdmVariationMarginCashFlowModel`
before execution and `BinanceUsdmVariationMarginValuationModel` for cash-only
valuation. `BinancePortfolioMarkTS` adapts the selected canonical interpolated
price into `(time, Future) -> price, quote Asset, observed_at, source_revision`.
At each mark, the lifecycle model settles
`signed quantity * contract size * (current mark - prior mark)` into USDT and
advances versioned per-Future mark state. Positions then have zero fair value,
so price P&L is recognized exactly once.

Every execution, lifecycle, valuation, FX, and terms observation must retain its
economic timestamp, availability timestamp, and immutable revision. The current
`as_known` historical-information policy rejects observations available after
the economic event. Missing or stale required marks, FX, terms, or funding are
errors, never zeroes or inferred fallbacks.

## Canonical Funding-Rate Dataset

Add one connector-owned storage class:

```text
BinancePerpetualFundingRateStorage
  logical identifier: BinancePerpetualFundingRateTS
  grain: (time_index, asset_identifier, source_event_identifier, source_revision)
```

The table is shared across portfolios and registered perpetual Assets. It is
not one table per Universe, Future, account, or Portfolio Configuration.

| Column | Contract |
| --- | --- |
| `time_index` | Binance funding settlement timestamp in UTC |
| `asset_identifier` | FK to the registered perpetual Future Asset |
| `source_event_identifier` | Stable provider event identity, including Binance rate type |
| `source_revision` | SHA-256 revision of the canonical provider event payload |
| `observed_at` | UTC as-known timestamp; version one uses the settlement timestamp |
| `funding_rate` | Finite signed decimal rate |
| `mark_price` | Finite positive mark price associated with the funding event |
| `rate_type` | Binance classification such as `Regular` or `Special` |

The rate can be positive, zero, or negative. The table stores observed funding
events, not forecasts. Its timestamps come from Binance; it has no synthetic
fixed cadence even when events usually follow a regular interval. Event
identity is not merely `(time, Future)` because Binance may report distinct
`Regular` and `Special` rows for the same contract and timestamp. Revisions are
immutable so a corrected provider payload produces a new auditable source
revision instead of rewriting the event that accounting previously consumed.
If more than one revision of the same event is visible to accounting, version
one blocks the run: `ms-markets` 1.0.16 has not yet released correction-tail
replay, so applying both revisions or choosing one silently would be false.

Version one ingests USD-M funding history from Binance's documented [Funding
Rate History
endpoint](https://developers.binance.com/docs/derivatives/usds-margined-futures/market-data/rest-api/Get-Funding-Rate-History).
The current [Funding Rate
Info](https://developers.binance.com/docs/derivatives/usds-margined-futures/market-data/rest-api/Get-Funding-Rate-Info)
endpoint may inform current operational validation, but current interval or cap
metadata is not stamped onto earlier events as if it were historical.

The funding updater:

- derives its Future Asset scope from the consuming portfolio or an explicit
  internal registered-Asset scope;
- resolves Binance symbols through registered Asset characteristics;
- paginates incrementally in ascending event order;
- uses inclusive-source boundaries with deterministic output de-duplication;
- validates the Future contract and the returned symbol before publishing; and
- rejects a collision or a missing Future registration.

Provider request limits, paging cursors, retry policy, and endpoint details are
runtime concerns. They do not enter portfolio business configuration or storage
identity.

The existing single canonical market-cap table remains unrelated in grain:

```text
BinanceMarketCapTS
  (time, currency Asset) -> market_cap

BinancePerpetualFundingRateTS
  (funding time, perpetual Future Asset, event, revision)
    -> funding_rate, mark_price, rate_type, observed_at
```

## USD-M Funding Cash-Flow Model

Add connector-owned
`BinanceUsdmPerpetualFundingCashFlowModel(PositionCashFlowModel)`. Its declared
dependency is the canonical funding-rate storage resolved internally as a
TimeIndexTableRef or an already-instantiated updater in the same graph.

The model has:

```text
cash_flow_type = perpetual_funding
application_phase = pre_execution
```

At a funding timestamp it applies the event to the position held immediately
before any same-timestamp rebalance. This is deterministic and does not shift
the Binance event timestamp. Within one timestamp, `PortfolioEngine` processes
pre-execution lifecycle events, strategy execution, post-execution lifecycle
events, and then an optional valuation marker. Lifecycle models are ordered by
`economic_ordering_priority` and stable model identifier; the ADR does not
claim that the still-pending general causal-DAG engine exists.

For a linear USD-M Future:

```text
signed funding amount in settlement Asset
  = -signed_position_quantity
    * contract_size
    * funding_mark_price
    * funding_rate
```

where:

- `signed_position_quantity` is the finite position quantity in the upstream
  accounting state immediately before the event; positive is long and negative
  is short;
- `contract_size` and settlement terms come from the registered Future
  details;
- `funding_mark_price` and `funding_rate` come from the same published
  funding observation; and
- positive output is a receipt while negative output is a payment.

Therefore, when the funding rate is positive, a long position pays and a short
position receives. When the rate is negative, those signs reverse.

The model returns a `CashDeltaBatch`; it never writes a storage table directly.
The upstream reducer appends the event and its cash/valuation effects to
`PortfolioEventLedgerTS`, which is the sole accounting authority. It updates
settled USDT cash in reducer state and makes `PortfolioStateTS` and
`PortfolioCashFlowsTS` rebuildable projections. `project_portfolio_values`,
`project_state`, and `project_cash_flows` are pure read projections in version
1.0.16; connector code must not pretend that a projection publisher exists
where upstream has not released one.

If the funding event settlement Asset already is the configured portfolio
valuation Asset, `valuation_amount == amount`. Any future cross-currency case
must declare an explicit conversion source and policy; it cannot assume parity.

## Funding Is Mandatory For USD-M Perpetual Portfolios

A preferred `usdm_perpetual` Portfolio Configuration always enables
position-aware upstream accounting and the Binance funding cash-flow model.
There is no user-facing `include_funding` boolean that silently permits a
mislabelled price-only derivative portfolio.

The Derived Universe exposes the instrument contract; the Portfolio API accepts
`initial_nav` but infers exposure from its signal. The connector's durable Portfolio Job composes the upstream
`TargetWeightExecutionModel` and `PortfolioEngine` with persisted Binance
instrument terms, canonical marks, variation margin, funding, and execution
costs. It never infers quantities from `PortfolioWeightsStorage`. Spot
portfolio behavior remains unchanged.

Preflight blocks creation or execution when:

- the installed `ms-markets` tag does not contain ADR 0042's released
  contracts;
- the rebalance simulation cannot produce canonical execution facts with
  signed quantities and source revisions;
- the Derived Universe is incomplete or its persisted mapping does not match
  the signal's target Assets;
- required Future contract, settlement, or margin details are missing;
- the selected bars configuration cannot value every mapped Future Asset;
- funding history does not cover a period in which a nonzero position is held;
- a funding row lacks a valid rate or mark price;
- the selected initial NAV or valuation Asset is invalid; or
- same-time source events are ambiguous.

Historical absence before an instrument's first valid funding event may be
allowed only when no position is held or an explicit source-coverage rule
proves that no funding event was due. Version one fails closed when exhaustive
backfill produces no settled funding event for any Future in the full historical
signal scope. Missing rows are never silently treated as zero-rate events.

## Portfolio Performance Contract

For `usdm_perpetual` portfolios:

- `PortfolioEventLedgerTS` is the authoritative modeled execution, lifecycle,
  cash, valuation, and restart history;
- `PortfolioStateTS` is a rebuildable Future, settled-cash, and obligation
  state projection;
- `PortfolioCashFlowsTS` is a rebuildable projection of completed cash
  movements, not a second ledger;
- position-aware weights are ledger-derived read models; legacy
  `PortfolioWeightsStorage` is neither an execution source nor an authoritative
  checkpoint;
- portfolio values and total return are projected from ledger state and include
  price P&L, funding, and commission exactly once under the explicit perpetual
  valuation policy; and
- funding attribution is read from signed cash-flow amounts and return
  contributions, not reconstructed from rates and current weights.

API and Command Center consumers may display price, funding, commission, and
total contribution separately. Analytical period bucketing remains downstream
of canonical economic observations.

The preferred portfolio API exposes semantic configuration and calculated
outputs. It does not expose or accept canonical storage UIDs.

## Modeled Funding Versus Actual Account Funding

`PortfolioEventLedgerTS` and its `PortfolioCashFlowsTS` projection are
simulation results. They are exact with respect to the modeled execution
quantities, registered contract terms, published funding events, marks, and
configured ordering. They are not proof of what Binance posted to a real
account.

Actual account funding remains a private account-ledger concern. A later phase
may add a separate connector-owned `BinanceAccountFundingPaymentsTS` sourced
from Binance's authenticated [Income History
endpoint](https://developers.binance.com/docs/derivatives/usds-margined-futures/account/rest-api/Get-Income-History)
with `incomeType=FUNDING_FEE`.

That account table would be keyed by account identity and Binance transaction
identity. It would not replace the modeled portfolio cash-flow ledger. A
reconciliation service could compare them only when a modeled portfolio is
explicitly mapped to the same account and execution history.

Actual-account ingestion and reconciliation are not part of the first
implementation authorized by this ADR.

## COIN-M Boundary

The upstream position cash-flow interface is intentionally capable of later
COIN-M support, but version one supports only linear USD-M perpetuals.

COIN-M contracts are inverse, have quote-notional contract sizing, and settle
in a coin margin Asset. They require a separate
`BinanceCoinmPerpetualFundingCashFlowModel`, explicit inverse-contract
valuation tests, and conversion of settlement coin into the Portfolio
Configuration's valuation Asset. USD-M formulas must not be reused.

Delivery futures are out of scope because periodic perpetual funding does not
apply to them.

## API And Job Boundaries

The preferred collection, discovery, detail, CRUD, preflight, Run, and Job-run
envelopes remain aligned with ADR 0013 and the provider-neutral HTTP package.

The amended public contract is semantic:

- Derived Universe accepts source Universe, target type, and quote;
- Signal Configuration accepts `derived_universe_uid`;
- Portfolio Configuration accepts `initial_nav` and infers its exposure path;
- discovery reports Derived Universes and their materialized target membership;
- preflight reports persisted currency-to-Future mappings, bars coverage,
  funding coverage, upstream engine availability, connector Job availability,
  and blockers;
- portfolio detail reports the target signal identity plus the
  canonical funding dataset;
- USD-M Run submits the existing durable Portfolio Job; and
- `GET /v1/portfolio-configurations/{uid}/accounting` derives current state,
  cash flows, weights, NAV/returns, and event attribution directly from the
  canonical ledger.

The read surface resolves `PortfolioEventLedgerTS` internally and never exposes
or accepts storage UIDs. Dedicated upstream projection publishers remain a
future optimization; the connector does not add authoritative projection
writers.

The Job owns schedule, compute, image, deployment, Environment, and JobRun
state. No Job field is copied into the Portfolio Configuration. A Job run
resolves its Portfolio Configuration through the existing one-to-one
relationship and receives no business arguments.

## Ownership Boundaries

`ms-markets` owns:

- provider-neutral position, execution, cost, valuation, and cash-flow interfaces;
- `RebalanceStrategy` execution scheduling plus strategy-owned execution and
  fill-time cost models;
- `PortfolioEngine` orchestration, dependency resolution, replay validation,
  and authoritative ledger publication;
- pure `PortfolioAccounting` state transitions and event ordering;
- the canonical authoritative ledger, restart contract, and rebuildable state,
  cash-flow, weight, value, and analytics read models; and
- portfolio-value projection from accounted state.

This Binance connector owns:

- first-class Derived Universe identity, target membership, and persisted
  currency-to-Binance-exposure mapping;
- USD-M funding-rate ingestion;
- Binance Future and Asset-characteristic validation;
- persisted quantity-step and versioned execution-term resolution;
- the linear USD-M funding formula and timing policy;
- the linear USD-M position valuation or variation-margin realization model;
- internal canonical-table resolution;
- Binance API, CLI, Job, and UI composition; and
- optional later actual-account funding ingestion and reconciliation.

The Universe remains connector-owned. CoinLore remains only a market-cap
provider. Neither Universe nor CoinLore participates in funding calculation.

## Implementation Plan

The implementation is intentionally phased at the upstream ownership boundary:

1. [x] Consume `ms-markets` 1.0.16 accounting, ledger, restart,
   lifecycle-model, execution-simulation, and read-projection contracts.
2. [x] Add unit tests for Binance funding sign, registered contract terms,
   settlement, NAV effects, and pre-execution event ordering through
   `PortfolioEngine.calculate_backtest(...)`.
3. [x] Add `BinancePerpetualFundingRateStorage` and SDK-managed migration
   `0011`.
4. [x] Add incremental USD-M funding ingestion and registered-Future
   validation.
5. [x] Add the connector-owned USD-M funding `PositionCashFlowModel` and
   internal canonical funding-source resolution.
6. [x] Consume the released upstream coordinated rebalance simulation that emits
   execution events from targets without reconstructing fills from weights
   ([MainSequenceMarkets issue #11](https://github.com/MainSequence-Markets/MainSequenceMarkets/issues/11)).
7. [x] Add compatibility `exposure_type` and `initial_nav` storage through
   connector migration `0012`.
8. [x] Supersede portfolio-owned mapping with first-class `DerivedUniverse` and
   `DerivedUniverseMapping` rows through migration `0015`; infer new Portfolio
   exposure from the signal's Derived Universe.
9. [x] Persist Binance quantity step and a stable execution-terms revision, then
   build one `InstrumentExecutionSpec` per economically required Future.
10. [x] Implement the explicit linear USD-M valuation/variation-margin policy
    and compose mapped signals, the existing rebalance strategy, simulated
    execution, funding inputs, and ledger publication through
    `PortfolioEngine.from_portfolio_configuration(...)` in the Binance Job.
11. [x] Expose ledger-derived state, cash-flow, weight, NAV, return, and
    attribution reads through pure projections. Consume upstream projection
    publishers when released; do not add connector-owned authoritative writers.
12. [x] Integrate configuration reads, capability responses, detailed preflight,
    Run submission, monitor/control fields, and ledger-result reads.
13. [ ] Add private account funding ingestion and reconciliation only under a
    separate implementation decision or explicit extension of this ADR.

Runtime code only attaches already-migrated tables. It does not register or
create storage dynamically. The connector must not vendor or copy the upstream
accounting package while waiting for a release.

## Implementation Status

Repository implementation is complete through migration `0016`. USD-M
registration persists quantity step and normalized terms revision; the
Derived-Universe Future signal feeds strategy-owned target-weight execution; canonical
daily marks drive pre-execution variation margin; Binance funding history drives
a separate pre-execution cash-flow model; and `PortfolioEngine` alone publishes
the authoritative ledger. The API derives state, cash flows, current executed
weights, normalized value/return history, and event attribution from that
ledger. Spot execution remains on the unchanged ADR 0013 path.

Deployment is a separate operational step. Apply this repository's migration
`0016` and ensure the shared backend contains the ms-markets portfolio-ledger
migration (upstream revision `0017`) before starting the API or Portfolio Job.
This local session could generate and validate the repository revision but
could not authenticate to verify or apply the live backend migration. The
shared rollout is tracked in
[MainSequenceMarkets issue #12](https://github.com/MainSequence-Markets/MainSequenceMarkets/issues/12).
