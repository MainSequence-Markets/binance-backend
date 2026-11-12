# Capability API

The repository exposes the same core capability structure as Alpaca Connectors for project state,
assets, accounts, immutable account holdings, Universe sources, and Asset Universes. The implementation is a thin provider adapter:
canonical account, asset, and holdings access delegates to `ms-markets`; Binance-specific discovery,
credential validation, registration, and snapshots remain under `src/`.

## Route Families

- `/health` and `/v1/project-state/*`
- `/v1/assets`, discovery, registration plan/execute, and observable registration operations
- `/v1/accounts`, registration preflight/create, refresh, update, sync, and removal (which deletes
  the stored keys and deactivates the account)
- `/v1/accounts/{account_uid}/holdings`, latest snapshots, capture preflight/action, and snapshot
  detail
- `/v1/market-data/bar-configurations`, discovery, CRUD, and deterministic shared-dataset resolution
- `/v1/signal-jobs`, discovery, CRUD, run/pause/resume/reconcile, Job runs, and signal observations
- `/v1/portfolio-rebalance-configurations`, discovery, CRUD, and persisted-calendar policy
- `/v1/portfolio-configurations`, discovery, exposure capabilities, CRUD, read-only preflight,
  run submission, Job runs, and ledger-derived accounting results
- `/v1/operations/job-runs/{job_run_uid}`, owned JobRun status, logs, image, commit, and failure details
- `/v1/operations/{operation_uid}`, an `account_sync` operation, to the acting owner that started it
- `/v1/universe-sources`, discovery, CRUD, and read-only CoinLore preview
- `/v1/universes`, discovery, CRUD, assets, dry-run/execute Run, lock, unlock, and removal
- `/v1/derived-universes`, discovery, CRUD, assets, persisted mappings, and dry-run/execute
  materialization

The canonical `Stablecoins` Universe is ensured before every ordinary Universe registration, not during API startup. Its initial membership registers all connector-maintained stablecoin symbols as currency Assets. Users can replace that membership through `PATCH /v1/universes/{universe_uid}` with `currency_symbols`; `/v1/assets/currencies` then exposes exactly those members to Futures and portfolio quote-asset pickers. Repeated registration checks preserve every non-empty user-maintained membership.

The Universe lock is a soft lifecycle gate, not deletion and not a global Job control. New
Universes are unlocked. Locking blocks Universe Run, creation of a new signal configuration, and the
next market-cap signal calculation. It preserves the linked category and membership, published
data, configurations, results, and Job definitions. A source that remains enabled can still be
previewed. Existing scheduled Jobs must be managed separately; Portfolio Jobs may continue from
already-published signal and bars data because they do not rerun the Universe or source Signal Job.
The API field is `is_locked`; bulk lifecycle routes are `POST /v1/universes/lock` and
`POST /v1/universes/unlock`.

Signal creation accepts a `derived_universe_uid` and resolves the project's single
`BinanceMarketCapTS` table internally. Portfolio creation accepts a
`bars_configuration_uid` and optional `initial_nav`; its exposure path is inferred from the
Derived Universe, and USD-M perpetual exposure requires a positive initial NAV. Preflight consumes
the persisted Future mappings plus the one canonical
`BinancePerpetualFundingRateTS` dataset. Neither workflow accepts a TimeIndexMetaTable UID.

Signal and portfolio configurations run on the two Jobs declared in
`.mainsequence/workflows/binance-connectors-api.yaml`, one per kind, and a dispatcher Job per kind
starts the daily scheduled runs
([ADR 0018](adr/0018-workflow-declared-configuration-jobs.md)).

- **Requests.** Create and update requests accept `scheduled` (default true). It decides whether
  the kind's daily scheduled run includes the configuration. A request that still sends nested
  `job` settings gets 422, because the schedule and compute belong to the workflow file.
- **Signal actions.** `pause` and `resume` set `scheduled`. `reconcile` only ensures the signal's
  metadata.
- **Responses.** They report the kind's Job as `job_uid` and `job`: its compute and image, with
  the schedule of the kind's dispatcher. Both are null until a push creates the Job on the branch,
  and the schedule is null while the dispatcher does not exist. A signal is `ready` when it is
  scheduled and the dispatcher has a schedule.
