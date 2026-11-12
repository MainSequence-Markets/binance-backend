# Operations

## Local Environment

The repository is intended to be used through the project virtual environment and the MainSequence CLI.

Typical setup:

```bash
cp .env.example .env
mainsequence code-repository build-local-venv --path .
uv sync
```

The repository root now includes a commit-safe `.env.example`. Fill the local `.env` only with the optional raw-file mirror or runtime overrides needed for your environment. MainSequence credentials are not kept in `.env`: `mainsequence login` stores the session in the operating system credential store, `mainsequence refresh-token` renews it, and `mainsequence refresh-token` also removes credential entries (such as `MAINSEQUENCE_ACCESS_TOKEN`) that an older setup left in `.env`. Native MinIO/S3 raw-file mirror support is part of the core package, so the standard `uv sync` install is sufficient.

MetaTables come from the `mainsequence-metatable` client (imported as `metatables`; see
[ADR 0015](../adr/0015-mainsequence-9-and-metatables-client.md)). Local development applies project
migrations to the local runtime with
`metatables --local migrations upgrade --provider src.migrations:migration`; hosted environments are
migrated by the deployment workflow's migration Job. See
[Deployment and migrations](#deployment-and-migrations) and the [CLI reference](cli.md#migrations).

## Deployment And Migrations

`git push` publishes a branch, and the project's single workflow file,
`.mainsequence/workflows/binance-connectors-api.yaml`, decides what deploys. `mainsequence
code-repository sync` (since SDK 9.0.5) only refreshes the local dependency files (`uv lock`,
`uv sync`, `uv export --locked --no-dev --no-hashes`); it does not bump, tag, commit or push.

The workflow (API 3.0.0) declares every resource the project deploys
([ADR 0016](../adr/0016-deployment-migration-job.md),
[ADR 0017](../adr/0017-single-deployment-workflow.md),
[ADR 0018](../adr/0018-workflow-declared-configuration-jobs.md),
[ADR 0020](../adr/0020-workload-access-and-table-owning-team.md)):

| Key | Kind | What it runs |
|---|---|---|
| `binance-connectors-api` | `fastapi` | the capability API, `api/app/main.py` |
| `migrate-binance-connectors` | `job` | the deployment migration Job, `src/jobs/migrate_binance_connectors.py` |
| `migrate-binance-credentials` | `job` | the one-off credential migration, `src/jobs/migrate_binance_credentials.py`, run by hand ([ADR 0021](../adr/0021-application-encrypted-account-credentials.md)) |
| `binance-bars-update` | `job` | the manual bars Job, `src/cli/run_bars_datanode_entry.py` |
| `binance-market-cap-signal` | `job` | the signal Job, `src/jobs/run_binance_market_cap_signal.py`, one signal configuration per run, no schedule |
| `binance-market-cap-portfolio` | `job` | the portfolio Job, `src/jobs/run_binance_market_cap_portfolio.py`, one portfolio configuration per run, no schedule |
| `binance-market-cap-signal-dispatcher` | `job` | the signal dispatcher, `src/jobs/dispatch_binance_market_cap_signal.py`, daily at 00:30 UTC |
| `binance-market-cap-portfolio-dispatcher` | `job` | the portfolio dispatcher, `src/jobs/dispatch_binance_market_cap_portfolio.py`, daily at 02:00 UTC |

Its execution graph deploys the API only after the migration Job succeeds:

```text
image       prepare_image  binance-connectors-api
migrate     run_job        migrate-binance-connectors   image_from: image, needs: [image]
deploy_api  deploy         binance-connectors-api       image_from: image, needs: [migrate]
```

The `migrate-binance-connectors` Job runs `src/jobs/migrate_binance_connectors.py` from the
candidate image and applies, in order:

1. `src.migrations:migration`: the project's Alembic history, every revision included, and the
   project table registrations.
2. `src.portfolios.interpolated_prices_migration:migration`: the dynamic `InterpolatedPrices`
   storage of the 1d trade-time bars source, configured from the environment's catalog. It is
   skipped when no committed revision creates that environment's table; the Job prints the table
   name and the provider variables to author that revision locally.

A failed migration stops the rollout and the previous release keeps serving. The Job applies only
this repository's providers: the ms-markets schema is migrated by the ms-markets deployment.

The bars, signal and portfolio Jobs and the two dispatchers are declared in the same file, but no
step references them. The steps form one connected group, which runs only when every target in it
admits the push. A Job named in it would tie its promotion to the API's, and the backend would
still not hold the Job's new image back until the migration ends: a Job's image step activates the
image as soon as it is ready (tdag-django `f16c42249`;
[ADR 0020](../adr/0020-workload-access-and-table-owning-team.md#consequences)).

So each of these Jobs keeps its own promotion policy:

- **Signal and portfolio Jobs and their dispatchers:** a push promotes their image independently of
  the migration. A run before the migration ends, or after it fails, uses the new image against the
  previous schema.
- **Bars Job:** promotion is disabled, so it keeps its image.

That is why revisions stay backward compatible: add first, and drop or rename in a later release
(see Rules below). Every launcher except the schema migration Job also starts with the schema gate
(`src/migrations/schema_gate.py`, the pattern of Alpaca's ADR 0012): it compares the applied
revisions of `binance_connectors.alembic_version` with the image's head and the Markets API's
`/health` release with the `ms-markets` release the image runs, and ends the run with a printed
reason while either is behind. The signal dispatcher, which declares no MainSequenceMarkets
access, checks the MetaTables history only. A database ahead of the image never blocks a run.
Beyond that, only
portfolio preflight blocks a run, and only while the Environment's `InterpolatedPrices` storage is
not registered.

An API or agent added later goes into this file with its own `prepare_image` step and a `deploy`
step that needs `migrate` and that image step.

Five project foreign keys cascade or set null, four of them into ms-markets tables: deleting an
ms-markets Account or Asset deletes its Binance rows, deleting a Portfolio clears the portfolio
configuration's `portfolio_uid`, and deleting a Derived Universe deletes its mappings. MetaTables
0.1.18 and later register these keys and leave write on the tables they reference unchanged.

The repository pins what the Environment runs. The upgrade run's read-only check on 2026-10-11
found MetaTables at 0.1.34 and MainSequence Markets at `ms-markets` 2.2.10 in Production and
development. `pyproject.toml` now requires exactly `ms-markets` 3.4.0 (the Markets API client and
the portfolio contract instances, ms-markets ADR 0047; the one-call account registration,
ms-markets ADR 0051) and `mainsequence-metatable` 0.1.61 or later, with `mainsequence` 9.0.38 or
later; `uv.lock` and `requirements.txt` resolve the published ms-markets 3.4.0, `mainsequence`
9.0.38 and MetaTables 0.1.63. Push it only after that Environment's Markets deployment runs 3.4.0
with its revisions 0021 and 0022 applied
([ADR 0020](../adr/0020-workload-access-and-table-owning-team.md), [ADR 0021](../adr/0021-application-encrypted-account-credentials.md)).
Account registration and every holdings sync call `POST /api/v1/account/registration/`, which an
older Markets API does not have, and the schema gate holds the Jobs but not the API
([ADR 0023](../adr/0023-one-markets-call-per-registration-and-sync.md)).
An API older than 0.1.19 still reports the runtime-switch fields that 0.1.19 removed. The client
rejects its runtime context, so the migration Job fails before it migrates anything and the API does
not roll out ([ADR 0016](../adr/0016-deployment-migration-job.md#consequences)).

The API installs the SDK request identity ([ADR 0019](../adr/0019-sdk-request-identity.md); see
[Authentication](../api.md#authentication)). The platform's FastAPI launcher, PodDeploymentOrchestrator
since `3057764`, refuses to start an app without it (`Application request identity is not
installed`), and the previous revision keeps serving. Once deployed, every request needs the
platform-signed caller assertion, so the Environment needs the backend's caller-assertion signing
and key discovery and a gateway that forwards `X-MainSequence-Caller-Assertion`. Without them the
new revision starts, but every API request answers 401 (503 while key discovery fails); nothing
falls back to `X-User-UID`. Since `mainsequence` 9.0.18 the assertion also carries the caller's
`is_organization_admin`; since 9.0.32 it names no teams and the verifier refuses any extra claim.
A revision built on an SDK with another claim set answers 401 to every hosted request, so the lock
and the platform must agree ([ADR 0021](../adr/0021-application-encrypted-account-credentials.md)).

Rules:

- Develop locally: author the revision and apply it to the local runtime. Enable local development
  once with `metatables init --local`, start the local API with `metatables serve --local`, then run
  `metatables --local migrations upgrade --provider src.migrations:migration`. A laptop runs one
  local API (MetaTables 0.1.19 and later): if one is already running, started from any checkout,
  `serve --local` reports it and exits, and this checkout's `--local` commands use it. Commits and
  branch changes need no restart. The local runtime must already contain the ms-markets tables the
  project tables reference; this repository does not migrate them.
- Commit the revision with the code that needs it, and keep it usable by the release still serving:
  add first, drop or rename in a later release. Keep the new code usable on the previous schema
  too, because the signal and portfolio Jobs and their dispatchers can run the new image before the
  migration ends.
- Never run `metatables migrations upgrade` or `downgrade` against a hosted runtime, and never
  migrate at application startup.

### Workload Access And The Owning Team

Each resource runs as its own workload User, which starts with no access. The workflow declares
what each one needs, and the push grants it with the pusher's authority
([ADR 0020](../adr/0020-workload-access-and-table-owning-team.md)):

| Key | Declared access |
|---|---|
| `binance-connectors-api` | `reader` on the MetaTables and MainSequenceMarkets branches; `value_reader` on the `BINANCE_CONNECTORS_DATA_KEY` Secret; `runner` on `binance-market-cap-signal` and `binance-market-cap-portfolio`, whose runs it starts; `viewer` on `binance-market-cap-signal-dispatcher` and `binance-market-cap-portfolio-dispatcher`, whose schedules it reports |
| `migrate-binance-connectors` | `reader` on the MetaTables branch |
| `migrate-binance-credentials` | `reader` on the MetaTables and MainSequenceMarkets branches; `value_reader` on the `BINANCE_CONNECTORS_DATA_KEY` Secret |
| `binance-bars-update` | `reader` on the MetaTables and MainSequenceMarkets branches |
| `binance-market-cap-signal` | `reader` on the MetaTables and MainSequenceMarkets branches |
| `binance-market-cap-portfolio` | `reader` on the MetaTables and MainSequenceMarkets branches |
| `binance-market-cap-signal-dispatcher` | `reader` on the MetaTables branch; `runner` on `binance-market-cap-signal`, whose runs it starts |
| `binance-market-cap-portfolio-dispatcher` | `reader` on the MetaTables and MainSequenceMarkets branches; `runner` on `binance-market-cap-portfolio`, whose runs it starts |

The MetaTables and MainSequenceMarkets entries name other repositories' branches. The push must
therefore resolve to a person who manages these workloads and can view those branches, such as an
Organization admin. A push by an unlinked or bot account fails those resources with
`declared_access_not_granted`.

The file declares no table access. The workloads use tables in two catalog namespaces, and the
tables belong to one platform Team per Environment:

1. **`binance-connectors`** holds the 15 project tables, the six ms-markets portfolio contract
   instances and the `InterpolatedPrices` table (revisions 0019 and 0020, ms-markets ADR 0047), and
   the `binance_connectors.alembic_version` registry.
2. **`mainsequence.markets`** is owned by MainSequence Markets, which also migrates its schema; its
   Team (`ms-markets-<environment>`) stays an owner. The connector no longer writes or reads its
   registries with MetaTables: see [Markets API Access](#markets-api-access), and its time series
   only in the one-off [Portfolio Series Cutover](#portfolio-series-cutover).
3. **The Team.** An Organization admin creates one Team for the Environment, for example
   `binance-connectors-production` for the `main` branch. Nobody creates the `binance-connectors`
   namespace by hand: the first migration in the Environment creates it and gives only the
   migration Job's workload User `editor` on it (MetaTables ADR 0024). After that migration, the
   admin grants the Team `editor` on it, keeping every existing grant, and pushes again. Until
   then the API exits at startup with `LookupError: Could not resolve registered markets
   MetaTables`, the run fails at `deploy_api`, and the failed revision is not retried
   ([ADR 0020, 2026-10-28 amendment](../adr/0020-workload-access-and-table-owning-team.md#2026-10-28-amendment-the-first-migration-creates-the-namespace)).
   With the namespace and Team UIDs, from a checkout of the Environment's branch:

   ```bash
   .venv/bin/python -c "from metatables.models import Namespace; Namespace.get_by_uid('<NAMESPACE_UID>').grant_role('<TEAM_UID>', 'editor', principal_kind='team')"
   ```

   A person, not the Team, holds `owner` on the namespace, because the Team's members are
   workloads. Environments that ran earlier releases may also give the Team a role on
   `mainsequence.markets`; no workload needs it, and the cutover below removes it once the
   history is moved.
4. **Members.** The Team's members are the workload Users of the eight resources above
   (`workload_user_uid` on each Job and on the API release). A resource's workload User exists once a
   push applies its declaration, and a recreated resource has a new one that needs membership again.
   The dispatchers read the configuration tables (and the portfolio dispatcher its preflight's
   inputs), so they need membership before their first scheduled run.

### Markets API Access

The connector reaches Markets registries through the Markets API (ms-markets ADR 0047). Every
process calls a `src.assets.msm_runtime` helper first; it selects ms-markets' remote row backend
(`src/markets_api.py`, `use_markets_api`) and attaches only the `binance-connectors` tables, whose
foreign keys to Markets tables are references, not attachments. `Asset.filter(...)`,
`AssetCategory.replace_memberships(...)`, `Account.update(...)`, `Calendar.upsert(...)`,
`Portfolio.upsert(...)`, `SignalMetadata.upsert(...)` and the publication composites
(`AccountHoldingsSnapshots.publish`, `AssetSnapshots.publish`) then run on the Markets API as the
workload. Reads are set-based: one row call per set of identifiers, never one per row.
Currency spots and futures are registered with one `CurrencySpot.upsert_many` and one
`Future.upsert_many` call per registration, wherever assets are registered: the API and the
signal Job's Universe refresh.

In each Environment, the workflow grants every workload that calls Markets `reader` on the
`MainSequenceMarkets` branch, which lets it find the Markets API release (`api`, from
`source_path: api/main.py`) and write through it; locally, `MARKETS_API_URL` (and
`MARKETS_API_TOKEN`) select a Markets API instead.

### Portfolio Series Cutover

From this release the connector writes and reads its portfolio time series only in its own
namespace (ms-markets ADR 0047, [Portfolios](../portfolios/index.md#where-the-series-live)):
signals, the USD-M exposure signal, calendar events, rebalance state, weights, values, the event
ledger and interpolated prices. Revision 0019 creates the six contract instances
(`binance_connectors__<contract>__main`); revision 0020 creates this connector's
`InterpolatedPrices` table. There is no switch back to the core tables and no fallback to them.
The history earlier releases wrote into the core tables is copied once by
`binance-connectors portfolio move-series`: signals come from live market-cap observations and
Universe memberships that change over time, so history is copied, never recomputed.

In each Environment, in this order. None of these steps is run by code in this repository; the
deployment applies the migration, and a person runs the rest.

1. **Markets first.** The Markets deployment runs the ms-markets release `pyproject.toml` pins
   (3.4.0) with revisions 0021 (portfolio catalog) and 0022 applied.
2. **Hold the schedules.** Set `scheduled` to false on every signal and portfolio configuration
   (`binance-connectors signal-job pause <uid>`, `PATCH ... {"scheduled": false}` or the CLI's
   `--no-scheduled`) and note which ones were scheduled. Pause the configurations, not the
   dispatchers: the push re-applies the dispatchers' declared schedules. Start no manual run until
   step 8.
3. **Push.** An Organization admin pushes (the workloads declare reader on the MainSequenceMarkets
   branch). The migration Job applies 0019, 0020 and 0021 (which drops the unused
   Markets-namespace `InterpolatedPrices` table revision 0003 created) and registers the six
   instances; where the 1d bars source produces suffix `66cf0aee4febe30f` it also registers
   `binance_connectors__interpolated_prices__t_66cf0aee4febe30f`. Elsewhere it prints
   `skipped (no committed revision creates binance_connectors__interpolated_prices__...)` with the
   provider variables: author that revision locally with them
   (`metatables --local migrations revision --provider src.portfolios.interpolated_prices_migration:migration`),
   commit and push. Until it is registered, portfolio preflight is blocked.
4. **Grant Markets read access.** The `binance-connectors` namespace owner grants the Markets
   workload User `data_viewer` on `binance_connectors__portfoliosts__main`,
   `binance_connectors__portfolioweightsts__main` and `binance_connectors__signalweightsts__main`:
   `PortfolioDatasets.register` and `PortfolioDatasets.register_signal` verify each table as the
   Markets workload, and Markets reads catalogued portfolios and bound signals from them. Grant
   nothing on `binance_connectors__acct_spot` or `binance_connectors__acct_usdm` (their encrypted
   credential columns), and never for `include`.
5. **Dry run.** As a person with `data_viewer` on the core `SignalWeightsTS`, `PortfoliosTS`,
   `PortfolioWeightsTS`, `PortfolioRebalanceStateTS` and `PortfolioEventLedgerTS` tables and
   Writer on `binance-connectors`, run `binance-connectors portfolio move-series`. It counts the
   rows of every configuration and changes nothing.
6. **Move.** Run `binance-connectors portfolio move-series --execute`. It runs ms-markets' shared
   series moves (`msm_portfolios.services.series_moves`, "Moving Existing History" in the
   ms-markets portfolios guide) over every configuration: one `SignalSeriesMove` per signal
   configuration, then one `PortfolioSeriesMove` per portfolio configuration that has run (spot:
   rebalance state, weights and values; USD-M: values, event ledger and, over a plain Universe,
   its exposure signal). Each copies only the rows the instance lacks, checks every key, checks
   that each signal it binds has a `SignalMetadata` row, binds the moved signals with
   `PortfolioDatasets.register_signal` and writes the portfolio's catalog row last with
   `PortfolioDatasets.register`. A configuration with a pending or running Job run is reported as
   `skipped`, an incomplete copy as `incomplete`, a refused binding as `failed`; run the command
   again (it copies only the gaps) until it reports `"pending": 0`. A portfolio that never ran is
   reported as `skipped` with nothing to move and is not pending. Calendar events and interpolated
   prices are not copied: the first run rebuilds them from the Markets calendar and the bars, so
   that run takes longer. The same moves run with ms-markets' own command, which leaves
   configurations with an active Job run out without listing them:
   `msm series move src.portfolios.series_cutover:series_moves [--execute] [--json]`.
7. **Verify.** `PortfolioDatasets.get(portfolio_uids=[...])` (or the Markets portfolio catalog
   route) shows each moved portfolio `populated`; signal observations and the USD-M accounting
   route read the instances.
8. **Resume.** Set `scheduled` back to true on the configurations noted in step 2. The next signal
   and Portfolio Job runs report `dataset_catalog` in their summary (an `error` there means the
   binding was refused, usually for a missing step 4 grant, and the next run tries again).
9. **Drop the Markets grant.** An Organization admin removes the Team's Writer on
   `mainsequence.markets` and grants nothing in its place: the workloads read and write no Markets
   table directly. A rollback needs the grant back for its duration.
10. **Leftovers.** The core rows of moved configurations stay in the core tables; Markets refuses
    weight and signal-weight deletes for catalogued portfolios. Revision 0021 drops the
    Markets-namespace `InterpolatedPrices` table revision 0003 created
    (`mt_mainsequence_markets_148efbdaf80ddd1a885101baac661659`, read by no release). The one
    revision 0005 created (`ms_markets__interpolated_prices__t_66cf0aee4febe30f`) is still written
    by the release deployed before this one, so the next release's revision drops it once this
    release runs in every Environment (MetaTables migrations: add first, drop in a later
    release).

**Rolling back.** Hold the schedules (step 2), deploy the previous release, then, from a checkout
of this release, run `binance-connectors portfolio move-series --rollback` (a dry run) and
`binance-connectors portfolio move-series --rollback --execute`, and resume the schedules. The
rollback runs the same shared moves backwards, portfolios first: it copies the rows the instances
gained since the move into the core tables, removes each portfolio's catalog row with
`PortfolioDatasets.unregister(portfolio_uid=..., unbind_signal=False)` and clears the moved
signals' bindings with `PortfolioDatasets.unregister_signal`, so Markets reads the core tables
again. It writes the core tables, so the person who runs it needs Writer on `mainsequence.markets`
and `data_viewer` on the instances; the instance rows stay.
(`msm series rollback src.portfolios.series_cutover:series_moves --execute` runs the same moves.)

A migration refused with `namespace_not_writable` or `table_not_editable` (403) names the
`caller_user_uid` missing from the Team. Add it, then run the migration Job again. Do not grant
tables directly to a workload User, and do not run the Job as an Organization admin to get around a
refusal.

No access depends on data any more. Binance account credentials are application-encrypted columns
of the account detail rows, and the only Secret the workloads need for them is the keyring Secret
below, which the file declares ([ADR 0021](../adr/0021-application-encrypted-account-credentials.md)).
The per-account Secret grants that ADR 0020 asked for by hand are only needed once more, for the
one-off migration Job, and are removed with it.

### The Credential Keyring Secret

`BINANCE_CONNECTORS_DATA_KEY` is one Environment Secret per Environment. Its value is a keyring,
never a Binance credential; the `api_key` and `api_secret` columns of
`binance_connectors__acct_spot` and `binance_connectors__acct_usdm` are sealed under it in the
application process (MetaTables ADR 0025).

The push needs it. The API declares `value_reader` on it, and a push to an Environment where it
does not exist fails entirely. The API is refused with `declared_access_not_granted`
(`secrets/BINANCE_CONNECTORS_DATA_KEY (value_reader): not_found`), the migration Job is not
admitted, and nothing migrates or deploys except the Jobs that declare nothing on it. This was
verified on 2026-10-27 in Production
([ADR 0021 amendment](../adr/0021-application-encrypted-account-credentials.md#2026-10-27-amendment-the-push-needs-the-secret)).

1. **Create it once per Environment, before the first push.** Generate a keyring and store its
   output as the Secret's value, in Command Center or with the SDK CLI. Never print it into a log,
   a ticket or a commit.

   The CLI creates the Secret in the Environment of the checkout's current branch, so run it from
   a checkout of the branch that deploys to that Environment (`main` for Production). The CLI takes
   the name and the value as positional arguments:

   ```bash
   mainsequence secrets create BINANCE_CONNECTORS_DATA_KEY "$(uv run metatables encryption new-keyring)"
   ```

   Then push again, or wait for the next push, so the workflow runs with the Secret in place.

2. **Grant it.** The workflow file declares `value_reader` on it for the API and for
   `migrate-binance-credentials`; the push grants it. A developer who registers accounts with the
   CLI needs to read it in their own SDK session.
3. **Rotate it.** Print the ring with a new active key, store it as the Secret's new value,
   re-encrypt both detail tables, then drop the old key from the ring. Reads keep working at every
   step, because each envelope names the key it was written under:

   ```bash
   uv run metatables encryption rotate BINANCE_CONNECTORS_DATA_KEY
   # store the printed keyring as the Secret's new value, then, for each detail table UID:
   uv run metatables encryption re-encrypt --table <uid>
   ```

4. **If it is lost,** the stored credentials are unrecoverable. Create a new keyring and store each
   account's credentials again with `PATCH /v1/accounts/{uid}`; identities, detail rows and holdings
   history survive.

### Migrating Accounts Registered Before ADR 0021

Accounts registered before ADR 0021 hold Secret names in `Account.metadata_json.credential_references`
and no credential columns. `migrate-binance-credentials` copies each one's credentials from its two
Secrets into the columns, exactly once, and forgets the names. It is declared in the workflow file,
outside the deployment graph, and run by hand:

1. Create the keyring Secret above and push, so the Job exists with its grant.
2. Grant the Job's workload User read access to every Secret the accounts reference, by hand, in the
   platform. The Job reads them as that User; a Secret it cannot read is counted as `secret_missing`.
3. Run the Job with `--dry-run`: it reads and verifies everything and prints counts
   (`accounts`, `migrated`, `already_migrated`, `secret_missing`, `fingerprint_mismatch`, …) and
   never a value. A `fingerprint_mismatch` means the Secret holds a different key than the account
   was registered with; store the right credentials through `PATCH /v1/accounts/{uid}` instead.
4. Run it without `--dry-run`. It stores the credentials through the model, reads them back, removes
   `credential_references` and records `credentials_migrated_at`. It exits non-zero while any account
   remains `pending`; running it again is safe.
5. When it reports every account migrated, remove the Job script, its declaration and the
   per-account Secrets.

### Cleanup After The Single-Workflow Push

The backend identifies a workflow resource by branch, workflow file path and resource key, and that
identity never changes. A declaration moved to another file is a new resource with a new UID, and
the old resource stays bound to the old file. [ADR 0017](../adr/0017-single-deployment-workflow.md)
moved one resource, so one old resource has to go after the push:

| Old workflow file | Key | Kind | Display name | Replaced by |
|---|---|---|---|---|
| `.mainsequence/workflows/binance-bars-update.yaml` (deleted) | `binance-bars-update` | `job` | `Binance Bars Update` | the same key in `.mainsequence/workflows/binance-connectors-api.yaml`, as a new Job |

The API (`binance-connectors-api`) and the migration Job (`migrate-binance-connectors`) did not
move, and keep their identities.

On each platform branch that receives this change (`main` first):

1. Before the push, note the old Job's UID
   (`mainsequence code-repository jobs list --filter "name=Binance Bars Update"` from a checkout of
   the branch) and check it on the platform. A schedule or saved scheduled arguments added to it by
   hand do not carry over: the workflow declares neither. Add them to the new Job after the push, or
   declare them in the workflow first.
2. After the push, find the new Job. The push's workflow result lists `binance-bars-update` under
   `.mainsequence/workflows/binance-connectors-api.yaml` with status `created` and its
   `target_uid`. Its image comes from the pushed commit.
3. Check whether the push removed the old Job. A backend that implements tdag-django ADR-077
   (implemented on tdag-django `development` on 2026-10-03, and documented in SDK 9.0.6 as "a
   workflow declaration owns its target") deletes a target whose declaration is gone, after it
   creates the new one, and lists it under `deletions` with status `deleted`. On an older backend,
   or with status `deletion_blocked`, the old Job stays: delete it in the platform UI, or from a
   checkout of the branch with
   `uv run python -c "from mainsequence.client import Job; Job.destroy_by_uid('<old Job UID>')"`.
   The `mainsequence` 9.0.24 CLI has no Job delete command.
4. Confirm one Job is left: the `jobs list` command from step 1 lists only the new UID.

On 2026-10-11 the platform's `main` branch had no `Binance Bars Update` Job, only the API's backing
Job, so this cleanup has nothing to delete there.

Until the old Job is deleted, the branch has two `Binance Bars Update` Jobs. The old one keeps the
image it was created with and never redeploys. The workflow gave it no schedule, so it runs only
when someone starts it, unless a schedule was attached to it on the platform. Deleting it, by hand
or by the push, also deletes its JobRuns.

What refers to the old identity: no code, test or other workbench project uses the old Job's UID or
the old file path. The old file is named only as history, on this page and in ADRs 0016 and 0017;
the key lives on in the new declaration. Anything attached to the old Job on the platform (step 1) is
the only thing to carry over.

## Before Any Live Validation

Run:

```bash
mainsequence code-repository current --debug --json
mainsequence refresh-token
```

Those checks confirm the selected project context and renew the saved MainSequence session before backend operations.

As of 2026-09-09, the repository migration chain is live at revision `0005 (head)` in the resolved
CodeRepository environment. Revision `0005` is the dynamic interpolation storage bound to the active
daily bars MetaTable UID, and the complete API runtime model union attaches successfully.

Importing `src.data_nodes` does not need credentials (the offline test suite imports it with none), but any live DataNode run needs an authenticated MainSequence session: `mainsequence login` once, then `mainsequence refresh-token` before validations. Token variables in `.env` are no longer used for this.

## Managed Bars Job

The `binance-bars-update` resource in `.mainsequence/workflows/binance-connectors-api.yaml` declares
the `Binance Bars Update` Job. Like the current Alpaca connector job, its entrypoint requires per-run
arguments rather than embedding one asset universe in the manifest. For example, pass `ohlc
--frequency-id 1d --asset-class spot --ticker BTC/USDT` for a daily BTC spot update, or use
`--asset-category` in place of the ticker and asset-class scope.

The Job is outside the workflow's execution steps. Its `automatic_redeployment.enabled: false` keeps
the image it was created with: later pushes do not promote a new one, so a new image reaches it only
when someone promotes it deliberately. It used to be declared in its own file,
`binance-bars-update.yaml`; moving it into this file creates a new Job (see
[Cleanup after the single-workflow push](#cleanup-after-the-single-workflow-push)). No such Job
existed on the `main` branch on 2026-10-11, so the push that carries this file creates it from that
push's commit. Like every workload in the file, it declares `reader` on the MetaTables branch.

The manifest intentionally does not create a schedule. Add a platform schedule only after its target
output tables have been migrated (by the workflow's migration Job in hosted environments) and a
manual run succeeds in the intended environment.

## Signal And Portfolio Jobs

Signal and portfolio configurations run on two Jobs declared in
`.mainsequence/workflows/binance-connectors-api.yaml`, one per kind, and two dispatcher Jobs in the
same file start their daily runs
([ADR 0018](../adr/0018-workflow-declared-configuration-jobs.md#2026-10-27-amendment-dispatcher-jobs-hold-the-schedules)).
No code creates a Job: since `mainsequence` 9.0.2 only a workflow declaration can, and the push that
carries a declaration creates its Job.

| Key | Display name | Daily schedule | Arguments |
|---|---|---|---|
| `binance-market-cap-signal` | `Binance Market Cap Signal` | none | `--configuration-uid <uid>` |
| `binance-market-cap-portfolio` | `Binance Market Cap Portfolio` | none | `--configuration-uid <uid>` |
| `binance-market-cap-signal-dispatcher` | `Binance Market Cap Signal Dispatcher` | `30 0 * * *` UTC | `--scheduled` |
| `binance-market-cap-portfolio-dispatcher` | `Binance Market Cap Portfolio Dispatcher` | `0 2 * * *` UTC | `--scheduled` |

How they run:

- **A manual run executes one configuration.** `POST /v1/signal-jobs/{uid}/actions/run`,
  `POST /v1/portfolio-configurations/{uid}/actions/run`, `binance-connectors signal-job run <uid>`
  and `binance-connectors portfolio run <uid>` all start a run of the kind's Job with the arguments
  `--configuration-uid <uid>`.
  - A run is refused while the configuration's newest run is pending or running, or while the Job's
    image is not ready, which includes the image build after each push.
  - A portfolio run also needs an allowed preflight.
- **The scheduled run is the dispatcher's, and it executes nothing itself.** It starts one
  `--configuration-uid` run of its kind's Job for each configuration whose `scheduled` flag is true.
  It skips configurations with a pending or running run and portfolios whose preflight is blocked,
  prints what it launched, skipped and failed, and fails if any start failed.
- **`scheduled` is the only per-configuration operational setting**, and it defaults to true.
  `POST /v1/signal-jobs/{uid}/actions/pause` and `resume` set it for a signal. `PATCH` sets it for
  either kind, and so do the CLI's `--scheduled` and `--no-scheduled`.
- **Schedule and compute belong to the declarations:** 0.25 CPU, 0.5 GiB and 3600 seconds for
  each of the four Jobs. To change them, edit the workflow file and push. A push re-applies the
  declared schedules, so a schedule edited on the platform lasts only until the next push. The
  kind's Jobs declare `task_schedule: null` and `scheduled_command_args: []`, because a push
  changes only the fields a declaration states: the first push of this layout removes any schedule
  earlier pushes attached to them.
- **Run history comes from each Job's 500 newest runs.** Configuration responses report the kind's
  Job as `job_uid` and `job`, with the schedule of its dispatcher; a signal is `ready` when it is
  scheduled and the dispatcher has a schedule. Run lists and `/v1/operations/job-runs/{uid}` find a
  configuration's runs by their `--configuration-uid` argument. A dispatcher's run is not a
  configuration run, so that route does not return it.

Starting runs of a Job needs `runner` on it. A JobRun acts as its own Job's workload User, which
holds no grant on that Job (tdag-django #841), and a workflow resource cannot declare access to
itself (`validate-workflow` answers `self_reference`). So the scheduled run lives on a separate
dispatcher Job, whose workload User declares `runner` on its kind's Job: it finds that Job by name,
reads its newest runs and calls `run_job`. Both dispatchers declare `reader` on the MetaTables
branch, to read the configurations. Only the portfolio dispatcher declares `reader` on the
MainSequenceMarkets branch, because its preflight reads Markets registries (assets and calendars);
the signal dispatcher reaches no Markets registry. The API declares `runner` on both kinds' Jobs,
whose runs it starts, and `viewer` on both dispatchers, whose schedules it reports. Manual runs and
scheduled runs work once the workload Users have table access through the Team; neither has run on
the platform yet.

### Cleanup Of Per-Configuration Jobs

Before ADR 0018, the API created one Job per configuration. That worked with SDK 8.1.9, from
2026-09-11 until the repository moved to 9.0.2 on 2026-10-01. Such a Job has no workflow binding,
so no push deletes it. Nothing refers to it any more, but it keeps its schedule and its old image.
Its runs fail or repeat work until it is deleted.

On each platform branch, after the push that creates the four declared Jobs:

1. List the candidates from a checkout of the branch:
   `mainsequence code-repository jobs list --filter "name__contains=Binance Market Cap"`.
   - The four declared Jobs are named exactly `Binance Market Cap Signal`,
     `Binance Market Cap Portfolio`, `Binance Market Cap Signal Dispatcher` and
     `Binance Market Cap Portfolio Dispatcher`.
   - A per-configuration Job is named `Binance Market Cap Signal — <configuration name> [<UID
     prefix>]` or `Binance Market Cap Portfolio — <configuration name> [<UID prefix>]`.
2. Delete each per-configuration Job in the platform UI, or with
   `uv run python -c "from mainsequence.client import Job; Job.destroy_by_uid('<Job UID>')"`.
   The `mainsequence` 9.0.24 CLI has no Job delete command. Deleting a Job also deletes its JobRuns.
3. Check that the list from step 1 shows only the four declared Jobs.

On 2026-10-11 the platform's `main` branch had no Job named like `Binance Market Cap`, so there is
nothing to delete there.

## macOS SSL Notes

The Binance fetch helpers use a shared SSL context builder in `src/http_utils.py`.

On macOS, the code prefers:

- `MAINSEQUENCE_SSL_CA_FILE`
- `SSL_CERT_FILE`
- `REQUESTS_CA_BUNDLE`
- otherwise the local `.venv` `certifi` bundle when available

This exists because Python.org macOS interpreters often fail certificate validation when they are run outside the project virtual environment.

## Commands

The canonical top-N asset registration entrypoint is:

```bash
./.venv/bin/binance-connectors register-top-market-cap-assets --asset-class spot --top-n 100
./.venv/bin/binance-connectors register-top-market-cap-assets --asset-class usdm-future --top-n 100
./.venv/bin/binance-connectors create-asset-category market-cap --asset-class usdm-future --top-n 10 --quote-asset USDT
./.venv/bin/binance-connectors register-asset --asset-class spot --symbol BTC/USDT
./.venv/bin/binance-connectors register-asset --asset-class option --symbol BTC-260327-100000-C
./.venv/bin/binance-connectors register-asset --asset-class usdm-future --symbol BTC/USDT
./.venv/bin/binance-connectors register-asset --asset-class usdm-delivery-future --symbol BTCUSDT_260626
./.venv/bin/binance-connectors register-asset --asset-class coinm-future --symbol BTCUSD_PERP
./.venv/bin/binance-connectors run-bars-datanode ohlc --frequency-id 1d --asset-class spot --ticker BTC/USDT
./.venv/bin/binance-connectors run-bars-datanode ohlc --frequency-id 1d --asset-class usdm-future --ticker BTC/USDT
./.venv/bin/binance-connectors portfolio prepare-interpolated-prices --frequency-id 1d
./.venv/bin/python scripts/sync_binance_raw_files.py --data-kind trades --destination-root s3://your-raw-mirror
./.venv/bin/python scripts/sync_binance_raw_files.py --asset-class spot --data-kind trades --symbols BTCUSDT ETHUSDT --start-date 2024-01-01 --end-date 2024-03-31
./.venv/bin/python scripts/validate_binance_futures_migration.py --top-n 10 --quote-asset USDT
```

To refresh the market-cap state artifact from Binance before registration:

```bash
./.venv/bin/binance-connectors register-top-market-cap-assets --asset-class spot --top-n 100 --force-refresh-top-n-market-cap-state
```

## Validation Rules

- `binance-connectors register-top-market-cap-assets` executes registration immediately; it does not have a dry-run flag.
- `binance-connectors register-top-market-cap-assets` reads the top-N market-cap universe from the persisted MainSequence Artifact when it exists; if it is missing, the helper rebuilds and persists it automatically. `--force-refresh-top-n-market-cap-state` still forces a fresh rebuild from Binance.
- `binance-connectors register-top-market-cap-assets` queries MainSequence for the candidate asset `unique_identifier`s before registration and previews which assets already exist versus which ones will be created.
- `binance-connectors register-top-market-cap-assets` refreshes the current top-N `AssetCategory` after each spot or USDM run. The maintained category name is `BINANCE__TOP_<N>_MCAP`; quote and asset class select tradable routes, but the category stores base market-cap assets.
- Market-cap registration and market-cap category creation exclude stablecoin base symbols by default. The static exclusion list includes USDT, USDC, USDS, USD1, and USDE; pass `--include-stablecoins` to opt into stablecoin bases.
- With the default stablecoin exclusion enabled, the resolver reads a wider market-cap snapshot before filtering so `--top-n 20` still targets the top 20 eligible non-stable symbols.
- In `--asset-class usdm-future` mode, the script only registers trading Binance USDM perpetuals whose pairs are also present in the selected top-market-cap spot universe.
- If the filtered top-N spot or futures universe is empty, `binance-connectors register-top-market-cap-assets` prints the empty preview and exits without attempting registration.
- `binance-connectors create-asset-category market-cap --asset-class usdm-future` never registers assets. It resolves the trading Binance futures universe for the selected `top_n` and `quote_asset`, verifies that every expected base currency asset is already registered, and then replaces `BINANCE__TOP_<N>_MCAP` membership with that base-asset set.
- The market-cap flows also exclude the quote asset itself from the candidate top-N base universe. For example, `USDT` is removed before any `USDT`-quoted category is built.
- If even one expected base currency asset is missing from MainSequence, `create-asset-category market-cap` fails before writing the category.
- `binance-connectors register-asset` only builds a registration plan when the requested symbol is present in the relevant Binance exchange endpoint, so unavailable spot pairs or contracts fail before any MainSequence write call.
- `binance-connectors register-asset` queries existing MainSequence assets by `unique_identifier`, compares the full planned payload fields against the persisted asset snapshot, and only creates payloads that are truly missing.
- If an asset exists under the same `unique_identifier` but with different stored characteristics, `binance-connectors register-asset` raises a conflict instead of silently treating it as equivalent.
- If an equivalent asset already exists under a different `unique_identifier` for the same queryable characteristics, `binance-connectors register-asset` raises a conflict instead of creating a duplicate.
- `scripts/validate_binance_futures_migration.py` is the ADR 0004 authenticated validation helper. It registers and verifies USD-M `BTC/USDT`, validates one secondary futures family contract by default through COIN-M `BTCUSD_PERP`, and verifies the UUID-backed top-N USD-M category. Run it only after `mainsequence refresh-token` succeeds. The selected branch supplies the default data source; `BINANCE_MARKETS_DATA_SOURCE_UID` is an optional explicit override.
- `binance-connectors run-bars-datanode` replaces the old `scripts/run_daily_trade_bars.py` helper.
- `binance-connectors run-bars-datanode ohlc` now separates DataNode hash configuration from runtime scope.
- `--frequency-id` is hashed configuration for the OHLC DataNode.
- `--asset-category` or `--ticker` are runtime scope selectors. Exactly one must be provided.
- When `--ticker` is used, `--asset-class` is required so the CLI can resolve the registered Binance spot or USD-M perpetual asset without ambiguity.
- The current `ohlc` command is backed by `BinanceTradeTimeBarsNode` and calls the current SDK
  `TimeIndexTableUpdater.run()` contract. Incremental update state determines the required range.
- Verify created assets or updates through the MainSequence CLI instead of assuming success.
- Use isolated namespaces first for future DataNode work.
- Keep explicit records of the exact command and outcome when a validation fails.
- For Binance website data pulls, prefer the website API used by the overview page instead of scraping the WAF-challenged HTML directly.
- The market-cap extractor is a library function in `src/extractors/market_cap.py`; it is not exposed as a project script.
- The market-cap extractor persists state through MainSequence `Artifact.upload_file(...)` in the `BinanceConnectors` bucket rather than writing long-lived local CSV files.
- The default artifact name is stable per extraction size, for example `market_cap_top_100.csv`; the extractor deletes the previous artifact with that logical name before uploading the refreshed state.
- When the MainSequence SDK returns market-cap artifact content as a signed HTTP(S) URL instead of inline CSV text, the extractor downloads the referenced file before parsing it.
- The market-cap artifact is the ranking snapshot. The top-N asset categories are the current registered-universe pointers built from that snapshot after market-specific filtering.
- `scripts/sync_binance_raw_files.py` downloads raw Binance trade or kline zip files and stores them in a local or S3-compatible mirror without running a DataNode.
- The sync script now emits MainSequence logger progress for resolved symbols, per-file sync start, per-file completion, and failures, so long runs show which assets are being processed before the final JSON summary is printed.
- The sync script now defaults to trade files, and kline mode defaults to `--frequency-id 1d`.
- When `scripts/sync_binance_raw_files.py` is run without `--symbols`, it resolves symbols from the persisted top-N market-cap workflow instead of requiring a manual symbol list.
- The sync script now defaults to `--asset-class both`, `--top-n 100`, `--start-date 2018-01-01`, and `--end-date <yesterday UTC>`. Use `--asset-class spot` or `--asset-class usdm-future` to limit the sync to one market family.
- In no-symbol mode, the sync script uses the same `quote_asset`, market-cap artifact, and Binance exchange-info filtering rules as the shared top-N registration paths.
- The Binance bar DataNodes read raw Binance Vision zip files and can be pointed at a local or remote raw-file mirror through `BINANCE_RAW_FILE_MIRROR_ROOT` so large files do not have to be re-downloaded from Binance for every workflow.
- Native `s3://...` mirrors are supported by the core package and `BINANCE_RAW_FILE_S3_ENDPOINT_URL` for MinIO-style endpoint overrides.
- `BINANCE_RAW_FILE_SPOT_DATA_PATH` and `BINANCE_RAW_FILE_USDM_DATA_PATH` let the mirror use deployment-specific prefixes while the node logic keeps the same symbol/date conventions.
- Those prefix overrides do not change the upstream Binance Vision download URL, which always stays on the canonical `data/spot/...` or `data/futures/um/...` path.
- Set `BINANCE_RAW_FILE_PRINT_PROGRESS=true` to print raw-download progress directly to the terminal on `stderr`; the final JSON summary still stays on `stdout`.
- The sync script now writes the canonical nested mirror key under those prefixes, for example `binance/spot/monthly/trades/BTCUSDT/...` and `binance/futures/um/monthly/trades/BTCUSDT/...`.
- If Binance has not published a requested raw zip yet, the sync script now marks that file as `skipped_missing` and continues with the rest of the run instead of aborting the full batch.
- The bar DataNodes also support `BINANCE_RAW_FILE_CACHE_DIR` for local zip-file reuse across runs.
- `BINANCE_RAW_FILE_ALLOW_PRIMARY_DOWNLOAD_ON_MISS` controls whether a DataNode may fall back to Binance Vision when the configured mirror is missing a file. Leave it enabled for development; disable it when the separate raw-file sync process is the required ingestion path.
- Trade-derived nodes now aggregate time bars at asset scope instead of keeping one DataFrame per zip file, and the shared update path can compact completed per-asset frames when `BINANCE_BARS_MAX_PENDING_FRAMES` or `BINANCE_BARS_MAX_MEMORY_MB` is configured.
- `BINANCE_BARS_SOFT_RSS_MB` can stop new asset scheduling when process RSS gets too high, while `BINANCE_BARS_HARD_RSS_MB` raises before the node starts more work after a completed asset or zip.
- The memory-pressure stop is boundary-based: once a raw Binance zip starts, the node reads that zip fully and only then decides whether to continue with the next zip or asset.

## Known Gaps

- No hosted revision with the SDK request identity has served yet. It needs the backend to sign
  caller assertions for the release and the gateway to forward them
  ([ADR 0019](../adr/0019-sdk-request-identity.md#verification)).
- The upgrade run's audit on 2026-10-11 found no Team that owns this application's tables in any
  Environment. An Organization admin creates it before the first hosted migration
  ([Workload access and the owning Team](#workload-access-and-the-owning-team)).
- No dispatcher has run on the platform yet: the push that creates them, their Team membership
  and their first scheduled runs are still to be checked
  ([Signal and Portfolio Jobs](#signal-and-portfolio-jobs)).
- The signal and portfolio Jobs and their dispatchers promote with every push, independently of
  the migration. Their launchers start with the schema gate, so a run before the migration ends
  prints that the schema is behind and exits 0 without work; backward-compatible revisions keep a
  run that passed the gate safe ([Deployment and migrations](#deployment-and-migrations)).
- `metatables migrations revision --autogenerate` refuses a provider whose newly reserved tables
  do not exist yet while the history has heads: "Refusing to autogenerate a migration ... cannot
  see any provider physical tables". That covers the dynamic `InterpolatedPrices` provider for a
  new Environment, and any `binance-connectors migrations revision` scope that adds only new
  tables. `prepare-interpolated-prices` fails at that step. `mainsequence-metatable` 0.1.20 refused
  the same way. For the dynamic provider, add `--sqlalchemy-url sqlite:///<file>` to the
  `metatables --local migrations revision` command the migration Job prints, using the local
  runtime file that `metatables --local runtime status` reports. The scoped wrapper has no such
  option; write that revision by hand with `--no-autogenerate`
  ([ADR 0020](../adr/0020-workload-access-and-table-owning-team.md#consequences)).
- The bars Job (`binance-bars-update` in `.mainsequence/workflows/binance-connectors-api.yaml`)
  declares no schedule; schedules and per-run arguments remain deployment configuration.
- Every signal configuration shares the signal dispatcher's schedule and the signal Job's compute,
  and every portfolio configuration shares the portfolio dispatcher's schedule and the portfolio
  Job's compute. A configuration's run history covers its Job's 500 newest runs.
- Dashboard release operations are not active yet because the repository only contains the scaffold app.
- The new Binance DataNodes were implemented but were not run in this task.
