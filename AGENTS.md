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
`access.branches: [{repository: MetaTables, level: view}]`, and the API declares `edit` on exactly
the Jobs it starts runs of. The tables belong to one platform Team per Environment, with Writer on
the `binance-connectors` and `mainsequence.markets` namespaces and the workload Users of those
resources as members. An Organization admin sets the Team up in the platform and MetaTables
Security; never grant a table directly to a workload User, and never run the migration Job as an
admin to get around a refusal. See ADR 0020 and `docs/operations/index.md#workload-access-and-the-owning-team`.

Binance account credentials are the `api_key` and `api_secret` columns of
`binance_connectors__acct_spot` and `__acct_usdm`, declared
`metatables.EncryptedString(secret="BINANCE_CONNECTORS_DATA_KEY")`. Write them only through the
model (`src/account/services.py`), read them only with `load_account_credentials`, and never add a
plaintext, environment-variable or shared-Secret fallback, a Secret-name request field, or a log or
response that carries a value. The keyring Secret is created by a person with `metatables encryption
new-keyring` and granted with `access.secrets` in the workflow file; never store a credential in a
platform Secret or in `Account.metadata_json`. See ADR 0021.

Main Sequence SDK guidance: `.agents/skills/mainsequence/`.
