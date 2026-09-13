# ADR 0012: Universe-Configured Base-Currency Market-Cap Observations

- Status: Accepted
- Date: 2026-09-10

## Context

The connector already uses `AssetCategoryTable` membership as an informal
universe, but a category does not preserve the configuration that produced its
members. It therefore cannot independently express source identity, lifecycle,
preview, locking, or a reproducible refresh operation.

The Alpaca connector solves this with two connector-owned resources:

- a `UniverseSource`, which stores the selection recipe; and
- an `AssetUniverse`, which links one source to one materialized
  `AssetCategoryTable`.

This connector should use the same structure and API shape. The first source
kind will rank crypto base currencies by current market capitalization, with
CoinLore as the first provider.

Binance asset registration already distinguishes:

- base currencies such as `BTC__BINANCE`, registered as `currency`;
- spot pairs such as `BTCUSDT__BINANCE`, registered as spot instruments; and
- perpetual futures, registered as futures.

Market capitalization belongs to the base currency, not to a trading pair or
perpetual future. A universe selected by market capitalization must therefore
materialize base-currency assets.

The repository also has `BinanceMarketCapStorage`, a historical estimate that
is derived from returns and stores `market_cap`, `price`, and `volume`. The
observed market-cap dataset proposed here has different provenance and a
narrower schema. It must not silently replace or mutate that existing table.

## Decision

Add connector-owned `UniverseSource` and `AssetUniverse` MetaTables, following
the Alpaca connector's resource boundaries and HTTP API structure.

Neither resource is proposed for upstream `ms-markets`. They remain
connector-owned application resources. This ADR only reuses the shared
`ms-markets` Asset, AssetCategory, HTTP, MetaTable, and DataNode APIs.

Add a provider-neutral market-cap TimeIndexMetaTable and an
`AssetTimestampedDataNode` updater configured by
`BaseCurrencyMarketCapConfig(universe_uid=...)`.

Strictly speaking, a TimeIndexMetaTable does not consume runtime
configuration. The updater consumes the Universe configuration, resolves the
linked category, and writes the selected observations to the table.

```text
UniverseSource
  source_kind=market_cap
  provider=coinlore
  top_n, denomination, stablecoin policy
          |
          v
AssetUniverse(source_uid, asset_category_uid, is_locked)
          |
          v
AssetCategory members
  BTC__BINANCE, ETH__BINANCE, ...
          |
          v
BaseCurrencyMarketCapConfig(universe_uid)
          |
          v
CoinLoreBaseCurrencyMarketCap updater
          |
          v
BinanceMarketCapTS
  (time_index, asset_identifier) -> market_cap
```

## Universe source contract

Create a project-owned MetaTable with the logical model name
`UniverseSourceTable` and physical concept `universe_source`.

The initial contract contains:

| Field | Meaning |
| --- | --- |
| `uid` | Stable source UID and primary key |
| `name` | Human-readable source name |
| `source_kind` | Selection algorithm; initially `market_cap` |
| `provider` | Extraction provider; initially `coinlore` |
| `top_n` | Number of ranked base currencies to select |
| `denomination` | Market-cap denomination; initially `USD` |
| `exclude_stablecoins` | Whether the source excludes the maintained stablecoin set |
| `excluded_currency_symbols` | Explicit currency symbols to exclude before selecting the final Top-N |
| `enabled` | Whether previews and runs are permitted |
| `created_at` | Creation timestamp |
| `updated_at` | Last update timestamp |

The table must:

- index `source_kind`, `provider`, and `enabled`;
- reject invalid `top_n` values;
- enforce semantic uniqueness across the algorithm, provider, Top-N,
  denomination, stablecoin policy, and normalized explicit exclusion set;
- keep provider paging, endpoint, retry, timeout, and scan limits out of the
  source's business identity; and
- make semantic fields immutable after an `AssetUniverse` links the source.
  `name` and `enabled` remain mutable.

The source intentionally contains no spot/future family or quote currency. It
selects ranked base currencies. Whether a selected currency has a usable
Binance spot or derivative instrument is a concern of the downstream price or
portfolio consumer.

## Asset universe contract

Create a project-owned MetaTable with the logical model name
`AssetUniverseTable` and physical concept `asset_universe`.

The contract contains:

| Field | Meaning |
| --- | --- |
| `uid` | Stable Universe UID and primary key |
| `source_uid` | Unique FK to `UniverseSourceTable.uid`, `RESTRICT` on delete |
| `asset_category_uid` | Unique FK to `AssetCategoryTable.uid`, `RESTRICT` on delete |
| `is_locked` | Whether planning, materialization, and new signal calculation are blocked |
| `created_at` | Creation timestamp |
| `updated_at` | Last update timestamp |

Universe creation must:

