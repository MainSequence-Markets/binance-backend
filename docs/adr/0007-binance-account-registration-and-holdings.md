# ADR 0007: Binance Account Registration And Holdings Snapshots

Status: Accepted (implemented offline; live apply pending); migrations now follow
[ADR 0016](0016-deployment-migration-job.md): local development applies them with
`metatables --local migrations upgrade --provider src.migrations:migration`, and hosted runtimes are
migrated only by the deployment workflow's migration Job. The registration contract is amended by
[ADR 0023](0023-one-markets-call-per-registration-and-sync.md): a registration and a holdings sync
are one Markets call (`registerAccount`, ms-markets ADR 0051) plus the detail-row write

Date: 2026-06-02

## Context

The project registers Binance **assets** into ms-markets (`Asset` / `CurrencySpot` / `Future`) and
extends them with a project-owned detail table (`BinanceAssetCharacteristics`). It does **not** yet
register Binance **accounts** or record account **holdings**.

ms-markets already provides the account machinery (verified against installed ms-markets 0.0.26 and
the `accounts/account_workflow` skill):

- `msm.api.accounts.Account` — typed row API. `Account.upsert(unique_identifier=..., account_name=...,
  is_paper=..., account_is_active=..., account_group_uid=..., ...)`, `__upsert_keys__ =
  ('unique_identifier',)`, `__required_tables__ = [AccountGroupTable, AccountTable]`. Fields include
  `uid, unique_identifier, account_name, is_paper, account_is_active, account_group_uid,
  holdings_data_node_uid, metadata_json`.
- `msm.data_nodes.accounts.AccountHoldings` — an asset-indexed DataNode whose
  `_required_output_table()` is `AccountHoldingsStorage`, keyed by
  `(time_index, account_uid, unique_identifier)`. Holdings are published by attaching a frame
  (`set_frame(...)`) and calling `run(...)`.
- `msm.services.build_account_holdings_frame(*, holdings_date, account_uid, positions,
  holdings_set_uid=None, is_trade_snapshot=False, target_trade_time=None) -> pd.DataFrame`.

The account model is **extended** exactly like assets: keep `AccountTable` small; put venue/provider
fields in a one-to-one detail table keyed by `account_uid` (`asset_model_extension` skill). The
analog for this project is per-account-family Binance detail tables.

Two project-specific facts:

- **No authenticated Binance code exists yet.** All current Binance fetches hit unauthenticated
  public endpoints (`src/http_utils.py`). Reading a Binance account/balances requires **signed**
  requests (HMAC-SHA256 over the query string with the API secret, `X-MBX-APIKEY` header). This ADR
  introduces that for the first time, isolated in the new `account` package.
- **Project MetaTables register through the SDK migration provider, not at runtime** (ADR 0006). The
  new detail tables must be added to `src/migrations/__init__.py` and migrated with
  `mainsequence migrations upgrade head --provider src.migrations:migration`.

## Decision

Add a `src/account/` package that mirrors the asset pattern for Binance accounts:

1. **Detail MetaTables** (`src/account/binance_account_details.py`) — one-to-one extensions of
   `AccountTable`, analogous to `BinanceAssetCharacteristics`:
   - `BinanceSpotAccountDetails` and `BinanceFuturesAccountDetail`
   - each `MarketsMetaTableMixin, MarketsBase`, with `account_uid` as **primary key + FK** to
     `AccountTable.uid` — a plain auto-named `sqlalchemy.ForeignKey(f"{AccountTable.__table__.fullname}.uid",
     ondelete="CASCADE")`, `primary_key=True`, no separate `uid` column. (ms-markets 0.0.32 idiom; the
     `MetaTableForeignKey` helper is no longer exported from `mainsequence.meta_tables` — see
     `src/data_nodes/binance_bars_storage.py` and the installed `msm/models/assets/*.py`.)
   - Binance-only fields (e.g. `account_type`, `can_trade`, `can_withdraw`, `update_time`, venue,
     and a JSON payload for the raw permissions/snapshot) — not added to `AccountTable`.

