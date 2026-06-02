# ADR 0006: Adopt The SDK-Managed MetaTable Migration Provider

Status: Proposed

Date: 2026-06-02

## Context

This project builds on **ms-markets (`msm`)**, which builds on **mainsequence-sdk
(`mainsequence`)**. The SDK and ms-markets were upgraded since ADR 0005:

- `mainsequence` 4.1.x → **4.2.1**
- `ms-markets` 0.0.18 → **0.0.26**

That upgrade changed how MetaTables (including DataNode `PlatformTimeIndexMetaData` storage tables
and project sidecar tables) get registered, and it breaks the approach ADR 0005 took. The change is
verified against the installed packages.

### What changed (verified, file:line against the installed venv)

1. **`msm.start_engine(...)` is attach-only.** It now calls
   `attach_markets_meta_tables_from_catalog(...)` (`msm/bootstrap.py`) and **does not register or
   create** tables. If a requested model has no finalized catalog row it raises
   `CatalogBootstrapError` (`msm/maintenance/catalog.py:93`) with the literal guidance:
   *"… Run `mainsequence migrations upgrade --provider msm.migrations:migration --to head` before
   runtime startup."*

2. **MetaTable registration moved to an SDK-managed migration engine.** The SDK ships
   `mainsequence.meta_tables.migrations.AlembicMetaTableMigration` plus a CLI
   (`mainsequence migrations current|revision|render|upgrade`). `upgrade` resolves/registers the
   provider's `metatable_models`, applies the Alembic revision, and finalizes the catalog via
   `sync_metatable_catalog()` (which calls `model.register(...)` per model). ms-markets' own 42
   built-in tables ship as the provider `msm.migrations:migration`.

3. **Projects declare their own tables through a project-local provider**, not by registering at
   runtime and not by hand-writing raw Alembic migrations against the platform. The SDK discovers a
   provider named `mainsequence_migrations:migration` in the project root (or one passed with
   `--provider module:attr`). The project lists *its* tables in that provider's `metatable_models`;
   the SDK owns the actual schema/catalog work.

4. **`mainsequence.client.models_metatables` was removed.** `MetaTable`, `UpdateStatistics`, and
   `DataNodeUpdate` now live under `mainsequence.client.metatables.core` and are re-exported from
   `mainsequence.client`.

### Why ADR 0005's approach is now wrong

ADR 0005 / commit `149997e` register bar StorageTables **at runtime**: `register_bars_storage_runtime`
calls `start_engine(models=[bar tables + scope])`, and `create_spot/futures_markets_runtime` call
`CurrencySpot.create_schemas(...)` / `Future.create_schemas(...)`. Under 0.0.26:

- `start_engine` can no longer create tables — it only attaches. A bars run that reaches it before the
  bar StorageTables are migrated into the catalog raises `CatalogBootstrapError`.
- The `bootstrap_registration` skill forbids the `create_schemas()` row-class shortcut and runtime
  registration: *"Runtime attachment does not sync migrations, apply migrations, register application
  tables, or reconcile catalog rows."*

So this project must move project-table registration **out of runtime** and into an SDK migration
provider, and reduce `start_engine` usage to attach-only.

### Verified broken imports introduced by the upgrade

The AST import audit (every `from mainsequence|msm import …` name resolved against the venv) found:

- `src/assets/binance_asset_characteristics.py:15` — `from mainsequence.client.models_metatables import MetaTable` (module removed).
- `tests/test_binance_bars_storage.py:136,146` — `from mainsequence.client.models_metatables import UpdateStatistics` (module removed).

(These are independent of the migration redesign but must be fixed for anything to import.)

## Decision

Adopt the SDK-managed MetaTable migration provider for all **project-owned** MetaTables, and make
runtime code attach-only.

1. **Add a project migration provider** `mainsequence_migrations.py` at the repo root exposing a
   module-level `migration = AlembicMetaTableMigration(...)` whose `metatable_models` lists this
   project's MetaTables: the three Binance bar StorageTables and `BinanceAssetCharacteristicsTable`.
   The provider uses a project `AlembicVersionMetaTable` subclass for `alembic_registry=` and a
   project Alembic `script_location`.

2. **Register schemas through the SDK migration CLI**, not at runtime:
   `mainsequence migrations upgrade --to head` (auto-discovers the project provider). This is the
   "migration engine" — Alembic-driven but **SDK-owned**, not project-hand-authored platform DDL.

3. **Reduce runtime to attach-only.** Replace the runtime-registration helpers
   (`register_bars_storage_runtime`, the `create_schemas`-based `create_spot/futures_markets_runtime`)
   with attach-only `start_engine(models=[...])` calls that assume the catalog is already finalized,
   and surface `CatalogBootstrapError` as "run migrations first" guidance.

4. **Fix the removed-module imports** to `mainsequence.client` (`MetaTable`, `UpdateStatistics`).

This keeps the project on the supported boundary: **the SDK migration provider registers MetaTables;
the runtime only attaches and updates.**

## Verified API the implementation will use

- `mainsequence.meta_tables.migrations.AlembicMetaTableMigration(package, migration_namespace,
  script_location, target_metadata, alembic_registry, metatable_models=..., after_register_metatables=...)`.
- `mainsequence.meta_tables.migrations.AlembicVersionMetaTable` — subclass it for `alembic_registry=`.
- CLI: `mainsequence migrations upgrade --to head [--provider mainsequence_migrations:migration]`
  (also `current`, `revision --autogenerate`, `render`).
