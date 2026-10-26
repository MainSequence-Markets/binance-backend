# AGENTS.md

## Project-Specific Instructions

The capability API authenticates callers only through the Main Sequence SDK request identity:
`create_app()` in `api/app/main.py` calls `mainsequence.server.fastapi.install_request_identity`
once, after every router is mounted, and the platform's FastAPI launcher refuses to serve an app
without it. Routes get the caller only from `request_user_uid()` in `api/app/identity.py`, which
calls `mainsequence.client.User.get_logged_user()`. Never read the caller from identity headers,
`request.state` or the process's own SDK user, and never add a local, synthetic or header fallback.
Every route needs a caller except the routes the workflow declares in `public_ingress` (none). The
vendored SDK `api_surfaces` skill describes the same contract. These guarantees cover HTTP: review
the SDK's WebSocket identity contract before adding a WebSocket route. See ADR 0019 and
`docs/api.md#authentication`.

Every workload in `.mainsequence/workflows/binance-connectors-api.yaml` declares
`access.branches: [{repository: MetaTables, level: view}]`, every workload that calls the Markets
API also declares `{repository: MainSequenceMarkets, level: view}`, and the API declares `edit` on
exactly the Jobs it starts runs of. The tables belong to one platform Team per Environment, with
Writer on the `binance-connectors` namespace and the workload Users of those resources as members.
An Organization admin sets the Team up in the platform and MetaTables Security; never grant a table
directly to a workload User, and never run the migration Job as an admin to get around a refusal.
See ADR 0020 and `docs/operations/index.md#workload-access-and-the-owning-team`.

Markets registries (assets, asset types, currency spots, futures, indexes, asset categories and
memberships, calendars, accounts, holdings, portfolios, signal metadata) are reached only through
the Markets API (ms-markets ADR 0047): every entrypoint calls a `src/assets/msm_runtime.py` helper,
which selects ms-markets' remote row backend and attaches only this repository's tables. Use the
`msm.api` row calls and the set-based helpers in `src/markets_api.py` (one call per set, never one
per row); never import a Markets table class to build a statement or attach one, and keep every own
row class's `__required_tables__` to this repository's tables. A new
Markets write needs its resource in the Markets `MARKETS_REGISTRY_WRITERS` constant for the
workloads that make it; list it in `docs/operations/index.md#markets-api-access`.

Signal and portfolio time series live in this repository's instances of the ms-markets contracts
(`src/portfolios/series_storage.py`, revisions 0019 and 0020). Bind every signal, portfolio,
calendar-event, ledger and interpolation updater through those helpers: a configuration's
`series_storage` decides between its instances (`provider`) and the core tables its history has not
left yet (`markets`); only `binance-connectors portfolio move-series` changes it (`--rollback`
changes it back). It runs ms-markets' shared series moves (`msm_portfolios.services.series_moves`),
which register the Markets catalog row and bind signals only after the copy; keep the copy and the
catalog order there, not in this repository. Never recompute history
into an empty instance, and never change an updater's configuration to move it: the output table
is not part of the update hash.

Binance account credentials are the `api_key` and `api_secret` columns of
`binance_connectors__acct_spot` and `__acct_usdm`, declared
`metatables.EncryptedString(secret="BINANCE_CONNECTORS_DATA_KEY")`. Write them only through the
model (`src/account/services.py`), read them only with `load_account_credentials`, and never add a
plaintext, environment-variable or shared-Secret fallback, a Secret-name request field, or a log or
response that carries a value. The keyring Secret is created by a person with `metatables encryption
new-keyring` and granted with `access.secrets` in the workflow file; never store a credential in a
platform Secret or in `Account.metadata_json`. See ADR 0021.

Main Sequence SDK guidance: `.agents/skills/mainsequence/`.