1. generate the Universe UID;
2. create an empty internal category with an identifier such as
   `BINANCE__UNIVERSE__<UNIVERSE_UID>`;
3. create the `AssetUniverse` link; and
4. perform no provider extraction or asset registration.

The source UID, Universe UID, and category UID are three distinct identities.
Source configuration and lifecycle state must never be copied into
`AssetCategoryTable.metadata_json`.

## Universe lifecycle

### Preview

Source preview is read-only. It fetches and validates provider data, resolves
what is already registered, and reports:

- selected symbols and market caps;
- resolved asset identifiers;
- assets that would be registered;
- exclusions and collisions; and
- blockers that would prevent execution.

Preview must not create Assets, categories, memberships, or market-cap rows.

### Creation

Creating an `AssetUniverse` creates only its empty category and relational
links. This keeps resource creation deterministic and separates configuration
from an external-data operation.

### Run

Universe Run is dry-run by default and requires an explicit `--execute` for
mutation. Execution follows this sequence:

1. require an unlocked Universe and an enabled source;
2. fetch CoinLore once and build an immutable `MarketCapUniversePlan`;
3. validate denomination, normalize explicit currency exclusions, apply those
   exclusions and the stablecoin policy, and then select the configured
   `top_n` eligible currencies;
4. resolve the Binance catalog and existing Asset rows with set-based queries;
5. identify symbol collisions and other blockers before changing category
   membership;
6. register missing base currencies through the existing
   `ensure_msm_assets` registry path with Asset type `currency`;
7. replace the linked category's membership exactly once with the selected
   base-currency Asset UIDs;
8. instantiate the market-cap updater with the Universe UID, attach the
   prepared plan transiently, and publish the observations without a second
   provider request; and
9. return the source UID, Universe UID, category UID, counts, exclusions,
   blockers, and output table UID.

The prepared plan is an in-memory execution optimization, not serialized
configuration. A blocker leaves category membership unchanged. Registering
spot or perpetual instruments for the selected currencies is a separate
consumer workflow and is not part of Universe Run.

### Locking and deletion

The Universe exposes explicit lock, unlock, and delete actions:

- locked universes cannot be planned, run, selected by a new Signal
  Configuration, or used by a new market-cap signal calculation;
- locking is a soft lifecycle gate: it does not remove category
  membership, linked configuration, observations, results, or Job definitions;
- locking does not pause or unschedule existing Signal or Portfolio Jobs;
  a subsequent Signal Job run fails while the Universe is locked, while a
  Portfolio Job may continue from already-published signal and bars data because
  it does not run the Universe or source Signal Job as a hidden dependency;
- an enabled source may still be previewed while its linked Universe is locked;
- disabling a source separately rejects source preview, Universe Run, new Signal
  Configuration, and market-cap signal calculation without deleting the source
  or its linked Universe;
- deleting a Universe removes its link and owned internal category only after
  dependency checks; and
- deleting a Universe does not delete its `UniverseSource`.

Therefore the Universe lock is not a global Job kill switch. Operators who
need a full operational stop must manage the related Jobs through their own
lifecycle controls in addition to locking the Universe. The lock does not make
the row immutable: metadata can still be edited, and the Universe can be
unlocked or deleted through its explicit lifecycle actions.

## Updater configuration

The persisted updater configuration is exactly:

```python
BaseCurrencyMarketCapConfig(universe_uid="<asset-universe-uid>")
```

It must not duplicate:

- provider;
- `top_n`;
- denomination;
- stablecoin policy and explicit excluded currency symbols;
- category UID; or
- a static asset list.

Those values resolve through `AssetUniverse -> UniverseSource` and
`AssetUniverse -> AssetCategoryTable`. The Universe UID participates in updater
configuration identity, while all configured instances write to the same
provider-neutral storage contract.

The implementation subclasses the installed `AssetTimestampedDataNode` and
uses its standard namespace, output metadata, validation, and insertion
behavior.

## Market-cap storage contract

Reuse the existing market-cap table through the canonical
`BaseCurrencyMarketCapStorage` model with:

- table identifier: `BinanceMarketCapTS`;
- project concept: `mktcap`;
- namespace: the Binance connector namespace;
- intended cadence: daily; and
- grain: one row per `(time_index, asset_identifier)`.

| Column | Contract |
| --- | --- |
| `time_index` | UTC nanosecond timestamp, non-null |
| `asset_identifier` | Non-null FK to `AssetTable.unique_identifier`, `RESTRICT` on delete |
| `market_cap` | Finite, non-negative market capitalization in USD |
| `price` | Legacy nullable compatibility column; canonical observations leave it null |
| `volume` | Legacy nullable compatibility column; canonical observations leave it null |

Runtime validation must additionally require the referenced asset to have type
`currency`. Every successful run publishes a new observation timestamp even
when a market cap has not changed.

