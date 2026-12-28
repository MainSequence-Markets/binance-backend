# ADR 0020: Declare Workload Access And Give The Tables To One Team Per Environment

Status: Accepted; amends decision 1 of [ADR 0016](0016-deployment-migration-job.md) (dependency
floors). It adds declared access to the workflow file of
[ADR 0017](0017-single-deployment-workflow.md) and
[ADR 0018](0018-workflow-declared-configuration-jobs.md); that file's Jobs stay outside
`execution.steps`. Amended by [ADR 0021](0021-application-encrypted-account-credentials.md): the
consequence "Per-account Secrets are granted by hand" no longer applies. Binance account credentials
are application-encrypted columns, and the workflow declares the one keyring Secret they need.
Amended on 2026-10-27 by
[ADR 0018's dispatcher amendment](0018-workflow-declared-configuration-jobs.md#2026-10-27-amendment-dispatcher-jobs-hold-the-schedules):
the consequence "The scheduled runs cannot start configuration runs yet" no longer applies. Two
dispatcher Jobs hold the schedules and declare `runner` on the kind's Job, and the API also declares
`viewer` on them.
Amended on 2026-10-28 by the
[namespace amendment](#2026-10-28-amendment-the-first-migration-creates-the-namespace): the first
migration creates the `binance-connectors` namespace, and the Team is granted `editor` on it after
that migration, not before the push.
Amended on 2026-12-28 by [ADR 0024](0024-publish-portfolio-series-and-keep-the-engine-tables.md):
revision 0023 drops tables in the release that stops writing them, a one-time exception to rule 5.

Date: 2026-10-11 (floors raised to `mainsequence` 9.0.24 and `mainsequence-metatable` 0.1.35 on
2026-10-14)

## 2026-10-28 Amendment: The First Migration Creates The Namespace

Decision 6 has an Organization admin create the `binance-connectors` namespace and grant the Team
Writer on it before the first push. MetaTables ADR 0024 (`mainsequence-metatable` 0.1.46) replaced
that model:

- Nobody creates the namespace by hand. The first migration in an Environment registers the
  provider's tables, which creates the namespace and gives the migration Job's workload User
  `editor` on it. No other principal gets a role.
- Access is a role: `data_viewer`, `data_writer`, `editor` or `owner`. Writer is now `editor`,
  which the bars, signal and portfolio Jobs need because they run updaters.

The 2026-10-27 Production push of `52e61e5` (workflow run `f518b375-de40-4ac2-a46a-6978863c31b3`)
was the first migration there:

- The migration Job created the namespace, registered the tables and succeeded. The consequence
  "A migration that runs before that fails with `namespace_not_writable`" did not happen.
- The API then exited at startup: ms-markets' table attach raised `LookupError: Could not resolve
  registered markets MetaTables for [...]` for all 15 project tables, because its workload User,
  a Team member, held no role on the namespace. The run failed at `deploy_api`.
- The failed revision was not retried after the grant, so the API needs a new workflow run.

After the first migration in an Environment, an Organization admin grants the Team `editor` on
`binance-connectors`, keeping every existing grant, adds the workload Users of the workflow file's
resources to the Team, and pushes again. A person, not the Team, holds `owner` on the namespace,
because the Team's members are workloads (`docs/operations/index.md`, Workload Access And The
Owning Team). The rest of this ADR stands.

## Context

On 2026-10-11 the Environment's MetaTables API runs 0.1.34 and MainSequence Markets runs
`ms-markets` 2.2.10. The repository was locked to `mainsequence` 9.0.6, `mainsequence-metatable`
0.1.20 and `ms-markets` 2.2.5, with 25 unpushed commits.

Since `mainsequence` 9.0.18 a platform-signed caller assertion carries the caller's `team_uids`
(sorted, unique) and `is_organization_admin`, and the verifier rejects one without them. 9.0.6
accepts only its own claim set, so a release on it answers 401 to every hosted request once the
platform sends these facts.

Every deployed resource runs as its own workload User, which starts with no access (tdag-django
ADR-0048). A 2.3.0 `job`, `fastapi` or `harness_agent` resource may declare the access its workload
needs. Each entry is checked and granted with the pusher's authority before the resource is
applied, and an entry that cannot be granted fails that resource with
`declared_access_not_granted`. Another repository's branch is outside the branch's own reach, so
only a push resolved to a person who holds that level on it can grant it.

`mainsequence-metatable` 0.1.34 asks for two things. Every workload that discovers the MetaTables
API declares `view` on the MetaTables branch. An application's tables belong to one platform Team
per Environment, with Writer on every namespace its providers register tables in. Registering a
table needs Writer on its namespace (`403 namespace_not_writable`). Reading or writing a table needs
a grant on the table or its namespace (`table_not_editable`).

This application uses two catalog namespaces:

- `binance-connectors`: the 15 tables of `src.migrations:migration` and its Alembic registry
  `binance_connectors.alembic_version`.
- `mainsequence.markets`, which MainSequence Markets owns. The dynamic provider registers the
  environment's `InterpolatedPrices` table there (`ms_markets__interpolated_prices__t_<hash>`).
  The API and the Jobs also write ms-markets rows there: Assets, spot and futures details,
  Indexes, Asset categories, Accounts and holdings, Portfolios, signal weights and prices.

The API starts per-configuration runs (`--configuration-uid <uid>`) of the signal and portfolio
Jobs and reads their runs (ADR 0018). Starting a run needs edit on the Job (tdag-django #781).

The backend rules this decision depends on, read in tdag-django at `f16c42249` (`development`):

- A JobRun acts as its Job's workload User, which holds no grant on its own Job (#841). A 2.3.0
  resource cannot declare access to itself (`self_reference`).
- For a Job's `prepare_image` step, workflow preparation enqueues the Job's image run
  (`JobImageDeploymentRun`) when the connected group is admitted. That run swaps the Job's image
  and re-enables its schedule as soon as the image is verified. The step's `needs` only order when
  the step completes. When `migrate` fails, the step ends `blocked`, but the image run is not
  cancelled.
- Every target of a connected group must admit the push. A Job named in the graph therefore ties
  its promotion to the API's group, and the API's to it.

The upgrade plan first asked for a `prepare_image` step with `needs: [migrate]` for each scheduled
Job that reads migrated tables. Because of the last two rules, it was revised the same day: those
Jobs stay outside the graph, as Alpaca's do.

## Decision

1. Require `mainsequence>=9.0.24,<10`, `mainsequence-metatable>=0.1.35,<0.2` and exactly
   `ms-markets[portfolios]==2.2.10`, the release the Environment's MainSequence Markets runs.
   `requires-python` stays `>=3.13,<3.14`. Test assertions carry the caller's `team_uids` and
   `is_organization_admin`, as the platform signs them. Since 9.0.24 the SDK neither scaffolds
   nor updates `AGENTS.md`: the managed block is deleted, and its guidance comes from the
   vendored skills under `.agents/skills/mainsequence/`.
2. Every workload in `.mainsequence/workflows/binance-connectors-api.yaml` declares
   `access.branches: [{repository: MetaTables, level: view}]`: the API, the migration Job, the
   bars Job and the signal and portfolio Jobs. The file declares no table access.
3. The API declares `access.resources` at `edit` on `binance-market-cap-signal` and
   `binance-market-cap-portfolio`, the Jobs `src/operations/portfolio_jobs.py` dispatches, and on
   no other resource.
4. `execution.steps` stays `image`, `migrate` and `deploy_api`. The bars, signal and portfolio
   Jobs stay outside it.
   - The signal and portfolio Jobs promote with every push, independently of the migration.
   - `binance-bars-update` keeps `automatic_redeployment.enabled: false`.
   - The file name, every key and every spec do not change.
5. Revisions stay backward compatible, as ADR 0016 requires: add first, and drop or rename in a
   later release. Code on a new image may meet the previous schema, and the release still serving
   meets the new one.
6. The tables belong to one Team per Environment, for example `binance-connectors-production` for
   the `main` branch's Production Environment. The Team has Writer on `binance-connectors` and on
   `mainsequence.markets`. Its members are the workload Users of the five resources above. An
   Organization admin creates the Team, the namespace and the grants in the platform and in
   MetaTables Security, keeping every existing grant, including the ms-markets Team's. Nothing in
   this repository grants a table to a workload User.

## Consequences

- **The first push creates four Jobs with new workload Users:** `migrate-binance-connectors`,
  `binance-bars-update` in this file, `binance-market-cap-signal` and
  `binance-market-cap-portfolio`. The API keeps its release, under the same file and key with the
  same `api/app/main.py` source, and so keeps its workload User. A Job's workload User must join
  the Team before the Job touches a table. A migration that runs before that fails with
  `namespace_not_writable` or `table_not_editable` and blocks the rollout. Add the
  `caller_user_uid` from the error to the Team, then run the Job again.
- **The API's grants on the two Jobs need no step.** The Jobs are referenced by no step, so the
  push applies their declarations when it handles the push. The API's connected group is prepared
  later, so the Jobs it names already exist.
- **The push needs a person.** The MetaTables entries need a push resolved to a person who
  manages the workloads and can view the MetaTables branch, for example an Organization admin. A
  bot's push without that authority fails those resources.
- **Per-account Secrets are granted by hand.** Each Binance account names its API key and secret
  Secrets, which are data, not declarations. Account registration and holdings refresh in the API
  read them as the API's workload User. A person who manages the API grants that User `view` on
  each Secret; otherwise the call fails as not found.
- **The scheduled runs cannot start configuration runs yet.** A `--scheduled` run looks up its own
  Job by name and starts runs of it, but its workload User holds no grant on that Job, and the file
  cannot declare one. The lookup finds nothing, so the run fails with "does not exist on this
  branch yet". Manual runs through the API are unaffected. Until someone decides on a design,
  someone who manages the Job could grant its own workload User `edit` on it after the push.
  Whether the platform accepts that grant has not been checked.
- **The signal and portfolio Jobs can run new code against the old schema.** A push promotes their
  image independently of `migrate`. A run before the migration ends, or after it fails, therefore
  uses the new image against the previous schema; ADR 0018 already accepted this window.
  - Decision 5 is what keeps such a run working.
  - Amended 2026-11-09 (binance-connectors issue #8): every launcher except the schema migration
    Job now starts with the schema gate of `src/migrations/schema_gate.py`, the pattern of
    Alpaca's ADR 0012. It reads the applied revisions of `binance_connectors.alembic_version` with
    a governed select and the Markets API's `/health` release, and ends the run cleanly, with a
    printed reason, while either is behind the image. A database ahead of the image never blocks
    a run. The gate covers the signal and portfolio Jobs, their dispatchers, the bars Job and the
    credential migration Job. The signal dispatcher declares no MainSequenceMarkets access and
    reads no Markets table, so it checks the MetaTables history only (`markets=False`).
  - Only portfolio preflight blocks a run otherwise, and only when the Environment's
    `InterpolatedPrices` storage is not registered.
- **The bars Job starts on this push's image.** No `Binance Bars Update` Job exists on the
  platform branch yet, so the push creates it from this commit. Later pushes do not promote it.
- **A new environment still needs a committed revision for its `InterpolatedPrices` table.**
  Until one exists, the migration Job reports the dynamic provider as skipped and succeeds.
  Portfolio preflight then fails on the missing storage.
- **Authoring that revision needs `--sqlalchemy-url`.** `metatables migrations revision
  --autogenerate` refuses any provider whose newly reserved tables do not exist yet while the
  history has heads. Here that means the dynamic provider, and any `binance-connectors migrations
  revision` scope that adds only new tables. `prepare-interpolated-prices` fails at that step. The
  pre-upgrade lock fails the same way, so this predates this ADR. For the dynamic provider, add
  `--sqlalchemy-url sqlite:///<local runtime SQLite file>` to the `metatables` command. The scoped
  wrapper passes no URL, so a new-table-only scope is written with `--no-autogenerate`.

## Verification

- `uv run pytest` passes 430 tests, and `ruff check` is clean. The tests cover:
  - the three steps, and that every graph target promotes every push;
  - that the bars, signal and portfolio Jobs stay outside the graph;
  - that every workload declares MetaTables `view`;
  - that the API names exactly the Jobs `src/operations/portfolio_jobs.py` dispatches;
  - that hosted callers carry the caller's facts, and that an assertion without them, or with
    unsorted team UIDs, is refused.
- The dev server's `validate-workflow` endpoint for the binance `main` branch reports the file
  valid, with no errors or warnings. Apart from the `access` blocks and comments, the file is
  structurally identical to `98d3a44`.
- The provider identity did not change in the upgrade. Package `src`, namespace
  `binance-connectors`, provider key `src:binance-connectors`, version table
  `binance_connectors__alembic_version`, every model's identifier, table, schema and columns,
  the dynamic table's name for a given source, and revisions 0001 to 0017 are the same under both
  locks.
- **Local migration proof, 2026-10-11.** It ran on an isolated MetaTables 0.1.34 local API with its
  own storage directory and port, and a fresh SQLite runtime at system revision
  `0012_table_creator`.
  1. The `ms-markets` 2.2.10 tables were installed as a local-only prerequisite (62 active, revision
     0020).
  2. The migration Job, `src/jobs/migrate_binance_connectors.py`, printed
     `src.migrations:migration: 0017 (migrated)`. It skipped the dynamic provider with
     `no committed revision creates ms_markets__interpolated_prices__t_2149de15252f3972`, printed
     the variables to author it, and exited 0.
  3. The 16 `binance-connectors` tables were active at 0017.
     `metatables --local migrations current --provider src.migrations:migration` reported
     `0017 (head)`, and a second `upgrade` changed nothing.
  4. A revision for that table was authored with the printed variables and `--sqlalchemy-url`.
  5. Applying it with the project provider alone created the physical table but did not register
     it.
  6. The Job then reported both providers `0018 (already current)` and registered
     `InterpolatedPricesTS.2149de15252f3972` as active in `mainsequence.markets`.
  7. `binance-connectors portfolio prepare-interpolated-prices --frequency-id 1d` then prepared the
     storage.
  8. The revision was downgraded and deleted, and the Job again reported `0017 (already current)`
     and the skip.
- The pre-upgrade lock (`mainsequence` 9.0.6, `mainsequence-metatable` 0.1.20, `ms-markets`
  2.2.5) ran the same autogenerate step on its own isolated 0.1.20 local API. It was refused the same
  way.
- **Not verified:**
  - the push and its workflow run;
  - the grants the push writes;
  - the Team, which does not exist yet;
  - the hosted migration;
  - a scheduled run;
  - the hosted MetaTables catalog of the Environment.