- **Runs.** A run returns 202 with the JobRun UID and a `status_url`. Run lists and
  `/v1/operations/job-runs/{job_run_uid}` find a configuration's runs by their
  `--configuration-uid` argument.

## Account Sync And Removal

`POST /v1/accounts/{account_uid}/actions/sync` takes no body and works for spot and USDⓈ-M futures
accounts alike. It runs the holdings capture in the request: it reads the account's registration
once, reads the Binance account with its stored keys and publishes one `AccountHoldingsSet` into
ms-markets in one Markets call (`registerAccount`,
[ADR 0023](adr/0023-one-markets-call-per-registration-and-sync.md)). The account's name and flags
are sent as they are, so a sync never reactivates a deactivated account, and the detail row is
written only when a column Binance reports changed. The holdings capture, the refresh and the bulk
capture make the same call; the bulk capture reads every selected account in one batch, and a
vouched call's access check passes its read on. It answers 200 with a terminal
`ObservableOperation[AccountSyncRequest, AccountSyncResult]`, `action: "account_sync"`:

- `succeeded`: `result` carries `account_uid`, `holdings_set_uid`, `time_index`, `holdings_rows`
  and `extra.unresolved_symbols`.
- `failed`: the capture ran and failed; `error` carries the sanitized `code`, `message` and
  `retryable`. Markets refusing the registration as a conflict (an asset this account holds is
  registered with another type) is `account_registration_conflict`, not retryable, with a fixed
  message; the holdings capture and the refresh answer it as `409`.

A refused request is an HTTP error and starts no operation: 404 for an unknown account or, on a
vouched call, another person's account; 409 `account_credentials_missing` for an account with no
stored keys (a removed one included). `GET /v1/operations/{operation_uid}` returns the operation to
the acting owner that started it and 404 to anyone else. Operations live in the API process (`msm.api.http.InMemoryOperationStore`), so a
restart forgets them. The request and result types are defined in `api/app/schemas.py` until
ms-markets ships them in `msm.api.http` (mainsequence-projects/MainSequenceMarkets#44).
`.../holdings/actions/capture` stays until HunchAPI has moved to the sync.

Removing an account (`DELETE /v1/accounts/{account_uid}` or the bulk `POST
/v1/accounts/actions/remove`) deletes its stored `api_key` and `api_secret`, then deactivates the
`Account`, and clears the account's owner. The detail row, its `api_key_fingerprint` and the
holdings history stay. The response says `credentials_deleted: true`. Registering the same key again stores new envelopes on the same
row and reactivates the same `Account`, whose identifier comes from the key's fingerprint and the
family.

Collection responses use `items` plus `pageInfo`. Discovery responses use
`command-center.resource_discovery@v1`, and account bulk preflights use
`command-center.bulk_action_preflight@v1`.

## Account Owners

Every account has an owner, a person pair returned as `owner: {gateway_uid, user_uid}`
([ADR 0022](adr/0022-account-owners-vouched-for-by-trusted-applications.md)). A Main Sequence user
is `(uid, uid)`. A person a gateway application serves, who is not a Main Sequence user, is
`(gateway workload User UID, the gateway's person id)`. The first registration sets the owner;
rotations never change it; removal clears it.

- **Vouching.** A caller listed in `BINANCE_CONNECTORS_VOUCHING_CALLERS` (a JSON list of
  `{caller_uid, segment, gateway_uids}`, `[]` in the workflow) may name a person in the W3C Baggage
  keys `mainsequence.<segment>.external_user_gateway` and `.external_user_uid`. Context from any
  other caller is ignored. An untrusted gateway is `403 caller_context_untrusted_gateway`; one key,
  equal values or an invalid value is `400 caller_context_invalid`. A malformed allow-list stops the
  API from starting.
- **Registration.** Registering a key another owner holds is `409 account_owned_by_another`, before
  any write; the preflight reports it as a blocker. A registration is one Markets call plus the
  detail-row write and answers from what it wrote, without reading the account back.
- **Scope.** A vouched call reaches only the person's accounts: every route that names an account
  (the account, its refresh and sync, its holdings, the bulk remove and capture) answers 404 for
  anyone else's. `GET /v1/accounts` lists only the person's accounts.
- **Listing filters.** `GET /v1/accounts?owner_gateway_uid=...&owner_user_uid=...`, both or neither.

Calls for Main Sequence users are unchanged.

## Credential Boundary

Account registration (`POST /v1/accounts`, its `registration/preflight`) and `PATCH
/v1/accounts/{uid}` accept the Binance credentials themselves, `api_key` and `api_secret`, as
`SecretStr` fields; Secret names are rejected (`extra="forbid"`). The API validates them against
Binance, then stores them in the `api_key` and `api_secret` columns of the account's detail row,
which are application-encrypted columns sealed under the `BINANCE_CONNECTORS_DATA_KEY` Secret
([ADR 0021](adr/0021-application-encrypted-account-credentials.md)). A `PATCH` replaces both
values together and must keep the account's identity. Refresh and holdings capture decrypt them in
the API process; a process that cannot read the Secret fails with a sanitized 503 and never falls
back to plaintext or to a shared Secret.

A key Binance refuses (HTTP 401, or a 4xx with code `-1002`, `-1022`, `-2014`, `-2015` or
`-2017`) is `400 binance_credentials_rejected`, not retryable, on registration, its preflight,
`PATCH` and refresh; a sync that hits it is a `failed` operation with that code. Its message is
fixed and never carries Binance's text or a key. Binance unreachable or failing (5xx, a 403 from
its WAF, 418, 429, timeouts) stays `503 dependency_unavailable`
([ADR 0021](adr/0021-application-encrypted-account-credentials.md), 2026-11-10 amendment).

