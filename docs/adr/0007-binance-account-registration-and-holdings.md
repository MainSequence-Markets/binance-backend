# ADR 0007: Binance Account Registration And Holdings Snapshots

Status: Proposed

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
  `_required_storage_table()` is `AccountHoldingsStorage`, keyed by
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
  new detail tables must be added to `migrations/__init__.py` and migrated with
  `mainsequence migrations upgrade --provider migrations:migration --to head`.

## Decision

Add a `src/account/` package that mirrors the asset pattern for Binance accounts:

1. **Detail MetaTables** (`src/account/binance_account_details.py`) — one-to-one extensions of
   `AccountTable`, analogous to `BinanceAssetCharacteristics`:
   - `BinanceSpotAccountDetails` and `BinanceFuturesAccountDetail`
   - each `MarketsMetaTableMixin, MarketsBase`, with `account_uid` as **primary key + FK** to
     `AccountTable.uid` (`MetaTableForeignKey(AccountTable, column="uid", ondelete="CASCADE")`,
     `primary_key=True`, no separate `uid` column).
   - Binance-only fields (e.g. `account_type`, `can_trade`, `can_withdraw`, `update_time`, venue,
     and a JSON payload for the raw permissions/snapshot) — not added to `AccountTable`.

2. **Services** (`src/account/services.py`) — the authenticated Binance access + ms-markets writes:
   - a signed Binance client helper (HMAC-SHA256, `X-MBX-APIKEY`) to read the spot account
     (`GET /api/v3/account`) and the USD-M futures account (`GET /fapi/v2/account` /
     `/fapi/v2/balance`), isolated so the API secret never leaves this layer.
   - `register_binance_account(*, api_key, api_secret, account_family, ...)` that performs the
     registration contract below.
   - `snapshot_binance_account_holdings(account, balances, ...)` that maps Binance balances to
     `positions=[{ "unique_identifier": <Asset.unique_identifier>, "quantity": ..., ... }]`, builds a
     frame with `build_account_holdings_frame(...)`, attaches it to `AccountHoldings`, and runs it.

3. **CLI endpoint** `account register --api-key <KEY>` (repeatable) — `src/cli/account_entry.py` +
   an `account register` subparser in `src/cli/main.py`, mirroring the existing `register-asset`
   wrapper. Accepts one or more API keys; the secret is supplied out-of-band (env var, never a flag
   value that lands in shell history — see Security).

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
  `metadata_json`. Supply it via an environment variable (e.g. `BINANCE_API_SECRET`, or a per-key
  scheme for multiple accounts) read only inside `services.py`.
- `--api-key` values are acceptable on the CLI but prefer env for those too; document the env path.
- Signed requests follow Binance spec: `signature = HMAC_SHA256(query_string, secret)`, header
  `X-MBX-APIKEY: <key>`, with `timestamp` and `recvWindow`.

## Implementation Tasks

- [x] **T1 — Account identity + package skeleton** (done). `src/account/__init__.py`: account-family
  constants (`spot` / `usdm_futures`, matching the asset-side family literals) and the
  `unique_identifier` scheme — `build_account_unique_identifier(account_family, api_key)` →
  `<sha256(api_key)[:16]><family-suffix>` (e.g. `…__BINANCE` / `…__BINANCE_FUTURES`), reusing the
  project's existing venue/suffix settings. Hashes the public **key**, never the secret; identity does
  not leak the key. Covered by `tests/test_account_identity.py` (11 tests).
- [ ] **T2 — Detail MetaTables.** `src/account/binance_account_details.py`:
  `BinanceSpotAccountDetails` + `BinanceFuturesAccountDetail` (`MarketsMetaTableMixin, MarketsBase`;
  `account_uid` PK+FK to `AccountTable.uid`, `ondelete="CASCADE"`). Reuse the project namespace
  (`PROJECT_NAMESPACE`) and the existing FK-name helper convention.
- [ ] **T3 — Register the detail tables in the SDK migration provider.** Add both tables to
  `migrations/__init__.py` `metatable_models`; generate + apply a migration
  (`mainsequence migrations revision --provider migrations:migration --autogenerate ...` then
  `upgrade ... --to head`). (Auth + data source required.)
- [ ] **T4 — Signed Binance client.** A helper in `src/account/services.py` (or
  `src/account/binance_signed_http.py`) doing HMAC-SHA256 signing + `X-MBX-APIKEY`, reading spot
  (`/api/v3/account`) and USD-M (`/fapi/v2/account`) balances. Secret read from env only.
- [ ] **T5 — Registration service.** `register_binance_account(...)` implementing the two-step
  contract: attach the markets runtime (Account + AccountGroup + AccountHoldingsStorage + asset
  tables) attach-only per ADR 0006; `Account.upsert`; detail upsert; holdings snapshot via
  `build_account_holdings_frame` + `AccountHoldings.set_frame().run(...)`. Map Binance balance assets
  to registered `Asset.unique_identifier` (skip/– or warn on unknown assets; do not fabricate).
- [ ] **T6 — CLI endpoint.** `account register --api-key <KEY>` (repeatable) in `src/cli/main.py` +
  `src/cli/account_entry.py`; emit resolved account `unique_identifier`/`uid`, detail-row status, and
  the holdings snapshot summary (no secrets in output).
- [ ] **T7 — Tests.** Detail-table contract (PK=account_uid, FK→AccountTable.uid, columns); identity
  scheme; balance→positions mapping; CLI arg parsing; signing helper (signature determinism with a
  fixed secret, secret never in output). Mock the Binance HTTP + ms-markets writes (offline).
- [ ] **T8 — Docs.** `docs/account.md`; link this ADR from `docs/adr/index.md`; note the migrate-first
  requirement and the env-based secret handling.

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
