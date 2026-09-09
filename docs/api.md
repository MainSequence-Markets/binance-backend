# Capability API

The repository exposes the same core capability structure as Alpaca Connectors for project state,
assets, accounts, and immutable account holdings. The implementation is a thin provider adapter:
canonical account, asset, and holdings access delegates to `ms-markets`; Binance-specific discovery,
credential validation, registration, and snapshots remain under `src/`.

## Route Families

- `/health` and `/v1/project-state/*`
- `/v1/assets`, discovery, registration plan/execute, and observable registration operations
- `/v1/accounts`, Secret-reference selection, registration preflight/create, refresh, update, and
  deactivation
- `/v1/accounts/{account_uid}/holdings`, latest snapshots, capture preflight/action, and snapshot
  detail

Collection responses use `items` plus `pageInfo`. Discovery responses use
`command-center.resource_discovery@v1`, and account bulk preflights use
`command-center.bulk_action_preflight@v1`.

## Credential Boundary

Account registration accepts only `api_key_secret_name` and `api_secret_secret_name`. The API rejects
raw credential fields, returns only Secret names, and stores those references in the canonical
`Account.metadata_json`. Secret values are resolved only inside the authenticated Binance provider
service and are never written to MetaTables or returned by the API.

The runtime supports Binance live endpoints. It does not label live provider reads as paper trading.

## Runtime And Errors

The FastAPI lifespan attaches one complete `ms-markets` model union through
`create_api_markets_runtime()`. Runtime startup is attach-only: apply the repository migration
provider before starting the API.

Unhandled dependency errors cross the HTTP boundary as a sanitized 503 response. Discovery responses
are caller-scoped, private, and revalidated; operation polling responses are not cached. Request-bound
identity is read from `request.state.user_uid`, as injected by the Main Sequence platform.

## Local Serve

After authentication and migrations:

```bash
mainsequence code-repository refresh-token --path .
mainsequence migrations upgrade --provider src.migrations:migration head
uv run uvicorn api.app.main:app --host 0.0.0.0 --port 8000
```

For offline contract tests, `create_app(attach_runtime=False)` skips platform attachment.

## Shared Package Boundary

`ms-markets` 1.0.13 already supplies the reusable row APIs and service operations used here, including
account lists/details, account holdings, asset rows, and CRUD. Its source repository also contains a
broader FastAPI application, but that application is not shipped in the 1.0.13 wheel. Therefore this
repository keeps only the minimum HTTP collection/discovery/preflight/error facade required for the
Binance adapter. Moving those remaining HTTP-only helpers into an installable `ms-markets` API extra
requires an upstream `ms-markets` packaging/release change; they should be deleted here once that
released surface is available.

Asset-registration operation state is currently process-local. A multi-worker or restart-safe release
requires the same upstream durable operation store before enabling more than one API worker.
