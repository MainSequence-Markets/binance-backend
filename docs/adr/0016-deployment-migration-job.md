# ADR 0016: Migrate Hosted MetaTables Only Through The Deployment Migration Job

Status: Accepted; amends [ADR 0015](0015-mainsequence-9-and-metatables-client.md) and the
operational step of [ADR 0006](0006-adopt-sdk-managed-metatable-migration-provider.md). Decision 3
is amended by [ADR 0017](0017-single-deployment-workflow.md): the bars Job moved from
`binance-bars-update.yaml` into `binance-connectors-api.yaml`, still outside the graph. Decision 1
is amended by [ADR 0020](0020-workload-access-and-table-owning-team.md): `mainsequence`
9.0.24, `mainsequence-metatable` 0.1.35 and exactly `ms-markets` 2.2.10. Decisions 2 and 4 are
amended by [ADR 0024](0024-publish-portfolio-series-and-keep-the-engine-tables.md): one provider
applies every table, the dynamic `InterpolatedPrices` provider and `prepare-interpolated-prices` are
gone.

Date: 2026-10-03 (floors raised to `mainsequence` 9.0.6, `mainsequence-metatable` 0.1.20 and
`ms-markets` 2.2.5 on 2026-10-04)

## Context

Since 0.1.14, `mainsequence-metatable` recommends one workflow for application migrations: author
and apply a revision on the local SQLite runtime, commit it with the code that needs it, and let a
migration Job in the application's own deployment workflow apply it to the hosted runtime from the
candidate image, before anything that reads or writes the tables rolls out. Nobody runs `metatables
migrations upgrade` or `downgrade` against a hosted runtime from a developer or agent session, and
nothing migrates at application startup.

`mainsequence-metatable` 0.1.17 registers tables whose foreign keys use `CASCADE`, `SET NULL` or
`SET DEFAULT`; earlier releases fail finalization with `cascading_foreign_key_unsupported`. It
records each table's cascade targets (system migration `0010_cascade_targets`) and adds the
`MetaTable.get_impact(action=...)` pre-flight. 0.1.18 makes write on a table depend only on that
table's own grants: a foreign key's action belongs to the referencing table, so whoever deletes a
referenced row needs no access to the referencing tables, and the pre-flight reports cascade effects
as information, never as blockers (MetaTables ADR api/0007, amended 2026-10-03, and ADR api/0016).

`mainsequence-metatable` 0.1.19 runs one local API per laptop (MetaTables ADR client/0011, amended
2026-10-03). The launcher publishes its address and token in `server.json` in the local storage
directory; `configure_local_client()`, which no longer takes a project, and the global `--local`
option read that file from any checkout. A second `serve --local` reports the running API and exits,
and commits or branch changes need no restart. 0.1.19 also removes the Local/Hosted switch and its
fields in `/runtime-context/`, and the client's runtime descriptor rejects fields it does not know.
0.1.20 requires `mainsequence>=9.0.6` and retries runtime-access requests that time out.
`mainsequence` 9.0.6 never replays a POST, PUT, PATCH or DELETE, bounds read-only retries by one
timeout, and ships PyJWT and cryptography in the base package instead of the `server` extra.
`ms-markets` 2.2.3 to 2.2.5 add the MetaTables delete impact to its own bulk-delete preflights and
omit unset optional fields of its bulk-action and tabular-frame contract models. This repository's
API mounts none of those ms-markets routes, its own preflight routes set every field, and it builds
no tabular frames.

Workflow API 2.3.0 supports that Job: `execution.steps` orders `prepare_image`, `run_job` and
`deploy` steps, and the product kinds (`fastapi`, `job`, ...) replace the generic
`resource_release`. The backend identifies a release by workflow file path, resource key and release
kind, so converting a `resource_release` declaration to its `release_kind` in the same file under the
same key keeps the same release. `ms-markets` 2.1.1 withdrew its rule that consumers apply
`msm_migrations:migration`; only the ms-markets deployment migrates the ms-markets schema.
`ms-markets` 2.2.2 requires `mainsequence-metatable>=0.1.17`, and its `PortfolioEventLedgerTS`
declares an explicit storage layout, so its schema applies to a new runtime. Since `mainsequence`
9.0.5, `mainsequence code-repository sync` only refreshes local dependency files; publishing is a
plain `git push` and the workflow files decide what deploys.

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

1. Require `mainsequence>=9.0.6,<10`, `mainsequence-metatable>=0.1.20,<0.2` and
   `ms-markets[portfolios]>=2.2.5,<3`.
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
   laptop's running local API with `configure_local_client()`, requires Local mode, and runs
   `metatables --local migrations`;
   `--check-only` stays a read-only verification. `binance-connectors migrations revision` gains
   `--local`. The example verifies registration instead of authoring and applying migrations. Every
   hint says: local development runs `metatables --local migrations upgrade --provider
   src.migrations:migration`; hosted environments are migrated by the deployment workflow's migration
   Job.
