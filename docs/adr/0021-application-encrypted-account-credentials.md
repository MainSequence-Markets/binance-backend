# ADR 0021: Store Binance Account Credentials In Application-Encrypted Columns

Status: Accepted. Supersedes the credential parts of
[ADR 0020](0020-workload-access-and-table-owning-team.md) (the consequence "Per-account Secrets
are granted by hand" and the matching operations guidance) and the credential resolution of
[ADR 0007](0007-binance-account-registration-and-holdings.md) (`BINANCE_API_KEY`,
`BINANCE_API_SECRET` and `BINANCE_API_SECRET__<fingerprint>`). The rest of both ADRs stands.

Date: 2026-10-24

Amended: 2026-10-27 by the
[deployment amendment](#2026-10-27-amendment-the-push-needs-the-secret): the Secret must exist
before the first push to an Environment, not only before the first write.

## 2026-11-10 Amendment: A Key Binance Refuses Is 400 `binance_credentials_rejected`

A key Binance refused used to surface as `urllib.error.HTTPError` from `_signed_get`, which the
shared `api_http_error` maps to `503 dependency_unavailable`, retryable: on 2026-11-10 a fake key
sent to the Production release's `POST /v1/accounts` was told Binance was unavailable. Since this
amendment `_signed_get` raises `BinanceCredentialsRejectedError` (a `ValueError`, as
alpaca-connectors' `AlpacaCredentialsRejectedError`) when Binance answers HTTP 401, or any 4xx
whose JSON body carries a code that refuses the key, from the spot and USDⓈ-M futures error-code
references:

- `-1002` UNAUTHORIZED, `-1022` INVALID_SIGNATURE (the secret does not sign for the key);
- `-2014` BAD_API_KEY_FMT, `-2015` REJECTED_MBX_KEY (invalid key, IP or permissions);
- `-2017` API_KEYS_LOCKED (USDⓈ-M futures).

`api/app/errors.py` maps it to `400 binance_credentials_rejected`, not retryable, on registration,
its preflight, rotation (`PATCH`) and refresh; a sync that hits it is a `failed` operation with
that code. The message is fixed ("Binance rejected the API key."): only the body's `code` is read,
and nothing of Binance's answer, the key or the secret reaches a response, a log line or the
exception chain. Everything else is unchanged: a 403 without such a code (Binance's WAF), 418,
429, other 4xx codes such as `-1021` (a clock outside `recvWindow`), 5xx, timeouts and network
errors stay `503 dependency_unavailable`. The CLI already reports a `ValueError` as exit code 2.

## 2026-11-09 Amendment: Removal Deletes The Keys

Removing an account used to deactivate the `Account` and keep its `api_key` and `api_secret`.
A person who removes an account expects the keys to go, as alpaca-connectors does ("the stored keys
go with the row"). Since this amendment `remove_account_registration` first calls
`src/account/services.py:delete_account_credentials`, which sets both columns to null through the
model and records `credentials_updated_at` and `credentials_updated_by_user_uid`, then deactivates
the `Account`. The detail row, its `api_key_fingerprint` and the holdings history stay; the
response adds `credentials_deleted: true`. A later refresh, capture or sync of the removed account
answers that it has no keys; registering the same key again stores new envelopes on the same row.
No schema change: both columns were already nullable (mainsequence-projects/binance-connectors#11).

## 2026-10-27 Amendment: The Push Needs The Secret

The consequence "The schema migration and the deployment need no Secret" was wrong under workflow
API 3.0.0. The API declares `value_reader` on `BINANCE_CONNECTORS_DATA_KEY`, and the platform
applies a declaration only to an object that exists.

The 2026-10-27 Production push of `d25fa50` (workflow run `6ace80da-9fac-4875-825d-044963d3835c`)
ran before the Secret existed there:

- The API was refused with `declared_access_not_granted` (`secrets/BINANCE_CONNECTORS_DATA_KEY
  (value_reader): not_found`).
- The migration Job was therefore not admitted, and the run failed without migrating or deploying.
- The Jobs that declare nothing on the Secret still deployed.

Create the Secret before the first push of this workflow to an Environment
(`docs/operations/index.md`, The Credential Keyring Secret). The rest of this ADR stands.

## Context

Until now a registered Binance account stored no credential. It stored two Secret *names* in
`Account.metadata_json.credential_references`, and the API read the named Secrets as its own
workload User on every registration, refresh and holdings capture. The CLI and the Python service
instead read the shared `BINANCE_API_KEY` Secret and `BINANCE_API_SECRET` or
`BINANCE_API_SECRET__<fingerprint>`, through `settings.get_platform_secret_value`, cached with
`lru_cache` for the life of the process. The monitor offered Secret-name pickers fed by
`GET /v1/accounts/secret-references`, which listed every Secret the API's workload User could see.

This had four costs:

- **Manual grants per account.** Each account's two Secrets had to be shared with the API's
  workload User by hand (ADR 0020), and with any other workload that would ever refresh the account.
  A Secret not shared answered as not found, at refresh time, long after registration.
- **A shared fallback.** When an account named no Secrets, the service fell back to the shared
  `BINANCE_API_KEY` and `BINANCE_API_SECRET`, so one account's refresh could silently use another
  account's key.
- **Credentials outside the data model.** Secret names were free text in a JSON column, with no
  record of who set them or when, and the `lru_cache` kept a rotated Secret's old value until the
  process restarted.
- **The wrong trust boundary.** The Secrets were readable by every person who could list them,
  and the API's workload User could read all of them, not only the one an account needed.

`mainsequence-metatable` 0.1.55 ships MetaTables ADR 0025, application-encrypted columns. A column
declared `EncryptedString(secret="<SECRET NAME>")` is `TEXT` in the database and holds an envelope
sealed in the application process with AES-256-GCM under a keyring stored in **one** Environment
Secret per application. The MetaTables API, the Admin, the Analyst, raw SQL, the database and its
backups see envelopes only; an Organization admin of MetaTables is no exception. Reading a value
needs both the table grant and `value_reader` on the Secret. Compiled statements through the model's
column encrypt; `read_rows` and frame reads decrypt; `execute_operation` returns compiled-SQL rows
as the API sends them, and `metatables.decrypt_values` opens a column by hand. Equality on the column
is impossible by design. `metatables encryption new-keyring`, `rotate` and `re-encrypt --table`
manage the keyring.

## Decision

1. **Require `mainsequence-metatable>=0.1.55,<0.2`**, the first release with
   `metatables.EncryptedString`, and `mainsequence>=9.0.32,<10`, which 0.1.55 needs (it asks for
   9.0.29 or later; 9.0.32 is what the lock resolved and the tests sign for). 9.0.32 changed the
   caller assertion: it carries `is_organization_admin` but no `team_uids`, and the verifier
   refuses any claim outside the exact set, so the test fixtures sign that shape. A revision built
   on this lock answers 401 to assertions of the previous shape, as ADR 0020 noted for 9.0.18.
   `ms-markets[portfolios]==2.2.10` does not change.
2. **The detail rows hold the credentials.** `binance_connectors__acct_spot` and
   `binance_connectors__acct_usdm` (`src/account/binance_account_details.py`) gain `api_key` and
   `api_secret`, declared `EncryptedString(secret="BINANCE_CONNECTORS_DATA_KEY")`, nullable, plus
   `credentials_updated_at` and `credentials_updated_by_user_uid`. Revision 0018 adds them as
   `sa.Text()`, `DateTime(timezone=True)` and `String(64)`; it needs no Secret. `api_key_fingerprint`
   stays the plaintext identity of the key, because an encrypted column cannot be compared.
   `Account.metadata_json` keeps `provider` and `account_family` only; `credential_references` is no
   longer written.
3. **One Secret per application.** `BINANCE_CONNECTORS_DATA_KEY` holds the keyring. A person creates
   it once per Environment from the output of `metatables encryption new-keyring`, in Command Center
   or with `mainsequence secrets create`; nothing in this repository creates or changes a Secret. The
   workflow file declares `access.secrets: [{name: BINANCE_CONNECTORS_DATA_KEY, policy: value_reader}]`
   on exactly the workloads that write or read the columns: the API and the one-off credential
   migration Job. The schema migration Job, the bars Job and the signal and portfolio Jobs do not
   touch credentials and declare nothing. No workload declares, and nobody grants by hand, a
   per-account Secret any more.
4. **The write path takes the values.** `POST /v1/accounts`, `POST /v1/accounts/registration/preflight`
   and `PATCH /v1/accounts/{uid}` accept `api_key` and `api_secret` as `SecretStr` fields; the request
   models keep `extra="forbid"`, so a Secret name is rejected. Every write first reads the account
   from Binance with the supplied credentials; a `PATCH` that replaces them must resolve to the same
   `unique_identifier`, otherwise it is refused and a new registration is required. The values are
   written through the model, so the compiled statement leaves the process encrypted. The row records
   `credentials_updated_at` and `credentials_updated_by_user_uid`: `User.get_requester()` when the
   request works for a person, else the caller (`api/app/identity.py:acting_user_uid`). The CLI
   `account register --api-key <KEY>` prompts for the secret, or reads it from stdin with
   `--api-secret-stdin`; it registers one account per run and records the SDK session's user.
5. **The read path decrypts in the process.** Refresh and holdings capture read the detail row and
   open `api_key` and `api_secret` with `metatables.decrypt_values`, bound to the table and column
   (`src/account/services.py:load_account_credentials`). A stored value that is not an envelope is
   refused; a row without credentials, or a process that cannot read the Secret, fails with
   `CredentialsUnavailableError` naming the account, the column or the Secret. Nothing falls back to
   plaintext, to an environment variable or to a shared Secret, and nothing calls `Secret.get_or_none`
   for a credential. The API returns `api_key_fingerprint`, `has_credentials`,
   `credentials_updated_at` and `credentials_updated_by_user_uid`, never a value or a Secret name.
6. **The Secret-name path is removed.** `GET /v1/accounts/secret-references`, the
   `SecretReference*` schemas, `list_secret_references`, `settings.get_platform_secret_value` and
   its `lru_cache`, `resolve_api_keys`, `resolve_api_key`, `resolve_api_secret`, the
   `BINANCE_API_SECRET__<fingerprint>` lookup and the `BINANCE_API_KEY` default are deleted. The
   only code that still reads a per-account Secret is the one-off Job below.
7. **A one-off Job migrates the data.** `migrate-binance-credentials`
   (`src/jobs/migrate_binance_credentials.py`) is declared in the workflow file outside the
   deployment graph and run by hand, `--dry-run` first. For every Binance account it reads the detail
   row; a row that already holds both envelopes is left alone. Otherwise it reads the two Secrets the
   account references, as its own workload User, checks that the key's fingerprint equals the one
   recorded at registration, stores both values through the model, reads them back, and removes
   `credential_references` from the account's metadata, recording `credentials_migrated_at`. It logs
   counts and account UIDs, never a value, and exits non-zero while any account still references a
   Secret it could not migrate. Its workload User receives read access to each per-account Secret by
   hand, once, before the run. When every account reports migrated, the Job, its declaration and
   the per-account Secrets are removed.
8. **Ownership stays recorded, not enforced.** As before this decision, any caller the API serves
   can register, refresh, update or remove any Binance account; the request identity says who called
   (ADR 0019) and authorizes nothing. `credentials_updated_by_user_uid` records who stored the
   credentials so the row carries that fact; it is not an access check, and no per-person grant is
   introduced here. Enforcing per-person ownership would be a separate decision. *Amended by
   [ADR 0022](0022-account-owners-vouched-for-by-trusted-applications.md): every account records an
   owner pair, and a call a trusted application vouches for reaches only its person's accounts;
   other calls are unchanged.*
9. **Rotation.** `metatables encryption rotate BINANCE_CONNECTORS_DATA_KEY` prints the keyring with a
   new active key; a person stores it as the Secret's new value; `metatables encryption re-encrypt
   --table <uid>` is run for each of the two detail tables; then the old key is dropped from the
   ring. Reads keep working throughout, because the envelope names its key.

## Consequences

- **Who can read a credential:** a process that holds `data_viewer` on the detail table and
  `value_reader` on `BINANCE_CONNECTORS_DATA_KEY`, which the workflow grants to the API and to the
  credential migration Job. Everyone else, table readers, the Analyst, the Admin, MetaTables
  Organization admins, database operators and anyone with a dump, sees envelopes. Sharing the table
  shares no credential. Granting the Secret to another workload is a visible change to the
  workflow file.
- **The Secret must exist before the first push.** Superseded by the
  [2026-10-27 amendment](#2026-10-27-amendment-the-push-needs-the-secret): the API's declaration
  makes a push to an Environment without it fail entirely. Creating it is a one-time step per
  Environment, documented in `docs/operations/index.md`.
- **A lost keyring loses the credentials.** The Secret is the only copy of the key. Recovery is to
  store each account's credentials again through `PATCH /v1/accounts/{uid}`; the account identity,
  the detail row and the holdings history survive.
- **Rollout.** Revision 0018 only adds nullable columns, so the release still serving keeps working
  (ADR 0020, rule 5). After the rollout, accounts refresh only once the credential Job has run or
  someone has stored their credentials; until then preflight for holdings capture reports the
  account as not ready, and refresh fails with a message that says so.
- **The API never lists Secrets.** The monitor's `AccountForm` takes the key and the secret in
  password fields and sends them once; the account detail shows the fingerprint and when, and by
  whom, the credentials were stored. Nothing in a response, a log line or an error carries a value:
  the request fields are `SecretStr`, `BinanceCredentials.__repr__` shows the fingerprint only, and
  `api_http_error` turns a `CredentialsUnavailableError` into a sanitized 503.
- **The CLI changed shape.** `account register` takes `--api-key` and prompts for the secret, so a
  single run registers a single account; the repeatable `--api-key` and the Secret defaults are gone.
- **Equality on the credential is impossible**, which is why the fingerprint stays and why the
  Secret-replacement check compares identities, not values.
- **`cryptography` is a runtime dependency**, which `mainsequence-metatable` 0.1.55 already brings.

## Verification

- `uv run pytest` and `ruff check` pass. The tests cover: the detail models declare the two
  `EncryptedString` columns bound to their own table; a compiled upsert through the model carries
  envelopes and no plaintext for `api_key` and `api_secret`, with a keyring injected through
  `metatables.encryption.set_keyring_source`; the read path decrypts envelopes, refuses a plaintext
  value and fails closed, naming the Secret, when the keyring is unavailable; `BinanceCredentials`
  and the request models redact the values; the request models accept the values and reject Secret
  names; the response model has no credential field; the route list has no `secret-references`; the
  workflow declares the Secret on the API and the credential Job only; the credential Job migrates,
  skips migrated rows, verifies fingerprints, forgets references and logs counts only; revision 0018
  is the head of the project's history.
- **Not verified:** the push and the grant it writes; the hosted schema migration; the credential
  Job against real Secrets; the monitor against a live API; key rotation on a hosted runtime.