2. **Services** (`src/account/services.py`) — the authenticated Binance access + ms-markets writes:
   - a signed Binance client helper (HMAC-SHA256, `X-MBX-APIKEY`) to read the spot account
     (`GET /api/v3/account`) and the USD-M futures account (`GET /fapi/v2/account` /
     `/fapi/v2/balance`), isolated so the API secret never leaves this layer.
   - `register_binance_account(*, account_family, api_key=None, ...)` that performs the registration
     contract below. When `api_key` is omitted, it resolves `BINANCE_API_KEY` from the MainSequence
     platform `Secret` store.
   - `snapshot_binance_account_holdings(account, balances, ...)` that maps Binance balances to
     `positions=[{ "asset_identifier": <Asset.unique_identifier>, "quantity": ..., ... }]`, builds a
     frame with `build_account_holdings_frame(...)`, attaches it to `AccountHoldings`, and runs it.

3. **CLI endpoint** `account register --api-key <KEY>` (repeatable) — `src/cli/account_entry.py` +
   an `account register` subparser in `src/cli/main.py`, mirroring the existing `register-asset`
   wrapper. Accepts one or more API keys; the secret is supplied out-of-band (a MainSequence platform
   secret, never a flag value that lands in shell history — see Security).

### Registration contract (always, per account)

`register_binance_account(...)` always does, in order:

1. **Get-or-create the account in the registry.** Resolve the Binance account identity to a stable
   `unique_identifier`, then `Account.upsert(unique_identifier=..., ...)` (idempotent on
   `unique_identifier`). Upsert the matching `BinanceSpotAccountDetails` /
   `BinanceFuturesAccountDetail` detail row keyed by `account.uid`.
2. **Snapshot the holdings.** Read balances via the signed client, build the holdings frame for
   `account.uid`, attach to `AccountHoldings`, and `run(...)` to persist one timestamped snapshot
   keyed by `(time_index, account_uid, unique_identifier)`.

Both steps run on every registration call; re-running re-upserts the account/detail and appends a new
holdings snapshot (holdings are an append-only timestamped history).

## Account identity

Binance does not expose a portable account id on the account endpoint. Decide one stable
`unique_identifier` scheme in T1 and use it consistently (it is the upsert key). Candidate:
`binance:<family>:<sha256(api_key)[:16]>` (stable per key, no secret leakage). Confirm against any
platform convention before coding; do not hash the secret.

## Security

- The **API secret is never** a CLI flag, never logged, never stored in a MetaTable, and never put in
  `metadata_json`. It is resolved only inside `services.py` from the MainSequence platform `Secret`
  store, by name — never from an environment variable: the per-key `BINANCE_API_SECRET__<fingerprint>`
  secret first, then the shared `BINANCE_API_SECRET` secret.
- An explicit Python `api_key` argument or CLI `--api-key` value wins; when omitted, the key is read
  from the `BINANCE_API_KEY` platform secret (also not an environment variable).
- Signed requests follow Binance spec: `signature = HMAC_SHA256(query_string, secret)`, header
  `X-MBX-APIKEY: <key>`, with `timestamp` and `recvWindow`.

## Detail MetaTable schemas (T2)

Both tables follow the `BinanceAssetCharacteristicsTable` precedent (ms-markets 0.0.32 idiom):
`MarketsMetaTableMixin, MarketsBase`; identity via `__metatable_identifier__` (table name derives as
`ms_markets__<identifier>`); `account_uid` is the **primary key and the FK** to `AccountTable.uid` via
a plain auto-named `sqlalchemy.ForeignKey(f"{AccountTable.__table__.fullname}.uid",
ondelete="CASCADE")` (no `MetaTableForeignKey`, no separate `uid`); indexes via `markets_table_args` +
auto-named `Index(None, ...)`. Columns are typed (`String`/`Boolean`/`BigInteger`/
`DateTime`/`JSON`), not stringly-typed. Each carries the family-stable identity fields plus a JSON
`raw_account_payload` holding the full Binance response (minus balances/positions, which become
holdings rows) so nothing is silently dropped. The exact balance/position numbers are **not** stored
here — they are timestamped holdings written to `AccountHoldingsStorage` (T5), since these detail
tables are one-row-per-account current metadata, not history.

> The field lists below map to the documented Binance authenticated account endpoints. Field
> presence/casing should be re-confirmed against a real response during T2/T4 (no live call has been
> made); unknown/extra fields are preserved in `raw_account_payload`.

### Common columns (both tables)