5. Revisions stay backward compatible and keep their IDs. Revisions 0008 and 0016 branch on
   `op.get_bind().dialect.name` where SQLite needs different statements; their PostgreSQL paths are
   unchanged.
6. Foreign keys keep the actions that revisions 0001 to 0016 and the models declare, including the
   keys into ms-markets tables. Five of them cascade or set null:
   - `acct_spot.account_uid` and `acct_usdm.account_uid` to `ms_markets__account`, and
     `asset_char.asset_uid` to `ms_markets__asset`: `ON DELETE CASCADE`;
   - `market_cap_portfolio_configuration.portfolio_uid` to `ms_markets__portfolio`:
     `ON DELETE SET NULL`;
   - `derived_universe_mapping.derived_universe_uid` to `derived_universe`: `ON DELETE CASCADE`.

   No revision replaces them. `delete_derived_universe` relies on the mapping cascade.

## Consequences

- Every API rollout runs the Job first. A failed migration blocks the rollout, and the previous
  release keeps serving against the new schema, so revisions add first and drop or rename in a later
  release. Redeploying an older image does not roll the schema back.
- A new environment gets its `InterpolatedPrices` storage only after a revision for its own table is
  authored locally (with the variables the Job prints), committed and deployed.
- The local runtime must contain the ms-markets tables that the project tables reference: SQLite
  batch operations reflect foreign-key targets, and finalization resolves them in the catalog. This
  repository does not migrate them.
- Deleting an ms-markets Account or Asset deletes the Binance account detail or asset
  characteristics rows that reference it, deleting an ms-markets Portfolio clears `portfolio_uid` on
  the market-cap portfolio configuration, and deleting a Derived Universe deletes its mappings. The
  referencing table's own key authorizes these effects, so the caller needs no access to this
  repository's tables, and this repository's tables never change who may write the ms-markets ones.
  `MetaTable.get_impact(action="delete_rows")` lists the effects before a delete. On the local SQLite
  runtime, MetaTables also checks the cascade's own reads and writes, so a local delete of a
  referenced row needs access to the referencing tables (MetaTables ADR api/0007).
- The environment's MetaTables API must run 0.1.19 or later, and 0.1.20 matches the lock. The 0.1.20
  client rejects the `/runtime-context/` of an older API, because it still sends the removed
  `runtime_switch_available`, `runtime_switch_error` and `hosted_environment_target`, so
  `upgrade_application` fails before it migrates anything and the API does not roll out. Older APIs
  also mishandle the cascading keys: before 0.1.17 they reject them at finalization
  (`cascading_foreign_key_unsupported`), and 0.1.17 keeps write on a referenced table only for
  callers who can write every table its cascades modify.

## Verification

- On the MetaTables 0.1.18 local SQLite runtime (isolated storage directory, system migrations
  through `0010_cascade_targets`), with the ms-markets 2.2.2 tables present and registered in that
  runtime, `metatables --local migrations upgrade --provider src.migrations:migration head` applies
  the history from empty to `0016` and finalizes all 16 project tables, including the five whose
  keys cascade or set null: 16 active, 0 reserved, 0 failed. `0016` downgrades to `0015` and
  upgrades again, and `metatables --local migrations current` reports `0016 (head)`.
- In that runtime the catalog records the cascade targets of `ms_markets__account` (`acct_spot`,
  `acct_usdm`), `ms_markets__asset` (`asset_char`), `ms_markets__portfolio`
  (`market_cap_portfolio_configuration`, set null) and `derived_universe`
  (`derived_universe_mapping`); all four stay writable. `get_impact(action="delete_rows")` on each is
  allowed with no blockers and lists those effects.
- The migration Job, run against that runtime through `metatables.configure_local_client()`, prints
  `src.migrations:migration: 0016 (already current)` and skips the dynamic provider, because no
  committed revision creates this runtime's `InterpolatedPrices` table. With an uncommitted revision
  for that table, `metatables --local migrations upgrade --provider
  src.portfolios.interpolated_prices_migration:migration head` finalizes it and the Job reports both
  providers `already current`; that revision was then downgraded and removed.
  `src.migrations.scopes:active_scoped_provider` does not load outside the revision wrapper
  (`got NoneType`).
- The workflow file passes the backend's `validate_execution` and its 2.3.0 resource field sets,
  run offline.
- The offline test suite covers the Job order and skip output, the deployment plan, the workflow
  graph, and the local-only preparation.
- On 2026-10-04, with `mainsequence` 9.0.6, `mainsequence-metatable` 0.1.20 and `ms-markets` 2.2.5
  locked, the offline test suite passes (361 tests) and the workflow file still passes the backend
  validator offline (tdag-django `5a6c9280b`). The local SQLite run above has not been repeated on
  0.1.20: the 0.1.20 local API resolves the developer's SDK user through the platform backend at
  startup, and the backend did not answer, so the API never became ready.
- Not verified here: the hosted Job run, the deployment, the branch `validate-workflow` endpoint, the
  hosted MetaTables API version, and the keys on PostgreSQL.
