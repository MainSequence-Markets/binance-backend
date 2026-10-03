# ADR 0016: Migrate Hosted MetaTables Only Through The Deployment Migration Job

Status: Accepted; amends [ADR 0015](0015-mainsequence-9-and-metatables-client.md) and the
operational step of [ADR 0006](0006-adopt-sdk-managed-metatable-migration-provider.md)

Date: 2026-10-03

## Context

`mainsequence-metatable` 0.1.14 recommends one workflow for application migrations: author and apply
a revision on the local SQLite runtime, commit it with the code that needs it, and let a migration Job
in the application's own deployment workflow apply it to the hosted runtime from the candidate image,
before anything that reads or writes the tables rolls out. Nobody runs `metatables migrations
upgrade` or `downgrade` against a hosted runtime from a developer or agent session, and nothing
migrates at application startup.

Workflow API 2.3.0 supports that Job: `execution.steps` orders `prepare_image`, `run_job` and
`deploy` steps, and the product kinds (`fastapi`, `job`, ...) replace the generic
`resource_release`. The backend identifies a release by workflow file path, resource key and release
kind, so converting a `resource_release` declaration to its `release_kind` in the same file under the
same key keeps the same release. `ms-markets` 2.1.1 withdrew its rule that consumers apply
`msm_migrations:migration`; only the ms-markets deployment migrates the ms-markets schema. Since
`mainsequence` 9.0.5, `mainsequence code-repository sync` only refreshes local dependency files;
publishing is a plain `git push` and the workflow files decide what deploys.

This repository still migrated hosted runtimes by hand. Docs and error messages told people to run
`metatables migrations upgrade --provider src.migrations:migration head`, and two code paths ran
`metatables migrations revision` and `upgrade` against whatever environment the process selected:
`binance-connectors portfolio prepare-interpolated-prices` and the full account portfolio example.

Three providers share one Alembic history (package `src`, namespace `binance-connectors`, version
table `binance_connectors__alembic_version`); they differ only in the models whose catalog entries
they reserve and finalize:

- `src.migrations:migration`, the project provider;
- `src.migrations.scopes:active_scoped_provider`, which `binance-connectors migrations revision` sets
  in-process to author a revision for a subset of tables, and which is `None` in any other process;
- `src.portfolios.interpolated_prices_migration:migration`, which builds the dynamic
  `InterpolatedPrices` storage at import from `BINANCE_PORTFOLIO_SOURCE_TIME_INDEX_META_TABLE_UID`
  and `BINANCE_PORTFOLIO_SOURCE_CADENCE`. The table name hashes the source bars MetaTable UID, so
  every environment has its own table.

## Decision

1. Require `mainsequence>=9.0.5,<10`, `mainsequence-metatable>=0.1.14,<0.2` and
   `ms-markets[portfolios]>=2.1.1,<3`.
2. `src/jobs/migrate_binance_connectors.py` is the migration Job. It calls
   `metatables.upgrade_application` and prints one line per provider, in this order:
   1. `src.migrations:migration`, which applies every revision of the shared history, including
      those authored through the other two providers, and registers the project tables, among them
      the 1d trade-time bars table;
   2. `src.portfolios.interpolated_prices_migration:migration`, configured after step 1 from the
      catalog (the bars table's MetaTable UID and cadence). It is skipped, without failing the
      rollout, when no committed revision creates the environment's table; the printed line names the
      table and the variables to author that revision locally.

   The scoped provider is authoring-only and is not applied. `msm_migrations:migration` is never
   applied by this repository.
3. `.mainsequence/workflows/binance-connectors-api.yaml` moves to API 2.3.0. The
   `binance-connectors-api` `resource_release` becomes `kind: fastapi` under the same key and file,
   with `source_path: api/app/main.py` in place of `resource_uid`. The `migrate-binance-connectors`
   Job declares `automatic_redeployment.enabled: true` with the API's every-push policy, and the graph
   is `image` (`prepare_image` of the API) → `migrate` (`run_job`, `image_from: image`) →
   `deploy_api` (`needs: [migrate]`). `binance-bars-update.yaml` stays outside the graph.
4. Developer tools target only the local runtime. `prepare-interpolated-prices` selects the
   project's running local API, requires Local mode, and runs `metatables --local migrations`;
   `--check-only` stays a read-only verification. `binance-connectors migrations revision` gains
   `--local`. The example verifies registration instead of authoring and applying migrations. Every
   hint says: local development runs `metatables --local migrations upgrade --provider
   src.migrations:migration`; hosted environments are migrated by the deployment workflow's migration
   Job.
5. Revisions stay backward compatible and keep their IDs. Revisions 0008 and 0016 branch on
   `op.get_bind().dialect.name` where SQLite needs different statements; their PostgreSQL paths are
   unchanged.

## Consequences

- Every API rollout runs the Job first. A failed migration blocks the rollout, and the previous
  release keeps serving against the new schema, so revisions add first and drop or rename in a later
  release. Redeploying an older image does not roll the schema back.
- A new environment gets its `InterpolatedPrices` storage only after a revision for its own table is
  authored locally (with the variables the Job prints), committed and deployed.
- The local runtime must contain the ms-markets tables that the project tables reference: SQLite
  batch operations reflect foreign-key targets, and finalization resolves them in the catalog. This
  repository does not migrate them.
- MetaTables refuses to register tables that have cascading foreign keys wherever it enforces table
  access (`cascading_foreign_key_unsupported`, MetaTables ADR api/0007, present since 0.1.0). This
  schema declares five: `acct_spot` and `acct_usdm` to `ms_markets__account` and `asset_char` to
  `ms_markets__asset` (`ON DELETE CASCADE`), `market_cap_portfolio_configuration` to
  `ms_markets__portfolio` (`ON DELETE SET NULL`), and `derived_universe_mapping` to
  `derived_universe` (`ON DELETE CASCADE`). The local runtime rejects finalization of
  `src.migrations:migration` for that reason, and a hosted runtime that enforces table access will
  fail the migration Job the same way, which blocks the API rollout until a new revision replaces
  those foreign keys or MetaTables changes the rule.

## Verification

- On the MetaTables 0.1.14 local SQLite runtime (isolated storage directory), the Alembic history
  applies from empty to `0016`, `0016` downgrades to `0015` and upgrades again, and
  `metatables --local migrations current` reports `0016 (head)` for `src.migrations:migration` and
  for the dynamic provider. `src.migrations.scopes:active_scoped_provider` does not load outside the
  revision wrapper (`got NoneType`). Finalization returns `400 cascading_foreign_key_unsupported`.
  The ms-markets foreign-key target tables were created directly in that SQLite file for the run,
  because the `ms-markets` 2.1.1 provider does not apply to the local runtime (`422`, secondary
  index name).
- The workflow file passes the backend's `validate_execution` and its 2.3.0 resource field sets,
  run offline.
- The offline test suite covers the Job order and skip output, the deployment plan, the workflow
  graph, and the local-only preparation.
- Not verified here: the hosted Job run, the deployment, and the branch `validate-workflow` endpoint.
