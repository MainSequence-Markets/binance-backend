# ADR 0020: Declare Workload Access And Gate The Configuration Job Images On The Migration

Status: Accepted; amends decision 1 of [ADR 0016](0016-deployment-migration-job.md) (dependency
floors), decision 3 of [ADR 0017](0017-single-deployment-workflow.md) and decision 1 of
[ADR 0018](0018-workflow-declared-configuration-jobs.md) (the signal and portfolio Jobs are no
longer outside `execution.steps`).

Date: 2026-10-11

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

The upgrade plan gates every scheduled Job that reads migrated tables with a `prepare_image` step
that needs `migrate`. Jobs whose promotion is disabled stay manual and out of the graph: every
target of a connected group must admit the push, so a target that refuses would hold back the API
on every later push.

The backend rules this decision depends on, read in tdag-django at `f16c42249` (`development`):

- A JobRun acts as its Job's workload User, which holds no grant on its own Job (#841). A 2.3.0
  resource cannot declare access to itself (`self_reference`).
- For a Job's `prepare_image` step, workflow preparation enqueues the Job's image run
  (`JobImageDeploymentRun`) when the connected group is admitted. That run swaps the Job's image
  and re-enables its schedule as soon as the image is verified. The step's `needs` order when the
  step completes; nothing in that path waits for them. When `migrate` fails, the step ends
  `blocked`, but the image run is not cancelled.

## Decision

1. Require `mainsequence>=9.0.22,<10`, `mainsequence-metatable>=0.1.34,<0.2` and exactly
   `ms-markets[portfolios]==2.2.10`, the release the Environment's MainSequence Markets runs.
   `requires-python` stays `>=3.13,<3.14`. Test assertions carry the caller's `team_uids` and
   `is_organization_admin`, as the platform signs them.
2. Every workload in `.mainsequence/workflows/binance-connectors-api.yaml` declares
   `access.branches: [{repository: MetaTables, level: view}]`: the API, the migration Job, the
   bars Job and the signal and portfolio Jobs. The file declares no table access.
3. The API declares `access.resources` at `edit` on `binance-market-cap-signal` and
   `binance-market-cap-portfolio`, the Jobs `src/operations/portfolio_jobs.py` dispatches, and on
   no other resource.
4. The graph gains `signal_image` and `portfolio_image`, the `prepare_image` steps of those two
   Jobs, each with `needs: [migrate]`. The file name, every key and spec, and the `image`,
   `migrate` and `deploy_api` steps do not change. `binance-bars-update` keeps
   `automatic_redeployment.enabled: false` and stays out of the graph.
5. The tables belong to one Team per Environment, for example `binance-connectors-production` for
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
  branch yet". Manual runs through the API are unaffected. Until the design changes, someone who
  manages the Job grants its own workload User `edit` on it after the push. Whether the platform
  accepts that grant has not been checked.
- **The image steps do not yet hold back the Jobs' new image.** By the rules above, a push can
  activate the signal and portfolio Jobs' new image before the migration ends, and also after it
  fails. ADR 0018's window, a run against the old schema, remains until the backend gates the
  activation. The steps still put both Jobs in the API's connected group. Their image readiness is
  reported in the workflow run after `migrate`.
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

- `uv run pytest` passes 430 tests, and `ruff check` is clean. The tests cover the steps, that every
  graph target promotes every push, that every workload declares MetaTables `view`, and that the
  API names exactly the Jobs `src/operations/portfolio_jobs.py` dispatches. Hosted callers must
  carry the caller's facts, and an assertion without them, or with unsorted team UIDs, is refused.
- The dev server's `validate-workflow` endpoint for the binance `main` branch reports the file
  valid, with no errors or warnings.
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
  - when the hosted Jobs' images activate;
  - a scheduled run;
  - the hosted MetaTables catalog of the Environment.
