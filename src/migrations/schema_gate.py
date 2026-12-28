"""Schema gate for Job launchers (ADR 0020 amendment; Alpaca ADR 0012 pattern).

A Job can start on a new image before the deployment's migration Job has applied that image's
revisions: the signal and portfolio Jobs, their dispatchers and the bars Job promote with every
push and no step orders them after ``migrate`` (ADR 0020). Every launcher therefore calls
:func:`skip_if_schema_behind` before it attaches a runtime or touches any table: when the database
is behind the code, the run ends cleanly without side effects and the next scheduled run does the
work. Revisions add first and drop in a later release (ADR 0020, rule 5), so a database *ahead* of
the code is never a reason to skip. Revision 0023 is the one exception: a run of the release before
it fails on the tables it dropped, and writes nothing (ADR 0024).

Applied revisions are read from this application's Alembic version MetaTable with an ordinary
governed SELECT, so the gate needs read access only and never takes the migration lock. The
ms-markets schema belongs to the Markets deployment, whose version table this application cannot
read: the gate instead waits until the Markets API reports, as ``ms_markets_version`` on its
``/health`` route, at least the ms-markets release this image runs (its ``version`` is the API's
own, ms-markets ADR 0069). The Markets deployment rolls its API out only after its own migration
Job applied that release's revisions.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Any

# The provider the deployment's migration Job applies (src/jobs/migrate_binance_connectors.py).
MIGRATION_PROVIDER = "src.migrations:migration"

# Providers whose version table the gate reads: this application's own.
GATED_PROVIDERS = (MIGRATION_PROVIDER,)

# The gate's name for the Markets deployment, whose release it reads from the Markets API.
MARKETS_API_GATE = "markets-api"


@dataclass(frozen=True, slots=True)
class ProviderSchemaState:
    """One provider's applied revisions compared with the head revision this image ships."""

    provider: str
    applied: tuple[str, ...]
    code_head: str
    behind: bool


@dataclass(frozen=True, slots=True)
class SchemaState:
    providers: tuple[ProviderSchemaState, ...]

    @property
    def behind(self) -> bool:
        return any(provider.behind for provider in self.providers)


def load_provider(reference: str) -> Any:
    from metatables.migrations import load_alembic_metatable_migration_provider

    return load_alembic_metatable_migration_provider(reference)


def script_directory(migration: Any) -> Any:
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    config = Config()
    config.set_main_option("script_location", migration.script_location)
    config.set_main_option("version_locations", " ".join(migration.version_locations))
    return ScriptDirectory.from_config(config)


def code_head_revision(script: Any) -> str:
    """Return the single head revision a provider ships in this image."""

    heads = tuple(script.get_heads())
    if len(heads) != 1:
        raise RuntimeError(f"Expected one migration head, found {heads!r}.")
    return heads[0]


def applied_revisions(migration: Any) -> tuple[str, ...]:
    """Read a provider's applied revisions from its version MetaTable.

    The catalog reserves the version table before the first migration and activates it once
    Alembic has created it. A missing or merely reserved registration means the provider has never
    completed a migration on this database, so no revision is applied.
    """

    import sqlalchemy as sa
    from msm.api.base import operation_result_rows

    from metatables import MetaTable
    from metatables.compiled_sql.v1 import compile_sqlalchemy_statement

    registry = migration.alembic_registry
    registrations = MetaTable.filter(identifier=registry.__metatable_identifier__)
    if not any(
        getattr(registration, "provisioning_status", None) == "active"
        for registration in registrations
    ):
        return ()

    column_name = registry.__alembic_version_column_name__
    version_table = sa.Table(
        migration.version_table,
        sa.MetaData(),
        sa.Column(column_name, sa.String(32), primary_key=True),
        schema=migration.version_table_schema,
    )
    operation = compile_sqlalchemy_statement(
        sa.select(version_table.c[column_name]),
        operation="select",
    )
    rows = operation_result_rows(MetaTable.execute_operation(operation))
    return tuple(str(row[column_name]) for row in rows)


