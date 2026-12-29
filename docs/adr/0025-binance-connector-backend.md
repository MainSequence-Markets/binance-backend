# ADR 0025 — Adopt Alpaca's backend architecture for Binance

**Implemented in the working trees.** The reference is Alpaca `13eac47`. The backend and
monitor have local verification. The section on release verification below describes work
that requires an isolated platform environment. No existing environment is reset by this change.

[Implementation plan](../implementation_tasks/adr-0025-binance-connector-backend.md) ·
[HTTP contract comparison](../implementation_tasks/adr-0025-contract-comparison.md)

## Decision

Use Alpaca `13eac47` as the reference for Binance `881465f`. An application that uses
Alpaca should recognize the same package structure, services, resources, request and response
shapes, permissions, Jobs, CLI, Agent and MCP tools in Binance. Treat every observable difference
as work to resolve or explicitly disclose. The exchange implementation belongs behind those
services. Do not introduce a second connector framework or a dependency on the Alpaca package.

**One portfolio model.** An application chooses weights. One account owns the signal definition.
A portfolio belongs to that account, follows one of its definitions, has its own bars
configuration and uses a rebalance rule. Several portfolios of that account can follow the
same definition. A second account using the same application key has a different signal.

**Start fresh.** Build directly against an empty connector schema. The replacement needs
no prior Binance database, migration chain, account mapping or historical data. Register accounts
and assets through the new services. Create new definitions, portfolios and targets as needed.
Applications supply the first weights. The connector starts recording history on first use.

Exclude shared research portfolios, market-cap selection, Universes and signal-computation
Jobs from the new connector.

The reference is the running design in Alpaca's `src/alpaca_connectors`, `docs/api.md`
and ADRs 0027, 0028, 0031 and 0033. Its proposed node Job and progress streams in ADRs
0034–0035 do not define the baseline. Alpaca's adoption process handled older accountless
portfolios. A fresh Binance installation has none.

## What stays from Binance

| Existing behavior | Disposition |
| --- | --- |
| Public feeds, raw archives, optional mirror, incremental ingestion and memory limits | Reuse inside the market-data provider where they implement the same configuration, resolution and freshness contract. A public price row can serve several accounts. |
| Spot pairs, characteristics, indexes, USD-M and COIN-M futures, delivery contracts and options | Retain instrument knowledge in Assets. Verify registration, pricing, portfolio, capture and execution support separately for each family. Registration alone establishes only registration. |
| Spot balance, quote and pair | A holding can be BTC and its price can come from BTCUSDT. The quote asset is worth one in its own units. Resolve the real instrument and currency without assuming every account uses USDT. |
| Calendar, observations and historical membership | Use actual `CRYPTO_24_7` UTC events and observed tradable prices. Include previously held instruments needed for history and exits. |
| USD-M perpetual accounting | Keep versioned contract terms, multipliers, increments, marks, funding, collateral and variation margin inside the implementation of the common portfolio and sizing services. A settled contract can have zero value weight and open exposure. |
| Account snapshots | Preserve the distinction between spot balances, USD-M wallet balances and contract positions. A wallet snapshot alone cannot establish open exposure. |
| CoinLore, top-N selection, supply anchors, Universes, Derived Universes and category builders | Retire these from the connector. An application can independently choose that strategy and submit weights through the same API as any other application. No built-in replacement producer is proposed. |
| Existing connector state and migrations | Start with one schema baseline. Omit old revisions, data imports, ID mappings, credential transfers, compatibility readers and portfolio adoption. |

For example, an application could still select ten currencies by market capitalization. It
would send the complete dated weights to a definition on account A. Binance would identify
the instruments, obtain prices and run the portfolios following that definition. The connector
would never fetch a ranking, select the ten or expose a Universe for that purpose.

## Same backend structure

Move business code into one installable `src/binance_connectors/` package mirroring
`src/alpaca_connectors/`. Keep the deployment entry points thin. HTTP, CLI, Agent and Job
adapters invoke the same services with the authority appropriate to each entry point. Exchange
clients implement venue I/O. They do not select a strategy, decide ownership or launch Jobs.

