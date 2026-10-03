"""Project-local MetaTable migration provider for binance-connectors.

Built on the ``metatables.migrations`` builders of the ``mainsequence-metatable`` client (with
``mainsequence`` 9 / ``ms-markets`` 2): ``build_alembic_version_metatable`` +
``build_metatable_migration_provider`` replace the previously hand-written
``AlembicVersionMetaTable`` subclass, ``AlembicMetaTableMigration`` construction, and the
per-namespace version-location logic (the client derives the per-namespace version directory from
``migration_namespace``). The project only supplies its own parameters: the ``binance_connectors``
table app (``PROJECT_TABLE_APP``), the ``src.``-prefixed script/version locations, and its model
scope. Local development runs it with
``metatables --local migrations upgrade --provider src.migrations:migration``; hosted environments
are migrated by the deployment workflow's migration Job (``src/jobs/migrate_binance_connectors.py``).
"""

from __future__ import annotations

from msm.base import MARKETS_SCHEMA, MarketsBase, markets_table_name
from msm.models import AccountGroupTable, AccountTable, AssetCategoryTable, AssetTable
from msm.models.calendars import CalendarTable
from msm.models.indices import IndexTable
from msm.models.portfolios import PortfolioTable
from msm.models.portfolios.signals import SignalMetadataTable
from msm.settings import (
    markets_auto_register_namespace,
    markets_configured_namespace,
)

from metatables import POSTGRES_IDENTIFIER_MAX_LENGTH, bounded_identifier
from metatables.migrations import (
    build_alembic_version_metatable,
    build_metatable_migration_provider,
    metadata_for_models,
)
from src.migrations.registry import metatable_provider_models
from src.settings import PROJECT_NAMESPACE, PROJECT_NAMESPACE_SLUG, PROJECT_TABLE_APP

PROJECT_METATABLE_NAMESPACE = markets_configured_namespace(PROJECT_NAMESPACE)


def _alembic_version_table_name() -> str:
    """Namespace-scoped Alembic version table name under the project app.

    The SDK builder does not reserve room for Alembic's hard-coded ``f"{version_table}_pkc"`` PK
    constraint name, so bound the table name to ``63 - len("_pkc")`` chars (the earlier
    ``IdentifierError`` fix) before handing it to ``build_alembic_version_metatable``.
    """

    name = markets_table_name(
        PROJECT_TABLE_APP,
        "alembic_version",
        suffix=markets_auto_register_namespace(),
    )
    cap = POSTGRES_IDENTIFIER_MAX_LENGTH - len("_pkc")
    return name if len(name) <= cap else bounded_identifier(name, max_length=cap)


BinanceConnectorsAlembicVersion = build_alembic_version_metatable(
    class_name="BinanceConnectorsAlembicVersion",
    namespace=PROJECT_METATABLE_NAMESPACE,
    identifier=f"{PROJECT_NAMESPACE_SLUG}.alembic_version",
    schema=MARKETS_SCHEMA,
    table_name=_alembic_version_table_name(),
)

_DEPENDENCY_MODELS: tuple[type[MarketsBase], ...] = (
    AssetTable,
    AccountGroupTable,
    AccountTable,
    AssetCategoryTable,
    PortfolioTable,
    CalendarTable,
    IndexTable,
    SignalMetadataTable,
)


def project_target_metadata_for_models(models: list[type[MarketsBase]]):
    """Metadata scoped to project models plus FK dependency tables."""

    return metadata_for_models([*models, *_DEPENDENCY_MODELS])


def project_include_object_hook(object_, name, type_, reflected, compare_to):
    """Keep ms-markets dependency tables available for FK resolution only."""

    dependency_table_names = {model.__table__.name for model in _DEPENDENCY_MODELS}
    if type_ == "table" and name in dependency_table_names:
        return False

    table = getattr(object_, "table", None)
    if getattr(table, "name", None) in dependency_table_names:
        return False

    return True


# Shared across the full provider and every scoped provider (src/migrations/scopes.py): only
# ``metatable_models`` differs, so all revisions chain in ONE history / version table.
SHARED_PROVIDER_KWARGS = {
    "package": "src",
    "migration_namespace": PROJECT_METATABLE_NAMESPACE,
    "script_location": "src.migrations:",
    "version_location_prefix": "src.migrations:versions",
    "target_metadata": project_target_metadata_for_models(metatable_provider_models()),
    "alembic_registry": BinanceConnectorsAlembicVersion,
}


migration = build_metatable_migration_provider(
    **SHARED_PROVIDER_KWARGS,
    metatable_models=metatable_provider_models(),
    include_object_hook=project_include_object_hook,
)


__all__ = [
    "BinanceConnectorsAlembicVersion",
    "PROJECT_METATABLE_NAMESPACE",
    "SHARED_PROVIDER_KWARGS",
    "migration",
    "project_include_object_hook",
    "project_target_metadata_for_models",
]
