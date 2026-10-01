# ADR 0015: Adopt mainsequence 9, The metatables Client, And ms-markets 2

Status: Accepted (dependency lock pending the `ms-markets` 2.x PyPI release); amends
[ADR 0006](0006-adopt-sdk-managed-metatable-migration-provider.md)

Date: 2026-10-01

## Context

`mainsequence` 9 moved MetaTables out of the SDK into the separate `mainsequence-metatable`
distribution, which is imported and run as `metatables`. `ms-markets` 2.0.0 made the same move and
removed the SQL operation scope: `compile_markets_statement(...)` no longer accepts `models=` or
`access=`, compiled operations carry `data_source_uid` at top level, and repository contexts lost
`scope_table(...)` and `reserved_policy`. The SDK also retired `mainsequence migrations`, moved
`refresh-token` to the top level, and no longer keeps credentials in the CodeRepository `.env`.

## Decision

1. Require `mainsequence>=9.0.1,<10`, `mainsequence-metatable>=0.1.5,<0.2` (declared directly
   because the project imports `metatables`), and `ms-markets[portfolios]>=2,<3`.
2. Import MetaTables names (`TimeIndexTableRef`, `TimeIndexTableUpdater`, `BaseConfiguration`,
   `TimeIndexMetaTable`, `MetaTable`, `UpdateStatistics`, `schema_table_name`,
   `bounded_identifier`, ...) from `metatables` and the migration builders from
   `metatables.migrations`. Identity, login, CodeRepository, jobs, artifacts, and secrets stay in
   `mainsequence`.
3. Drop `models=` and `access=` from every `compile_markets_statement(...)` call and keep the
   operation, limits, DataSource, and timeouts. Runtime attachment keeps `models=`
   (`resolve_runtime`, `msm.start_engine`). Account registration accepts a
   `MarketsRepositoryContext` or `MarketsMetaTableHandle` by type instead of probing `scope_table`.
4. Keep the migration provider unchanged: package `src`, namespace `binance-connectors`, version
   table `binance_connectors__alembic_version`, model registry, and revisions `0001`-`0016`. Run it
   with `metatables migrations <command> --provider src.migrations:migration`. The scoped
   `binance-connectors migrations revision` wrapper calls the `metatables` revision command
   in-process, and subprocesses run `python -m metatables.cli.app`.
5. Subprocess `PYTHONPATH` contains only the repository root, because `src/metatables.py` would
   otherwise shadow the installed `metatables` package.
6. Keep the version-matched client skills in `.agents/skills/metatables/` and refresh
   `.agents/skills/ms_markets/` from `ms-markets` 2.0.0.

## Consequences

- `uv.lock` and `requirements.txt` keep the SDK 8 resolution until `ms-markets` 2.x is published;
  the release step regenerates them. Until then `pyproject.toml` does not resolve from PyPI alone.
- `mainsequence-metatable` 0.1.5 fails to compile when the context has no `data_source_uid`
  (`'dict' object has no attribute 'uid'`, fixed upstream in 0.1.6). This project relies on the
  runtime-selected DataSource unless `BINANCE_MARKETS_DATA_SOURCE_UID` is set, so live repository
  queries need 0.1.6 or that explicit override.
- `mainsequence-metatable` 0.1.5 also installs top-level `api` and `examples` packages. This
  repository's `api` package wins only when the repository root is first on `sys.path` (pytest
  `pythonpath`, `uvicorn` run from the root). `examples/` is now a regular package so the
  repository copy wins from the root as well.
- SDK 9 has no replacement for `mainsequence.client.utils.META_TABLES_CONSTANTS`, so the legacy
  `to_mainsequence_payload()` preview builders used by `scripts/register_single_option.py`,
  `scripts/register_single_coinm_future.py`, and `scripts/register_single_usdm_delivery_future.py`
  fail until a replacement is chosen.
- The vendored SDK skills in `.agents/skills/mainsequence/` (pinned to 8.1.13) and the managed
  `AGENTS.md` section still need a refresh from a signed-in session.

## Verification

- `python -m metatables.sdk_compat` reports compatible `mainsequence` 9.0.1 interfaces.
- Offline, all three migration providers load with an unchanged Alembic history (16 revisions,
  head `0016`). Logical identifiers, physical table names, columns, foreign keys, and index names
  of every provider and scope model match the SDK 8 build.
- Offline, all 14 migrated statements compile through the real `metatables` compiler against a
  stubbed PostgreSQL runtime, with a top-level `data_source_uid`, no `scope`, `select` mode, and
  the context limits.
- The offline test suite passes (334 tests, as before the upgrade).
- Not verified here: hosted migration apply, live API or DataNode runs.
