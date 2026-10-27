# ADR 0018: Run Signal And Portfolio Configurations On Workflow-Declared Jobs

Status: Accepted; amends the Job ownership, signal execution lifecycle and Job settings of
[ADR 0013](0013-universe-backed-market-cap-portfolios.md), and adds two Jobs to the workflow file of
[ADR 0017](0017-single-deployment-workflow.md).
[ADR 0020](0020-workload-access-and-table-owning-team.md) gives the API declared edit on both
Jobs and keeps them outside `execution.steps`. It also records why a scheduled run cannot yet start
runs of its own Job.

Date: 2026-10-04

Amended: 2026-10-27 by the
[dispatcher Jobs amendment](#2026-10-27-amendment-dispatcher-jobs-hold-the-schedules): two
dispatcher Jobs hold the daily schedules and start the scheduled runs, and each kind's Job runs only
when started. Where decisions 1, 2 and 5 and the consequences below disagree with it, the amendment
applies.

## 2026-10-27 Amendment: Dispatcher Jobs Hold The Schedules

### Context

Decision 2 put the scheduled run on the kind's own Job, where it starts runs of that same Job. Under
workflow API 3.0.0, which the file declares since issue #3, starting a run needs `runner` on the
Job. A JobRun acts as its Job's workload User, which holds no grant on that Job (tdag-django #841),
and a workflow resource cannot declare access to itself: `validate-workflow` answers
`self_reference`. So the scheduled run's `Job.filter(name=...)` finds nothing and fails with "does
not exist on this branch yet", and `run_job` would need `runner` as well. This follows from the
documented rules; no scheduled run has been observed failing, because none has run on the platform.
[ADR 0020](0020-workload-access-and-table-owning-team.md#consequences) left it open, with a grant by
hand that was never checked. alpaca-connectors met the same problem and adopted dispatcher Jobs
(its ADR 0013, decision 8); this amendment applies that design (issue #4).

### Decision

1. `.mainsequence/workflows/binance-connectors-api.yaml` declares one dispatcher Job per kind,
   outside `execution.steps`, after the kind's Job:

   | Key | Name | Execution path | Daily crontab (UTC) | Declared access |
   |---|---|---|---|---|
   | `binance-market-cap-signal-dispatcher` | `Binance Market Cap Signal Dispatcher` | `src/jobs/dispatch_binance_market_cap_signal.py` | `30 0 * * *` | `runner` on `binance-market-cap-signal`; `reader` on the MetaTables branch |
   | `binance-market-cap-portfolio-dispatcher` | `Binance Market Cap Portfolio Dispatcher` | `src/jobs/dispatch_binance_market_cap_portfolio.py` | `0 2 * * *` | `runner` on `binance-market-cap-portfolio`; `reader` on the MetaTables and MainSequenceMarkets branches |

   - A dispatcher carries its kind's former crontab and `scheduled_command_args: ["--scheduled"]`,
     with the same compute and promotion policy as the kind's Job (decision 1).
   - Its entry point takes only `--scheduled` and calls `dispatch_scheduled_configurations`,
     unchanged from decision 2. With `runner` on the kind's Job it finds that Job by name, reads
     its newest runs and starts one `--configuration-uid` run per scheduled configuration.
   - The signal dispatcher reads only the signal configuration table, through MetaTables, so it
     declares no MainSequenceMarkets access. The portfolio dispatcher's preflight reads the quote
     Asset and the rebalance Calendar through the Markets API, so it declares `reader` on the
     MainSequenceMarkets branch.
   - Both read this application's tables, so their workload Users join the Environment's Team
     (ADR 0020).
2. The kind's Job keeps manual runs only. Its entry point takes only `--configuration-uid`, and its
   declaration states `task_schedule: null` and `scheduled_command_args: []`: a push changes only
   the fields a declaration states, and would otherwise keep a schedule an earlier push attached.
   Its key, name and execution path do not change, so a push keeps its identity.
3. The API keeps `runner` on the two kinds' Jobs and declares `viewer` on the two dispatchers.
   Responses (decision 5) report the kind's Job as `job_uid` and `job`, with the dispatcher's
   schedule. A signal is `ready` when it is scheduled and the dispatcher has a schedule, and the
   schedule is null while no dispatcher exists.

### Consequences

- **The scheduled run is a run of the dispatcher.** It acts as the dispatcher's workload User and
  uses that User's `runner` on the kind's Job, which replaces the consequence "The scheduled run
  starts runs of its own Job from inside that Job". `/v1/operations/job-runs/{uid}` does not return
  a dispatcher's run, because it is not a run of a configuration Job.
- **The push creates two Jobs with new workload Users.** They need Team membership before their
  first scheduled run; otherwise the run fails on its first table read.
- **Configuration responses keep their shape**, so the monitor still shows one shared schedule per
  kind.
- **Four declared Jobs share the `Binance Market Cap` prefix.** The cleanup of per-configuration
  Jobs in [Operations](../operations/index.md#cleanup-of-per-configuration-jobs) lists all four.

### Verification

- `pytest` (network sockets blocked) passes 512 tests and `ruff check` passes. The tests cover the
  dispatcher declarations and their access, the kind's Jobs' explicit null schedule, both parsers
  and launchers, the dispatcher lookup, the reported schedule and lifecycle, and the API's
  `viewer` entries. One test runs the signal dispatcher's entry point with the platform and
  MetaTables replaced, and fails if anything asks for a Markets API client.
- On 2026-10-27 the backend's `validate-workflow` action (branch
  `69215faa-004e-416c-9302-ac0f918215c5`) answered `valid: true` for API 3.0.0 with no errors or
  warnings.
- **Not verified:** the push that creates the dispatchers and clears the kind's Jobs' schedules; a
  hosted scheduled run, including `run_job` from inside a dispatcher's runtime; and the API reading
  a dispatcher's schedule with `viewer`.

## Context

[ADR 0013](0013-universe-backed-market-cap-portfolios.md) gave each Signal Configuration and each
Portfolio Configuration a dedicated Main Sequence Job. `src/operations/portfolio_jobs.py` created it
with `Job.create`, wrote its schedule and compute with a Job `PATCH`, and stored its UID in the
configuration's `job_uid`. A run found its configuration through
`JOB_RUN_UID -> Job.uid -> configuration.job_uid`.

Since `mainsequence` 9.0.2, `Job.COLLECTION_CREATE_SUPPORTED` is `False` and `Job.create` raises
`NotImplementedError("Job creation is owned by repository workflow declarations.")`. The backend
agrees. tdag-django ADR-070 makes repository workflow declarations the only way to create a Job, and
`POST /api/v1/jobs/` answers 405 to every caller. There is no runtime path, no Job template and no
child Job. The Job `PATCH` also rejects `automatic_deployment`, which belongs to the workflow file
(tdag-django ADR-076).

So the code broke as soon as the repository moved to 9.0.2. `POST /v1/signal-jobs` and
`POST /v1/portfolio-configurations` stored the configuration and then answered 503. The row stayed
without a Job and its state stayed `provisioning`. A signal for the same Derived Universe could not
be created again. A `PATCH` carrying `job`, and the signal `resume` and `reconcile` actions, failed
the same way. No test exercised that path.

The backend rules that shape the replacement, read in tdag-django at `01f475a86`:

- A Job has one schedule (one `PeriodicTask`) and one `scheduled_command_args` list. The scheduler
  copies that list into every JobRun it creates.
- `POST /api/v1/jobs/{uid}/run-job/` takes `command_args`. The container receives them as
  `sys.argv[1:]`, and the JobRun keeps them in `command_args`.
  - The JobRun list cannot filter on arguments. It lists the newest runs first.
  - A run needs a ready image, so run-job answers 409 while the image built for a push is still
    being prepared.
  - Runs of one Job may overlap.
- A declaration owns its Job (tdag-django ADR-077): removing it deletes the Job at the next push.
  - Every push re-applies the fields the declaration states, `task_schedule` and
    `scheduled_command_args` included.
  - A Job created at runtime has no binding, so no push ever deletes it.
- The SDK finds a Job by name, scoped to the current branch. It has no lookup by workflow key.

A portfolio's economic timing is already configuration data. The rebalance configuration picks the
calendar event, and a signal observation is eligible within `maximum_forward_fill_seconds`. A Job
schedule only decides how often the work runs.

## Decision

1. `.mainsequence/workflows/binance-connectors-api.yaml` declares one Job per configuration kind,
   outside `execution.steps` like the bars Job:

   | Key | Name | Execution path | Daily crontab (UTC) |
   |---|---|---|---|
   | `binance-market-cap-signal` | `Binance Market Cap Signal` | `src/jobs/run_binance_market_cap_signal.py` | `30 0 * * *` |
   | `binance-market-cap-portfolio` | `Binance Market Cap Portfolio` | `src/jobs/run_binance_market_cap_portfolio.py` | `0 2 * * *` |

   Both Jobs declare:

   - `scheduled_command_args: ["--scheduled"]`;
   - 0.25 CPU, 0.5 GiB and 3600 seconds, the former per-configuration defaults, with `spot: false`;
   - `automatic_redeployment.enabled: true` (`tag_regex: null`), so every push promotes the code
     the API calls.
2. Each entry point takes exactly one mode, and neither reads `JOB_RUN_UID` to find its
   configuration:
   - `--configuration-uid <uid>` executes that configuration.
   - `--scheduled` is the scheduled run. It starts one `--configuration-uid` run for each
     configuration whose `scheduled` flag is set. It skips a configuration that has a pending or
     running run, and a portfolio whose preflight is blocked.
   - A failed start doesn't stop the scheduled run, but it makes that run fail.
3. The API and the CLI start a run with `Job.run_job(command_args=["--configuration-uid", uid])`
   on the kind's Job. They find that Job by name and check its execution path and that its image is
   ready.
   - They refuse while the configuration's newest run is pending or running. A portfolio run also
     needs an allowed preflight.
   - Run history, the latest run status and `/v1/operations/job-runs/{uid}` map a run to its
     configuration by parsing `JobRun.command_args` across the Job's 500 newest runs.
4. Configuration rows gain `scheduled`, a boolean that defaults to true (revision 0017). Signal
   `pause` and `resume` set it, and `PATCH` sets it for both kinds.
   - Create and update requests no longer accept `job`. A request that sends it gets 422 naming
     the workflow file.
   - `reconcile` only ensures the signal's metadata row.
5. In configuration, run-accepted and JobRun responses, `job_uid` is the UID of the kind's declared
   Job, and `job` shows that Job's schedule, compute and image.
   - Both are null until a push creates the Job on the branch, and a signal is `provisioning`
     until then.
   - Once the Job exists, a signal is `ready` when it is scheduled and the Job has a schedule, and
     `paused` otherwise.
6. The `job_uid` columns and their unique indexes stay in the schema, so the release still serving
   during the rollout keeps working. Nothing reads or writes them any more. A later revision may
   drop them.
7. Deleting a configuration deletes only its row. Its JobRuns belong to the shared Job and remain.

## Consequences

- **Creating a configuration no longer touches the platform.** It succeeds before the Jobs exist,
  and runs can start once a push has created them.
- **Every configuration of a kind shares one schedule and one compute size.**
  - A configuration only chooses whether the scheduled run includes it.
  - Changing the time or the compute means editing the workflow file and pushing.
  - A schedule edited on the platform reverts at the next push.
- **History depth is shared.** A configuration's run history and latest status come from the
  Job's 500 newest runs.
- **Each configuration run is its own JobRun**, with its own status, logs and arguments. The
  scheduled run belongs to no configuration, so `/v1/operations/job-runs/{uid}` returns it with
  `configuration_uid: null`.
- **The scheduled run starts runs of its own Job from inside that Job.** It uses the Job runtime's
  credentials, which act as their user within the Environment.
- **A run can start before the schema is migrated.** The Jobs are outside the graph, so a push may
  promote their image before the migration Job finishes. A run in that window can fail against the
  old schema, and the next run does the work.
- **Old per-configuration Jobs are not removed by any push.** Configurations created with SDK 8.1.9,
  between 2026-09-11 and 2026-10-01, may still have a dedicated Job. Nothing points to it any more,
  but it keeps its schedule until someone deletes it.
  [Operations](../operations/index.md#signal-and-portfolio-jobs) lists the cleanup.
- **The monitor (`binanceconnectorsmonitor`) has to change.** It must stop sending `job` and show
  the shared schedule read-only.
- **Backend docs are out of date.** tdag-django ADR-055 still describes one platform Job per
  connector configuration as that configuration's schedule owner. Its text predates ADR-070.

## Verification

- `uv run --offline pytest` passes (380 tests). `tests/test_configuration_jobs.py` covers:
  - the Job lookup;
  - the run arguments and the launch guards;
  - mapping runs to configurations, and which JobRuns the API treats as its own;
  - the scheduled dispatch;
  - the entry points;
  - pause and resume;
  - response shaping;
  - the schema;
  - a guard that no code calls `Job.create` or patches a schedule.
- **Workflow validator.** The backend's own validator, compiled offline from the tdag-django
  `01f475a86` sources, accepts the file.
  - Both new Jobs are outside `execution.steps`, and the normalized specs keep the crontabs, UTC
    and `["--scheduled"]`.
  - The API, migration Job and bars Job declarations are unchanged.
- **Revision 0017 on SQLite.** The project's Alembic environment, including the MetaTables SQLite
  foreign-key check, ran revision 0017 on a fresh SQLite file. Rows were first inserted at 0016 the
  way the serving release inserts them.
  - Those rows were backfilled to `true`.
  - An old-style insert after 0017 got the default.
  - A downgrade to 0016 kept the rows, and the upgrade then ran again.
- **Revision 0017 on PostgreSQL.** It renders as
  `ALTER TABLE ... ADD COLUMN scheduled BOOLEAN DEFAULT true NOT NULL`.
- **Revision 0017 through a local MetaTables API.** On 2026-10-05, `mainsequence-metatable` 0.1.20
  ran an isolated local API on a fresh SQLite runtime. The ms-markets tables were installed as a
  local-only prerequisite, and the project was upgraded to 0016.
  - The deployment migration Job (`src/jobs/migrate_binance_connectors.py`) then reported
    `0017 (migrated)`.
  - Both configuration tables stayed `active` in the catalog, with `scheduled BOOLEAN NOT NULL
    DEFAULT 1`.
  - A downgrade to 0016 removed the column and kept the tables `active`. Upgrading to head
    restored it.
- **Dev server.** The branch `validate-workflow` endpoint on the dev server answered `valid` with no
  errors or warnings for the binance `main` branch. Its normalized specs match the offline run.
  - That branch has no per-configuration Jobs, only `Binance Bars Update` and the API's backing
    Job. The cleanup in Operations has nothing to delete there.
- **Not verified:**
  - creating the two Jobs by a push;
  - a hosted manual run, the scheduled run, and run-job called from inside a Job runtime.
