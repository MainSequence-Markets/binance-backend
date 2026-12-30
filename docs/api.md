# Binance capability API

The `binance` FastAPI resource exports `api/app/main.py`. The app lives under
`src/binance_connectors/api/app`. Its OpenAPI document describes 80 operations. Read the
[contract comparison](implementation_tasks/adr-0025-contract-comparison.md) for all differences.

## Authentication

The Main Sequence SDK verifies every request. It installs identity once after all routers.
Only the SDK user and verified requester supply identity. Only `acting_owner()` reads W3C
Baggage and only for configured `BINANCE_CONNECTORS_VOUCHING_CALLERS`. Other people's accounts
are hidden from external callers. The workflow declares no public ingress. The same app mounts
the authenticated MCP server at `/mcp`.

## Account capabilities

Read `accounts` from `GET /v1/project-state/capabilities` before displaying account actions.
A missing switch means that action is unavailable. The API checks authorization on every call.
Only Spot enables key requests. USD-M accepts direct managed credential entry.

Send only changed fields to `PATCH /v1/accounts/{account_uid}`. Use JSON booleans for
`account_is_active` and omit unchanged fields, including credentials. Registration preflight
returns `binance_asset_ids_to_register` and `unresolved_symbols`. Resolve any missing symbols
before submitting. A completed registration key request includes the newly created `account_uid`.
For history and latest holdings, repeat `asset_identifier` once per desired asset.

## Application flow

1. Read `GET /v1/project-state/configuration` for profiles, Environment and Agent. When `accounts.key_requests`
   is enabled, offer a key entry link. Otherwise preflight and create a managed account directly.
   Paper is the default. The API accepts `api_key` and `secret_key` inside `credentials` with
   `source` equal to `managed`. Never log the body.
2. Plan and execute `POST /v1/assets/registration/plan` and `/v1/assets/registration/execute`
   with the registered `account_uid` and `symbols`. Use the resulting canonical identifiers.
3. Create `POST /v1/signal-definitions` with `account_uid`, `key` and `name`. Publish complete
   signed observations through `POST /v1/signal-definitions/{definition_uid}/weights`. The
   timestamps must advance. Each omitted asset leaves the target.
4. Create a rule using `POST /v1/portfolio-rebalance-configurations`. Send `name`, `account_uid`,
   `signal_definition_uid` and `rebalance_configuration_uid` to `POST /v1/portfolio-configurations`.
   Alternatively create through `/v1/portfolio-configurations/provided-weights` with named or
   inline inputs. A repeated key returns its completed creation without publishing or rerunning.
5. Start `POST /v1/portfolio-configurations/{configuration_uid}/actions/run`, poll the returned
   JobRun and inspect portfolio detail. Account sync captures holdings first. When a target
   exists, sizing and allocation follow. First-rebalance deferral is explicit.

## Orders and deletion

The account orders collection and its `actions/submit/preflight`, `actions/submit`,
`actions/sync` and `actions/cancel` routes are the execution boundary. Only explicit submit
and cancel actions change exchange orders. Use a unique client ID for each distinct order.
Retain the batch ID and terms for a retry. Reconcile an unknown outcome before resubmission.

Removing keys keeps ownership and history. Full account deletion requires a separate preflight
and exact `DELETE <account_uid>` confirmation. A current target can block portfolio retirement.
See [the lifecycle decision](adr/0025-binance-connector-backend.md).
