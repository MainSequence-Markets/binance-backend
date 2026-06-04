# Binance Accounts

The `src/account/` package registers Binance accounts into ms-markets and records their holdings,
mirroring the asset pattern (one-to-one `AccountTable` detail tables, like
`BinanceAssetCharacteristics` for assets). See
[ADR 0007](adr/0007-binance-account-registration-and-holdings.md).

## Components

- `src/account/__init__.py` — account families (`spot`, `usdm_futures`) and the stable account
  `unique_identifier` scheme: `build_account_unique_identifier(account_family, api_key)` →
  `<sha256(api_key)[:16]><venue-suffix>` (e.g. `…__BINANCE` / `…__BINANCE_FUTURES`). It hashes the
  public API **key**, never the secret.
- `src/account/binance_account_details.py` — the detail MetaTables `BinanceSpotAccountDetails` and
  `BinanceFuturesAccountDetail` (`MarketsMetaTableMixin, MarketsBase`; `account_uid` is the primary
  key and the foreign key to `AccountTable.uid`). Current Binance account metadata only; point-in-time
  balances are holdings, not columns here.
- `src/account/services.py` — the signed Binance client (`read_binance_account`) and the registration
  service (`register_binance_account`).
- CLI: `account register --api-key <KEY>` (repeatable; defaults to the `BINANCE_API_KEY` env var when
  omitted).

## Registration contract

`register_binance_account(...)` / `account register` always, per account:

1. **Get-or-create the account.** `Account.upsert(unique_identifier=…)` (idempotent), then upsert the
   matching `BinanceSpotAccountDetails` / `BinanceFuturesAccountDetail` detail row keyed by
   `account_uid`.
2. **Snapshot the holdings.** Read balances via the signed client, build a frame with
   `build_account_holdings_frame(...)`, and write one timestamped snapshot through the `AccountHoldings`
   DataNode (keyed by `(time_index, account_uid, asset_identifier)`).

Re-running re-upserts the account/detail and appends a new holdings snapshot (holdings are an
append-only timestamped history).

## Prerequisite: migrate the MetaTables first

Per [ADR 0006](adr/0006-adopt-sdk-managed-metatable-migration-provider.md), the project MetaTables —
including the two account detail tables — are registered by the **SDK migration engine**, not at
runtime. Runtime only *attaches*. Before any `account register` run, migrate:

```bash
mainsequence migrations upgrade --provider migrations:migration --to head
```

If the tables are not migrated, registration fails with `CatalogBootstrapError` and the same guidance.

## Secret handling

- The API **secret is never** a CLI flag, never logged, never stored in a MetaTable, and never placed
  in `raw_account_payload`. It is read from the environment inside `services.py` only:
  - `BINANCE_API_SECRET__<fingerprint>` (preferred, per key), or
  - `BINANCE_API_SECRET` (shared fallback),
  where `<fingerprint>` is `sha256(api_key)[:16]`.
- The API key is acceptable on the CLI but is only fingerprinted for identity; it is not stored raw.
  When `--api-key` is omitted it defaults to the `BINANCE_API_KEY` environment variable (mirroring the
  secret's naming); pass `--api-key` (repeatably) to override or to register several accounts at once.

```bash
# Default both credentials from the environment (no key on the command line):
export BINANCE_API_KEY="<key>"
export BINANCE_API_SECRET="<secret>"
account register --account-family spot

# Or pass the key explicitly (secret still from the env):
account register --api-key "<key>" --account-family spot

# Multiple accounts (each key needs its own BINANCE_API_SECRET__<fingerprint>):
account register --api-key "<key1>" --api-key "<key2>" --account-family usdm_futures
```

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