| Package or entry point | Responsibility shared with Alpaca | Gap before this change |
| --- | --- | --- |
| `assets/` | Catalog, registration plan and execution, metadata and calendar links | Registration and provider details span separate modules. Current requests select an asset class. |
| `account/` | Identity, registration, rotation, key requests, removal and deletion | Current removal can release ownership. Key requests and full deletion are missing. |
| `holdings/` | Capture, immutable history, sizing and fund allocation | Capture exists. Sync stops before sizing and allocation. |
| `execution/` | Order preflight, submission, reconciliation, cancellation and reads | No equivalent order API. |
| `market_data/` | Account feeds, portfolio bars, profiles, datasets and observations | Global bar kinds and manual ingestion lack the parent and update contracts. |
| `portfolios/` | Definitions, observations, configurations, prices, rebalance, execution, history and retirement | Current portfolio creation requires a computed signal and an existing bars configuration. |
| `operations/` | Persist registration and sync status, submit and poll Jobs, dispatch batches | Two process-local stores and a separate scheduled signal pipeline. |
| `api/app/`, `cli/`, `agent_tools.py` | Routers, schemas, presentation, identity, CLI and requester-bound Agent tools | Split API and source trees, extra strategy surfaces and missing tools. |
| `base.py`, `runtime.py`, `markets_api.py`, `instances.py`, `dependencies.py`, `settings.py`, `migrations/` | Runtime wiring, private instances, Markets access and schema ownership | Define the package and initial schema together. Exclude legacy tables and upgrade logic. |
| `api/app/main.py`, `api/agent/main.py`, `src/jobs/` at repository root | Deployment shims, migration, bars and portfolio workers and dispatchers, opt-in lifecycle check | Replace market-cap-specific entry points and align the workload graph. |

## Contracts to match

### Accounts, holdings and execution

Use SDK identity for every HTTP and MCP request. Install it once after the routers. Only
`request_user_uid()` resolves the caller. Only `acting_owner()` reads vouched Baggage from
allowlisted callers. Apply `require_account_access()` to every account reference, including
filters, bodies and bulk options. Resolve externally vouched owners before pagination and
hide other people's accounts with `404`. Do not infer identity from headers or process state.

Match Alpaca's owner pair, credential rotation, key-request lifecycle, bulk preflight and
removal. Removing keys retains ownership, data and configurations. Full account deletion is
a separate action with read-only preflight, exact `DELETE <account_uid>` confirmation,
`409 account_delete_refused` for blockers and retryable dependent cleanup. It can remove
account history. Never map a legacy remove action to full deletion.

Persist registration and sync results in connector tables with the same caller and owner
scopes as Alpaca. Sync captures at time T, sizes the account target, then allocates funds
through Markets. With no target, skip the last steps. Report a pending first rebalance
through `allocation_deferred`. Retain the published capture if a later step fails.

Expose Alpaca's five order operations, batch and client-order identity, preflight without
placement, reconciliation, fills and subsequent sync. Only explicit execution actions may
place or cancel orders. Portfolio runs, account sync, CLI and Agent tools never submit orders.

### Definitions, portfolios and publication

- A definition takes `account_uid`, application `key`, `name` and optional description.
  Derive signal identity from namespace, account and key. Publish complete, finite, dated
  observations through Markets `ApplicationWeights` and `publish_signal_weights`. Read
  with `signal_history`. Preserve signed weights without normalization. Omission closes a
  previous holding. Reject unknown assets, invalid times and observations at or before the
  last publication. Track historical membership separately.
- Standard creation takes `name`, `account_uid`, `signal_definition_uid`,
  `rebalance_configuration_uid`, the optional `bars` profile and Alpaca's optional settings.
  Return `configuration`, `portfolio_uid`, `portfolio_unique_identifier` and
  `bars_configuration_uid`. Reject cross-account definitions. No built-in strategy selector.
- Support Alpaca's `/v1/portfolio-configurations/provided-weights` and the portfolio
  `/{configuration_uid}/weights` routes too. They use the same underlying records. Match
  inline or named bars and rebalance inputs, keyed replay, optional initial run and
  `run_error`. A replay neither republishes observations nor starts another run.
- Apply the account owner check to definition writes and standard creation. The acting
  creator owns the provided-weights portfolio. Portfolio changes, weights through the
  portfolio and retirement require its owner. Alpaca permits authenticated reads and runs.
  Preserve those semantics wherever the account-access rules permit them. Sharing read
  access does not confer ownership or a second portfolio type.
- Run the Markets portfolio recipe and publish weights and values to Markets. Read history
  by canonical identifier. Match detail, windowed statistics, first rebalance and effective
  weight times, including runs before the first event.
- A current target blocks retirement with `409 portfolio_in_account_target`. Retire in
  Markets first, then transactionally remove the configuration, owned bars and unreferenced
  dependencies. Respect retained signals, followed rules and other portfolios. Preserve
  retired history until the distinct account lifecycle permits deletion.

### Data, Jobs and clients