def _is_behind(script: Any, applied: tuple[str, ...], code_head: str) -> bool:
    from alembic.script.revision import ResolutionError
    from alembic.util import CommandError

    if code_head in applied:
        return False
    if not applied:
        return True
    for revision in applied:
        try:
            script.get_revision(revision)
        except (CommandError, ResolutionError):
            # A revision this image does not know: a newer release already migrated the database.
            # It keeps what this older code uses (ADR 0020, rule 5), so the code still runs.
            return False
    return True


def markets_api_version() -> str:
    """The ms-markets release the Environment's Markets API reports on ``GET /health``.

    The API reports it as ``ms_markets_version``; ``version`` is the API's own.
    """

    from msm.client import MarketsClient

    health = MarketsClient.from_environment().request("GET", "/health")
    version = str((health or {}).get("ms_markets_version") or "").strip()
    if not version:
        raise RuntimeError("The Markets API health response carries no ms_markets_version.")
    return version


def required_markets_version() -> str:
    """The ms-markets release this image runs."""

    from importlib.metadata import version

    return version("ms-markets")


def markets_api_state(
    *,
    read_version: Callable[[], str] | None = None,
    required: Callable[[], str] | None = None,
) -> ProviderSchemaState:
    """Whether the Markets deployment runs at least the ms-markets release of this image.

    The readers are resolved when called, not when defined, so a test may replace the module's
    ``markets_api_version`` for every launcher at once.
    """

    from packaging.version import Version

    deployed = (read_version or markets_api_version)()
    needed = (required or required_markets_version)()
    return ProviderSchemaState(
        provider=MARKETS_API_GATE,
        applied=(deployed,),
        code_head=needed,
        behind=Version(deployed).release < Version(needed).release,
    )


def schema_state(
    providers: Iterable[str] = GATED_PROVIDERS,
    *,
    markets: bool = True,
    read_applied: Callable[[Any], tuple[str, ...]] | None = None,
    read_markets: Callable[[], ProviderSchemaState] | None = None,
) -> SchemaState:
    """Compare each provider's applied revisions with the head revision this image ships.

    With ``markets`` the Markets deployment comes first: ``read_markets`` (the module's
    ``markets_api_state`` by default) compares the release the Markets API reports with the one
    this image runs. A launcher whose workload declares no ms-markets-backend access passes
    ``markets=False``: it cannot discover the Markets API and reads no Markets table. The readers
    are resolved when called, so a test may replace the module's functions for every launcher.
    """

    read_applied = read_applied or applied_revisions
    states = [(read_markets or markets_api_state)()] if markets else []
    for reference in providers:
        migration = load_provider(reference)
        script = script_directory(migration)
        code_head = code_head_revision(script)
        applied = tuple(read_applied(migration))
        states.append(
            ProviderSchemaState(
                provider=reference,
                applied=applied,
                code_head=code_head,
                behind=_is_behind(script, applied, code_head),
            )
        )
    return SchemaState(providers=tuple(states))


def skip_if_schema_behind(
    job_label: str,
    *,
    markets: bool = True,
    read_state: Callable[[], SchemaState] | None = None,
    emit: Callable[[str], None] = print,
) -> bool:
    """Return ``True`` (after reporting why) when this run must end without doing any work.

    ``markets=False`` skips the Markets API check, for a workload that declares no
    ms-markets-backend access (the signal dispatcher, which reads only MetaTables and starts
    runs; the portfolio dispatcher runs the preflight through the Markets API and keeps it).
    """

    state = read_state() if read_state is not None else schema_state(markets=markets)
    if not state.behind:
        return False
    details = "; ".join(
        f"{provider.provider} at {', '.join(provider.applied) or 'none'}, code at "
        f"{provider.code_head}"
        for provider in state.providers
        if provider.behind
    )
    emit(
        f"{job_label}: skipped; the database schema is behind this image ({details}). The "
        "deployment's migration Job has not run yet; the next scheduled run will do the work."
    )
    return True


__all__ = [
    "GATED_PROVIDERS",
    "MARKETS_API_GATE",
    "MIGRATION_PROVIDER",
    "ProviderSchemaState",
    "SchemaState",
    "applied_revisions",
    "code_head_revision",
    "load_provider",
    "markets_api_state",
    "markets_api_version",
    "required_markets_version",
    "schema_state",
    "script_directory",
    "skip_if_schema_behind",
]
