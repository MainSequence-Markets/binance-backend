# ADR 0017: Declare Every Deployed Resource In One Workflow File

Status: Accepted; amends decision 3 of [ADR 0016](0016-deployment-migration-job.md).
[ADR 0018](0018-workflow-declared-configuration-jobs.md) declares the Signal and Portfolio Jobs in
the same file, also outside `execution.steps`; they are no longer created at runtime.
[ADR 0020](0020-workload-access-and-migration-gated-job-images.md) adds their `prepare_image` steps
after `migrate` and declares every workload's access; the bars Job stays outside the graph.

Date: 2026-10-03

## Context

The repository had two workflow files:

- `.mainsequence/workflows/binance-connectors-api.yaml` (API 2.3.0): the `binance-connectors-api`
  FastAPI release, the `migrate-binance-connectors` Job, and the execution graph that deploys the
  API only after that Job succeeds ([ADR 0016](0016-deployment-migration-job.md));
- `.mainsequence/workflows/binance-bars-update.yaml` (API 2.2.0): the `binance-bars-update` Job,
  `Binance Bars Update`. It is a manual Job that takes per-run CLI arguments and has no schedule.

Since 2026-10-03 the repository owner's rule is one workflow per project: a project's APIs, agents,
scheduled Jobs and migration Job live in one file, so the migration Job gates every API and agent.

The backend rules, read in tdag-django at `122a395fe` (`development`):

- A workflow resource is identified by its CodeRepositoryBranch, workflow file path and resource
  key, assigned once and never changed (tdag-django ADR-030; `WorkflowJobBindingService` for Jobs).
  A declaration moved to another file is a new resource. Workflow API 2.3.0 accepts no Job `uid`,
  so the moved declaration finds no Job bound to its new file and creates one. The old Job stays
  bound to the old file.
- What a push does with the old Job depends on the backend. tdag-django ADR-077, accepted and
  implemented on its `development` branch on 2026-10-03, deletes a workflow-owned target whose
  declaration is gone. It does so after it applies the push's declarations, so the new Job exists
  before the old one goes. A backend without ADR-077 keeps the old Job, with the image it was created
  with, until someone deletes it.
- A key declared by two files makes both files invalid (`cross_file_conflict`). The declaration has
  to leave the old file in the same commit.
- A Job referenced by `execution.steps` gets its image prepared when the workflow run is admitted,
  and a connected group runs only if every target in it passes its promotion policy (tdag-django
  ADR-074). A step therefore cannot make a Job's schedule wait for the migration, and the bars Job's
  `automatic_redeployment.enabled: false` would make its group ineligible on every push after the
  one that creates it. A Job that no step references keeps its own automatic redeployment.
- Workflow API 2.3.0 Job specs accept the 2.2.0 Job fields except `uid`, `cluster_uid` and
  `namespace`. The bars declaration used none of the three.

The repository declares no agent: there is no `.agents/agent_card.json`, and `agents/example_agent`
is scaffold code. Signal and Portfolio Jobs are created at runtime, one per configuration, by
`src/operations/portfolio_jobs.py`; they are not workflow declarations.

## Decision

1. `.mainsequence/workflows/binance-connectors-api.yaml` is the project's only workflow file. Its
   name and its two existing resources stay as they are, so the API release and the migration Job
   keep their identities.
2. The `binance-bars-update` declaration moves into it with the same key and kind and every setting
   unchanged: name, description, `execution_path`, `cpu_request`, `memory_request`,
   `max_runtime_seconds`, `spot`, and `automatic_redeployment` (`enabled: false`,
   `tag_regex: null`). It still declares no schedule, scheduled arguments or environment variables.
   `binance-bars-update.yaml` is deleted in the same commit.
3. `execution.steps` is unchanged (`image`, then `migrate`, then `deploy_api`). No step references
   the bars Job.
4. An API or agent added later is declared in this file, with its own `prepare_image` step and a
   `deploy` step whose `needs` include `migrate` and that image step.

## Consequences

- The push that carries this change creates a new `Binance Bars Update` Job, bound to
  (`binance-connectors-api.yaml`, `binance-bars-update`), with a new UID and the image of the pushed
  commit. As before, later pushes do not promote its image.
- The old Job, bound to (`binance-bars-update.yaml`, `binance-bars-update`), has to go. A backend
  with ADR-077 deletes it during that push; otherwise someone deletes it by hand.
  [Operations](../operations/index.md#cleanup-after-the-single-workflow-push) lists the steps.
  Deleting it deletes its JobRuns, and a schedule or scheduled arguments added to it on the platform
  do not carry over.
- Until then, each deployed branch has two Jobs named `Binance Bars Update`.

## Verification

- The workflow directory was validated offline with the backend's own code, compiled from the
  tdag-django `122a395fe` sources: `CodeRepositoryWorkflowService.validate` (structure, 2.3.0 kinds
  and field sets, Job compute and runtime rules; no branch or user, so no database checks),
  `validate_execution`, and the cross-file conflict check. The file is valid. The graph has one
  connected group, and the bars Job is outside it.
- The moved declaration is identical to the old one, both as YAML and in the validator's normalized
  output. The API and migration Job declarations, the workflow name and the steps are unchanged.
- `tests/test_migration_job.py` checks that this is the only workflow file, that every API and agent
  deployment needs `migrate`, and that the bars Job keeps its settings outside the steps.
- Not verified: the branch `validate-workflow` endpoint (the local backend at `127.0.0.1:8000` did
  not answer), whether the old Job exists on the platform, and what the push does to it.
