# Binance Accounts

The `src/account/` package registers Binance accounts into ms-markets and records their holdings,
mirroring the asset pattern (one-to-one `AccountTable` detail tables, like
`BinanceAssetCharacteristics` for assets). See
[ADR 0007](../adr/0007-binance-account-registration-and-holdings.md).

## Components

- `src/account/__init__.py` — account families (`spot`, `usdm_futures`) and the stable account
  `unique_identifier` scheme: `build_account_unique_identifier(account_family, api_key)` →
  `<sha256(api_key)[:16]><venue-suffix>` (e.g. `…__BINANCE` / `…__BINANCE_FUTURES`). It hashes the
  public API **key**, never the secret.
- `src/account/binance_account_details.py` — the detail MetaTables `BinanceSpotAccountDetails` and
  `BinanceFuturesAccountDetail` (`MarketsMetaTableMixin, MarketsBase`; `account_uid` is the primary
  key and the foreign key to `AccountTable.uid`). Current Binance account metadata only; point-in-time
  balances are holdings, not columns here.
- `src/account/services.py` — the signed Binance client (`read_binance_account`), the registration
  service (`register_binance_account`), the refresh service (`refresh_binance_account`) and the
  credential store (`load_account_credentials`, `store_account_credentials`). Credentials travel as
  a `BinanceCredentials` value whose `repr` shows only the key's fingerprint.
- CLI: `account register --api-key <KEY>` (the secret is prompted for, or read from stdin with
  `--api-secret-stdin`); one account per run.

## Registration contract

`register_binance_account(...)` / `account register` always, per account:

1. **Get-or-create the account.** `Account.upsert(unique_identifier=…)` (idempotent), then upsert the
   matching `BinanceSpotAccountDetails` / `BinanceFuturesAccountDetail` detail row keyed by
   `account_uid`.
2. **Snapshot the holdings.** Read balances via the signed client and publish one timestamped
   snapshot through the Markets API with `AccountHoldingsSnapshots.publish(...)` (ms-markets ADR
   0047), which writes the holdings set and its rows (keyed by `(time_index, account_uid,
   asset_identifier)`) in one Markets operation; a snapshot without positions only records the set
   (`AccountHoldingsSet.upsert`). The `Account` itself is upserted through the Markets API as well;
   only the detail row is written to this repository's own table.

Re-running re-upserts the account/detail and appends a new holdings snapshot (holdings are an
append-only timestamped history).

## Prerequisite: migrate the MetaTables first

Per [ADR 0006](../adr/0006-adopt-sdk-managed-metatable-migration-provider.md) and
[ADR 0015](../adr/0015-mainsequence-9-and-metatables-client.md), the project MetaTables — including
the two account detail tables — are registered by the project migration provider through the
**`metatables` migration engine**, not at runtime. Runtime only *attaches*. Before any
`account register` run the tables must be migrated. In local development, apply them to the local
runtime:

```bash
metatables --local migrations upgrade --provider src.migrations:migration
```

Hosted environments are migrated by the deployment workflow's migration Job; never run `upgrade`
against a hosted runtime from a developer session. If the tables are not migrated, registration
fails with `CatalogBootstrapError` and the same guidance.

## Credentials (key + secret)

Each account's Binance API key and secret are stored in the `api_key` and `api_secret` columns of
its detail row (`BinanceSpotAccountDetails` / `BinanceFuturesAccountDetail`). Both are
`metatables.EncryptedString(secret="BINANCE_CONNECTORS_DATA_KEY")` columns
([ADR 0021](../adr/0021-application-encrypted-account-credentials.md), MetaTables ADR 0025): the
value is sealed in the application process with AES-256-GCM under the keyring in the
`BINANCE_CONNECTORS_DATA_KEY` Environment Secret, and the MetaTables API, the Admin, the Analyst,
raw SQL and the database only ever see an envelope. Reading a credential needs both the table grant
and `value_reader` on that Secret; the workflow file declares it for the API and the one-off
credential migration Job, and a developer's SDK session needs it to run `account register`.

