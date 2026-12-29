# ADR 0025 — Binance backend implementation plan

This is the delivery and release checklist for [ADR 0025](../adr/0025-binance-connector-backend.md).
Implementation is in the backend and monitor working trees. The [HTTP comparison](adr-0025-contract-comparison.md)
records the baseline and the resulting differences. Stage 9 still needs isolated platform
verification. A build or an offline test is insufficient evidence of deployment.

## Definition of done

An application can register an account, register assets, publish weights, create and run
portfolios, read published history, sync holdings and allocate funds, use the order lifecycle
and retire resources through the same contracts as Alpaca. The monitor, CLI, Jobs and Agent
use the same service boundaries. The application owns strategy selection. The connector has
one portfolio implementation and no scheduled strategy producer.

Start with an empty connector schema and no dependency on an existing Binance installation.
Build a single initial schema revision for the target package. Exclude prior revisions,
credential migration, historical imports, portfolio adoption, ID mapping and compatibility
adapters. New accounts, definitions and portfolios use the normal registration and creation
flows. The new system records its own history from first use.

Use Alpaca `13eac47` as the executable specification. For a common scenario, change the venue
and its fixtures and compare both outputs. Record exact differences in inputs, outputs, errors,
permissions, persistence, workloads and economics. No unreviewed difference passes. A feature
that still lacks truthful venue support remains an open item, even if its route exists.

## Delivery sequence

| Stage | Depends on | Reviewable result |
| --- | --- | --- |
| 0 | Existing checkouts | Reference fixtures, fresh installation tests and known failures |
| 1 | 0 | API boundary, bounded reads and contract tests |
| 2 | 0–1 | One package, initial schema, runtime and durable operations |
| 3 | 2 | Account identity, credential and asset services |
| 4 | 2–3 | Account feeds, portfolio bars, dataset queries and update Jobs |
| 5 | 2–4 | Account definitions, weights and portfolio creation |
| 6 | 4–5 | Portfolio graph, publication, scheduling, history and retirement |
| 7 | 3, 5–6 | Holdings, allocation, execution and complete account deletion |
| 8 | 1–7 | CLI, Agent, MCP, deployment and consumer parity |
| 9 | 0–8 | Verified fresh installation and end-to-end release checks |

Develop against isolated, empty storage. The stages divide the work for review. Release the
new connector and its clients together without a transitional API.

## 0. Pin the reference and specify the fresh installation

1. Export local OpenAPI and obtain fixtures from Alpaca routers, services, tests and launchers.
   Record request defaults, optionality, nested schemas, error bodies, discovery payloads,
   ordering, headers, cache behavior, CLI help and machine output, MCP schemas and Job arguments.
   Include full authorization cases for a caller, requester-bound Agent, vouched person, wrong
   gateway, different owner and unowned account. Use synthetic data and fake exchange I/O.
2. Use the HTTP comparison to specify the target API directly. Exclude all 45 Binance-only
   operations. Test the monitor, examples and scripts against the reference shapes. Cover the
   distinction between removing keys and confirming account deletion.
3. Start the test environment with an empty connector database, no previous migration metadata
   or updater progress, and isolated Markets fixtures. A fresh registration must work without
   looking up legacy secrets, old account IDs or a historical export.
