# ADR 0013: Universe-Backed Market-Cap Portfolios

- Status: Accepted (implemented)
- Date: 2026-09-10
- Amended: 2026-09-13
- Amended: 2026-10-04 by [ADR 0018](0018-workflow-declared-configuration-jobs.md): one
  workflow-declared Job per configuration kind replaces the dedicated Job per configuration.
  Runs select their configuration with `--configuration-uid`, configurations keep a `scheduled`
  flag instead of a `job_uid` link, and the API no longer accepts nested `job` settings. Where the
  Job ownership, signal execution lifecycle and HTTP sections below disagree, ADR 0018 applies.

## 2026-09-13 Amendment: Derived Universe Boundary

The original decision correctly separated signal, rebalance, Portfolio, and Job
ownership, but its base-currency-only signal identity was not sufficient for a
reusable Futures workflow. [ADR 0014](0014-binance-perpetual-funding-portfolio-accounting.md)
now defines the complete accounting path and this amendment establishes the
upstream instrument-selection boundary.

The preferred workflow is:

```text
AssetUniverse (market-cap currency ranking policy)
        |
        v
DerivedUniverse (target type, quote, derived membership, mapping)
        |
        v
Signal Configuration (Derived Universe UID)
        |
        v
target-Asset SignalWeights
        |
        v
Portfolio Configuration (valuation/accounting; no instrument translation)
```

`DerivedUniverse` is a connector-owned, user-relevant resource. It owns one
source `AssetUniverse`, `target_type` (`base_currency` or `usdm_perpetual`),
a required quote for Futures, one target `AssetCategory`, a lock, and persisted
source-currency-to-target-Asset mapping rows. Target cardinality is derived: the
connector checks every member selected by the source Universe against live
Binance USD-M exchange metadata and keeps every compatible active perpetual. It
does not backfill from currencies outside that source Universe.

New Signal Configurations reference `derived_universe_uid` and publish weights
directly on that Derived Universe's target Assets. The existing `universe_uid`
column remains populated with the source Universe only for legacy readability.
Its former unique constraint is replaced by a non-unique index because multiple
Derived Universes and signals may share a source ranking policy.

New Portfolio create/update contracts do not accept `exposure_type`. The
Portfolio infers its accounting path from the signal's Derived Universe and
validates that the valuation quote matches the Futures bridge. The stored
`exposure_type` column is retained only as a compatibility/execution cache for
existing rows. Portfolio preflight consumes persisted bridge mappings and must
not dynamically choose a Future.

Migration `0015` adds `DerivedUniverse`, `DerivedUniverseMapping`, and the
Signal Configuration relationship. Where the original ADR below describes one
signal per source Universe or a future downstream portfolio exposure mapping,
this amendment supersedes that text. Migration `0016` removes the redundant target-size column and derives cardinality from live eligibility.

## Context

[ADR 0012](0012-universe-configured-base-currency-market-cap.md) establishes
connector-owned `UniverseSource` and `AssetUniverse` resources and a
provider-neutral `BinanceMarketCapTS` table. Its rows are keyed by
Binance base-currency Assets such as `BTC__BINANCE`.

The current Binance portfolio path predates that design. It:

- starts from an `AssetCategory` identifier rather than an
  `AssetUniverse` UID;
- builds a transient portfolio configuration;
- derives historical market cap from price and a fixed supply anchor;
- uses a custom `BinanceMarketCapSignal` that requires `market_cap`,
  `price`, and `volume` in one table;
- executes with `ImmediateSignal`; and
- derives portfolio identity from the category name.

That path remains useful compatibility code, but it is not the target
architecture for observed CoinLore market caps.

The Alpaca connector has the desired resource and lifecycle structure:

- one durable Universe-backed Signal Configuration and a dedicated Job;
- one reusable Rebalance Configuration;
- one durable Portfolio Configuration and a dedicated Job;
- canonical `SignalWeightsStorage`, `PortfolioRebalanceStateStorage`,
  `PortfolioWeightsStorage`, and `PortfoliosStorage`; and
- separate signal observation, economic execution, valuation, and Job-run
  timestamps.

Binance adds one domain problem that Alpaca equities do not have. The
market-cap fact and portfolio weight belong to a base currency, while a
USDT-valued spot portfolio obtains prices from a quoted trading pair:

```text
market-cap Asset       BTC__BINANCE
signal/held Asset      BTC__BINANCE
valuation quote Asset  USDT__BINANCE
source price Asset     BTC/USDT__BINANCE
```

The architecture must preserve those identities rather than relabeling a
`BTC/USDT` observation as a market price for `BTC__BINANCE`.

The installed target versions used by this decision are Main Sequence 8.1.9
and `ms-markets` 1.0.14.

## Verified Alpaca reference