Each bars configuration belongs to one account feed (`assets` or `account_holdings`) or
one portfolio (`portfolios`). Derive the account and profile scope from all historical
assets of its active portfolios, including paused ones and excluding retired ones. Share
physical profile data. Resolve and update through the configuration. Offer dataset discovery,
bounded observations and asynchronous update with JobRun polling.

Keep Alpaca's daily dispatch structure. Allow time for Binance Vision file publication by
running Spot bars at 05:00 UTC and portfolios at 07:00 UTC. Run USD-M bars at 13:00 UTC
and portfolios at 15:00 UTC. These windows reflect observed publication times and are
not a guarantee from Binance. Dispatch
one bars run per eligible configuration and one portfolio run with repeated configuration
UIDs. Manual and scheduled runs use the same planner, readiness checks and per-configuration
results. Portfolio runs include fresh bars in their own dependency graph.

Provide the same project state, discovery, collection filters, CLI commands, Agent, MCP tools
and site integration. Keep application-only actions on the application surface. The
[operation inventory](../implementation_tasks/adr-0025-contract-comparison.md) identifies 29
missing operations, 33 changed contracts, 45 operations to retire and 18 other shared operations
requiring behavioral tests.

## Binance Demo Trading

The `paper` environment uses [Spot Demo](https://developers.binance.com/en/docs/products/spot/demo-mode/general-info)
at `demo-api.binance.com` and [USD-M Demo](https://developers.binance.com/en/docs/products/derivatives-trading-usds-futures/general-info)
at `demo-fapi.binance.com`. This applies to account reads, order operations and the trading
client’s public quotes and filters. Historical price Jobs continue to use public market
data without account keys.

A Spot snapshot must confirm a positive Binance UID. For USD-M, the same key must read
Futures account configuration, positions and balances and verify the paired Spot UID.
An alias alone cannot establish identity. Failure stops registration without retrying
on a live host. Existing one-way, single-collateral and quote restrictions apply.
Demo account numbers include the product and `demo` before the UID. Never open former
Spot Testnet keys for Demo Trading. Register fresh Demo credentials. Live identifiers
and routing stay unchanged.

### Deployment and account selection

One branch deploys two instances of the same application. The Spot API (`binance`) and
USD-M API (`binance-usdm`, entry point `api/usdm/main.py`) each have a portfolio worker,
a bars worker and their dispatchers. Both wait for one migration. The two sets of Jobs
use distinct names, grants and fixed family settings. Each API alone can read its
credential keyring. No Job receives Binance credentials. One Spot Agent handles Spot
key requests. The Futures form sends managed credentials directly to its API.

The monitor selects the API by market and verifies `account_family` and
`paper_environment=binance_demo` before offering registration. Switching markets clears
the form. The account field `environment` defaults to `paper`. Neither credentials nor a
caller-provided URL can change the market. Each family has its own account table.
Signals, portfolios and their schedules are restricted by account membership, bars by
feed, and tradable pairs by instrument class. Public reference instruments are shared.

## Implemented differences from Alpaca

The packaged FastAPI apps expose the same 63 paths and 80 method/path pairs. The
[comparison](../implementation_tasks/adr-0025-contract-comparison.md) identifies every
schema difference. An identical route does not establish identical runtime behavior.

| Area | Behavior seen by clients and operators |
| --- | --- |
| Credentials | The three account write and preflight requests accept `credentials.source=managed`, `api_key` and `secret_key`. The last field maps to encrypted `api_secret`. [ADR 0021](0021-application-encrypted-account-credentials.md) excludes external Secret-name imports. Agent registration and rotation use site key requests. Only the API workloads need the encryption keyring. |
| Account | Each API and its workers use a fixed family (`spot` or `usdm`) and `USDT`. Both tables exist. A key change must reproduce the same environment, family and verified account. Paper means Binance Demo Trading. Both live and demo USD-M require permission to read the paired Spot UID in the same environment. |
| Instruments | Use complete pair symbols. Connector UUIDs derive from product and symbol. The quote currency values at one. Spot values free plus locked balances using direct pairs. Available quote is buying power. USD-M separates wallet, equity, available collateral and signed one-way positions. Multi-collateral balances, hedged positions and indirect quotes are unsupported. |
| Reference data | `COINM:`, `USDM_DELIVERY:`, `OPTION:`, `INDEX:` and `SPOT_PAIR:` select public catalog records unambiguously. They store metadata as reference assets only. They are excluded from pricing and execution. This does not populate every legacy Markets instrument extension. Unqualified pairs identify active instruments for the installation. |
| Prices | Public final daily klines, `1d/spot/raw` or `1d/usdm/raw`, UTC midnight, `CRYPTO_24_7` and 365 daily periods. The simulated ledger opens at 1,000,000 quote units. The hosted workers read Binance Vision monthly and daily files. They fail on gaps after the first available observation and never send keys to the archive. Local configurations may also use REST. Daily portfolio and bars Jobs do not receive account keys. |
| USD-M | Quote-margined perpetual terms, increments, observed marks, signed quantities, variation margin and funding use the shared planner. Allocation uses open contracts per unit of NAV. A zero fair value after settlement does not imply a flat position. The exchange evaluates margin at submission. Funding requires settled REST marks. Reject signals before 2023-10-31 08:00 UTC because earlier BTC and ETH settlements lack marks. |
| Orders | Only explicit order actions place or cancel orders. Market orders are immediate. The shared `day` field does not cause a session queue. Lookup and cancellation require the stored symbol. Client IDs have a 36-character limit. Lot and notional filters apply. The API uses a generic refusal to avoid returning signed request data. |
| Ownership | Check named feeds as well as inline accounts. Every portfolio requires a same-account signal definition and its own bars. `adopted` is true. No adoption CLI, historical import, accountless portfolio or scheduled signal producer ships. |
| CLI | The same five command groups remain. Omit the rollout commands `account backfill-listing-fields` and `portfolio adopt`. Account registration and update omit the two Secret-name flags and use a managed key prompt. |
| Packaging | Substitute the Binance namespace, API key `binance`, tool prefix `binance_`, provider fields, IDs and error names. A single workload file grants each caller its specific Jobs. The [opt-in check](../operations/index.md#check-an-isolated-release) uses an existing Spot or USD-M Demo registration for sync, asset registration, two portfolios, JobRuns and retirement. It omits target edits, paper trades and account deletion. |

## Release verification

The local suite exercises the HTTP and SDK identity boundaries, requester tools, ownership,
fresh schema, lifecycle operations, both portfolio plans, simulated exchange calls and actual
Markets accounting models. The monitor tests consume discovery fixtures from these routers.
Operator verification still requires two fresh platform stores, namespace grants, cross-worker
JobRuns, account encryption with the deployed keyring and a requester-bound Agent session.
Test with exchange doubles. Do not send live orders during verification.

The lock selects [ms-markets 6.6.3](https://github.com/MainSequence-Markets/MainSequenceMarkets/blob/v6.6.3/CHANGELOG.md).
This release fixes the [daily price and membership defects in 6.6.1](0024-publish-portfolio-series-and-keep-the-engine-tables.md#known-limits-in-ms-markets-661).
`tests/test_markets_incremental_portfolios.py` reproduces both failures on 6.6.1. On 6.6.3,
adding an instrument to a Spot or USD-M portfolio leaves the recorded events intact, a
repeated run appends nothing and a correction to an old execution price is still refused.
The second batch of daily bars keeps observed prices even when optional fields are empty.

Follow the [Markets version and ledger checks](../operations/index.md#markets-version-and-ledger-checks)
before rollout. The local tests cover the engine in memory. Confirm the same scenarios
across separate JobRuns in the target Environment.

## Fresh installation and consequences

This decision replaces the strategy path of [ADR 0013](0013-universe-backed-market-cap-portfolios.md)
and the older category builder, changes [ADR 0018](0018-workflow-declared-configuration-jobs.md)
dispatch and updates account removal. Keep [ADR 0024](0024-publish-portfolio-series-and-keep-the-engine-tables.md)
publication boundaries and the venue economics of [ADR 0014](0014-binance-perpetual-funding-portfolio-accounting.md).

The change breaks compatibility with the current Binance API and CLI. Update the monitor,
examples and scripts to the Alpaca contracts directly. Remove the old strategy endpoints and
Jobs. Do not ship translation adapters or a period of dual operation.

The migration Job creates the new connector's tables from a single initial revision.
The `binance_connectors:binance-connectors` provider owns `binance_v2__` tables and an
independent version history. It keeps the governed namespace, uses distinct catalog identifiers
where a legacy name exists, and leaves the older provider and its updater progress alone. Keep
the schema gate for subsequent launches and future schema changes. Installation must succeed
without running any previous Binance revision. Use fresh storage so old updater progress and
Markets identifiers cannot silently attach to a new portfolio. Existing exchange accounts,
balances and orders are outside the reset. Shared Markets resources remain under Markets control.

Build history normally from the new installation's inputs, including any price observations
needed for a requested run. Verify repeated runs, changed membership, settlement and retirement
using newly generated fixtures. No historical Binance export, reconciliation or replay is
required.
