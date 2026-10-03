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
- `src/account/services.py` — the signed Binance client (`read_binance_account`) and the registration
  service (`register_binance_account`). Both default to the `BINANCE_API_KEY` platform secret when
  `api_key` is omitted.
- CLI: `account register --api-key <KEY>` (repeatable; defaults to the `BINANCE_API_KEY` MainSequence
  platform secret when omitted).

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

Both credentials default to the **MainSequence platform `Secret` store** — the same secret store every
other connector uses (`alpaca`, `fmp`, …), resolved by name via the authenticated client
(`settings.get_platform_secret_value` → `msc.Secret.get_or_none(name=...)`). The secret names are:

- `BINANCE_API_KEY` — the API key, and
- `BINANCE_API_SECRET` — the API secret.

**API key** resolution order:
1. the explicit `api_key` argument in Python or `--api-key <KEY>` on the CLI (repeatable in the CLI;
   pass several to register multiple accounts), else
2. the `BINANCE_API_KEY` MainSequence secret.

**API secret** resolution order (secret **names** in the platform store — never an environment
variable, never a CLI flag, never logged, never stored in a MetaTable or `raw_account_payload`):
1. the `BINANCE_API_SECRET__<fingerprint>` MainSequence secret (preferred, per key — `<fingerprint>`
   is `sha256(api_key)[:16]`), else
2. the `BINANCE_API_SECRET` MainSequence secret (shared).

The API key is only fingerprinted for identity; it is never stored raw.

The HTTP API uses the stricter Secret-reference contract. Its account registration request accepts
`api_key_secret_name` and `api_secret_secret_name`, resolves both values inside the provider service,
and stores only those names in `Account.metadata_json` so later refresh/capture actions can resolve
the same credentials. Raw credential fields are rejected by the API schema.

```bash
# Create the secrets once in the platform store:
mainsequence secrets create --name BINANCE_API_KEY    --value "<key>"
mainsequence secrets create --name BINANCE_API_SECRET --value "<secret>"
# then register (key + secret both resolved from the store):
account register --account-family spot

# The Python service has the same default:
python -c 'from src.account.services import register_binance_account; register_binance_account(account_family="spot")'

# Or pass the key explicitly (the secret is still resolved from the store):
account register --api-key "<key>" --account-family spot

# Multiple accounts at once — give each key its own per-fingerprint secret
# (BINANCE_API_SECRET__<fingerprint>) in the store:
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