| column | type | null | notes |
| --- | --- | --- | --- |
| `account_uid` | `Uuid` | no | **PK + FK** → `AccountTable.uid`, `ondelete=CASCADE` |
| `account_unique_identifier` | `String(255)` | no | the `Account.unique_identifier` (ADR T1 scheme); unique index |
| `account_family` | `String(32)` | no | `spot` / `usdm_futures` |
| `venue` | `String(64)` | no | `BINANCE` / `BINANCE_FUTURES` (from settings) |
| `api_key_fingerprint` | `String(32)` | no | `sha256(api_key)[:16]`; indexed. Never the raw key/secret |
| `account_type` | `String(32)` | yes | spot `accountType` (e.g. `SPOT`); futures fixed `USDM` |
| `can_trade` | `Boolean` | yes | `canTrade` |
| `can_deposit` | `Boolean` | yes | `canDeposit` |
| `can_withdraw` | `Boolean` | yes | `canWithdraw` |
| `update_time` | `DateTime(tz)` | yes | from `updateTime` (ms epoch → UTC) |
| `raw_account_payload` | `JSON` | yes | full endpoint response sans balances/positions |

### `BinanceSpotAccountDetails` — extra columns (`GET /api/v3/account`)

| column | type | null | source field |
| --- | --- | --- | --- |
| `maker_commission` | `BigInteger` | yes | `makerCommission` |
| `taker_commission` | `BigInteger` | yes | `takerCommission` |
| `buyer_commission` | `BigInteger` | yes | `buyerCommission` |
| `seller_commission` | `BigInteger` | yes | `sellerCommission` |
| `brokered` | `Boolean` | yes | `brokered` |
| `require_self_trade_prevention` | `Boolean` | yes | `requireSelfTradePrevention` |
| `permissions` | `JSON` | yes | `permissions[]` (e.g. `["SPOT"]`) |

`__metatable_identifier__ = "BinanceSpotAccountDetails"`,
`__metatable_extra_hash_components__ = {"storage_name": "binance_spot_account_details"}`.

### `BinanceFuturesAccountDetail` — extra columns (`GET /fapi/v2/account`)

| column | type | null | source field |
| --- | --- | --- | --- |
| `fee_tier` | `BigInteger` | yes | `feeTier` |
| `multi_assets_margin` | `Boolean` | yes | `multiAssetsMargin` |
| `trade_group_id` | `BigInteger` | yes | `tradeGroupId` |

Portfolio-level numeric totals (`totalWalletBalance`, `totalMarginBalance`, `availableBalance`, …)
are point-in-time values, so they are **not** columns here; they are captured per-snapshot via the
holdings path / `raw_account_payload`, not as current-metadata columns.

`__metatable_identifier__ = "BinanceFuturesAccountDetail"`,
`__metatable_extra_hash_components__ = {"storage_name": "binance_futures_account_detail"}`.

> Note on naming: the user specified the singular `BinanceFuturesAccountDetail` (vs. plural
> `BinanceSpotAccountDetails`); kept verbatim.

## Implementation Tasks

- [x] **T1 — Account identity + package skeleton** (done). `src/account/__init__.py`: account-family
  constants (`spot` / `usdm_futures`, matching the asset-side family literals) and the
  `unique_identifier` scheme — `build_account_unique_identifier(account_family, api_key)` →
  `<sha256(api_key)[:16]><family-suffix>` (e.g. `…__BINANCE` / `…__BINANCE_FUTURES`), reusing the
  project's existing venue/suffix settings. Hashes the public **key**, never the secret; identity does
  not leak the key. Covered by `tests/test_account_identity.py` (11 tests).
- [x] **T2 — Detail MetaTables** (done). `src/account/binance_account_details.py`:
  `BinanceSpotAccountDetails` + `BinanceFuturesAccountDetail`, `account_uid` PK+FK to
  `AccountTable.uid` (plain auto-named `ForeignKey`, `ondelete="CASCADE"`), `markets_table_args` +
  `Index(None, ...)`, columns per the schema section. Build-verified (distinct tables, FK →
  `ms_markets__account.uid`).
- [x] **T3 — Register the detail tables in the SDK migration provider** (provider updated; apply
  pending auth). Both tables added to `src/migrations/__init__.py` `_project_metatable_models()` (provider
  now lists 20 models). Running `mainsequence migrations revision --provider src.migrations:migration
  --autogenerate ...` then `upgrade head ...` is the operator step (auth + data source) — not run
  here.
