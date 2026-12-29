# ADR 0023: One Markets Call Per Account Registration And Holdings Sync

## Status

Accepted on 2026-11-12 to fix
[binance-connectors#16](https://github.com/MainSequence-Markets/binance-connectors/issues/16). It
adopts ms-markets 3.4.0's account registration call, `POST /api/v1/account/registration/`
(`registerAccount`, ms-markets ADR 0051), and amends the registration contract of
[ADR 0007](0007-binance-account-registration-and-holdings.md).

The Environment's Markets deployment must run ms-markets 3.4.0 before a release with this change:
the route does not exist on an older Markets API. Decision 1's exact pin is replaced by
[ADR 0024](0024-publish-portfolio-series-and-keep-the-engine-tables.md).

## Context

Every holdings capture was a full re-registration. The sync, the holdings capture, the refresh and
the bulk capture all reached `register_binance_account` through `refresh_binance_account`. A sync
read the `Account` three times and the detail row three times, upserted the `Account` (forcing it
active) and the detail row, upserted the currency asset type, published an asset snapshot for every
held currency and published the holdings: 12 to 13 sequential Markets and MetaTables calls. On a
hosted Markets API each costs about 4 to 5 seconds. A registration made 9 to 10 calls, including a
two-call read-back, and the bulk capture read each account once for its preflight and again for its
capture.

ms-markets 3.4.0 registers an account, its missing assets and asset types, its changed asset
snapshots and its holdings in one transaction, after two reads, and writes nothing when nothing
differs. It is idempotent on the account's `unique_identifier` and `holdings_date`.

## Decision

**Amendment for `ms-markets-connectors` 0.1.3.** Steps 5–8 describe the current capture
contract. The original dependency versions and single registration call below describe
the nonempty path when this decision was adopted.

1. **Pin ms-markets 3.4.0.** `pyproject.toml` requires exactly the release the Environment's Markets
   deployment runs, and `mainsequence-metatable` 0.1.61 or later, as ms-markets 3.4.0 does.
2. **Registration is one Markets call plus the detail row.** `register_binance_account` reads
   Binance, checks the owner against the detail row for the key (ADR 0022), sends one
   `registerAccount`, then upserts the detail row on the account uid Markets answered with. The API
   answers from Markets' account row and the detail values it wrote; it reads nothing back.
   Registering a key again reactivates its account, as before.
3. **A sync has its own path.** `sync_binance_account` starts from the registration its caller read
   once: the `Account` row and the detail row as stored. A route whose access check read it
   (ADR 0022) passes that read on, and the bulk capture reads every selected account in one batch.
   The sync opens the credentials from that row (`load_account_credentials(detail_row=...)`),
   refuses a stored key whose identity is not the account's, reads Binance, and sends one
   `registerAccount` with the account's fields as they are: a sync never changes the name, the
   paper flag or the active flag. It writes the detail row only when a column Binance reports
   changed, and then only those columns.
4. **Markets compares; the connector does not.** Each held currency is sent as an asset with the
   `currency` type and its snapshot values (name, ticker, exchange code, ticker group). Markets
   creates the missing ones and writes a snapshot only when it is new or changed. No asset type is
   upserted and no snapshot is published by the connector on a registration or a sync.
5. **Quote cash.** A nonzero quote balance uses `cash_currency`. Spot cash includes locked
   amounts and USD-M uses the wallet balance. Other positions use the venue instrument identity.
6. **Preserve observations.** Since `ms-markets-connectors` 0.1.3 the provider passes
   `overwrite=false`. A conflicting publication at the same observation time fails.
7. **Repeats.** Registration upserts account details. Repeating an identical observation
   can reuse its existing holdings set.
8. **An account without balances.** `registerAccount` needs at least one position.
   For a complete report with no cash or positions, registration first upserts the account.
   Registration and sync both use the shared publisher to create a dated `AccountHoldingsSet`
   if absent and verify the exact set and empty rows before returning its UID.
9. **New accounts carry no metadata.** The registration request has no `metadata_json`, so an
   account it creates has none. `is_binance_account_row` and `account_family_from_row` already fall
   back to the identifier's `__BINANCE` / `__BINANCE_FUTURES` suffix; existing accounts keep theirs.

The call counts below apply to nonempty observations.

| Operation | Before | After |
| --- | --- | --- |
| Sync, holdings capture or refresh of a known account | 12–13 calls | `Account` read, detail read, one `registerAccount`; a detail update only when a column changed |
| Registration | 9–10 calls | owner check, one `registerAccount`, detail upsert |
| Bulk capture of N accounts | two reads per account, then 12–13 calls per account | one `Account` read, one detail read per family, then one `registerAccount` per account and the changed detail rows |

## Consequences

- A nonempty sync of a known account uses one Markets registration call. A USDⓈ-M futures account's detail row usually
  changes on every sync, since Binance's account payload carries its wallet and margin totals, so
  its sync usually adds the detail update; a spot account's rarely does.
- The schema gate stops the Jobs until the Environment's Markets API reports 3.4.0, but not the API:
  deploy the Markets release first.
- ms-markets gaps, reported rather than worked around: the registration request has no
  `metadata_json` for the account, takes at least one position, and takes at most 1000 assets and
  positions.

## Validation

- `uv run pytest` and `ruff check` pass.
- `tests/test_account_sync_calls.py` runs the routes against a double of the Markets API, installed
  as ms-markets' remote row backend so every Markets row call is recorded, and of the detail tables.
  It counts the calls of a sync, a capture, a refresh, a vouched capture, a bulk capture and a
  registration, checks the request against ms-markets' own model, and covers a changed detail row, a
  repeat, an account without balances and a Markets conflict.