4. Run `uv run python -m pytest -q tests/test_markets_incremental_portfolios.py` to guard
   against [the two Markets 6.6.1 failures](../adr/0024-publish-portfolio-series-and-keep-the-engine-tables.md#known-limits-in-ms-markets-661).
   The tests cover the 6.6.3 fixes for optional fields in daily bars and new constituents in
   existing portfolios. Repeat them across deployed JobRuns after verifying the
   [Markets version and ledger checks](../operations/index.md#markets-version-and-ledger-checks).

**Exit check.** The tests describe all 80 reference operations and can run without any data
from today's Binance deployment.

## 1. Build the target API boundary

- Use Alpaca's sanitized validation and dependency error handling in the new app factory.
  Exercise malformed registration, update, nested credentials and provider failures with
  synthetic sentinels. Check responses, logs, traces and saved operation errors for input
  values. Cover ordinary validation errors as well as exceptions.
- Preserve the single SDK identity installation after all routers. Test health, docs, OpenAPI,
  MCP, body and filter account references, bulk selections and cross-owner reads. No anonymous
  ingress or alternative identity source. Match dependency prewarming, deadlines,
  `503 dependency_starting`, `Retry-After`, no-store polling and caller-specific discovery.
- Test the new catalog services against the 500-row truncation seen in the current API.
  Filter, order and count across the full catalog, page deterministically, then hydrate selected
  details in sets. Include currencies without characteristics. Filter accounts by permitted
  owner before paging and batch details by family. Support repeated `uid` and malformed-UID
  errors on the six Alpaca collections.

**Exit check.** A 600-asset fixture returns item 600, correct filtered counts and project state.
Mixed account pages use bounded family reads. Add regression cases to `test_api_contract.py`,
`test_api_request_identity.py`, the ownership tests and credential tests.

## 2. Establish the package, data boundary and durable operations

Mirror the module layout under `src/binance_connectors/`. Split business decisions out of API
services, CLI and Job argument handling. Use Alpaca's corresponding modules as the unit of
comparison. Keep HTTP schemas and response translation in `api/app/`. Provider calls remain in
the relevant capability. The root API launcher re-exports the packaged application.

| Existing location | Target responsibility |
| --- | --- |
| `src/account/`, API accounts and sync services | `account/`, `holdings/`, `operations/account_sync.py` |
| `src/assets/`, `src/registration/`, asset API | `assets/`, `operations/asset_registration.py` |
| Bar helpers, extractors, storage, `src/data_nodes/` and bar CLI | `market_data/`, `operations/bar_updates.py`, Job wrappers |
| Portfolio resources, configuration, accounting and valuation | `portfolios/` with Binance pricing, marks and funding dependencies |
| `src/operations/portfolio_jobs.py` | `operations/configuration_jobs.py` and `operations/platform_jobs.py` |
| Category, Universe, computed signal and ranking modules | Exclude from the package, schema, API, CLI and workflow. |

Define the target models directly. Use one provider for connector-owned tables and a single
initial revision for an empty schema. Do not copy the existing revision chain or build an
upgrade path. Keep future schema changes under the normal migration Job and schema gate.

Move the runtime, Markets helpers, project base, private instances, account credential service
and migration provider into their target modules together with the affected tests, launcher
references and repository guidance. Use the current project boundaries until that move.
There is no need to support historical import paths or serialized updater identities.

Use the remote Markets row backend, set-based `msm.api` operations and only project-owned tables
in attachments and `__required_tables__`. Declare private tables on the project base and bind
every updater output explicitly. Keep `tests/test_markets_api_boundary.py` effective throughout.

Replace both in-memory stores with the equivalent durable operation records. Persist safe steps,
scope, timestamps, terminal result and errors. Retain the distinct registration and account-sync
polling contracts. Check timeouts against durable and remote state before retrying a mutation.

**Exit check.** Import the installed package in a clean process. Initialize an empty schema
and run the migration Job again. The second run must make no changes. Verify that only target
tables exist and no old revisions are loaded. Restart between submission and poll. Check
cross-worker results, failure redaction and refusal of unauthorized reads.

## 3. Match account and asset lifecycle

Implement the equivalent of `account/ownership.py`, `credentials.py`, `key_requests.py`,
`provider_account_details.py`, `services.py` and the registration services. Match create,
preflight, update, refresh, pending key-request list/get/cancel/completion, single and bulk
remove-keys. Retain the acting owner after key removal. Verify re-registration, owner conflicts,
missing owner, same-account rotation and stale requests.

Accept the managed credential shape. Write only through the account model service and read only
through `load_account_credentials`. Keep `EncryptedString` on both fields under
`BINANCE_CONNECTORS_DATA_KEY`. No credential in environment variables, metadata, logs, responses
or platform Secrets. External Secret import is excluded. Fail closed on ambiguous account
identity, family or environment. Decide how to support paper explicitly before interchangeability
can be claimed.

For registration, reproduce plan, execute, observable start and poll with account and symbols.
Test an ambiguous symbol, an unregistered identifier, a known currency and contracts with
different terms. Record which assets support which operations. Preserve batched Markets reads
and writes under [ADR 0023](../adr/0023-one-markets-call-per-registration-and-sync.md).

**Exit check.** Same owner retains the same verified account through rotation. Another owner
cannot claim it. Omitted environment never selects a live venue. Attach a disposition for every
unresolved identity, credential, balance and symbol difference in the ADR.

## 4. Match bars, datasets and pricing scope

Implement profile storage, configurations, account bars and services under `market_data/`.
Enforce exactly one parent and the matching asset source. Create and delete portfolio-owned bars
with the portfolio. Reject arbitrary dataset identifiers on resolve/update. Expose dataset
list/detail, bounded observations, filters and discovery. Keep public archive access and raw
storage internal. Resolve the profile, quote and instrument per source before fetching.

Build the account and profile scope from configurations and historical signal-asset membership.
Reconstruct dependencies from IDs in a new process. Prove a new asset is included immediately,
a paused portfolio still contributes and a retired one drops out. Share underlying public price
rows without letting one account change another's configuration.

Implement read-only preflight, `202` update, polling and the bars dispatcher. Use one
`--configuration-uid` per run at 05:00 UTC for Spot and 13:00 UTC for USD-M. Skip unscheduled configurations in daily dispatch.
Allow enabled ones manually. Avoid a fetch when all final data is present. Fail affected graphs
on a fetch error.

**Exit check.** Include two accounts, two profiles, a shared pair, stale prices, a missing
mark and a funding gap. Confirm inputs, UTC event boundaries, coverage and duplicate-fetch counts.

## 5. Implement the one portfolio input

1. Mirror `portfolios/signal_definitions.py`, `signal_observations.py`, `signal_assets.py`,
   `configurations.py` and `provided_weights.py`. Add account-scoped key uniqueness,
   stable signal identity, historical asset membership and account-consistent references.
   Match definition CRUD, discovery, filters and weights reads and writes. Keep the public
   application key separate from the internal signal key.
2. Validate every observation before publication. Require unique timezone-aware times, sort
   in UTC, resolve registered holdings in one read, reject nonfinite inputs and close omitted
   assets at zero. Cover negatives, all-close, multiple observations and late or concurrent
   submissions. Match `422` validation and `409 observation_not_after_last`. Publish through
   Markets. No new private copy of application weights.
3. Build the standard create flow with its own bars and shared rebalance rule. Also implement
   the provided-weights create and portfolio weights endpoints using the same definitions and
   configurations. Cover named and inline resources, `immediate_signal` and
   `calendar_event_signal`, the first rebalance and owner checks. Enforce the account guard
   for all account references. Document the compatibility-route access difference.
4. Test failure after each local or remote write. Remove only resources created by that attempt.
   Reconcile uncertain outcomes before cleanup. A refused create leaves no new active resource.
   A failed optional launch leaves a successful creation and returns `run_error`. A keyed
   replay returns `created: false`, `weights: null` and starts no second run.

**Exit check.** Two portfolios can follow one definition. Two accounts using the same key have
different signals. Cross-account references, a conflicting key, a followed definition and
a retained signal produce the reference errors. No request depends on a Universe or signal Job.

## 6. Run, publish and retire portfolios

- Mirror `portfolios/execution.py`, `bars_scope.py`, `interpolated_prices.py`,
  `rebalance_schedule.py` and `portfolio_history.py`. Use one graph for account bars, prices,
  market events, rebalance state and the ledger. Trade only on observed permitted columns.
  Preserve staleness limits, interpolation and fees. Use private state, events, ledger,
  interpolated prices and marks with explicit output bindings. Publish portfolio weights and
  values to Markets. Read detail through `portfolio_history`.
- Check a BTC holding against its real pricing pair and one unit of the quote asset. Separately
  test USD-M quantities, contract revisions, mark changes, fees, funding, collateral, settlement
  and nonzero open exposure after settlement. Exercise both through the same application
  endpoints. Repeat the stage 0 multi-day and changing-membership tests. Prior events must
  remain unchanged and a repeated run must add no duplicate events.
- Provide list/detail, update, pause, run and history. Compare `observation_limit`, returned
  windows, truncation and statistics. Test `first_rebalance_at`, `first_rebalance_recorded`,
  `weights_effective_at` and `weights_effective_recorded` before and after the relevant events.
- Have the portfolio dispatcher (07:00 UTC for Spot, 15:00 UTC for USD-M) launch one portfolio Job with repeated `--configuration-uid`
  arguments for eligible configurations. Reuse the planner for a manual single run. Batch
  preflight and shared reads, recheck readiness in the worker, skip active configurations and
  attribute history to each UID. Test mixed success, blocked and failed configurations, a
  shared price failure and an independent profile.
- Check current targets before retirement. Retire the Markets portfolio, then delete local
  configuration and unreferenced dependents transactionally. Match the return states for
  portfolio, definition, signal and inline rule. Test a refused retirement, a timeout and
  failure after retirement followed by retry. A retired portfolio cannot run or become a target.

**Exit check.** Compare published observations, ledger evidence and per-configuration Job
outcomes to fixtures. Both recurring-run cases pass on unmodified compatible dependencies.

## 7. Complete holdings, execution and account deletion

Mirror `holdings/account.py`, `services.py`, `sizing.py` and `allocation.py`. Reuse one
registration and credential load per sync. Capture immutable holdings and read the target.
Size at the snapshot time, then allocate through Markets in one transaction. Match step
statuses, `position_set_uid`, allocation lines and pending-rebalance details. Test an empty
account, no target, a pending portfolio, stale input and failure after capture. Prove the
source of open USD-M positions independently of wallet balances.

Mirror `execution/orders.py` and `execution/services.py`. Expose the five API operations.
Distinguish read-only preflight from submission checks. Validate ownership, account identity,
symbols, order units, time-in-force and provider-specific limits. Persist batch and client IDs,
Markets order records and connector-owned order, trade and event instances. Reconcile partial
fills, provider refusals, lost acknowledgements and cancellation before retry. Sync after fills.
Use exchange doubles. Do not send live orders as part of this verification.

Implement `account/deletion.py` once the dependency graph is known. Compare the dry-run
counts, exact confirmation, target blockers, preserved external references, set-based cleanup
and retry semantics. Test missing and wrong confirmation against disposable data.

**Exit check.** Only explicit execution actions can change exchange orders. Duplicate submits
cannot place duplicate orders. Removing keys leaves the owner and history intact. Confirmed
deletion follows the preflight and dependency rules.

## 8. Align clients, Agent, MCP and deployment

- Mirror the eleven router groups for account key requests, accounts, assets, bar configurations,
  holdings, market data, operations, orders, portfolio configurations, project state and signal
  definitions. Match typed schemas, errors and discovery, including untyped success bodies.
- Match the `asset`, `market-data`, `account`, `holdings` and `portfolio` CLI groups,
  including rebalance. Omit Alpaca's rollout-only `portfolio adopt` command. All portfolios
  start with an account and report `adopted: true` in the reference response shape.
  Keep key values out of command arguments. No CLI order submission or portfolio weight authoring.
- Replace the sample Agent with a requester-bound `api/agent/main.py` using `ms_tau_sdk`,
  its agent card, skills extension and four venue-adapted skills. Install authenticated
  `/mcp` in the API. Compare the seven read tools for project state, assets, accounts, bars,
  rebalance rules, portfolios and JobRun status, and six mutation tools for asset registration,
  account management, key requests, bars, rebalance rules and portfolios. Match argument
  validation, safe errors and confirmation. No raw key entry, trading or weight authoring tools.
- Resolve caller, Environment and Agent at runtime in project configuration. Missing Agent
  returns a null UID. Update the monitor to use that response, the new endpoints, safe key entry,
  explicit deletion, status polling and the Binance app key. Remove strategy screens and old
  action calls in the coordinated release. Test a re-created Agent and an unavailable Agent.
- Preserve the Binance workflow and grants. Every workload gets MetaTables reader, Markets
  callers get Markets reader, and submitters get runner only on Jobs they start. Retain the
  Environment Team as namespace editor and scope keyring access to workloads that need it.
  Run `src.migrations.schema_gate.skip_if_schema_behind` first in every non-migration launcher.
  Update that import alongside the package move. Exit zero before runtime or tables on lag.
  Retain the schema migration Job as the only exception. Mirror the opt-in lifecycle driver
  separately from deployed schedules.

**Exit check.** Exercise the monitor and Agent against the candidate release with fake venue
I/O. Compare tool catalog, requester identity, all workload edges and CLI output. Re-run the
HTTP comparison. Resolve every remaining difference or list it for explicit review.

## 9. Verify a fresh installation and release

1. Build the release using only the new package, initial revision and target workflow. Confirm
   the [45 extra operations](adr-0025-contract-comparison.md#retire-45-operations), old CLI
   aliases, strategy workers, credential migration Job and obsolete grants are absent.
2. Initialize an empty connector store with the schema Job. Use a fresh storage identity
   wherever an old table or retained updater progress could collide. Do not empty a time-index
   table to reset its progress. Verify Team grants, schema readiness and launch behavior from
   a second worker. No part of setup may depend on an old Binance database.
3. Against exchange doubles, start with an empty monitor. Register accounts with new inputs,
   resolve assets, publish weights, create two portfolios following one definition and run
   them across several dates. Verify the new history, allocation, order lifecycle and
   retirement. Repeat the setup in another empty environment.
4. At deployment, stop old schedules and ensure outstanding workers have exited. Launch the
   new API, Jobs, Agent and monitor together. Register what the new installation needs through
   the supported interfaces. Do not import old credentials, targets, history or run status.
   Resetting connector state does not cancel exchange orders, change exchange balances or
   authorize deletion of shared Markets data.

**Final evidence.** Supply the exact operation diff, authorization matrix, CLI and tool
comparison, workflow grants, fresh installation results, economic fixtures and remaining
venue differences. Account for all 80 reference operations. No scheduled Job or connector
endpoint should require an internal market-cap strategy or a legacy data source.
