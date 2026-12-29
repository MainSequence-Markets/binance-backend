# ADR 0022: Account Owners Vouched For By Trusted Applications

## Status

Accepted on 2026-11-09 at the owner's request to implement
[binance-connectors#10](https://github.com/MainSequence-Markets/binance-connectors/issues/10),
which also covers [#7](https://github.com/MainSequence-Markets/binance-connectors/issues/7). It
adopts alpaca-connectors ADR 0019, *Account owners vouched for by trusted applications* (accepted
2026-11-07, alpaca-connectors PR #10), for Binance spot and USDⓈ-M futures accounts. The decisions
the Alpaca owner took on 2026-11-07 apply here unchanged: a vouched call reaches only its person's
accounts, a malformed allow-list stops the API from starting, and existing accounts take their
owner from whoever last entered the keys.

It amends:

- [ADR 0019](0019-sdk-request-identity.md): `api/app/identity.py` also reads the request's caller
  context, and only there;
- [ADR 0021](0021-application-encrypted-account-credentials.md) decision 8 ("Ownership stays
  recorded, not enforced"), for vouched calls only.

No Environment lists a vouching caller until that caller meets section 9.

## Terms

| Term | Meaning |
| --- | --- |
| Gateway application | An application that serves its own people, who are not Main Sequence users, and signs in to Main Sequence as an external workload (tdag-django ADR-0056). |
| External person | One of a gateway application's people. Main Sequence knows only the gateway's workload, never the person. |
| Vouching caller | The Main Sequence workload that calls this connector and states which external person a call is for: the gateway itself, or an application the gateway calls. |
| Caller context | The W3C Baggage keys a call carries under the prefix `mainsequence.` (tdag-django ADR-0057). |
| Vouched call | A call whose caller is on the allow-list (section 3) and whose caller context names an external person. |

## Context

Hunch people are not Main Sequence users. They reach Hunch through HunchBackend, a gateway
application (HunchAPI ADR 0010). HunchAPI registers a person's Binance account with the person's
keys, and keeps it only when the connector reports that person as the owner and lists only that
person's accounts (HunchAPI ADR 0026, proposed). Until this decision the connector:

- recorded only `credentials_updated_by_user_uid`, the Main Sequence user who last wrote the keys,
  "recorded, not enforced", and overwritten by every rotation;
- registered by upsert on the key's identifier, so a second registration of the same key replaced
  the keys and the author, whoever sent it;
- listed every account to every caller and returned no owner.

Caller context (tdag-django ADR-0057) lets a gateway name its person in two keys under its own
segment, `mainsequence.<segment>.external_user_gateway` and `.external_user_uid`. Main Sequence
delivers them as received and never checks them, so trust is each application's job: accept
context only from a caller trusted to vouch for it, and ignore it from anyone else.
`mainsequence` 9.0.38 (its ADR 0040) attaches a request's `baggage` to the OpenTelemetry context
once `install_request_identity` has verified the caller; this repository locked 9.0.33.

## Decision

### 1. An owner is a person pair

`(owner_gateway_uid, owner_user_uid)`: a Main Sequence user is `(uid, uid)`; an external person is
`(gateway workload User UID, the gateway's opaque person id)`. A vouched pair whose two values are
equal is refused, so an external person is never reported as a Main Sequence user.

The first registration sets the owner. Rotations, renames and active-state changes never change it.
Removing an account clears it together with the keys (the 2026-11-09 amendment of ADR 0021), so the
next registration claims the account; there is no transfer route.
`credentials_updated_by_user_uid` keeps its meaning: on a vouched call it is the vouching caller,
because the person has no Main Sequence user.

### 2. The acting owner

`api.app.identity.acting_owner()` decides it once per request:

| Call | Acting owner | Caller context |
| --- | --- | --- |
| Requester-bound (an Agent working for a person) | `(requester, requester)` | ignored |
| Caller on the allow-list, both keys present and valid, gateway allowed for that caller | `(gateway, user)` | used |
| Caller on the allow-list, both keys present, gateway not allowed | `403 caller_context_untrusted_gateway` | — |
| Caller on the allow-list, one key only, an empty, oversized or non-printable value, or equal values | `400 caller_context_invalid` | — |
| Caller on the allow-list, neither key | `(caller, caller)` | — |
| Any other caller | `(caller, caller)` | logged as an unverified claim, never used |

A refusal never falls back to the caller's own identity. The gateway is at most 64 characters and
the person id at most 255. Values are only ever bound as statement parameters; results and errors
never quote them.

### 3. The vouching allow-list

`BINANCE_CONNECTORS_VOUCHING_CALLERS`, set on the API in
`.mainsequence/workflows/binance-connectors-api.yaml`, is a JSON list:

```json
[{"caller_uid": "<vouching caller workload User UID>", "segment": "<segment>", "gateway_uids": ["<gateway workload User UID>"]}]
```

The connector reads `mainsequence.<segment>.external_user_gateway` and
`mainsequence.<segment>.external_user_uid` and names no application in code. Unset or `[]` means no
caller vouches, which is the behaviour before this decision. A malformed value fails
`create_app()`, so the deployment shows the failure and the previous revision keeps serving,
instead of silently registering accounts to the vouching caller itself. The workflow declares `[]`.

### 4. Reading caller context

Routes and services never read baggage. Only `api/app/identity.py` does, through
`opentelemetry.baggage`, filled by the SDK from `mainsequence` 9.0.38. The connector adds no
middleware or header parsing. Malformed or oversized baggage is no context and never fails a
request.

### 5. Registration

`POST /v1/accounts` keeps its shape: the keys pass once in the body, are stored encrypted
(ADR 0021) and are never returned or logged. Once Binance has accepted the keys and before any
write (the currency asset registration included), `register_binance_account(owner=...)` reads the
detail row for that key's identifier and compares its owner with the acting owner:

- no row, or a row without an owner: the acting owner becomes the owner;
- the same owner: registration proceeds, the owner unchanged;
- another owner: refused with `409 account_owned_by_another`, whose message never names the owner.

The registration preflight reports the same refusal as a blocker. The check and the upsert are
separate statements; two owners registering the same key at the same moment resolve to the last
writer, and both need that key. The CLI passes no owner and leaves the recorded owner alone.

### 6. A vouched call reaches only the person's accounts

On a vouched call every route that names an account checks it with
`require_account_access(account_uid, owner)`. An account the person does not own answers
`404 not_found`, the same answer as a missing account, and nothing is read from Binance. This covers:

- `GET`, `PATCH` and `DELETE /v1/accounts/{account_uid}`, its `actions/refresh` and `actions/sync`;
- every route under `/v1/accounts/{account_uid}/holdings` (a router dependency);
- the bulk `actions/remove` and `actions/capture-holdings` and their preflights, for every uid in
  the selection.

An `account_sync` operation belongs to the acting owner, so `GET /v1/operations/{operation_uid}`
serves a person's operation only to calls for that person. No other route names an account. Calls
that are not vouched are unchanged and read nothing extra.

### 7. Listing by owner

`GET /v1/accounts` accepts `owner_gateway_uid` and `owner_user_uid`, both or neither (otherwise
`400`), matched exactly against the detail tables. On a vouched call the listing is the person's
accounts, and a filter can only narrow it. Account discovery lists both as filterable fields.

### 8. Storage and records

- Revision `0022` adds `owner_gateway_uid` (`String(64)`) and `owner_user_uid` (`String(255)`),
  nullable, and one index on the pair, to `binance_connectors__acct_spot` and `__acct_usdm`. It fills
  both from `credentials_updated_by_user_uid` on rows that still hold keys; a row without an author,
  or a removed one, keeps a null owner until it is registered again. It adds only (ADR 0020,
  rule 5). Operators review the hosted accounts' owners once in each Environment after it runs.
- `AccountResponse` gains `owner: {gateway_uid, user_uid} | null` and keeps
  `credentials_updated_by_user_uid`.
- The API logs the acting owner pair on registration, rotation, removal, holdings capture and sync.
  The pair is public by contract (ADR-0057 §2); keys never appear.

### 9. What a vouching caller must do

Before an entry is added, the vouching caller:

1. sends the two keys to the connector only on a call made for a person it verified on the inbound
   request, with its own proof from the gateway;
2. removes its segment's `external_user_*` keys from the baggage it forwards on every other call to
   the connector, including calls made for a Main Sequence user;
3. runs Jobs that call the connector with a person's context only under run permission that only
   it holds, and lists them here only if they forward the context;
4. checks `owner` on the registration response before it links the account to the person.

### 10. Unchanged

Main Sequence users, the monitor and the CLI act as `(acting user, acting user)` or record no owner.
Jobs read no caller context. Main Sequence decides nothing from caller context; this connector
decides only what sections 2, 5 and 6 say.

## Names

| Name | Kind |
| --- | --- |
| `owner_gateway_uid` (`String(64)`), `owner_user_uid` (`String(255)`), and their index | columns of both account detail tables |
| `0022` (`0022_adr_0022_account_owner.py`) | migration revision |
| `BINANCE_CONNECTORS_VOUCHING_CALLERS` (`caller_uid`, `segment`, `gateway_uids`) | API environment variable |
| `external_user_gateway`, `external_user_uid` under `mainsequence.<segment>.` | caller context keys read |
| `owner` (`gateway_uid`, `user_uid`) on `AccountResponse` | response field |
| `owner_gateway_uid`, `owner_user_uid` on `GET /v1/accounts` | query parameters |
| `caller_context_invalid` (400), `caller_context_untrusted_gateway` (403), `account_owned_by_another` (409) | error codes |
| `acting_owner()`, `require_account_access()` | functions |

## Alternatives considered

- **An owner field in the registration body.** Rejected: a body is not an identity, it covers only
  registration, and caller context already travels on every call.
- **Verify the gateway's own proof of the person.** Rejected: that proof is addressed to the
  application the gateway calls, which does not forward it.
- **Trust any caller's context.** Rejected: anyone who may call the API could name any owner.
- **Keep the owner after removal.** Rejected: the row stays after removal (ADR 0021 amendment), so
  the owner would hold the key's identifier forever and nobody could register it again.

## Consequences

- HunchAPI can register and list a Hunch person's Binance accounts once it meets section 9 and the
  allow-list names it.
- Applications that read `credentials_updated_by_user_uid` as the owner move to `owner`.
- Registering a key another owner holds is refused instead of taking it over.
- The connector moves to `mainsequence` 9.0.38, and the vendored SDK skills to the same version.
- The monitor (binanceconnectorsmonitor) can show `owner` on the account detail; that change is in
  its own repository.

## Verification

The provider's `tests/test_account_ownership.py` and the shared
[test_ownership.py](https://github.com/MainSequence-Markets/ms-markets-connectors/blob/development/conformance/test_ownership.py) exercise the SDK's local request identity,
which attaches the `baggage` header once it has verified the caller. It covers every row of
section 2's table, the allow-list (empty, valid, each malformed shape, application creation failing,
the workflow's `[]`), registration (another owner refused before any write; new, unowned and
same-owner registrations recording the owner with the caller as key author; no owner from the CLI;
a rotation writing no owner; removal clearing it), the API (owner on responses, `409`, the preflight
blocker, the scoped and filtered listing, every route of section 6 answering `404` for another
person's account without calling its service, the person's own account, a Main Sequence caller
reading nothing extra, operations owned by the person), and revision `0022` (parent, columns, index
names equal to the models', backfill). **Not verified:** the hosted migration, the owner review,
and a vouched call from HunchAPI.

## Code

- `src/account/ownership.py`: the owner pair, the registered owner, the refusal.
- `src/account/binance_account_details.py`, `src/migrations/versions/binance_connectors/0022_adr_0022_account_owner.py`.
- `src/account/services.py`: the check before any write, the owner on the row, its removal.
- `api/app/caller_context.py`: the allow-list, validated by `create_app()`.
- `api/app/identity.py`: `acting_owner()`.
- `api/app/services/accounts.py`: `require_account_access()`, the owner filter, the action log.
- `api/app/routers/accounts.py`, `holdings.py`, `operations.py`, `api/app/services/account_sync.py`.
- `api/app/errors.py` and `schemas.py`: `409 account_owned_by_another`, `owner`.
- `pyproject.toml`, `uv.lock`: `mainsequence` 9.0.38; `.agents/skills/mainsequence/` refreshed.
- `.mainsequence/workflows/binance-connectors-api.yaml`: `BINANCE_CONNECTORS_VOUCHING_CALLERS: "[]"`.