- [x] **T4 — Signed Binance client** (done). `src/account/services.py`: HMAC-SHA256 signing +
  `X-MBX-APIKEY`, `read_binance_account(...)` for spot (`/api/v3/account`) and USD-M
  (`/fapi/v2/account`), balance parsing, payload stripping. Secret read only from the
  MainSequence platform `Secret` store, by name (`resolve_api_secret`).
- [x] **T5 — Registration service** (done). `register_binance_account(...)`:
  attach-only runtime, `Account.upsert`, detail `upsert_model`, holdings snapshot via
  `build_account_holdings_frame` + `AccountHoldings.set_frame().run(...)`. The Binance balance →
  `Asset.unique_identifier` mapping is implemented (`binance_asset_to_currency_identifier` builds the
  per-family currency identifier — `<SYMBOL>__BINANCE` / `<SYMBOL>__BINANCE_FUTURES` — then
  `_holdings_positions` verifies each candidate against the catalog and emits a row only for
  registered assets; unknown assets are skipped and logged, never fabricated). Quantities are positive
  magnitudes with sign in `direction` (1/-1).
- [x] **T6 — CLI endpoint** (done). `account register --api-key <KEY>` (repeatable; defaults to the
  `BINANCE_API_KEY` MainSequence platform secret when omitted, via `resolve_api_keys`),
  `--account-family`, `--is-paper` in `src/cli/main.py` + `src/cli/account_entry.py` + `pyproject`
  script. Output never includes secrets. Args parse-verified. Credentials resolve from the platform
  `Secret` store only (key + secret), by name, mirroring the other connector projects — no
  environment variables (key: `BINANCE_API_KEY`; secret: `BINANCE_API_SECRET__<fingerprint>` then
  `BINANCE_API_SECRET`).
- [x] **T7 — Tests** (done, offline). `tests/test_account_identity.py`: identity scheme, detail-table
  PK/FK/columns/distinctness, signing determinism, balance parsing, secret resolution, and the
  balance→asset mapping (currency-identifier builder + registered-only filtering + sign/direction)
  (31 tests). The auth-gated `register_binance_account` end-to-end path is not unit-tested (needs a
  live backend).
- [x] **T8 — Docs** (done). `docs/accounts/index.md` (contract, migrate-first prerequisite, secret handling,
  balance→asset mapping); this ADR linked from `docs/adr/index.md`.

### Remaining (not code-complete)

- The **live apply + run** (auth-gated): `mainsequence migrations upgrade head --provider
  migrations:migration`, then an authenticated `account register` against a real read-only
  key + data source, verifying the account/detail upsert and a holdings snapshot (with registered
  assets present so rows are emitted), and an idempotent re-run.

## Scope

Includes: the `src/account/` package (detail tables, signed client, registration service), the
`account register` CLI, migration-provider wiring, and tests/docs.

Excludes: target portfolios / `PositionSet` / `AccountTargetPortfolio` (account holdings only); order
placement or any write to Binance; multi-venue accounts beyond spot + USD-M; AccountGroup modeling
beyond an optional default group.

## Consequences

Benefits:

- Accounts follow the same supported ms-markets registry + one-to-one detail pattern as assets.
- Holdings recorded through the supported `AccountHoldings` DataNode + `build_account_holdings_frame`,
  not a hand-rolled writer.
- Authenticated Binance access is introduced once, isolated, with the secret confined to one layer.

Costs / risks:

- First authenticated Binance integration — signing/permission errors only surface with real keys;
  unit tests must cover signing deterministically and mock the network.
- Detail tables must be migrated (ADR 0006) before runtime use, or `start_engine`/holdings raise
  `CatalogBootstrapError`.
- Balance→asset mapping depends on the referenced `Asset.unique_identifier` rows already being
  registered; unknown Binance assets need a defined skip/warn policy.
- Holdings are append-only snapshots; repeated registration grows history (intended).

## Validation Plan

1. Offline unit tests (T7): detail-table shape, identity scheme, balance mapping, signing
   determinism, CLI parsing, no-secret-in-output — all with mocks.
2. AST import audit: zero broken `mainsequence`/`msm` imports including `src/account/`.
3. Offline: `import src.account` and `import src.cli.main` succeed.
4. Authenticated (pending auth + a real read-only API key + data source): `account register
   --api-key <KEY>` upserts the account + detail row and writes one holdings snapshot for at least
   one balance; a second run appends a new snapshot and re-upserts idempotently.