Responses carry `api_key_fingerprint`, `has_credentials`, `credentials_updated_at` and
`credentials_updated_by_user_uid` (the requester when the request worked for a person, else the
caller), never a credential or a Secret name. The API lists no Secrets.

The runtime supports Binance live endpoints. It does not label live provider reads as paper trading.

## Authentication

`create_app()` in `api/app/main.py` mounts the routers and then calls
`mainsequence.server.fastapi.install_request_identity(app)` once
([ADR 0019](adr/0019-sdk-request-identity.md)). The platform's FastAPI launcher
(PodDeploymentOrchestrator since `3057764`) serves an application only when
`app.state.mainsequence_request_identity` declares that installation with the deployment's caller
mode and public routes. Without it every new revision fails at startup with `Application request
identity is not installed`, and the previous revision keeps serving.

Every route needs an authenticated caller, `/health` and the OpenAPI document included. The
workflow declares no `public_ingress`, so the deployment's `FASTAPI_PUBLIC_INGRESS` is empty and no
route admits anonymous requests. Platform readiness probes use the launcher's own
`/ms-health-deployment`, which answers outside the application.

| Where | Caller proof | Rejected |
| --- | --- | --- |
| Hosted | The platform-signed caller assertion (`X-MainSequence-Caller-Assertion`) that the gateway forwards, verified against the issuer, key URL, release and Environment the backend sets on the deployment; since `mainsequence` 9.0.18 it must also carry the caller's `is_organization_admin`, and since 9.0.32 it names no teams and no claim outside the exact set | 401 for a missing, invalid, expired or foreign assertion, or one with a missing or extra claim; 503 while the caller keys cannot be fetched |
| Local, without deployment markers | `Authorization: Bearer <token>`, checked against `MAINSEQUENCE_ENDPOINT/api/v1/users/me/` | 401 for a missing or rejected token, or an `X-User-UID` that names someone else; 503 when the backend fails or `MAINSEQUENCE_ENDPOINT` is unset |

A rejected request never reaches the application; its body is `{"detail": "<message>"}`.
`X-User-UID` alone never names a caller, and `X-User-ID` is rejected. `OPTIONS` requests, CORS
preflights included, need no caller. The application's CORS middleware wraps the request identity,
so an allowed browser origin can read a 401 or 503.

Routes read the caller with `request_user_uid()` in `api/app/identity.py`, which calls
`mainsequence.client.User.get_logged_user()`. Nothing reads identity headers, `request.state` or the
process's own SDK user to identify a caller. A route reached without a bound caller, which only a
route the deployment declares public could be, answers 401 with the `unauthenticated` error code.
The caller is used in three places:

- `/v1/project-state/configuration` reports it as `request_user_uid`;
- an asset registration operation belongs to the caller that started it, and anyone else polling it
  gets 404;
- discovery responses are private, and their `ETag` is scoped to the caller.

The identity says who called, not what the caller may do; authorization is unchanged. These
guarantees cover HTTP. The API serves no WebSocket route, and the SDK takes a WebSocket caller from
the gateway's `X-User-UID` header, which nothing verifies in a local run: review that contract
before adding one.

## Runtime And Errors

The FastAPI lifespan attaches one complete `ms-markets` model union through
`create_api_markets_runtime()`. Runtime startup is attach-only and never migrates. In hosted
environments the deployment workflow runs the `migrate-binance-connectors` Job before the API
deploys (`.mainsequence/workflows/binance-connectors-api.yaml`); a failed migration keeps the
previous release serving.

Unhandled dependency errors cross the HTTP boundary as a sanitized 503 response. Discovery responses
are caller-scoped, private, and revalidated; operation polling responses are not cached. The caller
is the one the request identity verified (see [Authentication](#authentication)).

## Local Serve

The local API checks each request's Bearer token against the backend at `MAINSEQUENCE_ENDPOINT`.
Start it with the backend of your `mainsequence login` session, for example
`http://local-backend:8000`, and call it with a token from that session:

```bash
mainsequence refresh-token
MAINSEQUENCE_ENDPOINT=<backend URL> uv run uvicorn api.app.main:app --host 127.0.0.1 --port 8321 --reload
curl -H "Authorization: Bearer $(uv run mainsequence auth token)" http://127.0.0.1:8321/health
```

Development-backend access tokens last five minutes, so ask `mainsequence auth token` again for each
call. A request without a token gets 401, and one the backend does not accept gets 401 too.

The served API attaches to the tables of the MetaTables API its process selects. The Environment's
hosted API is migrated by the deployment workflow's migration Job; never migrate it from a developer
session. For schema work, apply the revisions to the local runtime with
`metatables --local migrations upgrade --provider src.migrations:migration`.

From VS Code, select **Local: Binance API + monitor** to start this API and the sibling Binance
monitor Vite site together. The compound launch uses `http://127.0.0.1:8321` for the API,
`http://127.0.0.1:5174` for the site, and stops both processes when the debug session ends. The API
launch reads `MAINSEQUENCE_ENDPOINT` from `.env`. The site's dev server forwards the page's API
requests to this API through its local API proxy, which adds your access token from
`mainsequence --json auth token` and renews it before it expires; the launch points
`MAINSEQUENCE_CLI` at this repository's `.venv/bin/mainsequence`. The CLI session and `.env` must
name the same backend, or the API answers 401. The API allows both `http://localhost:5174` and
`http://127.0.0.1:5174` by default for direct local calls; set `BINANCE_CONNECTORS_CORS_ORIGINS` to
override that comma-separated allowlist.

For offline contract tests, `create_app(attach_runtime=False)` skips platform attachment. Tests
authenticate the way callers do, through the fixtures in `tests/conftest.py`: `local_caller` sends
Bearer tokens that a loopback stand-in for `users/me` accepts, and `hosted_caller` sends caller
assertions signed by a test key under the environment the backend gives a deployment.

## Shared Package Boundary

`ms-markets` 1.0.14 ships the provider-neutral `msm.api.http` toolkit. This adapter imports its
collection and discovery contracts, bulk-action request and preflight contracts, sanitized error
mapping, and observable-operation models and store. Binance keeps only provider resource declarations,
request schemas, credential handling, registration callbacks, and holdings behavior.

The shared `InMemoryOperationStore` used for asset registration is process-local. It provides the
canonical owner-scoped observable-operation contract but is not restart-safe or suitable for multiple
API workers. A multi-worker deployment must replace it with a durable shared store implementing the
same contract.

The repository consumes ms-markets 1.0.16 for position-aware portfolios. Its
rebalance strategy owns execution sizing and costs, its accounting configuration
owns valuation and lifecycle models, and `PortfolioEngine` is the only
coordinated simulation and ledger-publication entry point. The Binance USD-M Job
composes the engine with persisted execution terms, canonical marks, variation
margin, and funding. The accounting result route uses the upstream pure ledger
projections and resolves the canonical ledger internally.
