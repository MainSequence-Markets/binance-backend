# ADR 0006: Adopt The SDK-Managed MetaTable Migration Provider

Status: Accepted (Option 1; live migration apply pending auth); amended by
[ADR 0015](0015-mainsequence-9-and-metatables-client.md) (the migration engine and CLI moved to the
`metatables` client: `metatables migrations ...` replaces `mainsequence migrations ...`) and by
[ADR 0016](0016-deployment-migration-job.md) (local development applies migrations with
`metatables --local migrations upgrade --provider src.migrations:migration`; hosted runtimes are
migrated only by the deployment workflow's migration Job)

Date: 2026-06-02

## Context

This project builds on **ms-markets (`msm`)**, which builds on **mainsequence-sdk
(`mainsequence`)**. The SDK and ms-markets were upgraded since ADR 0005:

- `mainsequence` 4.1.x → **4.2.1**
- `ms-markets` 0.0.18 → **0.0.26**

That upgrade changed how MetaTables (including DataNode `PlatformTimeIndexMetaTable` storage tables
and project sidecar tables) get registered, and it breaks the approach ADR 0005 took. The change is
verified against the installed packages.

### What changed (verified, file:line against the installed venv)

1. **`msm.start_engine(...)` is attach-only.** It now calls
   `attach_markets_meta_tables_from_catalog(...)` (`msm/bootstrap.py`) and **does not register or
   create** tables. If a requested model has no finalized catalog row it raises
   `CatalogBootstrapError` (`msm/maintenance/catalog.py:93`) with the literal guidance:
   *"… Run `mainsequence migrations upgrade --provider msm.migrations:migration head` before
   runtime startup."*

2. **MetaTable registration moved to an SDK-managed migration engine.** The SDK ships
   `mainsequence.meta_tables.migrations.AlembicMetaTableMigration` plus a CLI
   (`mainsequence migrations current|revision|render|upgrade`). `upgrade` resolves/registers the
   provider's `metatable_models`, applies the Alembic revision, and finalizes the catalog via
   `sync_metatable_catalog()` (which calls `model.register(...)` per model). ms-markets' own 42
   built-in tables ship as the provider `msm.migrations:migration`.

3. **Projects declare their own tables through a project-local provider**, not by registering at
   runtime and not by hand-writing raw Alembic migrations against the platform. The SDK either
   auto-discovers `mainsequence_migrations:migration` / `{package}.migrations:migration`, or takes an
   explicit `--provider module:attr`. This project keeps the provider in the conventional
   `migrations/__init__.py` package (mirroring `msm/migrations/__init__.py`) and passes it explicitly
   as `--provider src.migrations:migration`, because the project's importable code lives under `src/`
   (there is no top-level `binance_connectors` package for auto-discovery to find). The project lists
   *its* tables in that provider's `metatable_models`;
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

1. **Add a project migration provider** in `migrations/__init__.py` exposing a module-level
   `migration = AlembicMetaTableMigration(...)` whose `metatable_models` lists this project's
   MetaTables: the Binance bar StorageTables and `BinanceAssetCharacteristicsTable`. The provider uses
   a project `AlembicVersionMetaTable` subclass for `alembic_registry=` and the `migrations` Alembic
   `script_location`. Invoked explicitly as `--provider src.migrations:migration`.

2. **Register schemas through the SDK migration CLI**, not at runtime:
   `mainsequence migrations upgrade head` (auto-discovers the project provider). This is the
   "migration engine" — Alembic-driven but **SDK-owned**, not project-hand-authored platform DDL.

3. **Reduce runtime to attach-only.** Replace the runtime-registration helpers
   (`register_bars_storage_runtime`, the `create_schemas`-based `create_spot/futures_markets_runtime`)
   with attach-only `start_engine(models=[...])` calls that assume the catalog is already finalized,
   and surface `CatalogBootstrapError` as "run migrations first" guidance.

4. **Fix the removed-module imports** to `mainsequence.client` (`MetaTable`, `UpdateStatistics`).

This keeps the project on the supported boundary: **the SDK migration provider registers MetaTables;
the runtime only attaches and updates.**

### Namespace-aware version locations (mirrors the ms-markets provider)

Because the project's MetaTables are markets tables whose physical names are suffixed by the active
markets namespace (`MSM_AUTO_REGISTER_NAMESPACE`), the provider keeps an **independent Alembic
revision history per namespace** — the same pattern the ms-markets provider uses:

- `src.migrations.namespace_version_slug(ns)` derives a deterministic filesystem slug (`None`/empty →
  `default`; e.g. `mainsequence.examples` → `mainsequence_examples`; long names truncated + sha1).
- `version_locations` / `version_path` point at `src.migrations:versions/<active-slug>`, so revisions
  land in per-namespace subpackages (`src/migrations/versions/default/`, `…/mainsequence_examples/`, …).
- `BinanceConnectorsAlembicVersion.__alembic_version_table_name__` is built with
  `markets_table_name(MARKETS_TABLE_APP, "<project>_alembic_version", suffix=markets_auto_register_namespace())`,
  so each namespace gets its own version table.
- The provider's project-owned model scope lives in `src/migrations/registry.py`
  (`metatable_provider_models()`), deduped/validated by `__metatable_identifier__`.

## Verified API the implementation will use

- `mainsequence.meta_tables.migrations.AlembicMetaTableMigration(package, migration_namespace,
  script_location, target_metadata, alembic_registry, version_locations=..., version_path=...,
  metatable_models=..., after_register_metatables=...)`.
- `mainsequence.meta_tables.migrations.AlembicVersionMetaTable` — subclass it for `alembic_registry=`.
- CLI: `mainsequence migrations upgrade --provider src.migrations:migration head`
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

Decision update: the SDK migration provider is **explicitly scoped**. The default provider includes
only the project tables needed by the full spot account/portfolio workflow, including `1d` trade-time
bars. Additional bar tables are migrated only through explicit scopes such as `bars:1h`,
`bars:kline:1d`, or `bars:imbalance`. Runtime attaches only.

- [x] **T1 — Fix removed-module imports** (commit `8ac9e9a`). `mainsequence.client.models_metatables`
  → `mainsequence.client` in `binance_asset_characteristics.py` and `tests/test_binance_bars_storage.py`.
- [x] **T2 — Add the project migration provider** (commit `ac0561b`; revised later to narrow default
  scope). `migrations/__init__.py`: SDK migration provider with a `BinanceConnectorsAlembicVersion`
  registry and provider-scoped metadata. The default `metatable_models` intentionally avoids all bar
  family/frequency combinations; optional bar tables are selected through `src.migrations.scopes`.
- [ ] **T3 — Generate and apply the initial migration** (PENDING auth + data source).
  `mainsequence migrations revision --provider src.migrations:migration --autogenerate -m
  "binance-connectors metatables"`, then `mainsequence migrations upgrade --provider
  migrations:migration head`. Offline, `mainsequence migrations current --provider
  migrations:migration` reaches the data-source/auth boundary only; the autogenerate + apply need a
  backend.
- [x] **T4 — Make runtime attach-only** (commit `ac0561b`). `msm_runtime.py` reframed to attach-only;
  `register_bars_storage_runtime` → `attach_bars_runtime` (back-compat alias kept); no `create_schemas`.
- [x] **T5 — CLI runner** (commit `ac0561b`). `_register_ohlc_storage` → `_attach_ohlc_runtime`;
  rejects unsupported frequencies up front; translates `CatalogBootstrapError` into migrate-first
  guidance.
- [~] **T6 — Tests/docs.** Provider/model-set + pinned-frequency tests added (commit `ac0561b`).
  Still pending: refresh `docs/data_nodes/index.md` and supersede the ADR 0005
  runtime-registration sections.

## Consequences

Benefits:

- Matches the supported 0.0.26 boundary: SDK migration provider registers, runtime attaches.
- One declarative place (`migrations/__init__.py`) owns project MetaTable registration; no runtime
  `create_schemas` / hand-bound UIDs.
- Schema changes become reviewable Alembic revisions managed by the SDK engine.

Costs / risks:

- New operational step: `mainsequence migrations upgrade` must run before any runtime use; CI/dev
  docs must teach it. Runtime now *fails loudly* (`CatalogBootstrapError`) if skipped — intended.
- Per-frequency bar StorageTables are built by a memoised factory; migrations must select a concrete
  table scope. The default provider must not enumerate all supported frequencies.
- Requires auth + a data source to apply; the apply step is unverifiable offline.

## Open Questions

1. **Per-frequency StorageTables vs a fixed model list — RESOLVED: scoped concrete tables.** Keep the
   supported factory set (`SUPPORTED_BAR_FREQUENCIES`) available, but migrate only the specific storage
   classes selected by the workflow or CLI scope. `bars:<freq>` means one trade-time table;
   `bars:kline:<freq>` and `bars:imbalance` are explicit opt-ins.
2. **Provider location/name — RESOLVED.** The provider lives in the conventional
   `migrations/__init__.py` package (not a loose root module). Auto-discovery does **not** find it
   here: the SDK only tries `mainsequence_migrations:migration` and `{package}.migrations:migration`,
   and this project's name resolves to `binance_connectors`, which is not importable (code lives under
   `src/`). So the provider is passed explicitly: `--provider src.migrations:migration` (verified offline
   via `load_alembic_metatable_migration_provider("src.migrations:migration")`).
3. **`BinanceAssetCharacteristicsTable` ownership — partially resolved.** It is now listed in the
   project migration provider so the SDK engine registers it. The live apply (T3) must confirm its
   existing identifier and `markets_postgres_identifier`-built FK name are preserved unchanged; the
   asset-registration paths still call `create_spot_markets_runtime` (now attach-only) and must find
   it already migrated.

## Validation Plan

1. AST import audit: zero broken `mainsequence`/`msm` imports (offline).
2. Unit: the provider's `metatable_models` contains the bar StorageTables + `BinanceAssetCharacteristics`;
   runtime helpers call `start_engine` attach-only (no `create_schemas`).
3. Offline: `import src.data_nodes` / `import src.assets` succeed.
4. Authenticated (pending): `mainsequence migrations upgrade head` finalizes the catalog, then a
   bars run attaches and updates one pair (e.g. `BTC/USDT__BINANCE`); a run *without* migrating first
   fails with `CatalogBootstrapError`.