- **Writing.** `register_binance_account(credentials=BinanceCredentials(api_key=..., api_secret=...))`
  first reads the account from Binance with the supplied values, then upserts the detail row through
  the model; the compiled statement leaves the process encrypted. A key Binance refuses raises
  `BinanceCredentialsRejectedError` before any write; its message is fixed and carries neither
  Binance's text nor a key (the API answers `400 binance_credentials_rejected`). The row also records
  `api_key_fingerprint` (`sha256(api_key)[:16]`, the account identity), `credentials_updated_at` and
  `credentials_updated_by_user_uid` (the requester when the request worked for a person, else the
  caller; recorded, not enforced). `store_account_credentials` replaces the two values on an existing
  row; the API's `PATCH` uses it after checking that the new key resolves to the same identity.
- **Reading.** `load_account_credentials(account_uid=..., account_family=...)` reads the detail row
  and opens the envelopes with `metatables.decrypt_values` bound to the table and column. A stored
  value that is not an envelope is refused; a row without credentials, or a process that cannot read
  the Secret, raises `CredentialsUnavailableError` naming the account, the column or the Secret.
  Nothing falls back to plaintext, to an environment variable or to a shared Secret.
- **Never** log, print or return a value; never put one in `raw_account_payload`, in
  `Account.metadata_json` or in a platform Secret; never filter or index on the two columns
  (every write is a fresh random envelope).

The HTTP API takes the values themselves (`api_key` and `api_secret` as `SecretStr`, Secret names
rejected) on `POST /v1/accounts`, its preflight and `PATCH /v1/accounts/{uid}`, and returns only
`api_key_fingerprint`, `has_credentials`, `credentials_updated_at` and
`credentials_updated_by_user_uid`. Refresh, holdings capture and the account sync
(`POST /v1/accounts/{uid}/actions/sync`) read the stored credentials. Removing an account deletes
them (`delete_account_credentials` sets both columns to null) and deactivates the `Account`; its
holdings history stays, and registering the same key again reuses the same `Account`.

Each detail row also records the account's owner, `owner_gateway_uid` and `owner_user_uid`
([ADR 0022](../adr/0022-account-owners-vouched-for-by-trusted-applications.md)).
`register_binance_account(owner=AccountOwner(...))` refuses a key another owner holds with
`AccountOwnedByAnotherError` before any write; without `owner` (the CLI) the recorded owner is left
alone. Removal clears the owner with the keys.

```bash
# Register (the secret is prompted for; nothing is read from the environment):
account register --api-key "<key>" --account-family spot

# The Python service takes the same values:
python -c 'from src.account.services import BinanceCredentials, register_binance_account; \
register_binance_account(account_family="spot", credentials=BinanceCredentials(api_key="<key>", api_secret="<secret>"))'
```

Creating the `BINANCE_CONNECTORS_DATA_KEY` Secret, rotating it and migrating accounts registered
before ADR 0021 are described in
[Operations](../operations/index.md#the-credential-keyring-secret).

## Balance → asset mapping

Holdings rows are keyed by `asset_identifier` = `Asset.unique_identifier`. A Binance balance is
per-currency (`BTC`, `USDT`), so each balance maps to the project's **currency** asset, built with the
same identifier builders the asset-registration code uses — `<SYMBOL>__BINANCE` for spot,
`<SYMBOL>__BINANCE_FUTURES` for USD-M (`services.binance_asset_to_currency_identifier`). The candidate
is then **verified against the catalog** (a batched `Asset` lookup): a holdings row is emitted only
when that asset is actually registered. Unknown assets are **skipped and logged**, never fabricated —
so register the relevant assets first (`register-asset` / `register-top-market-cap-assets`) and the
balances you hold then resolve. Quantities are stored as positive magnitudes with the sign carried by
`direction` (1 long / -1 short), per the holdings storage contract.