The table intentionally excludes:

- `universe_uid`, because market cap is a fact about an Asset and the Universe
  selects the update scope;
- provider name and provider coin ID;
- rank and circulating supply; and
- raw provider payloads.

Provider details belong in operational diagnostics and run results. Rank can
be derived at a timestamp. Price and volume remain separate market-data
concerns even though their nullable legacy columns remain physically present.

`BaseCurrencyMarketCapStorage` and the legacy `BinanceMarketCapStorage` export
are the same SQLAlchemy model. ADR 0012 does not create a second market-cap
table.

## CoinLore adapter boundary

The first adapter uses CoinLore's `/api/tickers/` endpoint.

The adapter must:

- require no credential or secret;
- page at no more than 100 records per request;
- respect CoinLore's approximately one-request-per-second guidance;
- use the repository's shared HTTP retry and error machinery;
- parse numeric data through `Decimal`;
- reject missing, malformed, negative, or non-finite market caps;
- normalize and validate symbols before mapping them to Binance base
  currencies;
- reject ambiguous symbol collisions rather than choosing silently; and
- apply a bounded scan so a provider anomaly cannot cause unbounded requests.

CoinLore IDs, ranks, and raw payloads may appear in preview/run diagnostics but
do not enter Asset identity or the storage schema.

## HTTP API

Expose the same resource structure as the Alpaca connector, using the shared
`msm.api.http` collection, discovery, preflight, operation, and error
machinery. Route handlers remain thin.

Universe source routes:

```text
GET    /v1/universe-sources
POST   /v1/universe-sources
GET    /v1/universe-sources/{source_uid}
PATCH  /v1/universe-sources/{source_uid}
DELETE /v1/universe-sources/{source_uid}
POST   /v1/universe-sources/{source_uid}/preview
```

Universe routes:

```text
GET    /v1/universes
POST   /v1/universes
GET    /v1/universes/{universe_uid}
PATCH  /v1/universes/{universe_uid}
DELETE /v1/universes/{universe_uid}
GET    /v1/universes/{universe_uid}/assets
POST   /v1/universes/run
POST   /v1/universes/lock
POST   /v1/universes/unlock
POST   /v1/universes/remove
```

Request schemas may expose fields specific to a `market_cap` source. Response
envelopes and identifiers must follow the Alpaca API. CoinLore needs no
credential surface.

## CLI

Provide API-equivalent commands:

```text
binance-connectors universe-source list
binance-connectors universe-source get <SOURCE_UID>
binance-connectors universe-source create ...
binance-connectors universe-source update <SOURCE_UID> ...
binance-connectors universe-source delete <SOURCE_UID>
binance-connectors universe-source preview <SOURCE_UID>

binance-connectors universe list
binance-connectors universe get <UNIVERSE_UID>
binance-connectors universe create --source-uid <SOURCE_UID>
binance-connectors universe update <UNIVERSE_UID> ...
binance-connectors universe lock <UNIVERSE_UID>
binance-connectors universe unlock <UNIVERSE_UID>
binance-connectors universe delete <UNIVERSE_UID>
binance-connectors universe run <UNIVERSE_UID>
binance-connectors universe run <UNIVERSE_UID> --execute

binance-connectors run-market-cap-datanode --universe-uid <UNIVERSE_UID>
```

`universe run` is the canonical materialization workflow. The lower-level
DataNode command exists for operations and accepts only a Universe UID.

## Portfolio and price-data integration

The Universe-backed portfolio adapter will:

1. resolve its selection through a Universe UID;
2. read observed market cap from `BinanceMarketCapTS`; and
3. join price and volume from the existing bar datasets.

Price and volume come from bar resources, not from market-cap signal input.
Bar and portfolio configurations store domain resource UIDs and resolve the category through the
`AssetUniverse` FK. Existing category-based inputs may remain temporarily for
compatibility during that migration.

## MetaTable migrations

This is migration-first schema work. Add the two new project models to the
repository migration provider in dependency order:

1. `UniverseSourceTable`;
2. `AssetUniverseTable`, after the AssetCategory dependency is available.

Keep the existing `BinanceMarketCapTS` model in the provider exactly once.

Add the appropriate `AssetCategoryTable` dependency metadata and expose
migration scopes for `universes`, `market-cap`, and `all`.

After confirming the current provider head, generate the next revision
(expected to follow revision `0005`). The migration creates only the two
Universe resource tables, constraints, indexes, and foreign keys. It must not
create another market-cap table or drop/reshape `BinanceMarketCapTS`.

Existing ad hoc categories are not automatically reclassified as Universes.
Operators create explicit sources and Universes, run them, and then migrate
consumers deliberately.

