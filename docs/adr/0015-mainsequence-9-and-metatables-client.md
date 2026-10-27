# ADR 0015: Adopt mainsequence 9, The metatables Client, And ms-markets 2

Status: Accepted (dependency lock pending the `ms-markets` 2.x PyPI release); amends
[ADR 0006](0006-adopt-sdk-managed-metatable-migration-provider.md); amended by
[ADR 0016](0016-deployment-migration-job.md), which raises the floors to `mainsequence` 9.0.6,
`mainsequence-metatable` 0.1.20 and `ms-markets` 2.2.5 and limits `metatables migrations upgrade` and
`downgrade` to the local runtime: hosted environments are migrated by the deployment workflow's
migration Job. [ADR 0020](0020-workload-access-and-table-owning-team.md) raises the floors
to `mainsequence` 9.0.24 and `mainsequence-metatable` 0.1.35 and pins `ms-markets` 2.2.10

Date: 2026-10-01 (floors raised to `mainsequence` 9.0.2 and `mainsequence-metatable` 0.1.6 the
same day)

Amended: 2026-10-27 by the
[mixins module amendment](#2026-10-27-amendment-project-mixins-module-renamed): the project mixins
live in `src/metatable_mixins.py`, not `src/metatables.py`.

## 2026-10-27 Amendment: Project Mixins Module Renamed

Hosted runtimes run with `PYTHONPATH=/workspace/src:/workspace` (tdag-django
`CODE_REPOSITORY_RUNTIME_PYTHONPATH`), so a top-level name under `src/` wins over installed
packages. `src/metatables.py` therefore shadowed the MetaTables client inside every hosted Job and
the API; the same collision made IBKR's first hosted migration fail on import (issue #5). The
project mixins move to `src/metatable_mixins.py`, and `tests/test_sdk8_migration.py` keeps every
top-level name under `src/` clear of the standard library and of other installed distributions.
Decision 5 (subprocesses get only the repository root on `PYTHONPATH`) stays; it no longer guards
against this shadowing.

## Context

`mainsequence` 9 moved MetaTables out of the SDK into the separate `mainsequence-metatable`
distribution, which is imported and run as `metatables`. `ms-markets` 2.0.0 made the same move and
removed the SQL operation scope: `compile_markets_statement(...)` no longer accepts `models=` or
`access=`, compiled operations carry `data_source_uid` at top level, and repository contexts lost
`scope_table(...)` and `reserved_policy`. The SDK also retired `mainsequence migrations`, moved
`refresh-token` to the top level, and no longer keeps credentials in the CodeRepository `.env`.

`mainsequence` 9.0.2 and `mainsequence-metatable` 0.1.6 fixed the upstream issues found while
adopting 9.0.1 and 0.1.5:

- With `data_source_uid` `None`, the 0.1.6 compiler takes the DataSource and the SQL dialect
  together from the runtime of the MetaTables API selected by the caller's Organization
  Environment; missing or malformed runtime metadata raises
  `metatables.DataSourceResolutionError` (MetaTables#9). 0.1.5 failed with
  `'dict' object has no attribute 'uid'`.
- The 0.1.6 wheel ships only `metatables` packages. 0.1.5 also installed top-level `api` and
  `examples` packages that competed with this repository's packages (MetaTables#10).
- Hosted discovery selects the single `metatables` deployment of the caller's Organization
  Environment; `METATABLES_API_URL` is only for a loopback local API (MetaTables#11).
- `mainsequence code-repository update-agent-skills` mirrors the SDK-owned skills offline and
  fully replaces `.agents/skills/mainsequence/`; platform-owned skills moved to the authenticated
  `update-platform-skills` command and `.agents/skills/mainsequence_platform/`
  (mainsequence-sdk#181).

## Decision

1. Require `mainsequence>=9.0.2,<10`, `mainsequence-metatable>=0.1.6,<0.2` (declared directly
   because the project imports `metatables`), and `ms-markets[portfolios]>=2,<3`. The floors are
   the releases with the fixes listed above.
2. Import MetaTables names (`TimeIndexTableRef`, `TimeIndexTableUpdater`, `BaseConfiguration`,
   `TimeIndexMetaTable`, `MetaTable`, `UpdateStatistics`, `schema_table_name`,
   `bounded_identifier`, ...) from `metatables` and the migration builders from
   `metatables.migrations`. Identity, login, CodeRepository, jobs, artifacts, and secrets stay in
   `mainsequence`.
3. Drop `models=` and `access=` from every `compile_markets_statement(...)` call and keep the
   operation, limits, and timeouts. Runtime attachment keeps `models=`
   (`resolve_runtime`, `msm.start_engine`). Account registration accepts a
   `MarketsRepositoryContext` or `MarketsMetaTableHandle` by type instead of probing `scope_table`.
4. Keep the migration provider unchanged: package `src`, namespace `binance-connectors`, version
   table `binance_connectors__alembic_version`, model registry, and revisions `0001`-`0016`. Run it
   with `metatables migrations <command> --provider src.migrations:migration`. The scoped
   `binance-connectors migrations revision` wrapper calls the `metatables` revision command
   in-process, and subprocesses run `python -m metatables.cli.app`.
5. Subprocess `PYTHONPATH` contains only the repository root, because `src/metatables.py` would
   otherwise shadow the installed `metatables` package.
6. Keep the version-matched client skills in `.agents/skills/metatables/`, refresh
   `.agents/skills/ms_markets/` from `ms-markets` 2.0.0, and refresh the SDK-owned
   `.agents/skills/mainsequence/` and the managed `AGENTS.md` section offline from the installed
   SDK. Platform-owned skills are not vendored by this change.
7. Leave `data_source_uid` `None` in every repository context, as `msm.start_engine` builds it:
   the MetaTables API runtime supplies the DataSource and the dialect, so the project configures
   neither a DataSource nor an API URL.

## Consequences

- `uv.lock` and `requirements.txt` keep the SDK 8 resolution until `ms-markets` 2.x is published;
  the release step regenerates them. Until then `pyproject.toml` does not resolve from PyPI alone.
- Repository statements compile for the DataSource and dialect of the MetaTables API runtime. A
  runtime without a usable DataSource fails with `metatables.DataSourceResolutionError`, and an
  explicit `data_source_uid` that differs from the runtime is rejected.
- No installed distribution provides a top-level `api` or `examples` package any more, so
  `examples/` is a namespace package again and starting `uvicorn` needs no `sys.path` ordering.
- SDK 9 has no replacement for `mainsequence.client.utils.META_TABLES_CONSTANTS`, and none of the
  installed packages provides the FIGI security types or Binance exchange codes it served. The
  preview scripts `register_single_option.py`, `register_single_coinm_future.py`, and
  `register_single_usdm_delivery_future.py` built legacy custom-asset payloads from it
  (`to_mainsequence_payload()`) before any other step, so they failed in every mode. They and
  their payload builders are removed. `binance-connectors register-asset --asset-class
  option|usdm-delivery-future|coinm-future` and `POST /v1/assets/registration/plan` and
  `/execute` cover the same contracts through the `ms-markets` registration path.
- `.agents/skills/mainsequence/` follows the installed SDK (9.0.2): the retired SDK MetaTable
  skills are gone, `metatables_transition` is added, and the managed `AGENTS.md` section routes
  MetaTables work to `.agents/skills/metatables/`. Platform-owned skills need the authenticated
  `mainsequence code-repository update-platform-skills`, which installs them under
  `.agents/skills/mainsequence_platform/`.

## Verification

- `python -m metatables.sdk_compat` reports compatible `mainsequence` 9.0.2 interfaces.
- Offline, all three migration providers load with an unchanged Alembic history (16 revisions,
  head `0016`). Logical identifiers, physical table names, columns, foreign keys, and index names
  of every provider and scope model match the SDK 8 build, and are identical under
  `mainsequence-metatable` 0.1.5 and 0.1.6.
- Offline, all 14 migrated statements compiled through the real 0.1.5 compiler against a stubbed
  PostgreSQL runtime, with a top-level `data_source_uid`, no `scope`, `select` mode, and the
  context limits. With 0.1.6, project listings compile with `data_source_uid` `None` for the
  DataSource and dialect of a served runtime, and unusable runtime metadata raises
  `DataSourceResolutionError` (`tests/test_metatables_runtime_data_source.py`).
- From outside the repository, `import api` resolves to this repository's package; the 0.1.6
  distribution installs only `metatables`.
- The offline test suite passes (340 tests: the 335 of the 9.0.1 build plus the runtime
  DataSource tests).
- Not verified here: hosted migration apply, live API or DataNode runs.