This decision was checked against the clean `main` checkout of
[`mainsequence-projects/alpaca-connectors`](https://github.com/mainsequence-projects/alpaca-connectors)
at commit `d0ff1a42aabc621c61fd009ceffd517d829ceca8` and against the installed
`ms-markets` 1.0.14 portfolio implementation.

The Alpaca code confirms these reusable boundaries:

- `PortfolioRebalanceConfigurationTable` owns only persisted-calendar
  execution semantics;
- `AlpacaETFPortfolioConfigurationTable` owns calculation inputs and nullable
  links to one canonical Portfolio and one dedicated Job;
- Job settings are accepted as a nested API input but are written only to the
  Main Sequence Job;
- a Portfolio Job resolves its configuration through
  `JOB_RUN_UID -> Job.uid -> configuration.job_uid` and receives no business
  arguments;
- portfolio execution requires an already-published signal and does not
  re-extract the Universe or rerun raw bars;
- the graph explicitly updates persistent interpolation, calendar events,
  rebalance state, executed weights, and portfolio values; and
- the public resources are `/v1/signal-jobs`,
  `/v1/portfolio-rebalance-configurations`, and
  `/v1/portfolio-configurations`, with collection, discovery, detail, CRUD,
  Run, run-history, and signal-observation operations.

The current Alpaca Signal Job configuration still persists desired schedule,
compute, enabled, and lifecycle projection fields. Alpaca's accepted portfolio
ownership ADR identifies that as legacy duplication to remove. Binance does
not copy that inconsistency: its Signal and Portfolio Configuration tables
store business intent plus `job_uid`, while the Job and JobRun remain the
authoritative operational records.

## Decision

Build the Binance portfolio workflow with the same durable Signal,
Rebalance, Portfolio, and Job boundaries as Alpaca, while using Binance
Universes and the observed base-currency market-cap table.

The central dependency graph is:

```text
UniverseSource(market_cap)
        |
        v
AssetUniverse ------------------------------+
        |                                    |
        v                                    v
BaseCurrencyMarketCap updater     current base-currency membership
        |                                    |
        +------------------+-----------------+
                           v
              BinanceUniverseMarketCapSignal
                           |
                           v
              canonical SignalWeightsStorage
                           |
                           +------------------------------+
                                                          |
AssetUniverse -> base currencies                          |
        |                                                 |
valuation quote Asset = USDT__BINANCE                     |
        |                                                 |
        v                                                 |
BTC__BINANCE -> BTC/USDT__BINANCE                         |
        |                                                 |
registered Binance bars -> InterpolatedPrices             |
        |                                                 |
        v                                                 v
PortfolioValuationResolver                    persisted calendar events
        |                                                 |
        +--------------------------+----------------------+
                                   v
                         CalendarEventSignal
                                   |
                                   v
                         PortfolioRebalance
                                   |
                                   v
                         PortfolioWeights
                                   |
                                   v
                         PortfoliosDataNode
```

The signal has an explicit market-cap dependency. The quote transformation is
owned by portfolio valuation, not by signal production. This allows one
market-cap signal to feed separate USDT-, USDC-, or other quote-valued
portfolios without creating different signal identities.

No Universe resource or lifecycle is moved into `ms-markets`. The connector
continues to own `UniverseSource`, `AssetUniverse`, and their services.

## Alpaca parity and Binance substitutions

Parity means the same resource boundaries, lifecycle, canonical portfolio
graph, API envelopes, and Job ownership. It does not mean copying
provider-specific fields that have no Binance meaning.

| Concern | Alpaca reference | Binance decision |
| --- | --- | --- |
| Universe-backed signal | ETF holdings Universe plus runtime account | Market-cap Universe plus the connector's single canonical market-cap dataset |
| Signal output | Canonical `SignalWeightsStorage` | Canonical `SignalWeightsStorage` |
| Rebalance definition | Reusable persisted-calendar configuration | Same fields and validation, with `CRYPTO_24_7` default instead of `NYSE` |
| Price dependency | Durable Alpaca Bars Configuration | Durable Binance Bars Configuration that resolves shared storage internally |
| Held asset | Equity Asset | Base-currency Asset |
| Price instrument | Same equity Asset | Direct `BASE/QUOTE` Binance spot Asset |
| Valuation denomination | Implied by the equity price source | Explicit `valuation_quote_asset_uid`, initially supporting USDT |
| Portfolio graph | Interpolation -> calendar event -> rebalance -> weights -> valuation | Same canonical graph, with the existing Binance valuation resolver mapping base currencies to pairs |
| Operational execution | One dedicated Job per Signal/Portfolio Configuration | Same one-to-one Job relationship and argument-free JobRun entrypoints |
| HTTP structure | Signal, rebalance, and portfolio resources | Same routes and envelopes, plus a Binance-specific read-only portfolio preflight |

Binance therefore reuses the Alpaca structure without recreating canonical
`ms-markets` portfolio storage or execution machinery. The only new producer
logic is the connector-owned market-cap signal; the only new portfolio-domain
logic is strict quote-aware valuation routing and preflight.

## Market-cap signal configuration

Add a connector-owned
`BinanceMarketCapSignalConfigurationTable`. One row is one durable
definition of a Universe-backed market-cap signal.

| Field | Contract |
| --- | --- |
| `uid` | Stable configuration UID and primary key |
| `name` | Human-readable name |
| `description` | Optional operator-facing description |
| `universe_uid` | Unique FK to `AssetUniverseTable.uid`, `RESTRICT` on delete |
| `weighting_method` | Initially and exclusively `market_cap` |
| `maximum_forward_fill_seconds` | Positive maximum signal validity; default 172,800 seconds |
| `job_uid` | Nullable unique UID of the dedicated Main Sequence Job |
| `created_at` | Creation timestamp |
| `updated_at` | Last update timestamp |

The MetaTable must index `name`, `universe_uid`, and `job_uid`.
`BaseCurrencyMarketCapStorage` is the one canonical market-cap table for the
project. Its storage class resolves the registered TimeIndexMetaTable
internally; the signal configuration does not store or accept a table UID.

`universe_uid`, `weighting_method`, and `maximum_forward_fill_seconds` are immutable after
the first signal observation or after a Portfolio Configuration references
the Signal Configuration. Changing signal semantics requires a new
configuration and therefore a new signal UID. Human metadata and the Job
relationship may change without changing signal identity.

The signal configuration must not copy:

- CoinLore or another provider name;
- `top_n`, denomination, or stablecoin policy;
- category UID or a static Asset list;
- valuation quote Asset;
- Binance price-pair identifiers;
- Job schedule, compute, image, deployment, or JobRun state; or
- signal observations.

The Universe owns selection. The selected market-cap table owns observations.
The Portfolio Configuration owns valuation currency. The Job owns operational
execution.

## Signal identity and calculation

Implement a connector-owned
`BinanceUniverseMarketCapSignal(SignalWeights)`. It writes to the canonical
`SignalWeightsStorage`; it does not create a Binance-specific signal storage
table.

Its serialized signal identity contains:

```text
universe_uid
weighting_method
maximum_forward_fill_seconds
```

Human names and `job_uid` are excluded. The final `signal_uid` is derived
from the concrete signal class plus that semantic configuration.

The derived `signal_uid` is not copied into the connector configuration row.
Configuration create/reconcile reconstructs the signal and upserts its
`SignalMetadataTable` row before a Job can publish weights. This follows the
Alpaca `_ensure_signal_metadata` boundary and satisfies the canonical
`SignalWeightsStorage.signal_uid -> SignalMetadataTable.signal_uid` foreign
key. The API may project the derived signal UID in responses.

The node exposes:

```text
dependencies()
  -> market_cap_source: TimeIndexTableRef.from_uid(
       BaseCurrencyMarketCapStorage.get_time_index_meta_table().uid
     )
```

When the matching market-cap updater instance is already present in a run
graph, that instance is injected instead of constructing a second reader.
This is a runtime dependency, not serialized duplicate business
configuration.

For every complete market-cap observation batch:

```text
signal_weight(asset, t)
  = market_cap(asset, t)
    / sum(market_cap(all current Universe members, t))
```

The calculation must:

1. resolve the unlocked Universe and its current category membership;
2. require every member to be an Asset of type `currency`;
3. read only `market_cap` from the configured TimeIndexMetaTable;
4. accept only a timestamp containing a complete current-Universe batch;
5. require finite, non-negative values and a strictly positive total;
6. publish the market-cap observation timestamp unchanged;
7. publish one row for every current member, including explicit zero weights;
8. include zero-weight rows for Assets present in the previous signal
   observation but removed from the current Universe, so portfolios can
   liquidate them; and
9. reject incomplete or ambiguous batches rather than silently dropping
   Assets and renormalizing the remainder.

The new signal intentionally does not use the existing contributed
`MarketCap` calculation because that implementation also requires price,
volume, ATVR, and trading-frequency inputs. Version one is a pure
market-cap-proportional signal. Universe selection already owns `top_n`.

## Signal execution lifecycle

Signal execution follows the Alpaca one-configuration/one-Job pattern:

1. resolve `JOB_RUN_UID -> Job.uid -> Signal Configuration.job_uid`;
2. reconstruct the configured signal and require its registered
   `SignalMetadataTable` row;
3. require an unlocked Universe and enabled Universe source;
4. execute the ADR 0012 Universe Run service once, producing the current
   membership and one complete market-cap batch;
5. reuse the prepared market-cap plan and exact observation timestamp;
6. run `BinanceUniverseMarketCapSignal` without a second provider request;
7. publish a complete canonical signal observation; and
8. return the source, Universe, category, canonical market-cap dataset identifier, signal UID,
   observation timestamp, and row counts.

A direct Universe Run continues to own only Universe membership and
market-cap publication. It does not discover or run every downstream signal.
The Signal Job is the scheduled composition boundary.

Manual and scheduled Signal JobRuns receive no business arguments. Deleting a
Signal Configuration deletes its dedicated Job after dependency checks but
retains previously published canonical signal observations.

## Quote and valuation transformation

### Separation of identities

For a USDT-valued spot portfolio:

```text
Universe member               BTC__BINANCE
market-cap row                BTC__BINANCE
signal-weight row             BTC__BINANCE
portfolio-weight row          BTC__BINANCE
valuation quote               USDT__BINANCE
persisted source-price row    BTC/USDT__BINANCE
```

The portfolio holds the base currency. The quoted spot pair is the observable
price instrument, not the held Asset.

Extend and reuse the existing `PortfolioValuationResolver`; do not create a
second routing abstraction. The resolver derives:

```text
held base Asset + valuation quote Asset + Binance spot convention
  -> registered source-price Asset
```

For example:

```text
BTC__BINANCE + USDT__BINANCE
  -> BTC/USDT__BINANCE
```

The resolver reads persisted prices under the spot-pair identifier and aligns
them to base-currency holdings only inside portfolio calculation.

This shape is forbidden in market-price storage:

```text
(asset_identifier=BTC__BINANCE, close=<BTC/USDT close>)
```

It would attach a pair observation to the wrong Asset. It is valid for
`PortfolioWeightsStorage.price_current` to retain the aligned USDT price
beside the held `BTC__BINANCE` weight because that table is a portfolio
calculation result, not a market-price table.

### USD market caps and USDT valuation

CoinLore market caps are in USD. Version one does not convert them to USDT
before normalization. A common USD-to-USDT multiplier cancels from
proportional weights:

```text
(market_cap_usd_i * usd_to_usdt)
--------------------------------
sum(market_cap_usd_j * usd_to_usdt)

= market_cap_usd_i / sum(market_cap_usd_j)
```

The portfolio NAV is nevertheless denominated in USDT because valuation uses
`BASE/USDT` prices. If a later signal introduces absolute capitalization
thresholds, mixed denominations, or non-proportional currency-sensitive
rules, it must declare an explicit FX dependency. That behavior is outside
version one.

### Quote Asset as a constituent

If `USDT__BINANCE` itself is a Universe member, there is no
`USDT/USDT` market. The resolver treats the quote Asset as a unit-valued
cash holding inside the in-memory valuation frame:

```text
USDT__BINANCE -> 1 USDT
```

It adds that value only at real valuation-source timestamps produced by other
eligible pair observations. It must not persist a synthetic USDT market-price
series or invent timestamps. A portfolio whose positive signal scope contains
only the quote Asset has no external valuation clock and is rejected in
version one.

### Missing and inactive pairs

Every non-quote Asset with a positive signal weight must resolve to one active
direct Binance `BASE/QUOTE` spot Asset with matching
`BinanceAssetCharacteristics`.

Version one does not:

- silently remove an unpriceable Asset;
- renormalize after a price-route failure;
- invert a `QUOTE/BASE` pair;
- route through an intermediate currency; or
- substitute a perpetual future.

### Currency and futures examples

A Top-10 currency portfolio valued in USDT uses the following configuration boundary:

```text
UniverseSource(top_n=10, excluded_currency_symbols=[...])
  -> AssetUniverse(currency members)
  -> MarketCap Signal(currency weights)
  -> Portfolio(valuation_quote_asset_uid=USDT__BINANCE)
  -> spot price routes such as BTC/USDT__BINANCE
```

The Universe has no quote currency because market capitalization selects currencies, not markets.
The portfolio supplies USDT only as the valuation quote.

A Top-10 USD-M perpetual portfolio may reuse the same Universe and Signal, but needs an explicit
downstream exposure mapping:

```text
currency weight BTC__BINANCE + exposure=usdm_perpetual + quote=USDT__BINANCE
  -> held contract BTC/USDT__BINANCE_FUTURES
```

That mapping is outside version one. The current preferred API must reject or omit that choice
rather than silently turning currency weights into futures exposure. The legacy category-based
portfolio workflow remains the available futures path until a dedicated exposure contract is
designed and implemented.

Preflight returns the exact missing or inactive pair registrations. Operators
use the existing Binance asset-registration workflow before a Portfolio Job
can run.

## Portfolio rebalance configuration

Add a connector-owned `PortfolioRebalanceConfigurationTable` matching the
current Alpaca calculation contract:

| Field | Contract |
| --- | --- |
| `uid` | Stable configuration UID |
| `name` and `description` | Human-facing metadata |
| `strategy` | Initially `calendar_event_signal` only |
| `calendar_identifier` | Persisted calendar identifier; default `CRYPTO_24_7` |
| `session_label` | Persisted session label |
| `rebalance_event` | `market_open` or `market_close` |
| `event_offset_seconds` | Signed offset from the persisted event |
| `rebalance_cadence` | `every_session` or `weekly` |
| `rebalance_weekday` | Integer 0 through 6 |
| `created_at` and `updated_at` | Audit timestamps |

The default is the persisted `CRYPTO_24_7` regular-session close, zero
offset, every session. The Job schedule controls when computation is
attempted; it never becomes the economic rebalance timestamp.

`ImmediateSignal`, `TimeWeighted`, and `VolumeParticipation` are not
public choices in version one. The graph uses the released
`CalendarEventSignal` and canonical `PortfolioRebalance`.

## Binance Bars Configuration

Add a connector-owned `BinanceBarsConfigurationTable` and expose it at
`/v1/market-data/bar-configurations`, matching Alpaca's domain-resource
boundary. A user selects this configuration; no API, CLI, or UI flow accepts a
bars TimeIndexMetaTable UID.

Version one supports the existing shared `trade_time` / `1d` Binance bars
profile. The pair `(bar_kind, frequency_id)` deterministically resolves
`trade_time_bars_storage("1d")`, whose registered TimeIndexMetaTable UID is an
internal execution detail. The Bars Configuration stores `uid`, `name`,
`description`, `enabled`, `bar_kind`, `frequency_id`, `created_at`, and
`updated_at`; it stores no physical or platform table UID.

This differs from Alpaca only where provider semantics differ: Binance bars
storage is a shared multi-asset dataset, while the Portfolio's signal Universe
plus valuation quote determine which `BASE/QUOTE` rows are required.

## Portfolio configuration

Add a connector-owned
`BinanceMarketCapPortfolioConfigurationTable`. One row is one durable
analytical portfolio definition.

| Field | Contract |
| --- | --- |
| `uid` | Stable configuration UID and primary key |
| `name` | Human-readable portfolio name |
| `description` | Optional analytical description |
| `signal_configuration_uid` | FK to `BinanceMarketCapSignalConfigurationTable.uid`, `RESTRICT` |
| `bars_configuration_uid` | FK to `BinanceBarsConfigurationTable.uid`, `RESTRICT` |
| `rebalance_configuration_uid` | FK to `PortfolioRebalanceConfigurationTable.uid`, `RESTRICT` |
| `valuation_quote_asset_uid` | FK to `AssetTable.uid`, `RESTRICT` |
| `upsample_frequency_id` | Initially `1d` |
| `intraday_bar_interpolation_rule` | Initially `ffill` |
| `valuation_column` | Initially `close`, but stored explicitly |
| `valuation_maximum_staleness_seconds` | Positive bounded as-of tolerance |
| `fail_on_missing_prices` | Strict by default |
| `commission_fee` | Non-negative turnover fee |
| `portfolio_uid` | Nullable unique FK to `PortfolioTable.uid`, `SET NULL` |
| `job_uid` | Nullable unique dedicated Main Sequence Job UID |
| `created_at` and `updated_at` | Audit timestamps |

The selected Bars Configuration resolves its registered shared bars table
internally. Execution then uses the resolved UID with
`TimeIndexTableRef.from_uid(...)`; this UID is never a user input or a field on
the Portfolio Configuration. Its published cadence must be compatible with the
interpolation configuration.

The Portfolio Configuration must not copy:

- Universe UID or category UID already owned by the Signal Configuration;
- provider, `top_n`, stablecoin policy, or market-cap observations;
- a static base-to-pair mapping;
- signal weights, interpolated prices, portfolio weights, or portfolio values;
- Job schedule, compute, image, deployment, Environment, or JobRun state; or
- an optional published Index identity.

The valuation quote Asset is a required FK and must resolve to an Asset of type
`currency`. Changing it creates a different Portfolio Configuration and
portfolio identity.

## Portfolio identity

Materialize one canonical `PortfolioTable` row with:

```text
unique_identifier =
  BINANCE_MCAP_PORTFOLIO__<PORTFOLIO_CONFIGURATION_UID_WITHOUT_HYPHENS>

calendar_uid =
  resolved CRYPTO_24_7 Calendar.uid
```

`PortfolioTable.uid` is the relational identity used by account target
allocations. Canonical storage uses
`PortfolioTable.unique_identifier` as `portfolio_identifier`.

The configuration UID makes portfolios with different signal, quote,
rebalance, valuation, or fee settings distinct without encoding mutable names
into identity. Version one does not create a published `Index` automatically.

After a successful run, `PortfoliosDataNode.run(update_pointers=True)`
updates the canonical signal, weights, and portfolio DataNode pointers. The
project Portfolio Configuration stores only the resulting `portfolio_uid`
relationship.

## Portfolio execution graph

Portfolio execution requires an already-published signal. It does not run
CoinLore, Universe materialization, market-cap publication, signal
publication, or raw Binance bars as hidden side effects.

The resolved graph is:

```text
configured SignalWeights reference ----------------------+
                                                           |
persisted CRYPTO_24_7 Calendar                             |
  -> PortfolioCalendarEvents                              |
  -> CalendarEventSignal                                  |
  -> PortfolioRebalance ----------------------------------+
                                                           |
Binance Bars Configuration -> resolved TimeIndexTableRef   |
  -> persistent InterpolatedPrices                         |
  -> PortfolioValuationResolver(BASE -> BASE/QUOTE) -------+
                                                           |
                                                           v
                                                   PortfolioWeights
                                                           |
                                                           v
                                                   PortfoliosDataNode
```

The Portfolio Job explicitly updates:

1. persistent interpolation;
2. persisted calendar events;
3. canonical rebalance state;
4. executed portfolio weights; and
5. portfolio valuation with `update_pointers=True`.

The latest signal at or before each configured calendar event is eligible only
within `maximum_forward_fill_seconds`. Valuation uses the latest actual
source observation within
`valuation_maximum_staleness_seconds`. Neither policy creates an economic
timestamp.

Portfolio history starts at the first observed market-cap signal. The old
return-anchored market-cap table is not used to fabricate earlier signal
history.

## Job ownership

Each Signal Configuration and Portfolio Configuration has at most one
dedicated Main Sequence Job. Each such Job executes exactly one configuration.

Project configuration rows own calculation intent and only the nullable
`job_uid` relationship. The Main Sequence Job is the sole owner of:

- execution path;
- interval or crontab schedule and IANA timezone;
- CPU, memory, GPU, spot, and maximum runtime;
- image and automatic deployment; and
- schedule attachment or pause state.

JobRun owns status, timestamps, exact image and commit, logs, and failures.
Create/update API requests may nest `job` settings for convenience, but
services write every field only to its authoritative owner. Detail responses
compose configuration rows with live Job and JobRun reads.

Manual and scheduled JobRuns carry no Universe, quote, table, or portfolio
arguments. They resolve the configuration through their Job UID.

## HTTP API

Use the same public resource structure as Alpaca and the shared
`msm.api.http` collection, discovery, preflight, operation, and error
machinery.

Signal resources:

```text
GET|POST /v1/signal-jobs
GET       /v1/signal-jobs/discovery
GET|PATCH|DELETE /v1/signal-jobs/{configuration_uid}
POST      /v1/signal-jobs/{configuration_uid}/actions/run
POST      /v1/signal-jobs/{configuration_uid}/actions/pause
POST      /v1/signal-jobs/{configuration_uid}/actions/resume
POST      /v1/signal-jobs/{configuration_uid}/actions/reconcile
GET       /v1/signal-jobs/{configuration_uid}/runs
GET       /v1/signal-jobs/{configuration_uid}/observations
```

Rebalance resources:

```text
GET|POST /v1/portfolio-rebalance-configurations
GET      /v1/portfolio-rebalance-configurations/discovery
GET|PATCH|DELETE
         /v1/portfolio-rebalance-configurations/{configuration_uid}
```

Portfolio resources:

```text
GET|POST /v1/portfolio-configurations
GET      /v1/portfolio-configurations/discovery
GET|PATCH|DELETE /v1/portfolio-configurations/{configuration_uid}
POST      /v1/portfolio-configurations/{configuration_uid}/actions/preflight
POST      /v1/portfolio-configurations/{configuration_uid}/actions/run
GET       /v1/portfolio-configurations/{configuration_uid}/runs
```

Operation resources:

```text
GET       /v1/operations/job-runs/{job_run_uid}
```

Run actions return this owned status URL so clients can observe terminal
state, logs, image, commit, and sanitized failure details without relying on
raw platform JobRun access.

Preflight is read-only. It resolves the Signal Configuration, unlocked Universe,
quote Asset, required direct spot pairs, bars table contract and coverage,
interpolation storage, Calendar, and latest signal observations. It returns
all blockers in one response and performs set-based reads.

Portfolio detail composes:

- Signal Configuration and resolved signal UID;
- Universe and current member count;
- quote Asset and resolved pair routes;
- bars and interpolated-price table identities;
- Rebalance Configuration;
- live Job settings and recent JobRuns;
- canonical Portfolio and Calendar identity; and
- bounded portfolio history and transparent performance statistics.

The API does not run producer logic inside read handlers.

## CLI

Provide API-equivalent commands:

```text
binance-connectors signal-job list|get|create|update|delete
binance-connectors signal-job run|pause|resume|reconcile
binance-connectors signal-job runs|observations

binance-connectors portfolio-rebalance list|get|create|update|delete

binance-connectors portfolio list|get|create|update|delete
binance-connectors portfolio preflight <CONFIGURATION_UID>
binance-connectors portfolio run <CONFIGURATION_UID>
binance-connectors portfolio runs <CONFIGURATION_UID>

binance-connectors portfolio prepare-interpolated-prices
binance-connectors portfolio prepare-interpolated-prices --check-only
```

Commands emit machine-readable JSON when requested. Mutation commands make
their side effects explicit. The interpolation preparation command remains a
migration/operator workflow; normal Portfolio Jobs never create schema.

## Migration plan

After ADR 0012 is implemented, add these project models to the existing
migration provider in dependency order:

1. `BinanceMarketCapSignalConfigurationTable`;
2. `PortfolioRebalanceConfigurationTable`; and
3. `BinanceMarketCapPortfolioConfigurationTable`.

Register dependencies on `AssetUniverseTable`, `AssetTable`, and
`PortfolioTable` in the provider metadata. Add scopes for
`portfolio-configurations` and the existing aggregate `all` scope.

Generate the next revision only after confirming the actual provider head.
Do not hard-code a revision number based on the proposed ADR sequence.

The migration creates only connector-owned configuration tables, indexes,
checks, and foreign keys. Canonical `ms-markets` portfolio tables remain
package-owned. Dynamic `InterpolatedPrices` tables continue through the
existing migration-first preparation helper.

No legacy category-based configuration is auto-converted because it has no
durable source row from which to recover a Universe UID. Existing portfolio
rows and historical tables remain untouched.

## Implementation plan

### Phase 1: durable configurations

1. Add the Signal, Rebalance, and Portfolio Configuration models and row
   services.
2. Add their migration provider metadata and revision.
3. Implement relational reference validation and set-based list/detail reads.
4. Implement Job linkage without copying Job-owned operational state.

### Phase 2: Universe-backed market-cap signal

1. Implement `BinanceUniverseMarketCapSignal` on canonical
   `SignalWeightsStorage`.
2. Bind its explicit `BinanceMarketCapTS` dependency.
3. Implement complete-batch validation, proportional normalization, signal
   progress, and removed-member zero weights.
4. Compose Universe Run and signal publication in the Signal Job without
   duplicate CoinLore extraction.
5. Add bounded observation reads keyed by the resolved signal UID.

### Phase 3: quote-aware valuation

1. Extend the existing `PortfolioValuationResolver` to resolve
   base-currency holdings to direct `BASE/QUOTE` Binance spot Assets.
2. Add the quote-Asset unit-value branch without persisting synthetic market
   prices.
3. Add strict preflight for Asset types, characteristics, pair activity, bar
   coverage, and interpolation compatibility.
4. Keep source bars keyed by pair Asset and calculated portfolio weights keyed
   by base-currency Asset.

### Phase 4: canonical portfolio graph

1. Resolve existing signal observations and a registered bars
   `TimeIndexTableRef`.
2. Build persistent `InterpolatedPrices`.
3. Use persisted `PortfolioCalendarEvents`, `CalendarEventSignal`,
   `PortfolioRebalance`, `PortfolioWeights`, and
   `PortfoliosDataNode` from `ms-markets` 1.0.14.
4. Upsert `PortfolioTable` from Portfolio Configuration identity.
5. Run each non-producer stage explicitly and update canonical pointers.

### Phase 5: API, CLI, and Jobs

1. Add Alpaca-compatible collections, discovery, detail, lifecycle, run, and
   observation/history endpoints.
2. Add equivalent CLI commands and JSON output.
3. Add dedicated no-business-argument Signal and Portfolio Job entrypoints.
4. Compose live Job state into API responses without persisting duplicates.

### Phase 6: compatibility migration

1. Keep the current category-based command available under a clearly marked
   legacy path.
2. Direct new workflows to Universe UID and durable configuration resources.
3. Route all new signal workflows through the one canonical market-cap table;
   never register a second observed-market-cap table.
4. Remove the legacy category-based producer only in a later accepted ADR
   after callers and stored workflows have migrated.

## Test plan

Unit and contract tests must prove:

- one Signal Configuration per Universe and one dedicated Job per
  configuration;
- no Job schedule or compute fields exist in project configuration tables;
- the signal declares the exact market-cap TimeIndex dependency;
- Signal Metadata is registered before canonical signal weights are
  published;
- the connector configuration derives rather than persists a duplicate
  `signal_uid`;
- signal identity changes when semantic source or validity configuration
  changes, but not when name or Job changes;
- pure market-cap weights sum to one for a valid complete batch;
- missing members, invalid values, duplicate coordinates, and zero totals
  fail;
- removed Universe members receive explicit zero weights;
- market-cap timestamps pass unchanged into signal observations;
- USD-to-USDT conversion is not applied to proportional signal weights;
- `BTC__BINANCE` resolves to `BTC/USDT__BINANCE` for USDT valuation;
- source prices remain persisted under pair Assets;
- signal and portfolio weights remain keyed by base-currency Assets;
- the quote Asset receives unit value only in memory at real source
  timestamps;
- missing, inactive, inverse-only, or cross-only pair routes block execution;
- CalendarEventSignal uses persisted `CRYPTO_24_7` events;
- stale signals and stale valuations obey separate bounds;
- the Portfolio Job does not run CoinLore, Universe Run, the signal producer,
  or raw bars;
- portfolio progress is scoped by
  `PortfolioTable.unique_identifier`;
- `update_pointers=True` links the canonical DataNodes; and
- existing category-based portfolio tests remain green during transition.

## Implementation status

Implemented in revision `0007` with connector-owned Signal, Rebalance, and Portfolio Configuration MetaTables; canonical `SignalWeightsStorage`, rebalance, weights, and portfolio DataNodes remain owned by `ms-markets`. The FastAPI and CLI surfaces, dedicated argument-free Job entrypoints, read-only preflight, direct base-to-quote valuation resolver, persistent interpolation preparation, and `--check-only` verification path are present.

Local acceptance verified migration head `0007`, active runtime attachment for all three configuration MetaTables, API route construction, signal identity and dependency behavior, and automated tests. No live Signal or Portfolio Configuration, scheduled Job, provider extraction, portfolio history, image, ResourceRelease, or deployment was provisioned as part of implementation; the data-producing acceptance checks below remain operator-run checks.

## Live acceptance criteria

The implementation is complete only when:

1. all new connector MetaTables migrate and attach normally;
2. a Signal Configuration can be created for an unlocked market-cap Universe;
3. the Signal Configuration resolves to a registered canonical Signal
   Metadata row before weights are published;
4. a Signal Job performs one CoinLore extraction, refreshes the Universe,
   publishes one complete market-cap batch, and publishes one proportional
   signal observation at the same timestamp;
5. signal observations are stored in canonical
   `SignalWeightsStorage` under base-currency identifiers;
6. a Portfolio Configuration can select that signal, registered Binance bars,
   a Rebalance Configuration, and `USDT__BINANCE`;
7. preflight resolves every required `BASE/USDT` Asset or returns explicit
   blockers without writes;
8. a Portfolio Job produces canonical rebalance state, base-currency
   portfolio weights, and USDT-valued portfolio history;
9. persisted market prices remain keyed by `BASE/USDT` Assets;
10. a second run with no new signal, calendar event, or valuation observation
   produces an empty incremental update;
11. changing the quote Asset creates a distinct portfolio identity while
    retaining the same signal UID; and
12. API and CLI lifecycle behavior matches the Alpaca resource structure.

## Consequences

Positive consequences:

- Binance and Alpaca share the same user-facing portfolio lifecycle.
- Universe selection, market-cap production, signal generation, execution,
  valuation, and scheduling each have one owner.
- One market-cap signal can serve multiple valuation quotes.
- The observed market-cap table remains narrow and provider-neutral.
- The implementation reuses canonical `ms-markets` signal and portfolio
  storage and execution stages.
- Existing Binance registration, bars, interpolation, calendar, and valuation
  routing code is extended rather than recreated.

Costs and trade-offs:

- three connector configuration MetaTables and two dedicated Job workflows
  are added;
- quote routing needs strict pair availability and bar-coverage preflight;
- changing Universe membership requires explicit zero-weight liquidation rows;
- first history begins with observed market-cap data rather than reconstructed
  history; and
- direct-pair-only valuation limits version one but avoids hidden FX policy.

## Not claimed by this ADR

- No automatic provisioning or execution of a production Signal or Portfolio Configuration.
- No upstreaming of Universe resources into `ms-markets`.
- No new generic portfolio engine or canonical storage tables.
- No price, volume, or liquidity filters in the version-one market-cap signal.
- No inverse-pair, cross-currency, or perpetual-futures valuation.
- No automatic registration of missing spot pairs during a read or Portfolio
  Job.
- No synthetic historical market-cap or signal backfill.
- No destructive migration of the existing market-cap portfolio path.
- No production schedule, image, release, or deployment.
