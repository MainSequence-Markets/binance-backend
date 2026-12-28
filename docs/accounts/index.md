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
  service (`register_binance_account`), the holdings sync (`sync_binance_account`) and the
  credential store (`load_account_credentials`, `store_account_credentials`). Credentials travel as
  a `BinanceCredentials` value whose `repr` shows only the key's fingerprint.
- CLI: `account register --api-key <KEY>` (the secret is prompted for, or read from stdin with
  `--api-secret-stdin`); one account per run.

## Registration contract

`register_binance_account(...)` / `account register` always, per account
([ADR 0023](../adr/0023-one-markets-call-per-registration-and-sync.md)):

1. **One Markets call.** Read balances via the signed client, then send one `registerAccount`
   (`POST /api/v1/account/registration/`, ms-markets ADR 0051) through
   `src.markets_api.register_account`. In one transaction Markets creates the `Account` or updates
   only its differing fields, creates any held currency asset that is missing, writes an asset
   snapshot only when it is new or changed, and writes the holdings at the snapshot time, keyed by
   `(time_index, account_uid, asset_identifier)`. The request sends `overwrite: true`, so holdings
   already recorded at the same second are replaced, and no `cash_currency`: every Binance balance
   is a currency asset in `assets`. Registering a key again reactivates its account.
2. **The detail row.** Upsert the matching `BinanceSpotAccountDetails` /
   `BinanceFuturesAccountDetail` row on the account uid Markets answered with, with the encrypted
   credentials. It is this repository's own table; Markets never writes it.

The result carries Markets' account row and the detail values written (credentials only as whether
they are set), so the API answers a registration without reading it back. Re-running appends a new
holdings snapshot (holdings are an append-only timestamped history).

The registration call takes at least one position: an account without balances upserts the
`Account` and records an empty holdings set (`AccountHoldingsSet.upsert`) instead. The call has no
`metadata_json`, so an account it creates has none; `is_binance_account_row` and
`account_family_from_row` read the identifier's `__BINANCE` / `__BINANCE_FUTURES` suffix. Markets
answers an existing asset of another type with a 409, which becomes
`AccountRegistrationConflictError` (`409 account_registration_conflict` in the API, with a fixed
message).

## Holdings sync

The sync, the holdings capture, the refresh and the bulk capture all run `sync_binance_account`,
which never re-registers the account:

1. **Read the registration once**: the `Account` (one Markets row call) and its detail row as stored
   (one read of the connector's table). A route whose access check already read it (ADR 0022) passes
   that read on; the bulk capture reads every selected account in one batch (one `Account` read and
   one detail read per family) and uses it for both its preflight and its captures.
2. **Read Binance** with the credentials opened from that row; a stored key whose identity is not the
   account's is refused before Binance is called.
3. **One Markets call**, `registerAccount`, with the account's fields as they are (a sync never
   changes the name, the paper flag or the active flag), the held currencies and the positions at the
   new snapshot time. An account without balances records an empty holdings set instead.
4. **Write the detail row only when a column changed**, and only those columns. A USDⓈ-M futures
   account's row usually changes, since Binance's payload carries its wallet and margin totals.

A sync of a known account is therefore one registration read and one Markets call, plus the detail
update when Binance reported a change. A repeated or concurrent sync of the same account succeeds:
Markets is idempotent on the account and the snapshot time, and the detail update sets the same
values.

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
fails with a `LookupError` that names the missing tables.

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
  and opens the envelopes with `metatables.decrypt_values` bound to the table and column; a sync
  passes the row it already read as `detail_row=` and nothing is read again. A stored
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
`<SYMBOL>__BINANCE_FUTURES` for USD-M (`services.binance_asset_to_currency_identifier`). Every
non-zero balance is a position, and its currency is sent in the same `registerAccount` call with the
`currency` asset type and its snapshot values (name and ticker are the symbol, the venue's exchange
code, the symbol as ticker group). Markets creates a currency asset that is missing and writes its
snapshot only when it is new or changed; the connector compares nothing itself. Quantities are stored
as positive magnitudes with the sign carried by `direction` (1 long / -1 short), per the holdings
storage contract.