Revision `0014` renames the original `is_active` column to `is_locked` and
inverts every stored value in place. Thus an old `is_active=true` row becomes
`is_locked=false`, and an old `is_active=false` row becomes `is_locked=true`.
The physical table and the Universe identity remain unchanged.

## Implementation plan

### Phase 1: persistence and domain services

1. Add `UniverseSourceTable`, `AssetUniverseTable`, and their repository
   services.
2. Register the models and dependency metadata with the migration provider.
3. Generate, inspect, and test the migration.
4. Implement create, lookup, update, locking, dependency-aware deletion,
   and category membership replacement.

### Phase 2: provider-neutral planning and CoinLore extraction

1. Define normalized provider records and immutable
   `MarketCapUniversePlan`.
2. Implement the CoinLore adapter behind a provider protocol.
3. Implement stablecoin filtering, ranking, bounded paging, collision
   detection, and set-based registry/catalog resolution.
4. Implement read-only preview and dry-run execution planning.

### Phase 3: observed market-cap publishing

1. Expose the existing `BinanceMarketCapTS` model through the canonical
   `BaseCurrencyMarketCapStorage` name without creating another table.
2. Add `BaseCurrencyMarketCapConfig(universe_uid)`.
3. Implement `CoinLoreBaseCurrencyMarketCap` as an
   `AssetTimestampedDataNode`.
4. Reuse the prepared Universe Run plan when publishing.
5. Validate that output rows reference only registered `currency` Assets.

### Phase 4: API and CLI parity

1. Add the Universe source and Universe routes with Alpaca-compatible
   collection and operation envelopes.
2. Add CLI commands with dry-run defaults and explicit execution.
3. Document examples, errors, and lifecycle behavior.
4. Add discovery/preflight coverage through the shared `msm.api.http`
   machinery.

### Phase 5: consumer migration

1. Add Universe UID resolution to market-data and portfolio entry points.
2. Build the market-cap/price/volume adapter needed by the current signal.
3. Migrate selected workflows from raw category UIDs to Universe UIDs.
4. Retain and document temporary category compatibility until callers have
   moved.

## Test plan

Unit and contract tests must cover:

- source validation, normalized explicit currency exclusions, uniqueness, and
  post-link immutability;
- distinct source, Universe, and category identities;
- empty category creation without extraction;
- preview and default Run producing no writes;
- disabled source and locked Universe rejection;
- CoinLore pagination, throttling, retries, malformed numbers, missing values,
  collisions, explicit currency exclusions, stablecoin exclusions, and bounded scans;
- deterministic `top_n` selection;
- base-currency registration as `currency`;
- exact membership replacement and unchanged membership on blockers;
- prepared-plan reuse with only one provider extraction;
- DataNode config identity by Universe UID;
- storage schema, Asset FK, type validation, and repeated observations;
- API parity with the Alpaca route/envelope structure;
- dependency-aware locking and deletion; and
- one market-cap model identity across the canonical and legacy Python names.

## Live acceptance criteria

The feature is complete when all of the following are verified:

1. migrations upgrade cleanly, the two new Universe MetaTables attach, and the
   existing single market-cap MetaTable attaches through normal runtime bootstrap;
2. a `market_cap`/`coinlore` source can be created and previewed;
3. a Universe can be created with distinct source, Universe, and category UIDs;
4. dry-run produces no Asset, membership, or TimeIndex writes;
5. `--execute` registers missing base currencies, materializes the category,
   and writes one market-cap row per selected base currency;
6. every row references an `AssetTable` row of type `currency`;
7. a second run writes a newer observation without duplicating Asset or
   membership records;
8. the API and CLI expose the same lifecycle and identifiers as Alpaca; and
9. the existing historical market-cap workflow still passes its tests.

## Consequences

Positive consequences:

- Binance and Alpaca expose the same connector-level Universe mental model and
  API shape.
- Selection configuration has a durable identity and lifecycle.
- Category membership remains compatible with existing AssetCategory
  consumers.
- Market-cap storage is provider-neutral and reusable.
- CoinLore can be replaced or supplemented without changing the output table.
- Market cap is attached to the correct Asset type.

Costs and trade-offs:

- the connector owns two new relational resources and their migrations;
- lifecycle and dependency checks add API and CLI surface;
- CoinLore symbol mapping requires explicit collision handling;
- portfolio adoption needs a deliberate adapter because the old signal expects
  a combined table; and
- source refreshes can change membership, so Run results and audit logs must be
  clear.

## Not claimed by this ADR

- No upstreaming of `UniverseSource`, `AssetUniverse`, or their lifecycle into
  `ms-markets`.
- No automatic registration of spot pairs or perpetual futures.
- No destructive migration of the existing historical market-cap table.
- No automatic conversion of legacy categories into Universes.
- No production schedule, job, release, or deployment.
- No claim that CoinLore is suitable for intraday or institutional-grade
  valuation.