- `msm.start_engine(models=[...])` — attach-only; raises `CatalogBootstrapError` if not migrated.
- `from mainsequence.client import MetaTable, UpdateStatistics, DataNodeUpdate`.
- Built-in ms-markets provider: `msm.migrations:migration` (42 models) — for ms-markets' own tables,
  not this project's.

## Scope

Includes:

- A project `AlembicMetaTableMigration` provider listing the project's MetaTables.
- Project Alembic scaffolding (`script_location`, version table registry subclass).
- Moving bar-StorageTable and `BinanceAssetCharacteristics` registration off runtime onto the
  migration provider.
- Making `msm_runtime.py` / the bars CLI runner attach-only and drop `create_schemas`.
- Fixing the `mainsequence.client.models_metatables` import breakage.
- Tests for provider model membership and attach-only runtime behavior.

Excludes:

- Re-registering or migrating ms-markets' built-in tables (owned by `msm.migrations:migration`).
- DataNode frame/update logic (unchanged from ADR 0005).
- Futures registration design (ADR 0004).
- Authoring raw platform DDL or a project-local registry/UID map (the SDK provider owns schema work).

## Implementation Tasks

- [ ] **T1 — Fix removed-module imports.** `mainsequence.client.models_metatables` →
  `mainsequence.client` in `binance_asset_characteristics.py:15` and
  `tests/test_binance_bars_storage.py:136,146`. (Unblocks the whole import chain.)
- [ ] **T2 — Add the project migration provider.** Create `mainsequence_migrations.py` at repo root
  with `migration = AlembicMetaTableMigration(...)`; `metatable_models` = the three bar StorageTables
  (resolve the per-frequency factory classes to a concrete set — see Open Questions) +
  `BinanceAssetCharacteristicsTable`. Add a project `AlembicVersionMetaTable` subclass and Alembic
  `script_location` scaffolding.
- [ ] **T3 — Generate and apply the initial migration.** `mainsequence migrations revision
  --autogenerate -m "binance-connectors metatables"`, then `mainsequence migrations upgrade --to head`
  against the dev data source (requires auth + `BINANCE_MARKETS_DATA_SOURCE_UID`).
- [ ] **T4 — Make runtime attach-only.** Rework `src/assets/msm_runtime.py`: drop `create_schemas`
  and the runtime-registration of bar tables; `register_bars_storage_runtime` and
  `create_spot/futures_markets_runtime` become attach-only `start_engine(models=[...])` (still
  re-entrant via `get_runtime()`), assuming a migrated catalog.
- [ ] **T5 — CLI runner.** `src/cli/bars_datanode.py` `_register_ohlc_storage` → attach-only;
  on `CatalogBootstrapError`, emit the "run `mainsequence migrations upgrade` first" guidance.
- [ ] **T6 — Tests/docs.** Provider lists the expected project models; runtime path is attach-only and
  surfaces the migrate-first error; update `docs/data_nodes.md` + the migration plan; supersede the
  ADR 0005 runtime-registration sections.

## Consequences

Benefits:

- Matches the supported 0.0.26 boundary: SDK migration provider registers, runtime attaches.
- One declarative place (`mainsequence_migrations.py`) owns project MetaTable registration; no runtime
  `create_schemas` / hand-bound UIDs.
- Schema changes become reviewable Alembic revisions managed by the SDK engine.

Costs / risks:

- New operational step: `mainsequence migrations upgrade` must run before any runtime use; CI/dev
  docs must teach it. Runtime now *fails loudly* (`CatalogBootstrapError`) if skipped — intended.
- Per-frequency bar StorageTables are built by a memoised factory; the provider needs a **concrete,
  enumerable** model set, which forces a decision on which frequencies are migrated (Open Questions).
- Requires auth + a data source to apply; the apply step is unverifiable offline.

## Open Questions

1. **Per-frequency StorageTables vs a fixed model list.** `kline_bars_storage(freq)` /
   `trade_time_bars_storage(freq)` mint one class per frequency on demand. A migration provider needs
   a fixed `metatable_models` list, so we must either (a) pin a supported frequency set to migrate, or
   (b) reshape the bar tables to a single frequency-agnostic table with frequency as a column/hash
   component. This is the main design decision T2 must resolve.
2. **Provider location/name.** Confirm the SDK auto-discovers `mainsequence_migrations:migration` at
   the repo root for this project layout, or whether `--provider src.something:migration` is needed.
3. **`BinanceAssetCharacteristicsTable` ownership.** It is currently registered via
   `create_spot_markets_runtime`/`create_schemas`; moving it to the provider must preserve its
   existing identifier and the `markets_postgres_identifier`-built FK name.

## Validation Plan

1. AST import audit: zero broken `mainsequence`/`msm` imports (offline).
2. Unit: the provider's `metatable_models` contains the bar StorageTables + `BinanceAssetCharacteristics`;
   runtime helpers call `start_engine` attach-only (no `create_schemas`).
3. Offline: `import src.data_nodes` / `import src.assets` succeed.
4. Authenticated (pending): `mainsequence migrations upgrade --to head` finalizes the catalog, then a
   bars run attaches and updates one pair (e.g. `BTC/USDT__BINANCE`); a run *without* migrating first
   fails with `CatalogBootstrapError`.
